"""Outbox relay: turn committed domain events into scheduled automation work.

Runs after the producing transaction has committed, which is what makes the event and
the change it describes impossible to disagree. Each event is relayed under a ledger
key, so an at-least-once queue cannot double-schedule an automation.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.automations.engine import schedule_for_event
from app.modules.outbox import service as outbox
from app.shared import idempotency

JOB_NAME = "outbox.relay"


async def relay_batch(session: AsyncSession, limit: int = 100) -> dict[str, int]:
    events = await outbox.due_events(session, limit)
    dispatched = 0
    failed = 0
    scheduled = 0
    for event in events:
        event_id = event.id
        organization_id = event.organization_id
        claim = await idempotency.claim(
            session, organization_id, f"outbox:{event_id}", JOB_NAME
        )
        if not claim.acquired or claim.entry is None:
            await outbox.mark_dispatched(session, event_id)
            continue
        try:
            executions = await schedule_for_event(session, event)
        except Exception as exc:  # noqa: BLE001 - the event is retried with backoff
            await session.rollback()
            await idempotency.fail(session, claim.entry.id, str(exc))
            await outbox.mark_failed(session, event_id, str(exc))
            failed += 1
            continue
        scheduled += len(executions)
        await idempotency.succeed(
            session, claim.entry, {"scheduled": len(executions)}
        )
        await outbox.mark_dispatched(session, event_id)
        dispatched += 1
    return {"relayed": dispatched, "failed": failed, "scheduled": scheduled}


async def run_due_executions(session: AsyncSession, limit: int = 100) -> dict[str, Any]:
    from app.modules.automations.engine import due_executions
    from app.modules.automations.service import run_execution

    outcomes: dict[str, int] = {}
    for execution in await due_executions(session, limit):
        result = await run_execution(session, execution.id)
        status = str(result.get("status", "unknown"))
        outcomes[status] = outcomes.get(status, 0) + 1
    return {"processed": sum(outcomes.values()), "by_status": outcomes}
