"""Durable, inspectable planning for proactive lead touches.

The scheduler deliberately keeps the original due date separate from the next worker
attempt. Capacity pressure may delay an attempt, but it must never make an overdue lead
look as though its promised date was silently moved.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, or_, select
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
from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    read_autopilot_settings,
    read_workspace_profile,
)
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

# A first delivery attempt happens immediately.  If WAHA or the network is
# briefly unavailable, waiting two hours before the very first retry makes a
# newly imported lead look like it was deliberately scheduled later.  Keep a
# short, bounded retry ladder instead: 5 minutes, 15 minutes, then six attempts
# every 30 minutes. A lead that still cannot be reached is handed to a manager
# and never blocks the independently scheduled slots of other imported leads.
RETRY_DELAYS_MINUTES = (5, 15, 30, 30, 30, 30, 30, 30)
MAX_DELIVERY_FAILURES = len(RETRY_DELAYS_MINUTES)


async def try_acquire_queue_rebuild_lock(
    session: AsyncSession, organization_id: UUID
) -> bool:
    """Claim an organization-local recovery lane without waiting.

    Several Celery workers may wake up at nearly the same moment after a
    restart.  A rebuild is a read-calculate-write operation, so two concurrent
    copies can otherwise calculate the same first slot and overwrite one
    another.  A transaction-scoped PostgreSQL advisory lock makes one copy the
    owner; the other safely skips this pass and will see the committed queue on
    its next poll.  Tests using another database keep deterministic behaviour.
    """
    bind = session.bind
    if bind is None or bind.dialect.name != "postgresql":
        return True
    key = _queue_lock_key(organization_id)
    return bool(await session.scalar(select(func.pg_try_advisory_xact_lock(key))))


def _queue_lock_key(organization_id: UUID) -> int:
    return int.from_bytes(organization_id.bytes[:8], byteorder="big", signed=True)


async def acquire_queue_write_lock(session: AsyncSession, organization_id: UUID) -> None:
    """Serialize queue-tail writers for one tenant.

    Imports and manual additions can arrive in parallel. Without a blocking
    transaction lock both requests can observe the same tail and reserve the
    same timestamp. SQLite tests need no database-specific lock.
    """
    bind = session.bind
    if bind is None or bind.dialect.name != "postgresql":
        return
    await session.execute(select(func.pg_advisory_xact_lock(_queue_lock_key(organization_id))))


@dataclass(frozen=True, slots=True)
class InitialQueueForecast:
    """Whether the untouched queue fits before its earliest stage follow-up."""

    pending_first_contacts: int
    capacity_before_followup: int
    horizon_minutes: int
    can_finish_before_followups: bool

    @property
    def tail_mode(self) -> bool:
        return not self.can_finish_before_followups


def _initiative_minutes_between(
    start_at: datetime,
    end_at: datetime,
    *,
    active_hours: tuple[int, int] | None,
    timezone_name: str,
) -> UUID | None:
    """Count send-window minutes in a UTC interval, including overnight windows."""
    start_utc = as_utc(start_at)
    end_utc = as_utc(end_at)
    if end_utc <= start_utc:
        return 0
    if active_hours is None or active_hours[0] == active_hours[1]:
        return int((end_utc - start_utc).total_seconds() // 60)
    try:
        timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return int((end_utc - start_utc).total_seconds() // 60)

    window_start_hour, window_end_hour = active_hours
    first_day: date = start_utc.astimezone(timezone).date() - timedelta(days=1)
    last_day: date = end_utc.astimezone(timezone).date()
    day = first_day
    available_seconds = 0.0
    while day <= last_day:
        local_start = datetime.combine(day, time(hour=window_start_hour), tzinfo=timezone)
        local_end_day = day if window_start_hour < window_end_hour else day + timedelta(days=1)
        local_end = datetime.combine(local_end_day, time(hour=window_end_hour), tzinfo=timezone)
        window_start = as_utc(local_start)
        window_end = as_utc(local_end)
        overlap_start = max(start_utc, window_start)
        overlap_end = min(end_utc, window_end)
        if overlap_end > overlap_start:
            available_seconds += (overlap_end - overlap_start).total_seconds()
        day += timedelta(days=1)
    return int(available_seconds // 60)


def forecast_initial_queue(
    pending_first_contacts: int,
    first_followup_after: timedelta,
    settings: AutopilotOrgSettings,
    timezone_name: str,
    *,
    now: datetime | None = None,
) -> InitialQueueForecast:
    """Conservatively forecast throughput behind the automatic tail-mode switch.

    The maximum configured minute pause is intentional: `can_finish` means the
    queue fits even at the slow end of the random range, not merely on average.
    """
    current = as_utc(now or utcnow())
    horizon = max(first_followup_after, timedelta(0))
    horizon_minutes = max(0, int(horizon.total_seconds() // 60))
    pause_minutes = settings.send_pause_max_minutes
    available_minutes = _initiative_minutes_between(
        current,
        current + horizon,
        active_hours=settings.active_hours,
        timezone_name=timezone_name,
    )
    pending = max(0, pending_first_contacts)
    capacity = pending if pause_minutes == 0 else available_minutes // pause_minutes
    return InitialQueueForecast(
        pending_first_contacts=pending,
        capacity_before_followup=capacity,
        horizon_minutes=horizon_minutes,
        can_finish_before_followups=pending <= capacity,
    )


def progressive_plan(settings: AutopilotOrgSettings) -> dict:
    return {
        "mode": "progressive",
        "intervals_days": list(settings.progressive_intervals_days),
        "completed": 0,
        "delete_after": True,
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


def next_initiative_slot(
    when: datetime,
    *,
    active_hours: tuple[int, int] | None,
    timezone_name: str,
) -> datetime:
    """Return ``when`` or the next opening of the owner's send window."""
    candidate = as_utc(when)
    if active_hours is None:
        return candidate
    try:
        local = candidate.astimezone(ZoneInfo(timezone_name))
    except ZoneInfoNotFoundError:
        return candidate
    start, end = active_hours
    inside = start <= local.hour < end if start < end else local.hour >= start or local.hour < end
    if inside:
        return candidate
    opening = local.replace(hour=start, minute=0, second=0, microsecond=0)
    if opening <= local:
        opening += timedelta(days=1)
    return as_utc(opening)


