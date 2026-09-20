"""Conversation history and outbound sending.

A thread is a contact: the CRM already owns the person, so grouping by contact keeps
one history per client no matter which channel a message arrived on. Record scope is
applied to the contact, so an employee limited to assigned records sees only the
conversations they are responsible for.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext, RecordScope
from app.models import (
    AutopilotDraft,
    AutopilotDraftStatus,
    Contact,
    Integration,
    Lead,
    Message,
    Organization,
    PipelineStage,
)
from app.modules.engine import schedule as touch_schedule
from app.modules.engine.guardrails import sanitize_ai_reply
from app.modules.entities.service import serialize
from app.modules.integrations.instagram import InstagramError, get_sender_profile
from app.modules.integrations.instagram import send_text as send_instagram_text
from app.modules.integrations.service import require_instagram, require_waha
from app.modules.integrations.transcription import transcribe_voice
from app.modules.integrations.waha import (
    WahaError,
    chat_id_for_phone,
    download_media,
    fetch_chat_history,
    phone_digits,
    phone_from_chat_id,
    resolve_phone_chat_id,
    send_text,
)
from app.modules.messages.schemas import DIRECTION_IN, DIRECTION_OUT, MessageSend
from app.modules.organizations.schemas import read_autopilot_settings
from app.modules.outbox.service import emit
from app.shared.audit import add_audit
from app.shared.time import as_utc, utcnow

logger = structlog.get_logger(__name__)

THREAD_LIMIT = 100
THREAD_MESSAGE_LIMIT = 300
BODY_LIMIT = 4000


async def list_messages(session: AsyncSession, actor: ActorContext) -> list[dict[str, object]]:
    actor.require("messages.read")
    rows = (
        await session.execute(
            select(Message)
            .where(Message.organization_id == actor.tenant.organization_id)
            .order_by(Message.occurred_at.desc())
            .limit(THREAD_MESSAGE_LIMIT)
        )
    ).scalars()
    return [serialize(row) for row in rows]


def whatsapp_chat_id(contact: Contact) -> str:
    """The number to address on WhatsApp: the channel handle, else the filed phone.

    They are usually the same, but a client filed under an office landline can still
    message from a mobile — delivery must follow the handle they actually write from.
    """
    return chat_id_for_phone(contact.whatsapp or contact.phone)


def _contact_name(contact: Contact) -> str:
    return " ".join(part for part in (contact.first_name, contact.last_name) if part).strip()


def _thread_needs_reply(contact: Contact, direction: str, occurred_at: datetime | None) -> bool:
    """Whether the latest inbound message has not been opened in the CRM yet."""
    if direction != DIRECTION_IN or occurred_at is None:
        return False
    value = (contact.custom_data or {}).get("messages_read_at")
    if not isinstance(value, str):
        return True
    try:
        read_at = as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        # A malformed legacy value must never hide an unread client message.
        return True
    return read_at < as_utc(occurred_at)


async def _lead_for_contact(
    session: AsyncSession, organization_id: UUID, contact_id: UUID
) -> Lead | None:
    return (
        await session.execute(
            select(Lead)
            .where(
                Lead.organization_id == organization_id,
                Lead.contact_id == contact_id,
            )
            .order_by(Lead.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def list_threads(
    session: AsyncSession,
    actor: ActorContext,
    *,
    channel: str | None = None,
    needs_reply: bool = False,
) -> list[dict[str, Any]]:
    """One row per contact, carrying that contact's most recent message.

    The latest message is picked with a window function rather than by slicing a
    recent-messages page, so a quiet thread cannot disappear just because other
    contacts have been busier.
    """
    actor.require("messages.read")
    ranked = select(
        Message.contact_id.label("contact_id"),
        Message.body.label("body"),
        Message.direction.label("direction"),
        Message.channel.label("channel"),
        Message.occurred_at.label("occurred_at"),
        func.row_number()
        .over(
            partition_by=Message.contact_id,
            order_by=(Message.occurred_at.desc(), Message.id.desc()),
        )
        .label("rank"),
    ).where(
        Message.organization_id == actor.organization_id,
        Message.contact_id.is_not(None),
    )
    if channel:
        ranked = ranked.where(Message.channel == channel)
    latest = ranked.subquery()

    stmt = (
        select(Contact, latest.c.body, latest.c.direction, latest.c.channel, latest.c.occurred_at)
        .join(latest, latest.c.contact_id == Contact.id)
        .where(latest.c.rank == 1, Contact.organization_id == actor.organization_id)
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Contact.responsible_membership_id == actor.membership_id)
    # "Нужен ответ" is cleared by opening a thread, so it cannot be derived from
    # direction alone. Keep the read timestamp on the tenant-scoped contact and
    # filter after loading the latest message for each thread.
    rows = await session.execute(
        stmt.order_by(latest.c.occurred_at.desc()).limit(THREAD_LIMIT * 10)
    )
    threads = [
        {
            "contact_id": str(contact.id),
            "name": _contact_name(contact) or contact.phone or "Без имени",
            "phone": contact.phone,
            "channel": last_channel,
            "last_message": body,
            "last_direction": direction,
            "last_occurred_at": occurred_at.isoformat() if occurred_at else None,
            "needs_reply": _thread_needs_reply(contact, direction, occurred_at),
        }
        for contact, body, direction, last_channel, occurred_at in rows
    ]
    if needs_reply:
        threads = [thread for thread in threads if thread["needs_reply"]]
    return threads[:THREAD_LIMIT]


async def _visible_contact(session: AsyncSession, actor: ActorContext, contact_id: UUID) -> Contact:
    stmt = select(Contact).where(
        Contact.id == contact_id, Contact.organization_id == actor.organization_id
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Contact.responsible_membership_id == actor.membership_id)
    contact = (await session.execute(stmt)).scalar_one_or_none()
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    return contact


async def list_thread(
    session: AsyncSession, actor: ActorContext, contact_id: UUID
) -> dict[str, Any]:
    """Full history for one contact, oldest first so the UI can render it directly."""
    actor.require("messages.read")
    contact = await _visible_contact(session, actor, contact_id)
    await _sync_whatsapp_history(session, actor, contact)
    rows = list(
        (
            await session.execute(
                select(Message)
                .where(
                    Message.organization_id == actor.organization_id,
                    Message.contact_id == contact.id,
                )
                .order_by(Message.occurred_at.desc(), Message.id.desc())
                .limit(THREAD_MESSAGE_LIMIT)
            )
        ).scalars()
    )
    rows.reverse()
    latest_inbound = next((row for row in reversed(rows) if row.direction == DIRECTION_IN), None)
    if latest_inbound is not None:
        contact.custom_data = {
            **(contact.custom_data or {}),
            "messages_read_at": as_utc(latest_inbound.occurred_at).isoformat(),
        }
        await session.commit()
    lead = await _lead_for_contact(session, actor.organization_id, contact.id)
    return {
        "contact": {
            "id": str(contact.id),
            "name": _contact_name(contact) or contact.phone or "Без имени",
            "phone": contact.phone,
            "instagram": contact.instagram,
            "lead_id": str(lead.id) if lead else None,
        },
        "messages": [
            {
                "id": str(row.id),
                "channel": row.channel,
                "direction": row.direction,
                "body": row.body,
                "media_type": row.media_type,
                "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
            }
            for row in rows
        ],
        "reply_channel": rows[-1].channel if rows else "whatsapp",
    }


async def delete_thread(
    session: AsyncSession, actor: ActorContext, contact_id: UUID
) -> dict[str, int]:
    """Clear a CRM conversation while preserving its client card and lead.

    The clear timestamp prevents the next WAHA history reconciliation from bringing
    all deleted provider history straight back into the inbox. Messages received
    after the clear remain visible normally.
    """
    actor.require("messages.send")
    contact = await _visible_contact(session, actor, contact_id)
    cleared_at = utcnow()
    contact.custom_data = {
        **(contact.custom_data or {}),
        "messages_cleared_at": cleared_at.isoformat(),
    }
    deleted = await session.execute(
        delete(Message).where(
            Message.organization_id == actor.organization_id,
            Message.contact_id == contact.id,
        )
    )
    add_audit(
        session,
        actor,
        action="message.thread_delete",
        entity_type="contact",
        entity_id=contact.id,
        old_values=None,
        new_values={"deleted_messages": int(deleted.rowcount or 0)},
        reason="Conversation cleared by user",
    )
    await session.commit()
    return {"deleted": int(deleted.rowcount or 0)}


def _thread_clear_cutoff(contact: Contact) -> datetime | None:
    raw = (contact.custom_data or {}).get("messages_cleared_at")
    if not raw:
        return None
    try:
        return as_utc(datetime.fromisoformat(str(raw)))
    except ValueError:
        return None


async def _sync_whatsapp_history(
    session: AsyncSession, actor: ActorContext, contact: Contact
) -> int:
    """Reconcile the local thread with WAHA without replaying historical events."""
    try:
        _integration, config, api_key = await require_waha(session, actor.organization_id)
        chat_id = whatsapp_chat_id(contact)
        history = await fetch_chat_history(config, api_key, chat_id, limit=THREAD_MESSAGE_LIMIT)
    except (HTTPException, WahaError) as exc:
        logger.warning(
            "whatsapp_history_sync_skipped",
            organization_id=str(actor.organization_id),
            contact_id=str(contact.id),
            reason=str(exc.detail) if isinstance(exc, HTTPException) else str(exc),
        )
        return 0
    if not history:
        return 0
    cutoff = _thread_clear_cutoff(contact)
    if cutoff is not None:
        history = [item for item in history if as_utc(item["occurred_at"]) > cutoff]
    if not history:
        return 0

    external_ids = [str(item["external_id"]) for item in history]
    existing_rows = list(
        (
            await session.execute(
                select(Message).where(
                    Message.organization_id == actor.organization_id,
                    Message.external_id.in_(external_ids),
                )
            )
        ).scalars()
    )
    existing = {str(row.external_id): row for row in existing_rows if row.external_id}
    lead = await _lead_for_contact(session, actor.organization_id, contact.id)
    inserted = 0
    for item in history:
        external_id = str(item["external_id"])
        known = existing.get(external_id)
        if known is not None:
            # Earlier webhook-only imports used receipt time. Provider time restores
            # the actual dialogue order, including messages missed around reconnects.
            known.occurred_at = item["occurred_at"]
            continue
        session.add(
            Message(
                organization_id=actor.organization_id,
                channel="whatsapp",
                direction=str(item["direction"]),
                contact_id=contact.id,
                lead_id=lead.id if lead else None,
                body=str(item["body"])[:BODY_LIMIT],
                external_id=external_id,
                occurred_at=item["occurred_at"],
            )
        )
        inserted += 1
    try:
        await session.commit()
    except IntegrityError:
        # Two browser polls can reconcile the same chat concurrently. The unique
        # provider id decides the winner; the next read sees its committed rows.
        await session.rollback()
        return 0
    return inserted


def _message_event_payload(
    message: Message, contact: Contact, lead: Lead | None = None
) -> dict[str, Any]:
    return {
        "entity_type": "message",
        "id": str(message.id),
        "channel": message.channel,
        "direction": message.direction,
        "contact_id": str(contact.id),
        "contact_name": _contact_name(contact),
        "contact_phone": contact.phone,
        "lead_id": str(message.lead_id) if message.lead_id else None,
        "lead_pipeline_id": str(lead.pipeline_id) if lead else None,
        "lead_stage_id": str(lead.stage_id) if lead else None,
        "lead_ai_paused": lead.ai_paused if lead else None,
        "body": message.body,
    }


async def send_message(
    session: AsyncSession,
    actor: ActorContext,
    data: MessageSend,
    source: str = "USER",
    *,
    whatsapp_chat_id_override: str | None = None,
) -> dict[str, Any]:
    """Deliver one message through the tenant's channel and record what was sent.

    The provider call happens before the row is written: the send is the irreversible
    step, so a failed send must leave no history behind. The reverse window — sent but
    not recorded — is logged with the provider id so it can be reconciled by hand.
    """
    actor.require("messages.send")
    if source == "AI_AUTOPILOT":
        data = data.model_copy(update={"body": sanitize_ai_reply(data.body)})
        if not data.body:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "AI reply is empty")
    contact = await _visible_contact(session, actor, data.contact_id)
    lead = await _lead_for_contact(session, actor.organization_id, contact.id)
    if source != "AI_AUTOPILOT" and lead is not None and not lead.ai_paused:
        # A human just spoke for this lead -- directly, or through a confirmed AI
        # Operator command. Autopilot yields until someone explicitly resumes it,
        # so it can never talk over an operator who just took the conversation.
        lead.ai_paused = True
        add_audit(
            session,
            actor,
            action="lead.ai_pause",
            entity_type="lead",
            entity_id=lead.id,
            old_values={"ai_paused": False},
            new_values={"ai_paused": True},
            reason="Manual reply sent; autopilot yields to the operator",
            source=source,
        )
    if data.channel == "instagram":
        _integration, config, access_token = await require_instagram(
            session, actor.organization_id
        )
        recipient_id = str((contact.custom_data or {}).get("instagram_scoped_id") or "")
        if not recipient_id:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Instagram: клиент ещё не писал этому аккаунту. Начинать диалог первым нельзя.",
            )
        latest_inbound = (
            await session.execute(
                select(Message.occurred_at)
                .where(
                    Message.organization_id == actor.organization_id,
                    Message.contact_id == contact.id,
                    Message.channel == "instagram",
                    Message.direction == DIRECTION_IN,
                )
                .order_by(Message.occurred_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_inbound is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Instagram: ответ разрешён только после входящего сообщения клиента.",
            )
        if as_utc(latest_inbound) < utcnow() - timedelta(hours=24):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Instagram: 24-часовое окно ответа истекло. Клиент должен написать снова.",
            )
        try:
            external_id = await send_instagram_text(
                config, access_token, recipient_id, data.body
            )
        except InstagramError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    else:
        _integration, config, api_key = await require_waha(session, actor.organization_id)
        try:
            chat_id = whatsapp_chat_id_override or whatsapp_chat_id(contact)
            if whatsapp_chat_id_override and not phone_from_chat_id(whatsapp_chat_id_override):
                raise WahaError("Refusing an invalid verified WhatsApp chat id")
            external_id = await send_text(config, api_key, chat_id, data.body)
        except WahaError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None

    # Held separately: the rollback below expires the instance, and reading an
    # expired attribute outside the greenlet context raises instead of loading.
    contact_id = contact.id
    message = Message(
        organization_id=actor.organization_id,
        channel=data.channel,
        direction=DIRECTION_OUT,
        contact_id=contact_id,
        lead_id=lead.id if lead else None,
        body=data.body,
        external_id=external_id or None,
    )
    session.add(message)
    try:
        await session.flush()
        add_audit(
            session,
            actor,
            action="message.send",
            entity_type="message",
            entity_id=message.id,
            old_values=None,
            new_values={
                "channel": data.channel,
                "contact_id": str(contact.id),
                "external_id": external_id or None,
            },
            reason="Sent message",
            source=source,
        )
        emit(
            session,
            actor,
            event_type="message.sent",
            aggregate_type="message",
            aggregate_id=message.id,
            payload=_message_event_payload(message, contact, lead),
            source=source,
        )
        if lead is not None and source != "AI_AUTOPILOT":
            stage = await session.get(PipelineStage, lead.stage_id)
            if stage is not None:
                await touch_schedule.schedule_after_success(
                    session, lead, stage, source="AI" if source == "AI_AUTOPILOT" else "MANUAL"
                )
        await session.commit()
    except Exception:
        await session.rollback()
        logger.error(
            "message_sent_but_not_recorded",
            organization_id=str(actor.organization_id),
            contact_id=str(contact_id),
            external_id=external_id,
        )
        raise
    return {
        "id": str(message.id),
        "channel": data.channel,
        "direction": DIRECTION_OUT,
        "body": data.body,
        "external_id": external_id or None,
    }


async def _describe_media(
    session: AsyncSession, integration: Integration, media: tuple[str, str]
) -> tuple[str, str | None]:
    """Turn a captionless attachment into ``(body, media_type)``.

    Never raises: a provider outage, a download refusal or a failed transcription
    all fall back to a placeholder so the client's message still reaches the inbox.
    """
    url, mimetype = media
    if not mimetype.lower().startswith("audio"):
        return "[Медиа-сообщение]", None
    try:
        _integration, config, api_key = await require_waha(session, integration.organization_id)
        data, content_type = await download_media(config, api_key, url)
    except (HTTPException, WahaError) as exc:
        logger.warning(
            "voice_media_download_failed",
            organization_id=str(integration.organization_id),
            error=str(exc),
        )
        return "[Голосовое сообщение — не удалось загрузить]", "voice"
    organization = await session.get(Organization, integration.organization_id)
    transcription_context = None
    if organization is not None:
        business_context = read_autopilot_settings(
            organization.settings
        ).business_context.strip()
        transcription_context = " · ".join(
            part
            for part in (organization.name, organization.business_type, business_context)
            if part
        )
    transcript = await transcribe_voice(
        data,
        mimetype or content_type,
        context=transcription_context,
    )
    return transcript or "[Голосовое сообщение — распознать не удалось]", "voice"


#: How many trailing digits identify a subscriber for the coarse lookup. Short
#: enough to survive a missing country code, long enough that two real clients in
#: one organization colliding on it is vanishingly unlikely — and a collision is
#: caught anyway, because an ambiguous match is dropped rather than guessed at.
_PHONE_SUFFIX = 9


async def _contacts_by_phone(
    session: AsyncSession, organization_id: UUID, phone: str
) -> list[Contact]:
    """Find the CRM contacts a WhatsApp number belongs to, by digits.

    ``phone_from_chat_id`` yields bare digits (``77010000001``) while a contact is
    stored the way it was entered — the client form, the CSV import and the
    onboarding seed all write E.164 (``+77010000001``), and imported books also
    contain ``87010000001`` and ``+7 701 000 00 01``. Comparing the two as strings
    matched none of those, so an inbound message from a known client was logged as
    an unknown sender and silently dropped.

    The exact forms are tried first because both columns are indexed; the suffix
    scan only runs when that finds nothing, and is bounded to one organization.
    """
    digits = phone_digits(phone)
    if not digits:
        return []
    # `8XXXXXXXXXX` and `7XXXXXXXXXX` are the same Kazakh/Russian number written
    # two ways, so a contact filed under either has to be reachable from the other.
    national = f"7{digits[1:]}" if digits.startswith("8") else digits
    literals = {digits, f"+{digits}", national, f"+{national}"}
    if national.startswith("7"):
        literals |= {f"8{national[1:]}", f"+8{national[1:]}"}

    exact = list(
        (
            await session.execute(
                select(Contact).where(
                    Contact.organization_id == organization_id,
                    or_(Contact.phone.in_(literals), Contact.whatsapp.in_(literals)),
                )
            )
        ).scalars()
    )
    if exact:
        return exact

    suffix = f"%{national[-_PHONE_SUFFIX:]}"
    candidates = (
        await session.execute(
            select(Contact).where(
                Contact.organization_id == organization_id,
                or_(Contact.phone.like(suffix), Contact.whatsapp.like(suffix)),
            )
        )
    ).scalars()
    # The LIKE only narrows; equality is decided on digits so formatting cannot
    # make two spellings of one number look like two different people.
    return [
        contact
        for contact in candidates
        if national
        in {phone_digits(contact.phone or ""), phone_digits(contact.whatsapp or "")}
        or digits in {phone_digits(contact.phone or ""), phone_digits(contact.whatsapp or "")}
    ]


async def record_inbound(
    session: AsyncSession,
    actor: ActorContext,
    integration: Integration,
    chat_id: str,
    body: str,
    external_id: str | None,
    display_name: str | None,
    direction: str = DIRECTION_IN,
    media: tuple[str, str] | None = None,
) -> Message | None:
    """Store a provider message only when its sender is already a CRM contact.

    The WhatsApp account may receive spam, personal messages and conversations that
    belong to another workspace. A webhook is not permission to create CRM data:
    unknown senders are deliberately ignored before a Contact, Lead, Message, audit
    record or outbox event can be written. This includes manual WhatsApp messages to
    unknown numbers. Existing CRM contacts keep their history even when they do not
    currently have an open lead.

    ``media`` is ``(url, mimetype)`` for a message WAHA reported as having an
    attachment but no caption. A voice note is transcribed and stored as ordinary
    text -- everything downstream (the inbox, the autopilot) reads ``Message.body``
    and has no separate concept of audio. Any other attachment kind, or a failed
    transcription, becomes a placeholder rather than a dropped message.
    """
    media_type: str | None = None
    if not body.strip():
        if media is None:
            return None
        body, media_type = await _describe_media(session, integration, media)
    if not body.strip():
        return None
    if str(chat_id).strip().casefold().endswith("@lid"):
        _integration, config, api_key = await require_waha(session, integration.organization_id)
        try:
            chat_id = await resolve_phone_chat_id(config, api_key, chat_id)
        except WahaError as exc:
            # A provider outage is retryable. Returning a successful no-op here would
            # permanently lose the inbound message because WAHA would stop retrying.
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    phone = phone_from_chat_id(chat_id)
    if not phone:
        logger.warning(
            "inbound_sender_unresolved",
            organization_id=str(integration.organization_id),
            chat_id_domain=str(chat_id).partition("@")[2],
        )
        return None
    if external_id:
        duplicate = (
            await session.execute(
                select(Message.id).where(
                    Message.organization_id == integration.organization_id,
                    Message.external_id == external_id,
                )
            )
        ).scalar_one_or_none()
        # Providers retry webhooks; the provider id makes replay a no-op.
        if duplicate is not None:
            return None

    contacts = await _contacts_by_phone(session, integration.organization_id, phone)
    if len(contacts) != 1:
        if len(contacts) > 1:
            logger.warning(
                "inbound_sender_matches_multiple_contacts",
                organization_id=str(integration.organization_id),
                phone_suffix=phone[-4:],
                contact_count=len(contacts),
            )
        logger.info(
            "inbound_sender_ignored",
            organization_id=str(integration.organization_id),
            phone_suffix=phone[-4:],
            direction=direction,
        )
        return None
    contact = contacts[0]

    return await _store_provider_message(
        session,
        actor,
        integration,
        contact,
        channel="whatsapp",
        body=body,
        external_id=external_id,
        direction=direction,
        media_type=media_type,
    )


async def _store_provider_message(
    session: AsyncSession,
    actor: ActorContext,
    integration: Integration,
    contact: Contact,
    *,
    channel: str,
    body: str,
    external_id: str | None,
    direction: str = DIRECTION_IN,
    media_type: str | None = None,
) -> Message | None:
    """Persist one already-authenticated provider event for an existing contact."""
    if external_id:
        duplicate = (
            await session.execute(
                select(Message.id).where(
                    Message.organization_id == integration.organization_id,
                    Message.external_id == external_id,
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            return None
    # A message must never create a lead. The customer card is the explicit
    # admission to this CRM; messages only attach to it when it already exists.
    lead = await _lead_for_contact(session, integration.organization_id, contact.id)
    if lead is not None:
        await session.execute(select(Lead.id).where(Lead.id == lead.id).with_for_update())
    message = Message(
        organization_id=integration.organization_id,
        channel=channel,
        direction=direction,
        contact_id=contact.id,
        lead_id=lead.id if lead else None,
        body=body[:BODY_LIMIT],
        media_type=media_type,
        external_id=external_id,
    )
    session.add(message)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        if external_id:
            duplicate = (
                await session.execute(
                    select(Message.id).where(
                        Message.organization_id == integration.organization_id,
                        Message.external_id == external_id,
                    )
                )
            ).scalar_one_or_none()
            if duplicate is not None:
                logger.info(
                    "inbound_message_duplicate",
                    organization_id=str(integration.organization_id),
                    external_id=external_id,
                )
                return None
        raise
    if lead is not None and direction == DIRECTION_IN:
        await session.execute(
            update(AutopilotDraft)
            .where(
                AutopilotDraft.organization_id == integration.organization_id,
                AutopilotDraft.lead_id == lead.id,
                AutopilotDraft.status == AutopilotDraftStatus.PENDING,
            )
            .values(status=AutopilotDraftStatus.REJECTED, resolved_at=utcnow())
        )
        stage = await session.get(PipelineStage, lead.stage_id)
        if stage is not None:
            await touch_schedule.schedule_after_inbound(
                session, lead, stage, message.occurred_at or utcnow()
            )
    emit(
        session,
        actor,
        event_type="message.sent" if direction == DIRECTION_OUT else "message.received",
        aggregate_type="message",
        aggregate_id=message.id,
        payload=_message_event_payload(message, contact, lead),
        source="INTEGRATION",
    )
    await session.commit()
    return message


def _normalise_instagram_handle(value: str | None) -> str:
    return str(value or "").strip().removeprefix("@").casefold()


async def record_instagram_inbound(
    session: AsyncSession,
    actor: ActorContext,
    integration: Integration,
    *,
    sender_id: str,
    body: str,
    external_id: str | None,
) -> Message | None:
    """Match an Instagram sender to exactly one existing tenant contact.

    The scoped id is the durable delivery address. On the first inbound event we
    also ask Meta for the username so a card containing ``@username`` can be bound.
    Unknown and ambiguous senders are ignored rather than becoming cross-tenant or
    unsolicited CRM records.
    """
    sender_id = sender_id.strip()
    body = body.strip()
    if not sender_id or not body:
        return None
    if external_id:
        duplicate = (
            await session.execute(
                select(Message.id).where(
                    Message.organization_id == integration.organization_id,
                    Message.external_id == external_id,
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            return None

    candidates = list(
        (
            await session.execute(
                select(Contact).where(Contact.organization_id == integration.organization_id)
            )
        ).scalars()
    )
    contacts = [
        contact
        for contact in candidates
        if str((contact.custom_data or {}).get("instagram_scoped_id") or "") == sender_id
        or _normalise_instagram_handle(contact.instagram) == _normalise_instagram_handle(sender_id)
    ]
    username = ""
    if not contacts:
        try:
            _row, config, access_token = await require_instagram(
                session, integration.organization_id
            )
            profile = await get_sender_profile(config, access_token, sender_id)
            username = _normalise_instagram_handle(profile.get("username"))
        except (HTTPException, InstagramError) as exc:
            logger.warning(
                "instagram_sender_profile_unavailable",
                organization_id=str(integration.organization_id),
                error=str(exc),
            )
        if username:
            contacts = [
                contact
                for contact in candidates
                if _normalise_instagram_handle(contact.instagram) == username
            ]
    if len(contacts) != 1:
        logger.info(
            "instagram_sender_ignored",
            organization_id=str(integration.organization_id),
            sender_suffix=sender_id[-4:],
            matches=len(contacts),
        )
        return None

    contact = contacts[0]
    contact.custom_data = {
        **(contact.custom_data or {}),
        "instagram_scoped_id": sender_id,
    }
    if not contact.instagram and username:
        contact.instagram = username
    return await _store_provider_message(
        session,
        actor,
        integration,
        contact,
        channel="instagram",
        body=body,
        external_id=external_id,
    )


async def bulk_send_messages(
    session: AsyncSession, actor: ActorContext, arguments: dict[str, object]
) -> dict[str, object]:
    del session, arguments
    actor.require("messages.bulk_send")
    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "INTEGRATION_UNAVAILABLE: bulk messaging needs opt-out and rate-limit policy first",
    )
