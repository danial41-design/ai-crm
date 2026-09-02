"""Durable, inspectable planning for proactive lead touches.

The scheduler deliberately keeps the original due date separate from the next worker
attempt. Capacity pressure may delay an attempt, but it must never make an overdue lead
look as though its promised date was silently moved.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Lead, LeadAutopilotState, LeadTouchEvent, Message, PipelineStage
from app.modules.pipelines.stage_config import StageConfig, read_stage_config
from app.shared.time import as_utc, utcnow

PLANNED = "PLANNED"
WAITING_REVIEW = "WAITING_REVIEW"
PAUSED = "PAUSED"
CANCELLED = "CANCELLED"
RETRY = "RETRY"
SENT = "SENT"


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
            },
        )
    )


async def ensure_state(
    session: AsyncSession, lead: Lead, stage: PipelineStage, *, now: datetime | None = None
) -> LeadAutopilotState:
    """Create or repair a per-lead plan without sending anything."""
    current = now or utcnow()
    state = (
        await session.execute(select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id))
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

    if state.scheduled_for is None:
        if state.first_touch_at is None:
            state.scheduled_for = as_utc(lead.created_at or current) + timedelta(
                minutes=config.touch.initial_delay_minutes
            )
        else:
            base = state.last_touch_at or lead.created_at or current
            state.scheduled_for = _plan_time(config, base, state.touch_sequence_step)
        state.next_attempt_at = state.scheduled_for
        state.touch_status = PAUSED if lead.ai_paused else PLANNED
        record_event(session, state, "planned", reason="Первичное расписание этапа")
    return state


async def schedule_after_success(
    session: AsyncSession,
    lead: Lead,
    stage: PipelineStage,
    *,
    sent_at: datetime | None = None,
    source: str = "AI",
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage, now=sent_at)
    config = read_stage_config(stage.settings)
    when = as_utc(sent_at or utcnow())
    is_first = state.first_touch_at is None
    state.first_touch_at = state.first_touch_at or when
    state.last_touch_at = when
    state.retry_count = 0
    state.last_touch_error = None
    state.schedule_source = source
    state.touch_status = SENT
    if not is_first:
        state.touches_sent += 1
        state.touch_sequence_step += 1
    if lead.ai_paused or not (config.ai_enabled and config.touch.enabled) or (
        not is_first and state.touches_sent >= config.touch.max_touches
    ):
        state.next_attempt_at = None
        state.scheduled_for = None
        state.touch_status = PAUSED if lead.ai_paused else SENT
    else:
        state.scheduled_for = _plan_time(config, when, state.touch_sequence_step)
        state.next_attempt_at = state.scheduled_for
        state.touch_status = PLANNED
    record_event(session, state, "sent", reason="Касание успешно доставлено")
    return state


async def schedule_after_inbound(
    session: AsyncSession, lead: Lead, stage: PipelineStage, at: datetime
) -> LeadAutopilotState:
    """A client reply cancels the old queue position and starts a fresh interval."""
    state = await ensure_state(session, lead, stage, now=at)
    config = read_stage_config(stage.settings)
    state.last_incoming_at = as_utc(at)
    state.touch_sequence_step = 0
    state.touches_sent = 0
    state.retry_count = 0
    state.last_touch_error = None
    state.schedule_source = "STAGE"
    if lead.ai_paused or not (config.ai_enabled and config.touch.enabled):
        state.touch_status = PAUSED
        state.next_attempt_at = None
    else:
        state.scheduled_for = _plan_time(config, at)
        state.next_attempt_at = state.scheduled_for
        state.touch_status = PLANNED
    record_event(session, state, "client_reply", reason="Клиент ответил; очередь пересчитана")
    return state


async def postpone_for_capacity(session: AsyncSession, state: LeadAutopilotState) -> None:
    state.next_attempt_at = as_utc(state.next_attempt_at or utcnow()) + timedelta(days=1)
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


async def set_paused(
    session: AsyncSession, lead: Lead, stage: PipelineStage, paused: bool
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage)
    if paused:
        state.touch_status = PAUSED
        state.next_attempt_at = None
        record_event(session, state, "paused", reason="AI выключен пользователем")
    else:
        config = read_stage_config(stage.settings)
        base = state.last_touch_at or utcnow()
        state.scheduled_for = state.scheduled_for or _plan_time(config, base, state.touch_sequence_step)
        state.next_attempt_at = max(utcnow(), state.scheduled_for)
        state.touch_status = PLANNED
        record_event(session, state, "resumed", reason="AI включен пользователем")
    return state


async def schedule_manual(
    session: AsyncSession, lead: Lead, stage: PipelineStage, when: datetime
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage, now=when)
    state.scheduled_for = as_utc(when)
    state.next_attempt_at = as_utc(when)
    state.schedule_source = "MANUAL"
    state.touch_status = PAUSED if lead.ai_paused else PLANNED
    record_event(session, state, "manual_scheduled", reason="Дата касания назначена пользователем")
    return state


async def clear_attention(session: AsyncSession, lead: Lead, stage: PipelineStage) -> LeadAutopilotState:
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