async def schedule_import_queue(
    session: AsyncSession,
    entries: list[tuple[Lead, PipelineStage]],
    *,
    settings: AutopilotOrgSettings,
    timezone_name: str,
    now: datetime | None = None,
) -> None:
    """Append imported leads to the tenant's existing first-contact queue."""
    if not entries:
        return
    organization_id = entries[0][0].organization_id
    await acquire_queue_write_lock(session, organization_id)
    organization = await session.get(Organization, organization_id)
    if organization is not None:
        slot = await first_touch_queue_slot(session, organization, now=now)
    else:
        slot = next_initiative_slot(
            now or utcnow(), active_hours=settings.active_hours, timezone_name=timezone_name
        )
    for lead, stage in entries:
        state = await ensure_state(session, lead, stage, now=slot)
        if state.first_touch_at is None and state.touch_status == PLANNED:
            interval_minutes = random.randint(
                settings.send_pause_min_minutes, settings.send_pause_max_minutes
            )
            state.scheduled_for = slot
            state.next_attempt_at = slot
            state.schedule_source = "IMPORT_QUEUE"
            record_event(
                session,
                state,
                "import_queued",
                reason=(
                    "Импорт: первое касание назначено в общей очереди; "
                    f"следующий слот через случайные {interval_minutes} мин."
                ),
            )
            slot = next_initiative_slot(
                slot + timedelta(minutes=interval_minutes),
                active_hours=settings.active_hours,
                timezone_name=timezone_name,
            )


async def first_touch_queue_slot(
    session: AsyncSession,
    organization: Organization,
    *,
    exclude_lead_id: UUID | None = None,
    now: datetime | None = None,
) -> datetime:
    """Return the next free first-contact slot without disturbing the queue."""
    settings = read_autopilot_settings(organization.settings)
    current = as_utc(now or utcnow())
    slot = next_initiative_slot(
        current, active_hours=settings.active_hours, timezone_name=organization.timezone
    )
    filters = [
        Lead.organization_id == organization.id,
        Lead.ai_paused.is_(False),
        Lead.status == "OPEN",
        LeadAutopilotState.first_touch_at.is_(None),
        # A failed first contact still occupies the same outbound lane, so a
        # newly imported lead must be appended after it as well.
        LeadAutopilotState.touch_status.in_((PLANNED, RETRY)),
        LeadAutopilotState.scheduled_for.is_not(None),
        LeadAutopilotState.schedule_source != "MANUAL",
    ]
    if exclude_lead_id is not None:
        filters.append(Lead.id != exclude_lead_id)
    latest = await session.scalar(
        select(LeadAutopilotState.scheduled_for)
        .join(Lead, Lead.id == LeadAutopilotState.lead_id)
        .where(*filters)
        .order_by(LeadAutopilotState.scheduled_for.desc())
        .limit(1)
    )
    if latest is None or as_utc(latest) < slot:
        return slot
    interval = random.randint(settings.send_pause_min_minutes, settings.send_pause_max_minutes)
    return next_initiative_slot(
        as_utc(latest) + timedelta(minutes=interval),
        active_hours=settings.active_hours,
        timezone_name=organization.timezone,
    )


