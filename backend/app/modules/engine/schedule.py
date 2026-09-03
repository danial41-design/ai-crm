"""Durable, inspectable planning for proactive lead touches.

The scheduler deliberately keeps the original due date separate from the next worker
attempt. Capacity pressure may delay an attempt, but it must never make an overdue lead
look as though its promised date was silently moved.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, or_, select
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog,
    Lead,
    LeadAutopilotState,
    LeadTouchEvent,
    Message,
    Organization,
    PipelineStage,
)
from app.modules.organizations.schemas import AutopilotOrgSettings, read_autopilot_settings
from app.modules.pipelines.stage_config import StageConfig, read_stage_config
from app.shared.time import as_utc, utcnow

PLANNED = "PLANNED"
WAITING_REVIEW = "WAITING_REVIEW"
PAUSED = "PAUSED"
CANCELLED = "CANCELLED"
RETRY = "RETRY"
SENT = "SENT"
DELETE_PENDING = "DELETE_PENDING"
ARCHIVE_PENDING = "ARCHIVE_PENDING"
ARCHIVED = "ARCHIVED"
COMPLETED = "COMPLETED"
NEEDS_DATE = "NEEDS_DATE"
NEEDS_PLAN = "NEEDS_PLAN"


def progressive_plan(settings: AutopilotOrgSettings) -> dict:
    return {
        "mode": "progressive", "intervals_days": list(settings.progressive_intervals_days),
        "completed": 0, "final_wait_days": settings.progressive_final_wait_days,
        "delete_after": settings.delete_after_progressive, "awaiting_delete": False,
    }


async def apply_working_hours(session: AsyncSession, state: LeadAutopilotState) -> None:
    if state.next_attempt_at is None or state.touch_status not in {PLANNED, RETRY}:
        return
    organization = await session.get(Organization, state.organization_id)
    if organization is None:
        return
    hours = read_autopilot_settings(organization.settings).active_hours
    if hours is None:
        return
    try:
        local = as_utc(state.next_attempt_at).astimezone(ZoneInfo(organization.timezone))
    except ZoneInfoNotFoundError:
        return
    start, end = hours
    inside = start <= local.hour < end if start < end else local.hour >= start or local.hour < end
    if not inside:
        opening = local.replace(hour=start, minute=0, second=0, microsecond=0)
        if opening <= local:
            opening += timedelta(days=1)
        state.next_attempt_at = as_utc(opening)


def finish_plan(state: LeadAutopilotState, reason: str) -> None:
    state.touch_status = COMPLETED
    state.scheduled_for = None
    state.next_attempt_at = None
    state.followup_plan = {**(state.followup_plan or {}), "reason": reason}


def validated_client_time(value: str | None, *, now: datetime | None = None) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    current = as_utc(now or utcnow())
    if when.tzinfo is None or not current < as_utc(when) <= current + timedelta(days=366):
        return None
    return as_utc(when)


async def apply_scenario_plan(
    session: AsyncSession,
    lead: Lead,
    stage: PipelineStage,
    settings: AutopilotOrgSettings,
    action: str,
    *,
    at: datetime,
    client_time: datetime | None = None,
    after_wait_action: str = "stage_interval",
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage)
    config = read_stage_config(stage.settings)
    state.followup_plan = {}
    state.touch_sequence_step = 0
    state.touches_sent = 0
    state.schedule_source = "SCENARIO"
    state.scheduled_for = None
    state.next_attempt_at = None
    state.touch_status = CANCELLED
    if action == "stop":
        state.followup_plan = {"mode": "stop", "reason": "Сценарий: не писать первым"}
        record_event(session, state, "cancelled", reason="Сценарий отменил дальнейшие касания")
        return state
    if action == "after_delay":
        when = as_utc(at) + timedelta(minutes=settings.followup_delay_minutes)
        state.followup_plan = {"mode": action, "delay_minutes": settings.followup_delay_minutes}
    elif action == "progressive":
        when = as_utc(at) + timedelta(days=settings.progressive_intervals_days[0])
        state.followup_plan = progressive_plan(settings)
    elif action == "client_time":
        if client_time is None:
            state.last_touch_error = "Не удалось определить дату: нужно уточнить время у клиента"
            state.touch_status = NEEDS_DATE
            state.followup_plan = {"mode": action, "reason": state.last_touch_error}
            record_event(session, state, "date_missing", reason=state.last_touch_error)
            return state
        when = as_utc(client_time)
        state.followup_plan = {"mode": action}
    elif action in {"stage_interval", "transition"}:
        when = _plan_time(config, at)
        state.schedule_source = "STAGE"
    else:
        state.touch_status = NEEDS_PLAN
        state.followup_plan = {"reason": "Неизвестное действие; выберите правило ожидания"}
        record_event(session, state, "plan_missing", reason=state.followup_plan["reason"])
        return state
    if action in {"after_delay", "client_time"}:
        state.followup_plan = {
            **state.followup_plan, "after_wait_action": after_wait_action,
            "continuation": progressive_plan(settings) if after_wait_action == "progressive" else None,
        }
    state.last_touch_error = None
    state.scheduled_for = when
    state.next_attempt_at = when
    state.touch_status = PLANNED
    if (
        lead.ai_paused
        or not config.touch.enabled
        or lead.status != "OPEN"
        or stage.type != "OPEN"
    ):
        state.next_attempt_at = None
        state.touch_status = PAUSED
        state.followup_plan = {**state.followup_plan, "pause_scope": "lead" if lead.ai_paused else "stage"}
    elif action in {"stage_interval", "transition"} and config.touch.max_touches == 0:
        state.scheduled_for = None
        state.next_attempt_at = None
        finish_plan(state, "Лимит напоминаний этапа равен 0")
    await apply_working_hours(session, state)
    record_event(session, state, "scenario_planned", reason=f"Действие после ответа: {action}")
    return state


async def finalize_exhausted_lead(
    session: AsyncSession,
    organization_id: UUID,
    lead_id: UUID,
    *,
    now: datetime | None = None,
) -> str | None:
    """Archive or explicitly delete a completed chain under the lead/state lock."""
    current = as_utc(now or utcnow())
    result = await session.execute(
        select(Lead, LeadAutopilotState)
        .join(LeadAutopilotState, LeadAutopilotState.lead_id == Lead.id)
        .where(Lead.id == lead_id, Lead.organization_id == organization_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    row = result.one_or_none()
    if row is None:
        return None
    lead, state = row
    plan = state.followup_plan or {}
    organization = await session.get(Organization, organization_id)
    stage = await session.get(PipelineStage, lead.stage_id)
    if organization is None or stage is None:
        return None
    org_settings = read_autopilot_settings(organization.settings)
    config = read_stage_config(stage.settings)
    if state.touch_status == DELETE_PENDING and not org_settings.delete_after_progressive:
        state.touch_status = ARCHIVE_PENDING
        state.followup_plan = {**plan, "awaiting_delete": False, "delete_after": False}
        plan = state.followup_plan
        record_event(session, state, "archive_planned", reason="Удаление отключено; лид будет сохранён в архиве")
    if (
        lead.ai_paused
        or lead.status != "OPEN"
        or stage.type != "OPEN"
        or state.stage_id != lead.stage_id
        or not org_settings.ai_enabled
        or org_settings.drafts_only
        or not config.touch.enabled
        or state.touch_status not in {DELETE_PENDING, ARCHIVE_PENDING}
        or not state.next_attempt_at
        or as_utc(state.next_attempt_at) > current
        or not state.last_touch_at
        or plan.get("mode") != "progressive"
        or not plan.get("intervals_days")
        or plan.get("completed", 0) != len(plan["intervals_days"])
    ):
        return None
    latest_reply = await session.scalar(
        select(Message.occurred_at)
        .where(
            Message.organization_id == organization_id,
            Message.direction == "IN",
            or_(Message.lead_id == lead.id, Message.contact_id == lead.contact_id),
            Message.occurred_at >= state.last_touch_at,
        )
        .order_by(Message.occurred_at.desc())
        .limit(1)
    )
    if latest_reply is not None:
        await schedule_after_inbound(session, lead, stage, latest_reply)
        await session.commit()
        return None
    delete = state.touch_status == DELETE_PENDING and plan.get("delete_after") and org_settings.delete_after_progressive
    session.add(
        AuditLog(
            organization_id=organization_id,
            user_id=None,
            source="AI_AUTOPILOT",
            action="lead.delete" if delete else "lead.archive",
            entity_type="lead",
            entity_id=lead.id,
            old_values={
                "lead": {
                    column.name: str(getattr(lead, column.name))
                    for column in lead.__table__.columns
                },
                "followup_plan": plan,
            },
            new_values=None,
            reason="Прогрессивная цепочка завершена; после последнего сообщения ответа не было",
        )
    )
    if delete:
        await session.delete(lead)
    else:
        state.touch_status = ARCHIVED
        state.scheduled_for = None
        state.next_attempt_at = None
        state.followup_plan = {**plan, "reason": "Нет ответа — цепочка завершена, история сохранена"}
        record_event(session, state, "archived", reason=state.followup_plan["reason"])
    await session.commit()
    return "deleted" if delete else "archived"


async def delete_exhausted_lead(session: AsyncSession, organization_id: UUID, lead_id: UUID, *, now: datetime | None = None) -> bool:
    return await finalize_exhausted_lead(session, organization_id, lead_id, now=now) == "deleted"


def interval_for(config: StageConfig, step: int) -> timedelta:
    ladder = config.touch.sequence_days
    if ladder:
        return timedelta(days=ladder[min(max(step, 0), len(ladder) - 1)])
    return timedelta(hours=config.touch.delay_hours)


def _plan_time(config: StageConfig, base: datetime, step: int = 0) -> datetime:
    return as_utc(base) + interval_for(config, step)


def record_event(
    session: AsyncSession,
    state: LeadAutopilotState,
    event_type: str,
    *,
    reason: str | None = None,
) -> None:
    session.add(
        LeadTouchEvent(
            organization_id=state.organization_id,
            lead_id=state.lead_id,
            event_type=event_type,
            scheduled_for=state.scheduled_for,
            next_attempt_at=state.next_attempt_at,
            reason=reason,
            payload={
                "status": state.touch_status,
                "source": state.schedule_source,
                "step": state.touch_sequence_step,
                "retry_count": state.retry_count,
                "followup_plan": state.followup_plan or {},
            },
        )
    )


async def ensure_state(
    session: AsyncSession, lead: Lead, stage: PipelineStage, *, now: datetime | None = None
) -> LeadAutopilotState:
    """Create or repair a per-lead plan without sending anything."""
    current = now or utcnow()
    state = (
        await session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one_or_none()
    config = read_stage_config(stage.settings)
    if state is None:
        state = LeadAutopilotState(
            organization_id=lead.organization_id,
            lead_id=lead.id,
            stage_id=stage.id,
            asked_question_keys=[],
            touches_sent=0,
            touch_status=PAUSED if lead.ai_paused else PLANNED,
            schedule_source="STAGE",
        )
        session.add(state)
        await session.flush()
    elif state.stage_id != stage.id:
        state.stage_id = stage.id
        state.asked_question_keys = []
        state.touches_sent = 0
        state.touch_sequence_step = 0
        state.retry_count = 0
        state.last_touch_error = None
        state.attention_required = False
        state.attention_reason = None
        state.followup_plan = {}
        state.scheduled_for = None
        state.next_attempt_at = None
        state.touch_status = PLANNED

    # A manual outbound message is a genuine first contact too. Backfill existing
    # leads lazily so deployment needs no destructive history migration.
    if state.first_touch_at is None:
        outbound = (
            await session.execute(
                select(Message.occurred_at)
                .where(
                    Message.organization_id == lead.organization_id,
                    Message.lead_id == lead.id,
                    Message.direction == "OUT",
                )
                .order_by(Message.occurred_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if outbound is not None:
            state.first_touch_at = as_utc(outbound)
            state.last_touch_at = as_utc(outbound)

    if state.scheduled_for is None and state.touch_status in {PLANNED, RETRY}:
        plan = state.followup_plan or {}
        if plan.get("mode") in {"client_time", "after_delay", "progressive"}:
            # A lost explicit date must never become an immediate first contact.
            state.touch_status = NEEDS_PLAN
            state.next_attempt_at = None
            state.followup_plan = {**plan, "reason": "Потеряна дата плана; назначьте следующее касание"}
            record_event(session, state, "plan_missing", reason=state.followup_plan["reason"])
            return state
        if state.first_touch_at is None:
            # First-contact timing is now either the queue's immediate due time
            # or an explicit date selected in the lead card. Stages no longer
            # carry a hidden first-contact delay.
            state.scheduled_for = as_utc(current)
        else:
            base = state.last_touch_at or lead.created_at or current
            state.scheduled_for = _plan_time(config, base, state.touch_sequence_step)
        state.next_attempt_at = state.scheduled_for
        state.touch_status = PAUSED if lead.ai_paused else PLANNED
        record_event(session, state, "planned", reason="Первичное расписание этапа")
    if state.touch_status in {PLANNED, RETRY} and state.next_attempt_at is None:
        state.next_attempt_at = state.scheduled_for
        record_event(session, state, "plan_repaired", reason="Восстановлена дата попытки из сохранённого плана")
    inactive = lead.ai_paused or not config.touch.enabled or lead.status != "OPEN" or stage.type != "OPEN"
    if inactive and state.touch_status in {PLANNED, RETRY, DELETE_PENDING, ARCHIVE_PENDING}:
        state.followup_plan = {**(state.followup_plan or {}), "pause_scope": "lead" if lead.ai_paused else "stage", "resume_status": state.touch_status}
        state.touch_status = PAUSED
        state.next_attempt_at = None
    elif not inactive and state.touch_status == PAUSED and (state.followup_plan or {}).get("pause_scope") == "stage":
        plan = dict(state.followup_plan)
        state.touch_status = plan.pop("resume_status", PLANNED)
        plan.pop("pause_scope", None)
        state.followup_plan = plan
        state.scheduled_for = state.scheduled_for or (as_utc(current) if state.first_touch_at is None else _plan_time(config, state.last_touch_at or current))
        state.next_attempt_at = max(as_utc(current), as_utc(state.scheduled_for))
        record_event(session, state, "resumed", reason="Плановые касания включены на этапе")
    await apply_working_hours(session, state)
    return state


async def schedule_after_success(
    session: AsyncSession,
    lead: Lead,
    stage: PipelineStage,
    *,
    sent_at: datetime | None = None,
    source: str = "AI",
    is_initial: bool = False,
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage, now=sent_at)
    config = read_stage_config(stage.settings)
    when = as_utc(sent_at or utcnow())
    is_first = is_initial or state.first_touch_at is None
    state.first_touch_at = state.first_touch_at or when
    state.last_touch_at = when
    state.retry_count = 0
    state.last_touch_error = None
    plan = dict(state.followup_plan or {})
    state.schedule_source = "SCENARIO" if plan else source
    state.touch_status = SENT
    one_off = plan.get("mode") in {"after_delay", "client_time"}
    if one_off and plan.get("after_wait_action") == "progressive":
        # The message at the promised date is already reminder #1. Do not wait
        # the first progressive interval again before counting that send.
        plan = dict(plan["continuation"])
    if plan.get("mode") == "progressive" and source == "AI":
        completed = int(plan.get("completed", 0)) + 1
        intervals = plan["intervals_days"]
        plan["completed"] = completed
        state.touches_sent += 1
        state.touch_sequence_step = completed
        if completed < len(intervals):
            state.scheduled_for = when + timedelta(days=intervals[completed])
            state.touch_status = PLANNED
        else:
            state.scheduled_for = when + timedelta(days=plan["final_wait_days"])
            state.touch_status = DELETE_PENDING if plan.get("delete_after") else ARCHIVE_PENDING
            plan["awaiting_delete"] = bool(plan.get("delete_after"))
        state.followup_plan = plan
        state.next_attempt_at = state.scheduled_for
        if lead.ai_paused or not config.touch.enabled:
            state.followup_plan = {**plan, "pause_scope": "lead" if lead.ai_paused else "stage", "resume_status": state.touch_status}
            state.next_attempt_at = None
            state.touch_status = PAUSED
        await apply_working_hours(session, state)
        record_event(session, state, "sent", reason="Доставлено касание прогрессивной цепочки")
        return state
    state.followup_plan = {}
    if one_off:
        state.touches_sent = 0
        state.touch_sequence_step = 0
    elif not is_first:
        state.touches_sent += 1
        state.touch_sequence_step += 1
    if (
        lead.ai_paused
        or not config.touch.enabled
        or state.touches_sent >= config.touch.max_touches
    ):
        state.next_attempt_at = None
        state.scheduled_for = None
        if lead.ai_paused or not config.touch.enabled:
            state.touch_status = PAUSED
            state.followup_plan = {"pause_scope": "lead" if lead.ai_paused else "stage"}
        else:
            finish_plan(state, "Нет ответа — достигнут лимит напоминаний этапа")
    else:
        state.scheduled_for = _plan_time(config, when, state.touch_sequence_step)
        state.next_attempt_at = state.scheduled_for
        state.touch_status = PLANNED
    await apply_working_hours(session, state)
    record_event(session, state, "sent", reason="Касание успешно доставлено")
    return state


async def schedule_after_inbound(
    session: AsyncSession, lead: Lead, stage: PipelineStage, at: datetime
) -> LeadAutopilotState:
    """A client reply cancels the old queue position and starts a fresh interval."""
    state = await ensure_state(session, lead, stage, now=at)
    config = read_stage_config(stage.settings)
    state.last_incoming_at = as_utc(at)
    state.followup_plan = {}
    state.touch_sequence_step = 0
    state.touches_sent = 0
    state.retry_count = 0
    state.last_touch_error = None
    state.schedule_source = "STAGE"
    if lead.ai_paused or not config.touch.enabled or lead.status != "OPEN" or stage.type != "OPEN":
        state.touch_status = PAUSED
        state.scheduled_for = None
        state.next_attempt_at = None
        state.followup_plan = {"pause_scope": "lead" if lead.ai_paused else "stage"}
    elif config.touch.max_touches == 0:
        finish_plan(state, "Лимит напоминаний этапа равен 0")
    else:
        state.scheduled_for = _plan_time(config, at)
        state.next_attempt_at = state.scheduled_for
        state.touch_status = PLANNED
    await apply_working_hours(session, state)
    record_event(session, state, "client_reply", reason="Клиент ответил; очередь пересчитана")
    return state


async def postpone_for_capacity(session: AsyncSession, state: LeadAutopilotState) -> None:
    state.next_attempt_at = as_utc(state.next_attempt_at or utcnow()) + timedelta(days=1)
    if state.touch_status != DELETE_PENDING:
        state.touch_status = RETRY
    record_event(session, state, "capacity_delayed", reason="Очередь касаний перенесена на день")


async def record_failure(session: AsyncSession, state: LeadAutopilotState, reason: str) -> None:
    state.retry_count += 1
    state.last_touch_error = reason[:1000]
    state.next_attempt_at = utcnow() + timedelta(minutes=min(60 * (2**state.retry_count), 24 * 60))
    state.touch_status = RETRY
    if state.retry_count >= 3:
        state.attention_required = True
        state.attention_reason = "Не удалось отправить касание после 3 попыток"
    record_event(session, state, "failed", reason=reason)
    await apply_working_hours(session, state)


async def set_paused(
    session: AsyncSession, lead: Lead, stage: PipelineStage, paused: bool
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage)
    if paused:
        state.followup_plan = {**(state.followup_plan or {}), "resume_status": state.touch_status, "pause_scope": "lead"}
        state.touch_status = PAUSED
        state.next_attempt_at = None
        record_event(session, state, "paused", reason="AI выключен пользователем")
    else:
        config = read_stage_config(stage.settings)
        plan = dict(state.followup_plan or {})
        previous_status = plan.pop("resume_status", state.touch_status)
        plan.pop("pause_scope", None)
        state.followup_plan = plan
        if previous_status in {CANCELLED, NEEDS_DATE, NEEDS_PLAN, ARCHIVED, COMPLETED, SENT}:
            state.touch_status = previous_status
            state.next_attempt_at = None
            return state
        base = state.last_touch_at or utcnow()
        state.scheduled_for = state.scheduled_for or _plan_time(
            config, base, state.touch_sequence_step
        )
        state.next_attempt_at = max(utcnow(), as_utc(state.scheduled_for))
        state.touch_status = (
            previous_status if previous_status in {DELETE_PENDING, ARCHIVE_PENDING} else PLANNED
        )
        record_event(session, state, "resumed", reason="AI включен пользователем")
    await apply_working_hours(session, state)
    return state


async def schedule_manual(
    session: AsyncSession, lead: Lead, stage: PipelineStage, when: datetime
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage, now=when)
    state.scheduled_for = as_utc(when)
    state.next_attempt_at = as_utc(when)
    state.schedule_source = "MANUAL"
    state.followup_plan = {}
    state.touches_sent = 0
    state.touch_sequence_step = 0
    state.last_touch_error = None
    state.touch_status = PAUSED if lead.ai_paused else PLANNED
    await apply_working_hours(session, state)
    record_event(session, state, "manual_scheduled", reason="Дата касания назначена пользователем")
    return state


async def cancel_if_new_inbound(session: AsyncSession, lead: Lead, stage: PipelineStage, state: LeadAutopilotState) -> bool:
    since = state.last_incoming_at or state.last_touch_at or lead.created_at
    latest = await session.scalar(
        select(Message.occurred_at).where(
            Message.organization_id == lead.organization_id, Message.direction == "IN",
            or_(Message.lead_id == lead.id, and_(Message.lead_id.is_(None), Message.contact_id == lead.contact_id)),
            Message.occurred_at > since,
        ).order_by(Message.occurred_at.desc()).limit(1)
    )
    if latest is None:
        return False
    await schedule_after_inbound(session, lead, stage, latest)
    await session.commit()
    return True


async def clear_attention(
    session: AsyncSession, lead: Lead, stage: PipelineStage
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage)
    state.attention_required = False
    state.attention_reason = None
    record_event(session, state, "attention_cleared", reason="Пользователь снял отметку менеджера")
    return state


async def touch_timeline(
    session: AsyncSession, organization_id: UUID, lead_id: UUID, limit: int = 30
) -> list[LeadTouchEvent]:
    rows = await session.execute(
        select(LeadTouchEvent)
        .where(LeadTouchEvent.organization_id == organization_id, LeadTouchEvent.lead_id == lead_id)
        .order_by(LeadTouchEvent.created_at.desc())
        .limit(limit)
    )
    return list(rows.scalars())
