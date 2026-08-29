"""Exactly-once execution for worker jobs.

Celery guarantees at-least-once delivery, so every mutating job must be idempotent.
The ledger turns that into exactly-once: the unique constraint on
`(organization_id, idempotency_key)` is what actually arbitrates between two workers
racing for the same job — not an in-process check.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExecutionLedger, LedgerState
from app.shared.time import utcnow


@dataclass(frozen=True, slots=True)
class LedgerClaim:
    """Outcome of trying to take ownership of a job."""

    entry: ExecutionLedger | None
    #: True when this caller owns the job and must run it.
    acquired: bool
    #: Why the job was not acquired: "duplicate" (already done) or "in_progress".
    reason: str | None = None


async def claim(
    session: AsyncSession, organization_id: UUID, idempotency_key: str, job_name: str
) -> LedgerClaim:
    """Take ownership of a job, or report that someone else already has it.

    A previously FAILED entry is retryable; a SUCCEEDED one never re-runs.
    """
    existing = await _find(session, organization_id, idempotency_key)
    if existing is not None:
        return await _resolve(session, existing)

    entry = ExecutionLedger(
        organization_id=organization_id,
        idempotency_key=idempotency_key,
        job_name=job_name,
        state=LedgerState.RUNNING,
        attempts=1,
    )
    session.add(entry)
    try:
        await session.flush()
    except IntegrityError:
        # Lost the race to a concurrent worker; the constraint is the arbiter.
        await session.rollback()
        raced = await _find(session, organization_id, idempotency_key)
        if raced is None:
            return LedgerClaim(entry=None, acquired=False, reason="in_progress")
        return await _resolve(session, raced)
    await session.commit()
    return LedgerClaim(entry=entry, acquired=True)


async def _find(
    session: AsyncSession, organization_id: UUID, idempotency_key: str
) -> ExecutionLedger | None:
    return (
        await session.execute(
            select(ExecutionLedger).where(
                ExecutionLedger.organization_id == organization_id,
                ExecutionLedger.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()


async def _resolve(session: AsyncSession, existing: ExecutionLedger) -> LedgerClaim:
    if existing.state == LedgerState.SUCCEEDED:
        return LedgerClaim(entry=existing, acquired=False, reason="duplicate")
    if existing.state == LedgerState.RUNNING:
        return LedgerClaim(entry=existing, acquired=False, reason="in_progress")
    existing.state = LedgerState.RUNNING
    existing.attempts += 1
    existing.error = None
    existing.completed_at = None
    await session.commit()
    return LedgerClaim(entry=existing, acquired=True)


async def succeed(
    session: AsyncSession, entry: ExecutionLedger, result: dict[str, Any] | None = None
) -> None:
    entry.state = LedgerState.SUCCEEDED
    entry.result = result
    entry.completed_at = utcnow()
    await session.commit()


async def fail(session: AsyncSession, entry_id: UUID, error: str) -> None:
    """Record a failure on a fresh read: the caller has usually just rolled back."""
    entry = (
        await session.execute(
            select(ExecutionLedger)
            .where(ExecutionLedger.id == entry_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if entry is None:
        return
    entry.state = LedgerState.FAILED
    entry.error = error[:2000]
    entry.completed_at = utcnow()
    await session.commit()
