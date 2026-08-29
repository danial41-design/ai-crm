"""Operational gauges for the asynchronous pipeline.

`docs/operations.md` tells operators to alert on outbox backlog, automation failures and
pending-action expiry; these are the series that make those alerts possible. Every label
is a bounded enum state — no tenant, actor or entity identifier is ever a metric label,
so a scrape cannot become a cross-tenant disclosure channel.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AIExecution,
    AutomationExecution,
    OutboxEvent,
    OutboxState,
    PendingAction,
)
from app.shared.time import as_utc, utcnow

#: (metric name, help text, model) for the plain state gauges.
STATE_GAUGES = (
    ("crm_outbox_events", "Outbox events by state.", OutboxEvent),
    (
        "crm_automation_executions",
        "Automation executions by state.",
        AutomationExecution,
    ),
    ("crm_pending_actions", "HITL pending actions by state.", PendingAction),
    ("crm_ai_executions", "AI orchestrator executions by state.", AIExecution),
)


async def collect(session: AsyncSession) -> str:
    """Render the pipeline gauges. Aggregate across tenants only."""
    lines: list[str] = []
    for name, help_text, model in STATE_GAUGES:
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        for state, count in await _by_state(session, model):
            lines.append(f'{name}{{state="{state}"}} {count}')

    backlog = await _oldest_pending_age_seconds(session)
    lines.extend(
        [
            "# HELP crm_outbox_backlog_seconds Age of the oldest undispatched outbox event.",
            "# TYPE crm_outbox_backlog_seconds gauge",
            f"crm_outbox_backlog_seconds {backlog:.3f}",
        ]
    )
    return "\n".join(lines) + "\n"


async def _by_state(session: AsyncSession, model: Any) -> list[tuple[str, int]]:
    rows = await session.execute(
        select(model.state, func.count()).group_by(model.state).order_by(model.state)
    )
    return [(_label(state), int(count)) for state, count in rows]


def _label(state: Any) -> str:
    return str(getattr(state, "value", state))


async def _oldest_pending_age_seconds(session: AsyncSession) -> float:
    """Zero when nothing is waiting; growing values mean the relay is falling behind."""
    oldest = await session.scalar(
        select(func.min(OutboxEvent.created_at)).where(
            OutboxEvent.state == OutboxState.PENDING
        )
    )
    if oldest is None:
        return 0.0
    return max(0.0, (utcnow() - as_utc(oldest)).total_seconds())
