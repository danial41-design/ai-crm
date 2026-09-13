"""Explain autopilot failures from durable, tenant-scoped evidence only.

This module intentionally never calls an LLM and never reads application logs or
settings outside ``actor.organization_id``.  It is safe to use when the LLM itself
is the component that is failing.
"""
# ruff: noqa: E501

from __future__ import annotations

from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import (
    AuditLog,
    Integration,
    Lead,
    LeadAutopilotState,
    LeadTouchEvent,
    Organization,
)
from app.shared.time import as_utc


def _local_time(value: Any, timezone_name: str) -> str:
    try:
        timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        timezone = ZoneInfo("UTC")
        timezone_name = "UTC"
    local = as_utc(value).astimezone(timezone)
    return f"{local:%d.%m.%Y %H:%M} ({timezone_name})"


def is_diagnostic_request(text: str) -> bool:
    value = text.casefold()
    signals = (
        "почему бот",
        "бот не пишет",
        "касани",
        "ваха",
        "waha",
        "ошибк",
        "404",
        "openai",
        "промпт",
        "почему написал",
        "когда касаем",
        "когда касание",
        "следующее касание",
        "ближайшее касание",
        "ближайшие касания",
        "самые ближайшие",
    )
    return any(signal in value for signal in signals)


def _error_advice(error: str) -> tuple[str, str]:
    value = error.casefold()
    if "404" in value or "waha" in value:
        return (
            "WAHA не нашёл нужный API-маршрут или сессию WhatsApp.",
            "Проверьте в «Настройки → Интеграции», что WAHA подключён и WhatsApp-сессия активна; затем повторите касание.",
        )
    if "name or service not known" in value or "connection" in value or "network" in value:
        return (
            "Сервис доставки временно недоступен по сети.",
            "Проверьте доступность WAHA и DNS на сервере; очередь сохранена и повторит отправку автоматически.",
        )
    if any(
        token in value
        for token in ("openai", "quota", "insufficient", "429", "api key", "provider")
    ):
        return (
            "Недоступен провайдер генерации сообщений или исчерпан его лимит.",
            "Проверьте ключ и лимиты AI-провайдера. После восстановления повторите касание; очередь не удаляется.",
        )
    if "whatsapp" in value or "no supplied phone" in value:
        return (
            "У лида нет номера, зарегистрированного в WhatsApp.",
            "Карточка не будет получать первое касание; система освобождает её слот и сдвигает очередь вперёд.",
        )
    return (
        "Последняя отправка завершилась временной ошибкой.",
        "Откройте журнал касаний, проверьте текст ошибки и повторите касание после устранения причины.",
    )


