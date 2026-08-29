"""Pending clarification tasks.

When required data is missing the agent asks instead of guessing, and the question is
persisted so the next message in the thread can be resolved against the original intent.
User text can supply the missing *business* fields only; tenant and actor context is
always re-resolved server-side on resume.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import ActorContext
from app.models import AIPendingTask, PendingTaskState
from app.shared.time import as_utc, utcnow


def create_pending_task(
    session: AsyncSession,
    actor: ActorContext,
    conversation_id: UUID,
    original_request: str,
    question: str,
    missing_fields: list[str],
    known_fields: dict[str, Any],
    detected_intent: str | None = None,
) -> AIPendingTask:
    task = AIPendingTask(
        organization_id=actor.organization_id,
        conversation_id=conversation_id,
        user_id=actor.user_id,
        membership_id=actor.membership_id,
        original_request=original_request,
        detected_intent=detected_intent,
        question=question,
        missing_fields=missing_fields,
        known_fields=known_fields,
        expires_at=utcnow() + timedelta(seconds=settings.ai_clarification_ttl_seconds),
    )
    session.add(task)
    return task


async def open_pending_task(
    session: AsyncSession, actor: ActorContext, conversation_id: UUID
) -> AIPendingTask | None:
    """The clarification this thread is currently waiting on, if it has not lapsed."""
    task = (
        await session.execute(
            select(AIPendingTask)
            .where(
                AIPendingTask.organization_id == actor.organization_id,
                AIPendingTask.conversation_id == conversation_id,
                AIPendingTask.user_id == actor.user_id,
                AIPendingTask.membership_id == actor.membership_id,
                AIPendingTask.state == PendingTaskState.OPEN,
            )
            .order_by(AIPendingTask.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if task is None:
        return None
    if as_utc(task.expires_at) <= utcnow():
        task.state = PendingTaskState.EXPIRED
        return None
    return task


def resolve_pending_task(task: AIPendingTask) -> None:
    task.state = PendingTaskState.RESOLVED
    task.resolved_at = utcnow()


async def expire_pending_tasks(session: AsyncSession) -> int:
    result = await session.execute(
        update(AIPendingTask)
        .where(
            AIPendingTask.state == PendingTaskState.OPEN,
            AIPendingTask.expires_at <= utcnow(),
        )
        .values(state=PendingTaskState.EXPIRED)
    )
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0)
