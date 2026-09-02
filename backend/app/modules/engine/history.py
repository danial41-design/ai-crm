"""Recent conversation history for one contact, shared by the turn and touch flows."""

from __future__ import annotations

from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Message
from app.shared.time import as_utc, utcnow

#: Deliberately generous: a model that can only see the last few messages cannot
#: tell "the client just repeated themselves" from "this is new", which is exactly
#: the failure this limit exists to avoid.
HISTORY_LIMIT = 10


async def recent_history(
    session: AsyncSession,
    organization_id: UUID,
    contact_id: UUID,
    *,
    exclude: UUID | None = None,
    limit: int = HISTORY_LIMIT,
) -> list[Message]:
    capped_limit = max(1, min(limit, settings.autopilot_history_limit))
    stmt = select(Message).where(
        Message.organization_id == organization_id, Message.contact_id == contact_id
    )
    if exclude is not None:
        stmt = stmt.where(Message.id != exclude)
    rows = (
        await session.execute(stmt.order_by(Message.occurred_at.desc()).limit(capped_limit))
    ).scalars()
    return list(reversed(list(rows)))


def _local(timezone_name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        # A malformed tenant timezone must not break prompt-building; fall back to
        # UTC rather than raising out of a conversation turn over a config typo.
        return None


def format_message_line(message: Message, timezone_name: str) -> str:
    """One history line with a real timestamp, so the model can reason about
    elapsed time -- "5 minutes ago" reads very differently from "yesterday"."""
    when = as_utc(message.occurred_at)
    zone = _local(timezone_name)
    if zone is not None:
        when = when.astimezone(zone)
    speaker = "Client" if message.direction == "IN" else "Business"
    return f"[{when.strftime('%Y-%m-%d %H:%M')}] {speaker}: {message.body}"


def current_time_line(timezone_name: str) -> str:
    now = utcnow()
    zone = _local(timezone_name)
    if zone is not None:
        now = now.astimezone(zone)
    return f"Current date/time ({timezone_name}): {now.strftime('%Y-%m-%d %H:%M, %A')}"
