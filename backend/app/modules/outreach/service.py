"""Deliver a confirmed message and its attachments to one client.

Ordering is deliberate: the text goes first, then each file. A client who receives a
price list with no explanation has been sent something confusing; a client who receives
the explanation and then the file has been sent a message. If a file fails, the text has
still arrived and the failure is reported per item rather than collapsing the whole send.

Every provider call happens before its row is written, matching the rule the existing
send path already follows: a send that fails must leave no history claiming it happened.
The reverse window — delivered but unrecorded — is logged with the provider id so it can
be reconciled by hand.

This module is only ever reached through a confirmed :class:`PendingAction`. It performs
no permission check of its own beyond the ones the services it calls apply, because the
HITL claim already revalidated the actor's rights against the previewed command.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import (
    Contact,
    KnowledgeAsset,
    KnowledgeDelivery,
    KnowledgeStatus,
    Message,
)
from app.modules.integrations.service import require_waha
from app.modules.integrations.waha import WahaError, send_file
from app.modules.knowledge import storage
from app.modules.messages.schemas import DIRECTION_OUT, MessageSend
from app.modules.messages.service import (
    BODY_LIMIT,
    _lead_for_contact,
    _visible_contact,
    send_message,
    whatsapp_chat_id,
)
from app.shared.audit import add_audit

logger = structlog.get_logger(__name__)

#: Attachments per message. The draft path offers one; this is the ceiling the executor
#: enforces regardless of what reaches it.
MAX_ATTACHMENTS = 3


async def send_client_message(
    session: AsyncSession,
    actor: ActorContext,
    *,
    contact_id: UUID,
    body: str,
    attachment_ids: list[UUID],
    source: str = "AI",
) -> dict[str, Any]:
    """Send one text message plus up to three knowledge materials."""
    actor.require("messages.send")
    if len(attachment_ids) > MAX_ATTACHMENTS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Не больше {MAX_ATTACHMENTS} вложений в одном сообщении",
        )
    contact = await _visible_contact(session, actor, contact_id)
    assets = await _resolve_assets(session, actor, contact, attachment_ids)

    sent = await send_message(
        session,
        actor,
        MessageSend(contact_id=contact.id, body=body[:BODY_LIMIT], channel="whatsapp"),
        source,
    )

    delivered: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for asset in assets:
        try:
            delivered.append(await _deliver_file(session, actor, contact, asset, source))
        except (WahaError, storage.StorageError, HTTPException) as exc:
            reason = exc.detail if isinstance(exc, HTTPException) else str(exc)
            logger.warning(
                "knowledge_attachment_failed",
                organization_id=str(actor.organization_id),
                asset_id=str(asset.id),
                reason=str(reason),
            )
            failed.append({"asset_id": str(asset.id), "title": asset.title, "error": str(reason)})

    return {
        "message_id": sent["id"],
        "contact_id": str(contact.id),
        "external_id": sent.get("external_id"),
        "body": body,
        "attachments_sent": delivered,
        "attachments_failed": failed,
    }


async def _resolve_assets(
    session: AsyncSession,
    actor: ActorContext,
    contact: Contact,
    attachment_ids: list[UUID],
) -> list[KnowledgeAsset]:
    """Re-check every attachment rule at execution time.

    The preview showed what was true when the draft was built. Between then and the
    confirmation a material can be un-shared, deleted, or sent to this client by a
    colleague — so the rules are applied again here, against live rows, rather than
    trusted from the stored command.
    """
    if not attachment_ids:
        return []
    actor.require("knowledge.read")
    rows = list(
        (
            await session.execute(
                select(KnowledgeAsset).where(
                    KnowledgeAsset.organization_id == actor.organization_id,
                    KnowledgeAsset.id.in_(attachment_ids),
                )
            )
        ).scalars()
    )
    found = {asset.id: asset for asset in rows}
    already = await already_delivered(session, actor.organization_id, contact.id)

    resolved: list[KnowledgeAsset] = []
    for asset_id in attachment_ids:
        asset = found.get(asset_id)
        if asset is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Материал не найден")
        if asset.status != KnowledgeStatus.READY:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Материал «{asset.title}» ещё не обработан"
            )
        if not asset.sendable:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Материал «{asset.title}» запрещено отправлять клиентам",
            )
        if asset.id in already:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Материал «{asset.title}» уже отправляли этому клиенту",
            )
        if not storage.exists(asset.storage_key):
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Файл материала «{asset.title}» недоступен"
            )
        resolved.append(asset)
    return resolved


async def already_delivered(
    session: AsyncSession, organization_id: UUID, contact_id: UUID
) -> set[UUID]:
    rows = await session.execute(
        select(KnowledgeDelivery.asset_id).where(
            KnowledgeDelivery.organization_id == organization_id,
            KnowledgeDelivery.contact_id == contact_id,
        )
    )
    return set(rows.scalars())


async def _deliver_file(
    session: AsyncSession,
    actor: ActorContext,
    contact: Contact,
    asset: KnowledgeAsset,
    source: str,
) -> dict[str, Any]:
    """Send one file, then record it as a message and as a delivery.

    The ledger row is inserted with the unique constraint doing the deciding: two
    managers confirming drafts for the same client at the same moment both pass the
    check above, and only one of them gets the row.
    """
    _integration, config, api_key = await require_waha(session, actor.organization_id)
    payload = storage.read_bytes(asset.storage_key)
    external_id = await send_file(
        config,
        api_key,
        whatsapp_chat_id(contact),
        payload=payload,
        filename=asset.file_name,
        mimetype=asset.media_type,
    )

    lead = await _lead_for_contact(session, actor.organization_id, contact.id)
    message = Message(
        organization_id=actor.organization_id,
        channel="whatsapp",
        direction=DIRECTION_OUT,
        contact_id=contact.id,
        lead_id=lead.id if lead else None,
        # The history is a text log; naming the file is what makes the thread readable
        # months later, when the attachment itself is only in WhatsApp.
        body=f"[Файл] {asset.title} ({asset.file_name})",
        external_id=external_id or None,
    )
    session.add(message)
    try:
        await session.flush()
        session.add(
            KnowledgeDelivery(
                organization_id=actor.organization_id,
                asset_id=asset.id,
                contact_id=contact.id,
                message_id=message.id,
                external_id=external_id or None,
                sent_by_membership_id=actor.membership_id,
            )
        )
        add_audit(
            session,
            actor,
            action="knowledge.send",
            entity_type="knowledge_asset",
            entity_id=asset.id,
            old_values=None,
            new_values={
                "contact_id": str(contact.id),
                "file_name": asset.file_name,
                "external_id": external_id or None,
            },
            reason="Материал отправлен клиенту",
            source=source,
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # The file did reach the client; only the bookkeeping lost a race. Reporting
        # success here is honest, and the winning row already records the delivery.
        logger.warning(
            "knowledge_delivery_recorded_twice",
            organization_id=str(actor.organization_id),
            asset_id=str(asset.id),
            contact_id=str(contact.id),
        )
        return {"asset_id": str(asset.id), "title": asset.title, "external_id": external_id or None}
    except Exception:
        await session.rollback()
        logger.error(
            "knowledge_file_sent_but_not_recorded",
            organization_id=str(actor.organization_id),
            asset_id=str(asset.id),
            contact_id=str(contact.id),
            external_id=external_id,
        )
        raise
    return {
        "asset_id": str(asset.id),
        "title": asset.title,
        "file_name": asset.file_name,
        "external_id": external_id or None,
    }