async def compact_first_touch_queue(
    session: AsyncSession,
    organization: Organization,
    *,
    freed_at: datetime,
    excluded_lead_id: UUID | None,
    reason: str,
) -> int:
    """Close one vacant first-contact slot without disturbing other plans.

    A failed WhatsApp lookup is terminal for that card.  Leaving its time in
    the lane wastes a pacing window, whereas moving every lead by a fixed
    random interval would scramble the queue.  We therefore move the next
    autonomous first contact to the freed slot and preserve each subsequent
    *existing* gap.  Broken/duplicate source slots receive the configured
    minimum pause, so the operation also cannot create a new collision.
    """
    settings = read_autopilot_settings(organization.settings)
    anchor = next_initiative_slot(
        max(as_utc(freed_at), as_utc(utcnow())),
        active_hours=settings.active_hours,
        timezone_name=organization.timezone,
    )
    filters = [
        Lead.organization_id == organization.id,
        Lead.status == "OPEN",
        Lead.ai_paused.is_(False),
        Lead.contact_id.is_not(None),
        LeadAutopilotState.first_touch_at.is_(None),
        # A pending first-contact retry occupies the same outbound lane and
        # must move with the rest when a vacant slot is compacted.
        LeadAutopilotState.touch_status.in_((PLANNED, RETRY)),
        LeadAutopilotState.next_attempt_at.is_not(None),
        LeadAutopilotState.schedule_source.not_in(("MANUAL", "MANUAL_NOW")),
    ]
    if excluded_lead_id is not None:
        filters.append(Lead.id != excluded_lead_id)
    rows = list(
        (
            await session.execute(
                select(Lead, LeadAutopilotState)
                .join(LeadAutopilotState, LeadAutopilotState.lead_id == Lead.id)
                .where(*filters)
                .order_by(
                    LeadAutopilotState.next_attempt_at,
                    LeadAutopilotState.scheduled_for,
                    Lead.created_at,
                    Lead.id,
                )
            )
        ).all()
    )
    previous_original: datetime | None = None
    previous_slot: datetime | None = None
    next_lead_id: UUID | None = None
    minimum_gap = timedelta(minutes=settings.send_pause_min_minutes)
    for queued_lead, state in rows:
        original = as_utc(state.next_attempt_at)
        if previous_original is None:
            slot = anchor
            next_lead_id = queued_lead.id
        else:
            original_gap = original - previous_original
            # The database may already contain duplicate timestamps.  Keep the
            # original rhythm where it is sound, otherwise enforce the minimum
            # configured gap instead of sending two messages together.
            gap = max(minimum_gap, original_gap)
            slot = next_initiative_slot(
                previous_slot + gap,  # type: ignore[operator]
                active_hours=settings.active_hours,
                timezone_name=organization.timezone,
            )
        previous_original = original
        previous_slot = slot
        if state.scheduled_for != slot or state.next_attempt_at != slot:
            state.scheduled_for = slot
            state.next_attempt_at = slot
            state.schedule_source = "QUEUE_COMPACTED"
            record_event(session, state, "queue_compacted", reason=reason)
    return next_lead_id


async def schedule_new_first_touch(
    session: AsyncSession,
    lead: Lead,
    stage: PipelineStage,
    organization: Organization,
    *,
    mode: str,
    now: datetime | None = None,
) -> LeadAutopilotState:
    """Put a newly created lead at queue tail or make it the explicit next send."""
    await acquire_queue_write_lock(session, organization.id)
    current = as_utc(now or utcnow())
    state = await ensure_state(session, lead, stage, now=current)
    if lead.ai_paused or state.first_touch_at is not None or state.touch_status != PLANNED:
        return state
    if mode == "now":
        # An owner explicitly asked to write now. This lead takes the first slot;
        # automatic first contacts are shifted behind it, while manually dated
        # cards remain untouched.
        state.scheduled_for = current
        state.next_attempt_at = current
        state.schedule_source = "MANUAL_NOW"
        record_event(
            session,
            state,
            "priority_queued",
            reason="Пользователь выбрал «написать сейчас»",
        )
        settings = read_autopilot_settings(organization.settings)
        slot = next_initiative_slot(
            current + timedelta(
                minutes=random.randint(
                    settings.send_pause_min_minutes,
                    settings.send_pause_max_minutes,
                )
            ),
            active_hours=settings.active_hours,
            timezone_name=organization.timezone,
        )
        rows = list(
            (
                await session.execute(
                    select(LeadAutopilotState)
                    .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                    .where(
                        Lead.organization_id == organization.id,
                        Lead.id != lead.id,
                        Lead.status == "OPEN",
                        Lead.ai_paused.is_(False),
                        LeadAutopilotState.first_touch_at.is_(None),
                        LeadAutopilotState.touch_status == PLANNED,
                        LeadAutopilotState.schedule_source != "MANUAL",
                    )
                    .order_by(LeadAutopilotState.scheduled_for, Lead.id)
                )
            ).scalars()
        )
        for queued in rows:
            queued.scheduled_for = slot
            queued.next_attempt_at = slot
            queued.schedule_source = "QUEUE_REBUILD"
            interval = random.randint(
                settings.send_pause_min_minutes,
                settings.send_pause_max_minutes,
            )
            record_event(
                session,
                queued,
                "queue_shifted",
                reason="Приоритетное касание добавлено перед очередью",
            )
            slot = next_initiative_slot(
                slot + timedelta(minutes=interval),
                active_hours=settings.active_hours,
                timezone_name=organization.timezone,
            )
        return state
    slot = await first_touch_queue_slot(
        session, organization, exclude_lead_id=lead.id, now=current
    )
    state.scheduled_for = slot
    state.next_attempt_at = slot
    state.schedule_source = "MANUAL_QUEUE"
    record_event(session, state, "queued", reason="Пользователь добавил клиента в общую очередь")
    return state


