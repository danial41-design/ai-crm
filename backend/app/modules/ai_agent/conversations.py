"""Conversation service: threads, messages and tenant-safe history for the planner."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import AIConversation, AIConversationMessage

#: How much history the planner may see. Bounded on purpose: context is minimized.
HISTORY_LIMIT = 20


async def get_or_create_conversation(
    session: AsyncSession, actor: ActorContext, conversation_id: UUID | None
) -> AIConversation:
    if conversation_id is not None:
        conversation = await load_conversation(session, actor, conversation_id)
        return conversation
    conversation = AIConversation(
        organization_id=actor.organization_id, user_id=actor.user_id, context={}
    )
    session.add(conversation)
    await session.flush()
    return conversation


async def load_conversation(
    session: AsyncSession, actor: ActorContext, conversation_id: UUID
) -> AIConversation:
    """A conversation belongs to one tenant and one user; nobody else can read it."""
    conversation = (
        await session.execute(
            select(AIConversation).where(
                AIConversation.id == conversation_id,
                AIConversation.organization_id == actor.organization_id,
                AIConversation.user_id == actor.user_id,
            )
        )
    ).scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


async def list_conversations(
    session: AsyncSession, actor: ActorContext, limit: int = 50
) -> list[AIConversation]:
    rows = await session.execute(
        select(AIConversation)
        .where(
            AIConversation.organization_id == actor.organization_id,
            AIConversation.user_id == actor.user_id,
        )
        .order_by(AIConversation.updated_at.desc())
        .limit(limit)
    )
    return list(rows.scalars())


def add_message(
    session: AsyncSession,
    actor: ActorContext,
    conversation_id: UUID,
    role: str,
    content: str,
    execution_id: UUID | None = None,
) -> AIConversationMessage:
    message = AIConversationMessage(
        organization_id=actor.organization_id,
        conversation_id=conversation_id,
        execution_id=execution_id,
        role=role,
        content=content,
    )
    session.add(message)
    return message


async def list_messages(
    session: AsyncSession, actor: ActorContext, conversation_id: UUID, limit: int = HISTORY_LIMIT
) -> list[AIConversationMessage]:
    await load_conversation(session, actor, conversation_id)
    rows = await session.execute(
        select(AIConversationMessage)
        .where(
            AIConversationMessage.organization_id == actor.organization_id,
            AIConversationMessage.conversation_id == conversation_id,
        )
        .order_by(AIConversationMessage.created_at.desc())
        .limit(limit)
    )
    return list(reversed(list(rows.scalars())))


def render_history(messages: list[AIConversationMessage]) -> str:
    """Compact transcript for the planner prompt. Carries no tenant or actor fields."""
    return "\n".join(f"{message.role}: {message.content}" for message in messages)
