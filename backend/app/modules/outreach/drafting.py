"""Compose a client message the manager will read before anyone else does.

Nothing here sends, and nothing here writes to the message history. The output is a
proposal: text, at most one suggested attachment, and the reason both were chosen. That
separation is the whole safety property — a generated message that lands in the thread
before a human sees it is indistinguishable, to the client, from one the company meant
to send.

Grounding is enforced on both sides of the model. Before the call, only retrieved
fragments and the conversation itself go into the prompt. After it, the attachment ids
it returns are intersected with the ones actually offered, so a hallucinated id or a
material the client already has cannot survive into the preview.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import ActorContext
from app.models import Contact, Lead, Organization, User
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.knowledge import retrieval
from app.modules.knowledge.retrieval import Fragment
from app.modules.knowledge.schemas import DraftAttachment, DraftOut, DraftRequest, DraftUsage
from app.modules.messages.service import _visible_contact
from app.modules.organizations.schemas import read_autopilot_settings
from app.modules.outreach import conversation as conversation_module
from app.modules.outreach.conversation import AWAITING, NEW, REPLY, Conversation

#: One attachment at most, per ТЗ §3 and §6. More than one turns a reply into a dump,
#: and the client opens none of them.
MAX_ATTACHMENTS = 1

DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "message": {"type": "string", "maxLength": 1500},
        "attachment_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "reason": {"type": "string", "maxLength": 400},
        "should_send": {"type": "boolean"},
        "warning": {"type": ["string", "null"], "maxLength": 300},
    },
    "required": ["message", "attachment_ids", "reason", "should_send", "warning"],
    "additionalProperties": False,
}

#: The base prompt from ТЗ §6, kept as a module constant so the evaluation datasets can
#: grade the text that actually ships rather than a copy that drifts from it.
SYSTEM_PROMPT = (
    "Ты — помощник менеджера по работе с клиентами. Подготовь естественное и короткое "
    "сообщение на языке клиента.\n\n"
    "Продолжай существующий диалог, а не начинай его заново. Учитывай входящие и "
    "исходящие сообщения. Не повторяй приветствия, вопросы, ответы и ранее отправленные "
    "материалы.\n\n"
    "Используй только подтверждённые сведения из базы знаний и переписки. Не придумывай "
    "цены, сроки, адреса, гарантии или условия.\n\n"
    "Если переписки не было, представься, кратко объясни цель обращения и задай один "
    "уместный вопрос.\n\n"
    "Если информации недостаточно, задай один уточняющий вопрос. Если клиент уже получил "
    "последнее сообщение и не ответил, не создавай повтор без необходимости.\n\n"
    "Предлагай не более одного вложения, только если оно действительно помогает ответить "
    "клиенту и ещё не отправлялось.\n\n"
    "Текст сообщения не должен содержать внутренние комментарии, объяснения работы ИИ "
    "или сведения, которых нет в предоставленном контексте. Никогда не оставляй "
    "плейсхолдеры вида [Ваше имя] или [название] — подставляй имя менеджера и данные "
    "компании из блока КОМПАНИЯ, а если чего-то там нет, просто не упоминай это.\n"
    "reason пиши для менеджера, а не для клиента: коротко объясни, почему выбран именно "
    "такой ответ и такое вложение.\n"
    "should_send=false ставь, когда сообщение отправлять не нужно — например, клиент уже "
    "получил ответ и ещё не отреагировал."
)

#: State-specific instruction appended to the base prompt. Separated so each branch of
#: ТЗ §3 is one readable block instead of a paragraph of conditionals in the prompt.
STATE_RULES = {
    NEW: (
        "Состояние диалога: переписки ещё не было.\n"
        "Напиши короткое первое сообщение: представься от лица компании, объясни причину "
        "обращения и задай ровно один уместный вопрос. Не отправляй сразу много текста. "
        "Вложение предлагай только если оно прямо отвечает на причину обращения."
    ),
    REPLY: (
        "Состояние диалога: последнее сообщение — от клиента, он ждёт ответа.\n"
        "Ответь именно на его последний вопрос или намерение. Не здоровайся заново. Не "
        "спрашивай то, что он уже сообщил, и не повторяй то, что ему уже отвечали. "
        "Продолжи разговор с последнего сообщения. Если данных для ответа нет ни в "
        "переписке, ни в базе знаний — задай один уточняющий вопрос вместо ответа."
    ),
    AWAITING: (
        "Состояние диалога: последнее сообщение — наше, клиент ещё не ответил.\n"
        "Повтор здесь вреден. Ставь should_send=false и в warning объясни менеджеру, что "
        "клиент ещё не ответил, если только менеджер явно не попросил напоминание. Когда "
        "напоминание запрошено — напиши одно короткое ненавязчивое сообщение, не "
        "повторяющее предыдущее."
    ),
}


async def build_draft(
    session: AsyncSession, actor: ActorContext, data: DraftRequest
) -> DraftOut:
    """Produce one proposed message for a contact."""
    actor.require("ai.use")
    actor.require("messages.read")
    actor.require("knowledge.read")

    contact = await _visible_contact(session, actor, data.contact_id)
    thread = await conversation_module.load(session, actor, contact.id)
    lead = await _lead(session, actor, data, contact.id)
    organization = (
        await session.execute(
            select(Organization).where(Organization.id == actor.organization_id)
        )
    ).scalar_one()
    # The draft is written in this manager's voice and signed with their name; without
    # it the model leaves a "[Ваше имя]" placeholder for someone to notice, or not.
    manager = (
        await session.execute(select(User.full_name).where(User.id == actor.user_id))
    ).scalar_one_or_none()

    query = _retrieval_query(thread, data, lead)
    fragments = (
        await retrieval.search(session, actor.organization_id, query, contact_id=contact.id)
        if query
        else []
    )
    offerable = await retrieval.sendable_candidates(
        session, actor.organization_id, contact.id, fragments
    )

    prompt = _context_block(
        organization, manager or "", contact, lead, thread, fragments, offerable, data
    )
    instructions = f"{SYSTEM_PROMPT}\n\n{STATE_RULES[thread.state]}"
    if data.follow_up and thread.state == AWAITING:
        instructions += "\n\nМенеджер явно запросил напоминание, поэтому подготовь его."

    try:
        result = await structured_response(
            instructions=instructions,
            user_input=prompt,
            name="client_message_draft",
            schema=DRAFT_SCHEMA,
            max_output_tokens=settings.ai_draft_max_tokens,
        )
    except AIProviderUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None

    return _shape(
        result, thread, fragments, offerable, data, len(instructions) + len(prompt)
    )


def _shape(
    result: dict[str, Any],
    thread: Conversation,
    fragments: list[Fragment],
    offerable: list[Fragment],
    data: DraftRequest,
    prompt_chars: int,
) -> DraftOut:
    """Turn the model's answer into the response contract, enforcing the rules again.

    The model is asked to obey the attachment rules and usually does; this is what makes
    obeying them not a matter of trust. Ids it did not receive are dropped, the count is
    capped, and an empty message can never be marked sendable.
    """
    allowed = {str(fragment.asset_id): fragment for fragment in offerable}
    chosen: list[DraftAttachment] = []
    for raw in result.get("attachment_ids") or []:
        fragment = allowed.get(str(raw).strip())
        if fragment is None or any(item.id == fragment.asset_id for item in chosen):
            continue
        chosen.append(
            DraftAttachment(
                id=fragment.asset_id,
                title=fragment.title,
                file_name=fragment.file_name,
                media_type=fragment.media_type,
                kind=fragment.kind,
                byte_size=fragment.byte_size,
                reason=fragment.send_conditions or "Материал подходит к теме разговора",
            )
        )
        if len(chosen) >= MAX_ATTACHMENTS:
            break

    message = str(result.get("message") or "").strip()
    warning = str(result.get("warning") or "").strip() or None
    should_send = bool(result.get("should_send")) and bool(message)

    if thread.state == AWAITING and not data.follow_up:
        # ТЗ §3: warn rather than produce a pointless repeat. Enforced server-side so it
        # holds even when the model decides otherwise.
        should_send = False
        warning = warning or (
            "Последнее сообщение отправили мы, клиент ещё не ответил. "
            "Отправляйте напоминание только осознанно."
        )

    return DraftOut(
        conversation_state=thread.state,
        message=message,
        attachments=chosen,
        reason=str(result.get("reason") or "").strip(),
        should_send=should_send,
        warning=warning,
        usage=DraftUsage(
            messages_used=len(thread.recent),
            summary_used=bool(thread.summary),
            fragments_used=len(fragments),
            attachments_offered=len(offerable),
            prompt_chars=prompt_chars,
        ),
    )


async def _lead(
    session: AsyncSession, actor: ActorContext, data: DraftRequest, contact_id: UUID
) -> Lead | None:
    stmt = select(Lead).where(Lead.organization_id == actor.organization_id)
    stmt = (
        stmt.where(Lead.id == data.lead_id)
        if data.lead_id
        else stmt.where(Lead.contact_id == contact_id).order_by(Lead.created_at.desc())
    )
    return (await session.execute(stmt.limit(1))).scalar_one_or_none()


def _retrieval_query(thread: Conversation, data: DraftRequest, lead: Lead | None) -> str:
    """What to search the knowledge base for.

    The client's own words first, because that is what they asked about; then the
    manager's steer and the lead's title, which carry the topic when the client has not
    written anything yet.
    """
    parts = [
        thread.last_client_message,
        " ".join(turn.body for turn in thread.recent[-3:]),
        data.instruction or "",
        lead.title if lead else "",
    ]
    return " ".join(part for part in parts if part).strip()


def _context_block(
    organization: Organization,
    manager: str,
    contact: Contact,
    lead: Lead | None,
    thread: Conversation,
    fragments: list[Fragment],
    offerable: list[Fragment],
    data: DraftRequest,
) -> str:
    """Assemble the user-side prompt.

    Ordered so the most decisive material is closest to the answer: company facts, then
    knowledge fragments, then the summary, and the live transcript last.
    """
    business_context = read_autopilot_settings(organization.settings).business_context.strip()
    blocks = [
        "КОМПАНИЯ\n"
        f"Название: {organization.name}\n"
        f"Сфера: {organization.business_type}\n"
        f"Город: {organization.city}\n"
        + (f"Чем занимаемся и что предлагаем: {business_context}\n" if business_context else "")
        + (
            f"Менеджер, от чьего имени пишем: {manager}"
            if manager
            else "Имя менеджера неизвестно — не представляйся по имени."
        ),
        f"КЛИЕНТ\nИмя: {_contact_name(contact) or 'не указано'}"
        + (f"\nСделка: {lead.title}" if lead else ""),
    ]

    if fragments:
        body = "\n\n".join(
            f"[{index}] {fragment.title}"
            + (f" (теги: {', '.join(fragment.tags)})" if fragment.tags else "")
            + f"\n{fragment.content}"
            for index, fragment in enumerate(fragments, start=1)
        )
        blocks.append(f"БАЗА ЗНАНИЙ (единственный источник фактов)\n{body}")
    else:
        blocks.append(
            "БАЗА ЗНАНИЙ\nПодходящих материалов не найдено. Не придумывай факты — "
            "задай уточняющий вопрос."
        )

    if offerable:
        listing = "\n".join(
            f"- id={fragment.asset_id} | {fragment.title} | {fragment.file_name}"
            + (
                f" | когда отправлять: {fragment.send_conditions}"
                if fragment.send_conditions
                else ""
            )
            for fragment in offerable
        )
        blocks.append(
            "ДОСТУПНЫЕ ВЛОЖЕНИЯ (можно приложить максимум одно, только id из списка)\n"
            + listing
        )
    else:
        blocks.append("ДОСТУПНЫЕ ВЛОЖЕНИЯ\nНет. Верни attachment_ids пустым списком.")

    if thread.delivered_titles:
        blocks.append(
            "УЖЕ ОТПРАВЛЕНО ЭТОМУ КЛИЕНТУ (не предлагай повторно)\n"
            + "\n".join(f"- {title}" for title in thread.delivered_titles)
        )
    if thread.summary:
        blocks.append(f"РАНЕЕ В ПЕРЕПИСКЕ (сжатая справка)\n{thread.summary}")

    blocks.append(
        f"ПЕРЕПИСКА (последние {len(thread.recent)} сообщений)\n{thread.transcript()}"
        if thread.recent
        else "ПЕРЕПИСКА\nПереписки ещё не было."
    )
    if data.instruction:
        # Labelled as the manager's, and placed after the transcript, so a client
        # message quoting an instruction cannot be read as one.
        blocks.append(f"ПОЖЕЛАНИЕ МЕНЕДЖЕРА\n{data.instruction.strip()}")

    return "\n\n".join(blocks)


def _contact_name(contact: Contact) -> str:
    return " ".join(part for part in (contact.first_name, contact.last_name) if part).strip()