async def prioritize_touch(
    session: AsyncSession,
    lead: Lead,
    stage: PipelineStage,
    organization: Organization,
) -> LeadAutopilotState:
    """Make one due lead the next autonomous touch and pace the rest behind it.

    This is deliberately a queue operation, not a direct message send.  The
    worker still owns delivery, duplicate protection and working hours.  Human
    dates are left alone; only autonomous planned work is moved.
    """
    await acquire_queue_write_lock(session, organization.id)
    current = as_utc(utcnow())
    state = await ensure_state(session, lead, stage, now=current)
    if lead.ai_paused:
        raise ValueError("AI is paused for this lead")
    if lead.status != "OPEN" or stage.type != "OPEN":
        raise ValueError("Lead is not in an active stage")
    if not read_stage_config(stage.settings).touch.enabled:
        raise ValueError("Scheduled touches are disabled for this stage")

    state.scheduled_for = current
    state.next_attempt_at = current
    state.schedule_source = "MANUAL_NOW"
    state.last_touch_error = None
    state.attention_required = False
    state.attention_reason = None
    state.touch_status = PLANNED
    record_event(session, state, "priority_queued", reason="Пользователь назначил касание сейчас")

    settings = read_autopilot_settings(organization.settings)
    slot = next_initiative_slot(
        current + timedelta(
            minutes=random.randint(settings.send_pause_min_minutes, settings.send_pause_max_minutes)
        ),
        active_hours=settings.active_hours,
        timezone_name=organization.timezone,
    )
    rows = list(
        (
            await session.execute(
                select(PipelineStage, LeadAutopilotState)
                .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                .join(PipelineStage, PipelineStage.id == Lead.stage_id)
                .where(
                    Lead.organization_id == organization.id,
                    Lead.id != lead.id,
                    Lead.status == "OPEN",
                    Lead.ai_paused.is_(False),
                    LeadAutopilotState.touch_status == PLANNED,
                    LeadAutopilotState.schedule_source.not_in(("MANUAL", "MANUAL_NOW")),
                )
                .order_by(
                    LeadAutopilotState.next_attempt_at,
                    LeadAutopilotState.scheduled_for,
                    Lead.id,
                )
            )
        ).all()
    )
    for queued_stage, queued in rows:
        if (
            queued_stage.type != "OPEN"
            or not read_stage_config(queued_stage.settings).touch.enabled
        ):
            continue
        queued.scheduled_for = slot
        queued.next_attempt_at = slot
        queued.schedule_source = "QUEUE_REBUILD"
        interval = random.randint(settings.send_pause_min_minutes, settings.send_pause_max_minutes)
        record_event(
            session,
            queued,
            "queue_shifted",
            reason="Приоритетное касание поставлено перед очередью",
        )
        slot = next_initiative_slot(
            slot + timedelta(minutes=interval),
            active_hours=settings.active_hours,
            timezone_name=organization.timezone,
        )
    return state


async def enqueue_touch(
    session: AsyncSession,
    lead: Lead,
    stage: PipelineStage,
    organization: Organization,
) -> LeadAutopilotState:
    """Return a lead to the tail of the first-contact queue without jumping it."""
    await acquire_queue_write_lock(session, organization.id)
    state = await ensure_state(session, lead, stage)
    if lead.ai_paused:
        raise ValueError("AI is paused for this lead")
    slot = await first_touch_queue_slot(session, organization, exclude_lead_id=lead.id)
    state.scheduled_for = slot
    state.next_attempt_at = slot
    state.schedule_source = "MANUAL_QUEUE"
    state.last_touch_error = None
    state.attention_required = False
    state.attention_reason = None
    state.touch_status = PLANNED
    record_event(session, state, "queued", reason="Пользователь вернул лид в конец очереди")
    return state


