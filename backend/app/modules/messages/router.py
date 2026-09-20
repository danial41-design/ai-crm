from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status

from app.api.deps import ActorDep, SessionDep
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.integrations.service import (
    authenticate_webhook,
    load_instagram_webhook,
    verify_instagram_challenge,
    verify_instagram_signature,
)
from app.modules.integrations.waha import extract_media
from app.modules.messages.schemas import DIRECTION_IN, DIRECTION_OUT, MessageSend, WahaWebhookEvent
from app.modules.messages.service import (
    delete_thread,
    list_thread,
    list_threads,
    record_inbound,
    record_instagram_inbound,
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
async def delete_thread_route(
    contact_id: UUID, actor: ActorDep, session: SessionDep
) -> dict[str, int]:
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


@webhook_router.get("/instagram/{integration_id}")
async def instagram_webhook_challenge(
    integration_id: UUID,
    session: SessionDep,
    hub_mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    hub_verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    hub_challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> Response:
    """Complete Meta's one-time webhook ownership challenge."""
    integration = await load_instagram_webhook(session, integration_id)
    if (
        hub_mode != "subscribe"
        or not hub_challenge
        or not verify_instagram_challenge(integration, hub_verify_token)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook")
    return Response(content=hub_challenge, media_type="text/plain")


@webhook_router.post("/instagram/{integration_id}")
async def instagram_webhook(
    integration_id: UUID,
    request: Request,
    session: SessionDep,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    """Ingest signed Instagram DM events for one tenant-owned account."""
    integration = await load_instagram_webhook(session, integration_id)
    raw = await request.body()
    try:
        signature_ok = verify_instagram_signature(integration, raw, x_hub_signature_256)
    except HTTPException:
        signature_ok = False
    if not signature_ok:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown webhook")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid JSON") from None
    if not isinstance(payload, dict) or payload.get("object") != "instagram":
        return {"status": "ignored"}

    config = integration.config or {}
    account_id = str(config.get("account_id") or "")
    membership_id = config.get("connected_by_membership_id")
    try:
        actor = await resolve_principal(
            session,
            integration.organization_id,
            UUID(str(membership_id)) if membership_id else None,
        )
    except PrincipalUnavailable as exc:
        integration.last_error = f"Instagram inbound blocked: {exc}"
        await session.commit()
        return {"status": "ignored"}

    recorded = False
    entries = payload.get("entry")
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or str(entry.get("id") or "") != account_id:
            continue
        events = entry.get("messaging")
        for event in events if isinstance(events, list) else []:
            if not isinstance(event, dict):
                continue
            sender = event.get("sender")
            message = event.get("message")
            if not isinstance(sender, dict) or not isinstance(message, dict):
                continue
            if message.get("is_echo"):
                continue
            sender_id = str(sender.get("id") or "").strip()
            body = str(message.get("text") or "").strip()
            external_id = str(message.get("mid") or "").strip() or None
            stored = await record_instagram_inbound(
                session,
                actor,
                integration,
                sender_id=sender_id,
                body=body,
                external_id=external_id,
            )
            recorded = recorded or stored is not None
    return {"status": "recorded" if recorded else "ignored"}
