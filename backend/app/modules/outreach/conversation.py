"""Reading a client conversation before writing into it.

Two jobs, both of which exist to stop the AI repeating itself. The first is deciding
what state the dialogue is in — never written, waiting on us, or waiting on them — since
that alone determines whether the right output is an introduction, an answer or a
warning that no message is needed. The second is compression: recent turns go to the
model verbatim and everything older is folded into a cached summary, so a thread with
600 messages in it costs the same as one with 30.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import ActorContext
from app.models import ConversationSummary, KnowledgeDelivery, Message
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.messages.schemas import DIRECTION_IN

#: Turns shown to the model word for word. Enough that a follow-up question still has
#: the turn it refers to; ТЗ §5 asks for 10-15.
RECENT_TURNS = 12

#: Older messages are summarised only once there are enough of them to be worth a call.
SUMMARY_MIN_MESSAGES = 6
SUMMARY_MAX_SOURCE_CHARS = 6000
SUMMARY_MAX_TOKENS = 320

#: Hard ceiling on the transcript handed to the model, after the summary has absorbed
#: everything before it.
TRANSCRIPT_MAX_CHARS = 4000

#: How far back to look at all. Older than this and the summary is the whole memory.
HISTORY_LIMIT = 400

NEW = "NEW"
REPLY = "REPLY"
AWAITING = "AWAITING"

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string", "maxLength": 1200}},
    "required": ["summary"],
    "additionalProperties": False,
}

SUMMARY_INSTRUCTIONS = (
    "Ты сжимаешь переписку менеджера с клиентом в короткую справку для другого "
    "менеджера. Пиши на языке переписки, 3-6 предложений, только факты из текста.\n"
    "Обязательно сохрани: что клиент запрашивал, что ему уже ответили, какие вопросы "
    "он уже задал, на какие вопросы менеджера он уже ответил, о чём договорились и что "
    "осталось нерешённым.\n"
    "Не добавляй ничего, чего нет в переписке. Не давай советов и оценок."
)


@dataclass(slots=True)
class Turn:
    direction: str
    body: str

    @property
    def label(self) -> str:
        return "Клиент" if self.direction == DIRECTION_IN else "Менеджер"


@dataclass(slots=True)
class Conversation:
    """Everything known about one thread, ready to be turned into a prompt."""

    state: str
    recent: list[Turn]
    summary: str
    total_messages: int
    #: Titles of materials this client already received, so the model can be told not to
    #: promise them again in prose even when the attachment itself is already blocked.
    delivered_titles: list[str] = field(default_factory=list)

    @property
    def last_client_message(self) -> str:
        for turn in reversed(self.recent):
            if turn.direction == DIRECTION_IN:
                return turn.body
        return ""

    def transcript(self) -> str:
        body = "\n".join(f"{turn.label}: {turn.body}" for turn in self.recent)
        return body[-TRANSCRIPT_MAX_CHARS:]


async def load(
    session: AsyncSession, actor: ActorContext, contact_id: UUID
) -> Conversation:
    """Read the thread from CRM history and classify its state.

    History comes from the database rather than ``messages.list_thread``: that helper
    also reconciles against the provider over the network, which would make drafting a
    message fail whenever WhatsApp is unreachable.
    """
    actor.require("messages.read")
    rows = list(
        (
            await session.execute(
                select(Message)
                .where(
                    Message.organization_id == actor.organization_id,
                    Message.contact_id == contact_id,
                )
                .order_by(Message.occurred_at.desc(), Message.id.desc())
                .limit(HISTORY_LIMIT)
            )
        ).scalars()
    )
    rows.reverse()

    if not rows:
        return Conversation(state=NEW, recent=[], summary="", total_messages=0)

    recent = [Turn(row.direction, row.body) for row in rows[-RECENT_TURNS:]]
    older = rows[:-RECENT_TURNS] if len(rows) > RECENT_TURNS else []
    summary = await _summary(session, actor, contact_id, older)
    state = REPLY if rows[-1].direction == DIRECTION_IN else AWAITING
    return Conversation(
        state=state,
        recent=recent,
        summary=summary,
        total_messages=len(rows),
        delivered_titles=await delivered_titles(session, actor, contact_id),
    )


async def delivered_titles(
    session: AsyncSession, actor: ActorContext, contact_id: UUID
) -> list[str]:
    from app.models import KnowledgeAsset

    rows = await session.execute(
        select(KnowledgeAsset.title)
        .join(KnowledgeDelivery, KnowledgeDelivery.asset_id == KnowledgeAsset.id)
        .where(
            KnowledgeDelivery.organization_id == actor.organization_id,
            KnowledgeDelivery.contact_id == contact_id,
        )
    )
    return [title for title in rows.scalars()]


async def _summary(
    session: AsyncSession, actor: ActorContext, contact_id: UUID, older: list[Message]
) -> str:
    """Return the cached summary of ``older``, regenerating it only when it is stale.

    Staleness is decided by the last message the cache covers, not by age: as long as no
    new message has fallen out of the recent window, the stored paragraph still
    describes exactly the same text and re-generating it would buy nothing.
    """
    if len(older) < SUMMARY_MIN_MESSAGES:
        return ""

    cached = (
        await session.execute(
            select(ConversationSummary).where(
                ConversationSummary.organization_id == actor.organization_id,
                ConversationSummary.contact_id == contact_id,
            )
        )
    ).scalar_one_or_none()
    boundary = older[-1].id
    if cached is not None and cached.covered_message_id == boundary:
        return cached.summary

    source = "\n".join(
        f"{'Клиент' if row.direction == DIRECTION_IN else 'Менеджер'}: {row.body}"
        for row in older
    )[-SUMMARY_MAX_SOURCE_CHARS:]
    try:
        result = await structured_response(
            instructions=SUMMARY_INSTRUCTIONS,
            user_input=source,
            name="conversation_summary",
            schema=SUMMARY_SCHEMA,
            max_output_tokens=SUMMARY_MAX_TOKENS,
            # Bookkeeping, not client-facing prose: the cheap model is the right one.
            model=settings.ai_summary_model,
        )
    except AIProviderUnavailable:
        # A missing summary degrades the draft; a failed draft helps nobody. The recent
        # turns still carry the immediate context, so fall back to the stale summary.
        return cached.summary if cached else ""

    text = str(result.get("summary") or "").strip()
    if not text:
        return cached.summary if cached else ""

    if cached is None:
        session.add(
            ConversationSummary(
                organization_id=actor.organization_id,
                contact_id=contact_id,
                summary=text,
                covered_message_id=boundary,
                covered_count=len(older),
            )
        )
    else:
        cached.summary = text
        cached.covered_message_id = boundary
        cached.covered_count = len(older)
    await session.commit()
    return text