async def requeue_organization_touches(
    session: AsyncSession,
    organization: Organization,
    *,
    now: datetime | None = None,
    overdue_only: bool = False,
    reason: str,
) -> int:
    """Lay pending autonomous touches out again as one paced organization queue.

    A scheduled timestamp is not a promise that the worker will be alive at that
    exact moment. On a restart, and whenever an owner changes the allowed hours
    or pacing range, rebuild the queue instead of leaving every old date overdue.
    Explicit future dates chosen by a person or supplied by a client stay intact;
    an already missed explicit date joins the recovery queue.
    """
    if not await try_acquire_queue_rebuild_lock(session, organization.id):
        return 0
    settings = read_autopilot_settings(organization.settings)
    if not settings.ai_enabled:
        return 0
    current = as_utc(now or utcnow())
    filters = [
        Lead.organization_id == organization.id,
        Lead.status == "OPEN",
        Lead.ai_paused.is_(False),
        PipelineStage.type == "OPEN",
        # Planned work and delivery retries share one outbound channel and
        # therefore must be rebuilt as one queue.
        LeadAutopilotState.touch_status.in_((PLANNED, RETRY)),
    ]
    if overdue_only:
        filters.append(
            or_(
                LeadAutopilotState.next_attempt_at <= current,
                LeadAutopilotState.scheduled_for <= current,
            )
        )
    rows = list(
        (
            await session.execute(
                select(Lead, PipelineStage, LeadAutopilotState)
                .join(LeadAutopilotState, LeadAutopilotState.lead_id == Lead.id)
                .join(PipelineStage, PipelineStage.id == Lead.stage_id)
                .where(*filters)
                .order_by(
                    LeadAutopilotState.next_attempt_at,
                    LeadAutopilotState.scheduled_for,
                    Lead.created_at,
                    Lead.id,
                )
            )
        ).all()
    )
    slot = next_initiative_slot(
        current, active_hours=settings.active_hours, timezone_name=organization.timezone
    )
    requeued = 0
    for _lead, stage, state in rows:
        config = read_stage_config(stage.settings)
        if not config.touch.enabled:
            continue
        plan = state.followup_plan or {}
        is_future_explicit = (
            state.scheduled_for is not None
            and as_utc(state.scheduled_for) > current
            and (state.schedule_source == "MANUAL" or plan.get("mode") == "client_time")
        )
        if is_future_explicit:
            continue
        interval_minutes = random.randint(
            settings.send_pause_min_minutes, settings.send_pause_max_minutes
        )
        state.scheduled_for = slot
        state.next_attempt_at = slot
        state.schedule_source = "QUEUE_REBUILD"
        record_event(
            session,
            state,
            "queue_rebuilt",
            reason=f"{reason}; следующий слот через случайные {interval_minutes} мин.",
        )
        slot = next_initiative_slot(
            slot + timedelta(minutes=interval_minutes),
            active_hours=settings.active_hours,
            timezone_name=organization.timezone,
        )
        requeued += 1
    return requeued


async def repair_organization_queue_spacing(
    session: AsyncSession,
    organization: Organization,
    *,
    now: datetime | None = None,
    reason: str = "Коллизия расписания устранена",
) -> int:
    """Enforce the configured minimum gap across every autonomous touch lane.

    Historic imports, delivery retries and recovery passes used to create
    independent timelines. This pass moves only autonomous work forward and
    preserves explicit human/client dates. It is idempotent: a healthy queue
    causes no writes or timeline noise.
    """
    if not await try_acquire_queue_rebuild_lock(session, organization.id):
        return 0
    settings = read_autopilot_settings(organization.settings)
    minimum_gap = timedelta(minutes=settings.send_pause_min_minutes)
    if minimum_gap <= timedelta(0):
        return 0
    rows = list(
        (
            await session.execute(
                select(LeadAutopilotState)
                .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                .where(
                    Lead.organization_id == organization.id,
                    Lead.status == "OPEN",
                    Lead.ai_paused.is_(False),
                    LeadAutopilotState.touch_status.in_((PLANNED, RETRY)),
                    LeadAutopilotState.next_attempt_at.is_not(None),
                )
                .order_by(
                    LeadAutopilotState.next_attempt_at,
                    LeadAutopilotState.scheduled_for,
                    LeadAutopilotState.lead_id,
                )
                .with_for_update()
            )
        ).scalars()
    )
    fixed_slots = sorted(
        as_utc(state.next_attempt_at)
        for state in rows
        if state.schedule_source == "MANUAL"
        or (state.followup_plan or {}).get("mode") == "client_time"
    )
    autonomous = [
        state
        for state in rows
        if state.schedule_source != "MANUAL"
        and (state.followup_plan or {}).get("mode") != "client_time"
    ]
    previous_slot: datetime | None = None
    repaired = 0
    for state in autonomous:
        original = as_utc(state.next_attempt_at)
        candidate = original
        if previous_slot is not None and candidate < previous_slot + minimum_gap:
            # A repair must obey the complete configured pacing range, not
            # flatten a damaged queue to its minimum value (for example every
            # five minutes when the owner selected 5-10).
            candidate = previous_slot + timedelta(
                minutes=random.randint(
                    settings.send_pause_min_minutes,
                    settings.send_pause_max_minutes,
                )
            )
        candidate = next_initiative_slot(
            candidate,
            active_hours=settings.active_hours,
            timezone_name=organization.timezone,
        )
        # A fixed appointment is an immovable reservation. If an autonomous
        # slot lands within its safety window, put that slot after the
        # appointment and keep the remaining autonomous order behind it.
        while True:
            conflict = next(
                (slot for slot in fixed_slots if abs(slot - candidate) < minimum_gap),
                None,
            )
            if conflict is None:
                break
            candidate = next_initiative_slot(
                conflict
                + timedelta(
                    minutes=random.randint(
                        settings.send_pause_min_minutes,
                        settings.send_pause_max_minutes,
                    )
                ),
                active_hours=settings.active_hours,
                timezone_name=organization.timezone,
            )
        previous_slot = candidate
        if candidate == original:
            continue
        if state.first_touch_at is None and state.scheduled_for is not None:
            state.scheduled_for = candidate
        state.next_attempt_at = candidate
        state.schedule_source = "QUEUE_REPACED"
        record_event(session, state, "queue_repaced", reason=reason)
        repaired += 1
    return repaired


