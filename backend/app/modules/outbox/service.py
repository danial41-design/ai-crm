"""Transactional outbox.

Events are written by domain services inside the same transaction as the mutation and
its audit record, so an event can never describe a change that was rolled back — and a
committed change can never lose its event. The relay picks them up afterwards.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import OutboxEvent, OutboxState
from app.shared.time import utcnow

#: Give up after this many relay attempts; the event stays FAILED for inspection.
MAX_ATTEMPTS = 5


def emit(
    session: AsyncSession,
    actor: ActorContext,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: UUID,
    payload: dict[str, Any],
    source: str = "USER",
) -> OutboxEvent:
    """Queue a domain event. Never commits: it joins the caller's transaction."""
    event = OutboxEvent(
        organization_id=actor.organization_id,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        actor_user_id=actor.user_id,
        actor_membership_id=actor.membership_id,
        source=source,
        state=OutboxState.PENDING,
        attempts=0,
        available_at=utcnow(),
    )
    session.add(event)
    return event


async def due_events(session: AsyncSession, limit: int = 100) -> list[OutboxEvent]:
    """Events ready for relay, oldest first, across every tenant."""
    rows = await session.execute(
        select(OutboxEvent)
        .where(
            OutboxEvent.state == OutboxState.PENDING,
            OutboxEvent.available_at <= utcnow(),
        )
        .order_by(OutboxEvent.created_at)
        .limit(limit)
    )
    return list(rows.scalars())


async def mark_dispatched(session: AsyncSession, event_id: UUID) -> None:
    await session.execute(
        update(OutboxEvent)
        .where(OutboxEvent.id == event_id)
        .values(
            state=OutboxState.DISPATCHED,
            dispatched_at=utcnow(),
            attempts=OutboxEvent.attempts + 1,
            error=None,
        )
    )
    await session.commit()


async def mark_failed(session: AsyncSession, event_id: UUID, error: str) -> None:
    """Retry with a bounded backoff, then park the event as FAILED."""
    event = await session.get(OutboxEvent, event_id)
    if event is None:
        return
    event.attempts += 1
    event.error = error[:2000]
    if event.attempts >= MAX_ATTEMPTS:
        event.state = OutboxState.FAILED
    else:
        event.available_at = utcnow() + _backoff(event.attempts)
    await session.commit()


def _backoff(attempts: int) -> Any:
    from datetime import timedelta

    return timedelta(seconds=min(300, 10 * (2 ** (attempts - 1))))
