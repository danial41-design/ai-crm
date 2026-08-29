"""Outbox relay: turn a committed ``message.received`` event into one autopilot turn.

A second, independent reader of the same outbox table the automations engine
consumes (see ``app.modules.outbox.relay``) -- deliberately not the same query.
``OutboxEvent.state`` is a single shared field; if this module also transitioned it
to DISPATCHED, whichever relay polled first would make the event invisible to the
other. Instead this module reads ``OutboxEvent`` directly by type and recency, and
uses its own idempotency-ledger claim (job name ``autopilot.relay``, distinct from
the automations engine's) to guarantee each event still triggers at most one turn.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OutboxEvent
from app.modules.engine.turn import run_turn
from app.shared import idempotency
from app.shared.time import utcnow

JOB_NAME = "autopilot.relay"

#: An inbound message an autopilot poll never reached within this window is not
#: worth replying to belatedly -- the whole point is an instant reply, and an old
#: event outside this window is simply left for a human instead.
RECENT_WINDOW = timedelta(hours=1)


async def _recent_message_events(session: AsyncSession, limit: int) -> list[OutboxEvent]:
    rows = await session.execute(
        select(OutboxEvent)
        .where(
            OutboxEvent.event_type == "message.received",
            OutboxEvent.created_at >= utcnow() - RECENT_WINDOW,
        )
        .order_by(OutboxEvent.created_at)
        .limit(limit)
    )
    return list(rows.scalars())


async def relay_batch(session: AsyncSession, limit: int = 100) -> dict[str, int]:
    handled = 0
    skipped = 0
    failed = 0
    for event in await _recent_message_events(session, limit):
        raw_lead_id = event.payload.get("lead_id")
        if not raw_lead_id:
            # No lead pipeline/stage is configured for auto-created leads on this
            # tenant, so the message never became a lead the autopilot could act on.
            skipped += 1
            continue
        claim = await idempotency.claim(
            session, event.organization_id, f"autopilot:{event.id}", JOB_NAME
        )
        if not claim.acquired or claim.entry is None:
            continue
        # Held separately: a rollback below expires the ledger entry, and reading
        # an expired attribute outside the greenlet context raises instead of
        # loading.
        claim_id = claim.entry.id
        try:
            outcome = await run_turn(
                session, event.organization_id, UUID(str(raw_lead_id)), event.aggregate_id
            )
        except Exception as exc:  # noqa: BLE001 - retried with backoff by the ledger
            await session.rollback()
            await idempotency.fail(session, claim_id, str(exc))
            failed += 1
            continue
        if outcome.status == "skipped":
            skipped += 1
        else:
            handled += 1
        await idempotency.succeed(session, claim.entry, {"status": outcome.status})
    return {"handled": handled, "skipped": skipped, "failed": failed}