async def recover_overdue_queues(
    session: AsyncSession, *, now: datetime | None = None
) -> int:
    """Recover missed planned work after a worker/server restart without moving future slots."""
    current = as_utc(now or utcnow())
    organizations = list((await session.execute(select(Organization))).scalars())
    recovered = 0
    for organization in organizations:
        if (
            read_workspace_profile(organization.settings) == "ALFA"
            or not read_autopilot_settings(organization.settings).ai_enabled
        ):
            continue
        recovered += await requeue_organization_touches(
            session,
            organization,
            now=current,
            overdue_only=True,
            reason="Пропущенные касания возвращены в очередь после запуска планировщика",
        )
        recovered += await repair_organization_queue_spacing(
            session,
            organization,
            now=current,
            reason="Очередь выровнена по минимальной паузе между касаниями",
        )
    return recovered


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
            **state.followup_plan,
            "after_wait_action": after_wait_action,
            "continuation": progressive_plan(settings)
            if after_wait_action == "progressive"
            else None,
        }
    state.last_touch_error = None
    state.scheduled_for = when
    state.next_attempt_at = when
    state.touch_status = PLANNED
    if lead.ai_paused or not config.touch.enabled or lead.status != "OPEN" or stage.type != "OPEN":
        state.next_attempt_at = None
        state.touch_status = PAUSED
        state.followup_plan = {
            **state.followup_plan,
            "pause_scope": "lead" if lead.ai_paused else "stage",
        }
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
    session.add(
        AuditLog(
            organization_id=organization_id,
            user_id=None,
            source="AI_AUTOPILOT",
            action="lead.delete",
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
            reason="Прогрессивная цепочка завершена; ответа после последнего сообщения не было",
        )
    )
    await session.delete(lead)
    await session.commit()
    return "deleted"


async def delete_exhausted_lead(
    session: AsyncSession, organization_id: UUID, lead_id: UUID, *, now: datetime | None = None
) -> bool:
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

    if state.scheduled_for is None and state.touch_status in {
        PLANNED,
        RETRY,
        ARCHIVE_PENDING,
        DELETE_PENDING,
    }:
        plan = state.followup_plan or {}
        if plan.get("mode") in {"client_time", "after_delay", "progressive"}:
            # A lost explicit date must never become an immediate first contact.
            state.touch_status = NEEDS_PLAN
            state.next_attempt_at = None
            state.followup_plan = {
                **plan,
                "reason": "Потеряна дата плана; назначьте следующее касание",
            }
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
    if (
        state.touch_status in {PLANNED, RETRY, ARCHIVE_PENDING, DELETE_PENDING}
        and state.next_attempt_at is None
    ):
        state.next_attempt_at = state.scheduled_for
        record_event(
            session,
            state,
            "plan_repaired",
            reason="Восстановлена дата попытки из сохранённого плана",
        )
    inactive = (
        lead.ai_paused or not config.touch.enabled or lead.status != "OPEN" or stage.type != "OPEN"
    )
    if inactive and state.touch_status in {PLANNED, RETRY, DELETE_PENDING, ARCHIVE_PENDING}:
        state.followup_plan = {
            **(state.followup_plan or {}),
            "pause_scope": "lead" if lead.ai_paused else "stage",
            "resume_status": state.touch_status,
        }
        state.touch_status = PAUSED
        state.next_attempt_at = None
    elif (
        not inactive
        and state.touch_status == PAUSED
        and (state.followup_plan or {}).get("pause_scope") == "stage"
    ):
        plan = dict(state.followup_plan)
        state.touch_status = plan.pop("resume_status", PLANNED)
        plan.pop("pause_scope", None)
        state.followup_plan = plan
        state.scheduled_for = state.scheduled_for or (
            as_utc(current)
            if state.first_touch_at is None
            else _plan_time(config, state.last_touch_at or current)
        )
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
            # The final configured pause has just elapsed and its message was
            # delivered. There is no hidden final wait or archive branch: the
            # next scheduler pass removes an unanswered lead immediately.
            state.scheduled_for = when
            state.touch_status = DELETE_PENDING
        state.followup_plan = plan
        state.next_attempt_at = state.scheduled_for
        if lead.ai_paused or not config.touch.enabled:
            state.followup_plan = {
                **plan,
                "pause_scope": "lead" if lead.ai_paused else "stage",
                "resume_status": state.touch_status,
            }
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
    if lead.ai_paused or not config.touch.enabled or state.touches_sent >= config.touch.max_touches:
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


