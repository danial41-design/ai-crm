"""Human-readable audit trail for what the autopilot did and why.

Reuses the existing ``AuditLog`` table rather than a new one -- an entity-scoped
timeline of "who did what and why" is exactly what that table already is, and a
dedicated table would duplicate the same row shape for no real benefit. Every
detail needed to explain a decision after the fact -- the exact prompt sent, which
WhatsApp number, what strategy and which conditions were checked -- lives in
``new_values``; ``reason`` carries a one-line summary for a list view that does not
want to render JSON just to show something.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import AuditLog
from app.shared.audit import add_audit

#: The two engine paths that ever write here: a reactive reply (turn.py) and a
#: proactive first-contact/reminder (touch.py).
ACTIONS = ("engine.turn", "engine.touch")


def record(
    session: AsyncSession,
    actor: ActorContext,
    *,
    action: str,
    lead_id: UUID,
    phone: str | None,
    stage: str,
    goal: str,
    strategy: list[str],
    conditions: list[str],
    instructions: str,
    reply: str | None,
    outcome: str,
    source: str,
) -> AuditLog:
    """Record one engine decision. Does not commit -- the caller's own commit
    (already required for the lead/state/message changes this decision made)
    covers this row too."""
    return add_audit(
        session,
        actor,
        action=action,
        entity_type="lead",
        entity_id=lead_id,
        old_values=None,
        new_values={
            "phone": phone,
            "stage": stage,
            "goal": goal,
            "strategy": strategy,
            "conditions": conditions,
            "instructions": instructions,
            "reply": reply,
            "outcome": outcome,
        },
        reason=" · ".join(conditions) or None,
        source=source,
    )


@dataclass(frozen=True, slots=True)
class ActivityView:
    id: UUID
    lead_id: UUID | None
    phone: str | None
    stage: str
    goal: str
    strategy: list[str]
    conditions: list[str]
    instructions: str
    reply: str | None
    outcome: str
    timestamp: datetime


def _view(row: AuditLog) -> ActivityView:
    values: dict[str, Any] = row.new_values or {}
    return ActivityView(
        id=row.id,
        lead_id=row.entity_id,
        phone=values.get("phone"),
        stage=str(values.get("stage") or ""),
        goal=str(values.get("goal") or ""),
        strategy=list(values.get("strategy") or []),
        conditions=list(values.get("conditions") or []),
        instructions=str(values.get("instructions") or ""),
        reply=values.get("reply"),
        outcome=str(values.get("outcome") or ""),
        timestamp=row.timestamp,
    )


async def list_activity(
    session: AsyncSession, actor: ActorContext, limit: int = 50
) -> list[ActivityView]:
    actor.require("audit.read")
    rows = (
        await session.execute(
            select(AuditLog)
            .where(
                AuditLog.organization_id == actor.organization_id,
                AuditLog.action.in_(ACTIONS),
            )
            .order_by(AuditLog.timestamp.desc())
            .limit(limit)
        )
    ).scalars()
    return [_view(row) for row in rows]
