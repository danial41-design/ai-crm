"""Matching outbox events to automations and scheduling their executions."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Automation,
    AutomationExecution,
    AutomationExecutionState,
    OutboxEvent,
)
from app.modules.automations.conditions import InvalidCondition, evaluate
from app.shared.time import utcnow

#: Hard ceiling on a configured delay, so a typo cannot park work for a decade.
MAX_DELAY = timedelta(days=30)


def delay_for(delay: dict[str, Any] | None) -> timedelta:
    if not delay:
        return timedelta(0)
    total = timedelta(
        days=float(delay.get("days", 0) or 0),
        hours=float(delay.get("hours", 0) or 0),
        minutes=float(delay.get("minutes", 0) or 0),
        seconds=float(delay.get("seconds", 0) or 0),
    )
    if total < timedelta(0):
        return timedelta(0)
    return min(total, MAX_DELAY)


async def active_automations_for(
    session: AsyncSession, organization_id: UUID, event_type: str
) -> list[Automation]:
    """Only ACTIVE automations in the event's own tenant may fire."""
    rows = await session.execute(
        select(Automation).where(
            Automation.organization_id == organization_id,
            Automation.status == "ACTIVE",
        )
    )
    return [
        automation
        for automation in rows.scalars()
        if str((automation.trigger or {}).get("event", "")) == event_type
    ]


async def schedule_for_event(
    session: AsyncSession, event: OutboxEvent
) -> list[AutomationExecution]:
    """Create one execution per matching automation. Commits its own transaction.

    Scheduling is idempotent per (automation, event): relaying the same event twice
    cannot double-fire an automation.
    """
    automations = await active_automations_for(
        session, event.organization_id, event.event_type
    )
    payload = {**(event.payload or {}), "event_type": event.event_type}
    scheduled: list[AutomationExecution | None] = []
    for automation in automations:
        try:
            matched = evaluate(automation.conditions, payload)
        except InvalidCondition as exc:
            scheduled.append(
                await _record(
                    session,
                    automation,
                    event,
                    payload,
                    state=AutomationExecutionState.FAILED,
                    error=("INVALID_CONDITION", str(exc)),
                )
            )
            continue
        if not matched:
            scheduled.append(
                await _record(
                    session,
                    automation,
                    event,
                    payload,
                    state=AutomationExecutionState.SKIPPED,
                    error=("CONDITIONS_NOT_MET", "Trigger conditions did not match"),
                )
            )
            continue
        scheduled.append(
            await _record(
                session,
                automation,
                event,
                payload,
                state=AutomationExecutionState.SCHEDULED,
                delay=delay_for(automation.delay),
            )
        )
    return [execution for execution in scheduled if execution is not None]


async def _record(
    session: AsyncSession,
    automation: Automation,
    event: OutboxEvent,
    payload: dict[str, Any],
    *,
    state: AutomationExecutionState,
    delay: timedelta = timedelta(0),
    error: tuple[str, str] | None = None,
) -> AutomationExecution | None:
    execution = AutomationExecution(
        organization_id=automation.organization_id,
        automation_id=automation.id,
        outbox_event_id=event.id,
        principal_membership_id=automation.created_by_membership_id,
        idempotency_key=f"{automation.id}:{event.id}",
        trigger_event=event.event_type,
        event_payload=payload,
        state=state,
        scheduled_at=utcnow() + delay,
        error_code=error[0] if error else None,
        error_message=error[1] if error else None,
        finished_at=utcnow() if state != AutomationExecutionState.SCHEDULED else None,
        action_results=[],
    )
    session.add(execution)
    try:
        await session.commit()
    except IntegrityError:
        # Already scheduled for this event by an earlier relay attempt.
        await session.rollback()
        return None
    return execution


async def due_executions(
    session: AsyncSession, limit: int = 100
) -> list[AutomationExecution]:
    rows = await session.execute(
        select(AutomationExecution)
        .where(
            AutomationExecution.state == AutomationExecutionState.SCHEDULED,
            AutomationExecution.scheduled_at <= utcnow(),
        )
        .order_by(AutomationExecution.scheduled_at)
        .limit(limit)
    )
    return list(rows.scalars())
