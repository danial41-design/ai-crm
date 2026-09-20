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

from app.models import Message, Organization, OutboxEvent
from app.modules.engine.turn import run_turn
from app.modules.organizations.schemas import read_autopilot_settings, read_workspace_profile
from app.shared import idempotency
from app.shared.time import as_utc, utcnow

JOB_NAME = "autopilot.relay"

#: An inbound message an autopilot poll never reached within this window is not
#: worth replying to belatedly -- the whole point is an instant reply, and an old
#: event outside this window is simply left for a human instead.
RECENT_WINDOW = timedelta(hours=1)


async def _recent_message_events(session: AsyncSession, limit: int) -> list[OutboxEvent]:
    organizations = list((await session.execute(select(Organization))).scalars())
    active_ids = [
        organization.id
        for organization in organizations
        if read_workspace_profile(organization.settings) != "ALFA"
        and read_autopilot_settings(organization.settings).ai_enabled
    ]
    if not active_ids:
        return []
    rows = await session.execute(
        select(OutboxEvent)
        .where(
            OutboxEvent.organization_id.in_(active_ids),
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
        organization = await session.get(Organization, event.organization_id)
        if organization is None:
            skipped += 1
            continue
        delay_seconds = read_autopilot_settings(
            organization.settings
        ).reply_after_inbound_seconds
        # `as_utc` because a timestamp read back from the database may be naive,
        # and comparing that to an aware "now" raises rather than debouncing.
        if as_utc(event.created_at) + timedelta(seconds=delay_seconds) > utcnow():
            # Do not claim it yet. A following client bubble restarts this quiet
            # interval, and the most recent event will answer the assembled thought.
            continue
        contact_id = event.payload.get("contact_id")
        if contact_id:
            try:
                contact_uuid = UUID(str(contact_id))
            except ValueError:
                skipped += 1
                continue
            latest_message_id = await session.scalar(
                select(Message.id)
                .where(
                    Message.organization_id == event.organization_id,
                    Message.contact_id == contact_uuid,
                    Message.direction == "IN",
                )
                .order_by(Message.occurred_at.desc(), Message.id.desc())
                .limit(1)
            )
            if latest_message_id is not None and latest_message_id != event.aggregate_id:
                # This bubble has been superseded. Claim it as skipped; otherwise
                # it would remain visible to every poll for the full recent window.
                claim = await idempotency.claim(
                    session, event.organization_id, f"autopilot:{event.id}", JOB_NAME
                )
                if claim.acquired and claim.entry is not None:
                    await idempotency.succeed(
                        session, claim.entry, {"status": "superseded_by_newer_inbound"}
                    )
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