async def restore_capacity_delay(session: AsyncSession, state: LeadAutopilotState) -> None:
    """Make an overdue follow-up eligible immediately after tail mode ends."""
    if (
        state.first_touch_at is None
        or state.scheduled_for is None
        or state.retry_count != 0
        or state.last_touch_error is not None
    ):
        return
    state.next_attempt_at = max(utcnow(), as_utc(state.scheduled_for))
    if state.touch_status == RETRY:
        state.touch_status = PLANNED
    record_event(
        session,
        state,
        "capacity_restored",
        reason="Хвост первых касаний снова помещается до интервала этапа",
    )


async def shift_queue_after_delivery_failure(
    session: AsyncSession,
    state: LeadAutopilotState,
    *,
    failed_at: datetime,
    retry_at: datetime,
    delay_minutes: int,
) -> int:
    """Move autonomous work behind a failed delivery retry without collisions.

    A transient transport failure consumes the organization's sending lane just
    like a successful attempt: the lead will retry shortly.  Leaving later
    cards at their old timestamps makes them collide with that retry and loses
    the visible queue order.  Explicit human/client appointments are promises,
    so they are deliberately never moved here.
    """
    if delay_minutes <= 0:
        return 0
    organization = await session.get(Organization, state.organization_id)
    if organization is None:
        return 0
    await acquire_queue_write_lock(session, organization.id)
    settings = read_autopilot_settings(organization.settings)
    failed_due = as_utc(failed_at)
    previous_slot = as_utc(retry_at)
    minimum_gap = timedelta(minutes=settings.send_pause_min_minutes)
    rows = list(
        (
            await session.execute(
                select(LeadAutopilotState)
                .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                .where(
                    Lead.organization_id == organization.id,
                    Lead.id != state.lead_id,
                    Lead.status == "OPEN",
                    Lead.ai_paused.is_(False),
                    LeadAutopilotState.touch_status.in_((PLANNED, RETRY)),
                    LeadAutopilotState.next_attempt_at.is_not(None),
                    LeadAutopilotState.next_attempt_at >= failed_due,
                    LeadAutopilotState.schedule_source.not_in(("MANUAL", "MANUAL_NOW")),
                )
                .order_by(
                    LeadAutopilotState.next_attempt_at,
                    LeadAutopilotState.scheduled_for,
                    LeadAutopilotState.lead_id,
                )
                .with_for_update()
            )
        ).scalars()
    )
    shifted = 0
    for queued in rows:
        plan = queued.followup_plan or {}
        if plan.get("mode") == "client_time":
            continue
        original_attempt = as_utc(queued.next_attempt_at)
        moved_attempt = next_initiative_slot(
            original_attempt + timedelta(minutes=delay_minutes),
            active_hours=settings.active_hours,
            timezone_name=organization.timezone,
        )
        # A short pre-existing gap can otherwise put a later lead immediately
        # after the retry.  Preserve the organization's configured safe pause.
        moved_attempt = max(
            moved_attempt,
            next_initiative_slot(
                previous_slot + minimum_gap,
                active_hours=settings.active_hours,
                timezone_name=organization.timezone,
            ),
        )
        previous_slot = moved_attempt
        if queued.scheduled_for is not None and as_utc(queued.scheduled_for) >= failed_due:
            queued.scheduled_for = moved_attempt
        queued.next_attempt_at = moved_attempt
        queued.schedule_source = "QUEUE_SHIFTED_FAILURE"
        record_event(
            session,
            queued,
            "queue_shifted",
            reason=(
                "Временная ошибка доставки: очередь сдвинута за повторным "
                f"касанием на {delay_minutes} мин."
            ),
        )
        shifted += 1
    return shifted


