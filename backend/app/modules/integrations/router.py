from typing import Any
from uuid import UUID

from fastapi import APIRouter, status

from app.api.deps import ActorDep, SessionDep
from app.modules.integrations.alfacrm import import_alfacrm
from app.modules.integrations.schemas import AlfaCRMImportRequest, AlfaCRMImportResult, WahaConnectRequest
from app.modules.integrations.service import (
    check_qr_session_status,
    connect_waha,
    disconnect,
    fetch_qr_code,
    list_integrations,
    logout_qr_session,
    refresh_status,
    start_qr_session,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.post("/alfacrm/import", response_model=AlfaCRMImportResult)
async def import_alfacrm_route(data: AlfaCRMImportRequest, actor: ActorDep, session: SessionDep):
    """One-time import. Credentials are held in memory only for this request."""
    return await import_alfacrm(session, actor, data)


@router.get("")
async def list_route(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    return await list_integrations(session, actor)


@router.post("/waha", status_code=status.HTTP_201_CREATED)
async def connect_waha_route(
    data: WahaConnectRequest, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    """Connect the tenant's WhatsApp channel. The webhook token is returned only here."""
    return await connect_waha(session, actor, data)


@router.post("/waha/session/start")
async def start_qr_session_route(
    actor: ActorDep, session: SessionDep, force: bool = False
) -> dict[str, Any]:
    """Start or initialize a tenant-scoped WAHA session for QR code pairing."""
    return await start_qr_session(session, actor, force_restart=force)


@router.get("/waha/session/qr")
async def get_qr_code_route(actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    """Get the live QR code image for scanning in WhatsApp mobile app."""
    return await fetch_qr_code(session, actor)


@router.get("/waha/session/status")
async def check_qr_session_status_route(actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    """Poll the tenant's WAHA session status."""
    return await check_qr_session_status(session, actor)


@router.post("/waha/session/logout")
async def logout_qr_session_route(actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    """Logout / disconnect the WhatsApp session."""
    return await logout_qr_session(session, actor)


@router.post("/{integration_id}/check")
async def check_route(
    integration_id: UUID, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await refresh_status(session, actor, integration_id)


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_route(integration_id: UUID, actor: ActorDep, session: SessionDep) -> None:
    await disconnect(session, actor, integration_id)
