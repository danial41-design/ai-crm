from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, Query

from app.api.deps import ActorDep, SessionDep
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.integrations.service import authenticate_webhook
from app.modules.integrations.waha import extract_media
from app.modules.messages.schemas import DIRECTION_IN, DIRECTION_OUT, MessageSend, WahaWebhookEvent
from app.modules.messages.service import (
    delete_thread,
    list_thread,
    list_threads,
    record_inbound,
    send_message,
)

router = APIRouter(prefix="/messages", tags=["messages"])

#: Provider ingress. Authenticated by integration id plus token, never by a user session.
webhook_router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _conversation_chat_id(data: dict[str, Any]) -> str:
    """Return the other party for inbound and WhatsApp-originated outbound events."""
    if data.get("fromMe"):
        return str(data.get("to") or data.get("chatId") or "").strip()
    return str(data.get("from") or data.get("chatId") or "").strip()


@router.get("/threads")
async def threads_route(
    actor: ActorDep,
    session: SessionDep,
    channel: Annotated[str | None, Query(max_length=32)] = None,
    needs_reply: bool = False,
) -> list[dict[str, Any]]:
    return await list_threads(session, actor, channel=channel, needs_reply=needs_reply)


@router.get("/threads/{contact_id}")
async def thread_route(
    contact_id: UUID, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await list_thread(session, actor, contact_id)


@router.delete("/threads/{contact_id}")
async def delete_thread_route(contact_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, int]:
    return await delete_thread(session, actor, contact_id)


@router.post("", status_code=201)
async def send_route(
    data: MessageSend, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await send_message(session, actor, data)


@webhook_router.post("/waha/{integration_id}")
async def waha_webhook(
    integration_id: UUID,
    event: WahaWebhookEvent,
    session: SessionDep,
    x_webhook_token: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    """Ingest one inbound WhatsApp message.

    Everything in the body is untrusted: the tenant comes from the authenticated
    integration row, never from the payload. Business no-ops answer 200 so the
    provider does not retry a message the CRM has deliberately ignored.
    """
    integration = await authenticate_webhook(session, integration_id, x_webhook_token)
    if event.event not in {"message", "message.any"}:
        return {"status": "ignored"}

    data = event.payload
    from_me = bool(data.get("fromMe"))
    chat_id = _conversation_chat_id(data)
    body = str(data.get("body") or "").strip()
    media = None if body else extract_media(data)
    if not chat_id or (not body and media is None):
        return {"status": "ignored"}

    config = integration.config or {}
    membership_id = config.get("connected_by_membership_id")
    try:
        actor = await resolve_principal(
            session,
            integration.organization_id,
            UUID(str(membership_id)) if membership_id else None,
        )
    except PrincipalUnavailable as exc:
        # Surfaced in the integrations panel: inbound stops until someone reconnects.
        integration.last_error = f"Inbound blocked: {exc}"
        await session.commit()
        return {"status": "ignored"}

    identifier = data.get("id")
    if isinstance(identifier, dict):
        identifier = identifier.get("_serialized") or identifier.get("id")
    message = await record_inbound(
        session,
        actor,
        integration,
        chat_id=chat_id,
        body=body,
        external_id=str(identifier) if identifier else None,
        display_name=(
            None
            if from_me
            else str(data.get("notifyName") or data.get("pushName") or "").strip() or None
        ),
        direction=DIRECTION_OUT if from_me else DIRECTION_IN,
        media=media,
    )
    return {"status": "recorded" if message else "ignored"}