async def record_failure(session: AsyncSession, state: LeadAutopilotState, reason: str) -> None:
    failed_at = as_utc(state.next_attempt_at or utcnow())
    state.retry_count += 1
    state.last_touch_error = reason[:1000]
    if state.retry_count >= MAX_DELIVERY_FAILURES:
        state.attention_required = True
        state.attention_reason = (
            f"Не удалось отправить касание после {MAX_DELIVERY_FAILURES} попыток"
        )
        state.touch_status = PAUSED
        state.next_attempt_at = None
        state.followup_plan = {
            **(state.followup_plan or {}),
            "pause_scope": "delivery_failure",
            "reason": state.attention_reason,
        }
        record_event(session, state, "failed", reason=f"{state.attention_reason}: {reason}")
        return
    delay_minutes = RETRY_DELAYS_MINUTES[state.retry_count - 1]
    state.next_attempt_at = utcnow() + timedelta(minutes=delay_minutes)
    state.touch_status = RETRY
    record_event(
        session,
        state,
        "failed",
        reason=f"Отправка не удалась; повтор через {delay_minutes} мин.: {reason}",
    )
    await apply_working_hours(session, state)
    await shift_queue_after_delivery_failure(
        session,
        state,
        failed_at=failed_at,
        retry_at=as_utc(state.next_attempt_at),
        delay_minutes=delay_minutes,
    )


async def set_paused(
    session: AsyncSession, lead: Lead, stage: PipelineStage, paused: bool
) -> LeadAutopilotState:
    state = await ensure_state(session, lead, stage)
    if paused:
        state.followup_plan = {
            **(state.followup_plan or {}),
            "resume_status": (state.followup_plan or {}).get("resume_status", state.touch_status),
            "pause_scope": "lead",
        }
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


async def cancel_if_new_inbound(
    session: AsyncSession, lead: Lead, stage: PipelineStage, state: LeadAutopilotState
) -> bool:
    since = state.last_incoming_at or state.last_touch_at or lead.created_at
    latest = await session.scalar(
        select(Message.occurred_at)
        .where(
            Message.organization_id == lead.organization_id,
            Message.direction == "IN",
            or_(
                Message.lead_id == lead.id,
                and_(Message.lead_id.is_(None), Message.contact_id == lead.contact_id),
            ),
            Message.occurred_at > since,
        )
        .order_by(Message.occurred_at.desc())
        .limit(1)
    )
    if latest is None:
        return False
    await schedule_after_inbound(session, lead, stage, latest)
    await session.commit()
    return True


def describe_state(state: LeadAutopilotState, lead: Lead, stage: PipelineStage) -> dict:
    plan = state.followup_plan or {}
    config = read_stage_config(stage.settings)
    reason = plan.get("reason") or {
        CANCELLED: "Сценарий: не писать первым",
        SENT: "Цепочка завершена — дальнейшие касания не запланированы",
        COMPLETED: "Нет ответа — достигнут лимит напоминаний",
        NEEDS_DATE: "Нужно уточнить дату следующего сообщения",
        NEEDS_PLAN: "Нужно назначить следующее действие",
        ARCHIVED: "Архив: нет ответа, история сохранена",
        ARCHIVE_PENDING: "Ждём последний ответ, затем сохраним лид в архиве",
        DELETE_PENDING: "Ждём последний ответ, затем удаление по настройке организации",
        WAITING_REVIEW: "Сообщение ожидает подтверждения",
    }.get(state.touch_status)
    if lead.ai_paused:
        reason = "ИИ выключен в карточке клиента"
    elif not config.touch.enabled:
        reason = "Плановые касания выключены на этапе"
    elif lead.status != "OPEN" or stage.type != "OPEN":
        reason = "Сделка закрыта; плановые касания остановлены"
    elif state.touch_status == PAUSED:
        reason = "Плановые касания на паузе"
    following = None
    if plan.get("mode") == "progressive":
        intervals = plan.get("intervals_days", [])
        index = int(plan.get("completed", 0)) + 1
        following = intervals[index] if index < len(intervals) else None
    elif plan.get("after_wait_action") == "progressive":
        intervals = (plan.get("continuation") or {}).get("intervals_days", [])
        following = intervals[1] if len(intervals) > 1 else None
    elif state.touches_sent + 1 < config.touch.max_touches or plan.get("mode") in {
        "after_delay",
        "client_time",
    }:
        following = interval_for(config, state.touch_sequence_step + 1).total_seconds() / 86400
    return {
        "schedule_reason": reason,
        "waiting_for_reply": bool(
            state.first_touch_at
            and state.next_attempt_at
            and state.touch_status in {PLANNED, RETRY, ARCHIVE_PENDING, DELETE_PENDING}
        ),
        "next_after_send_days": following,
        "reminders_sent": state.touches_sent,
        "reminder_limit": len(plan["intervals_days"])
        if plan.get("mode") == "progressive"
        else config.touch.max_touches,
    }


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