async def diagnose_autopilot(
    session: AsyncSession, actor: ActorContext, question: str, lead_id: str | None = None
) -> dict[str, Any]:
    actor.require("audit.read")
    timezone_name = (
        await session.scalar(
            select(Organization.timezone).where(Organization.id == actor.organization_id)
        )
        or "UTC"
    )
    target: UUID | None = UUID(lead_id) if lead_id else None
    if target is not None:
        exists = await session.scalar(
            select(Lead.id).where(Lead.id == target, Lead.organization_id == actor.organization_id)
        )
        if exists is None:
            return {
                "answer": "Лид не найден в текущей организации. Я не могу просматривать данные другой организации."
            }

    schedule_question = any(
        phrase in question.casefold()
        for phrase in (
            "когда касаем",
            "когда касание",
            "следующее касание",
            "ближайшее касание",
            "ближайшие касания",
            "самые ближайшие",
        )
    )
    if schedule_question:
        if target is None and any(
            phrase in question.casefold()
            for phrase in ("ближайшее", "ближайшие", "самые ближайшие")
        ):
            rows = list(
                (
                    await session.execute(
                        select(LeadAutopilotState, Lead)
                        .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                        .where(
                            LeadAutopilotState.organization_id == actor.organization_id,
                            Lead.organization_id == actor.organization_id,
                            LeadAutopilotState.next_attempt_at.is_not(None),
                        )
                        .order_by(LeadAutopilotState.next_attempt_at.asc())
                        .limit(5)
                    )
                ).all()
            )
            if rows:
                items = "; ".join(
                    f"{lead.title}: {_local_time(state.next_attempt_at, timezone_name)}"
                    for state, lead in rows
                )
                return {"answer": f"Ближайшие касания: {items}."}
        state_query = select(LeadAutopilotState).where(
            LeadAutopilotState.organization_id == actor.organization_id
        )
        if target is not None:
            state_query = state_query.where(LeadAutopilotState.lead_id == target)
        state = (
            await session.execute(
                state_query.order_by(LeadAutopilotState.next_attempt_at.asc().nullslast()).limit(1)
            )
        ).scalar_one_or_none()
        if state and state.next_attempt_at:
            return {
                "answer": "Следующее касание в текущей организации запланировано на "
                f"{_local_time(state.next_attempt_at, timezone_name)}. "
                f"Статус очереди: {state.touch_status}."
            }
        lead_count = int(
            await session.scalar(
                select(func.count(Lead.id)).where(
                    Lead.organization_id == actor.organization_id,
                    Lead.status == "OPEN",
                )
            )
            or 0
        )
        plan_count = int(
            await session.scalar(
                select(func.count(LeadAutopilotState.id)).where(
                    LeadAutopilotState.organization_id == actor.organization_id
                )
            )
            or 0
        )
        if lead_count == 0:
            return {
                "answer": "В текущей организации нет активных лидов, поэтому очередь "
                "касаний пуста и ближайшего времени нет."
            }
        if plan_count == 0:
            return {
                "answer": f"В текущей организации есть {lead_count} активных лидов, но для "
                "них ещё не созданы планы касаний. Нужно запустить планирование очереди."
            }
        return {
            "answer": f"В текущей организации есть {lead_count} активных лидов и "
            f"{plan_count} записей автопилота, но ни у одной нет следующего времени. "
            "Проверьте паузу AI и лидов, ожидающих действия менеджера."
        }

    events_query = select(LeadTouchEvent).where(
        LeadTouchEvent.organization_id == actor.organization_id
    )
    if target is not None:
        events_query = events_query.where(LeadTouchEvent.lead_id == target)
    event = (
        await session.execute(events_query.order_by(LeadTouchEvent.created_at.desc()).limit(1))
    ).scalar_one_or_none()

    # For “why did it write this?” use the exact persisted decision, but return a
    # concise explanation rather than exposing the full internal prompt.
    if target is not None and ("написал" in question.casefold() or "промпт" in question.casefold()):
        audit = (
            await session.execute(
                select(AuditLog)
                .where(
                    AuditLog.organization_id == actor.organization_id,
                    AuditLog.entity_id == target,
                    AuditLog.action.in_(("engine.touch", "engine.turn")),
                )
                .order_by(AuditLog.timestamp.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if audit is not None:
            data = audit.new_values or {}
            conditions = "; ".join(str(x) for x in data.get("conditions") or [])
            return {
                "answer": f"Я проверил сохранённый prompt этого касания. Сообщение было создано для цели этапа «{data.get('goal') or 'не указана'}». Условия отправки: {conditions or 'не зафиксированы'}. В ответ вошли правила этапа и контекст только этого лида; полный внутренний prompt другим организациям недоступен."
            }

    if event is not None and event.reason:
        cause, action = _error_advice(event.reason)
        return {"answer": f"Причина: {cause} Последняя запись очереди: «{event.reason}». {action}"}

    state_query = select(LeadAutopilotState).where(
        LeadAutopilotState.organization_id == actor.organization_id
    )
    if target is not None:
        state_query = state_query.where(LeadAutopilotState.lead_id == target)
    state = (
        await session.execute(state_query.order_by(LeadAutopilotState.updated_at.desc()).limit(1))
    ).scalar_one_or_none()
    if state and state.last_touch_error:
        cause, action = _error_advice(state.last_touch_error)
        return {
            "answer": f"Причина: {cause} Последняя ошибка: «{state.last_touch_error}». {action}"
        }

    waha = await session.scalar(
        select(Integration)
        .where(Integration.organization_id == actor.organization_id, Integration.provider == "WAHA")
        .limit(1)
    )
    if waha is None or waha.status != "CONNECTED":
        return {
            "answer": "WAHA не подключён или не активен в этой организации. Откройте «Настройки → Интеграции», подключите WhatsApp и после этого поставьте касание в очередь."
        }
    return {
        "answer": "В журнале текущей организации нет ошибки доставки. Бот может ожидать своё время в очереди или рабочее окно. Откройте карточку лида и проверьте «След. контакт» и статус AI."
    }
