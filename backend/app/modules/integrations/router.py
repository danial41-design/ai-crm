from typing import Any
from uuid import UUID

from fastapi import APIRouter, status

from app.api.deps import ActorDep, SessionDep
from app.modules.integrations.alfacrm import (
    latest_alfacrm_import,
    list_alfacrm_branches,
    start_alfacrm_import,
)
from app.modules.integrations.schemas import (
    AlfaCRMImportJobOut,
    AlfaCRMImportRequest,
    InstagramConnectRequest,
    WahaConnectRequest,
)
from app.modules.integrations.service import (
    check_qr_session_status,
    connect_instagram,
    connect_waha,
    disconnect,
    fetch_qr_code,
    list_integrations,
    logout_qr_session,
    refresh_status,
    start_qr_session,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.post(
    "/alfacrm/import", response_model=AlfaCRMImportJobOut, status_code=status.HTTP_202_ACCEPTED
)
async def import_alfacrm_route(data: AlfaCRMImportRequest, actor: ActorDep, session: SessionDep):
    """Start a background import; navigation cannot cancel the worker task."""
    return await start_alfacrm_import(session, actor, data)


@router.get("/alfacrm/import/latest", response_model=AlfaCRMImportJobOut | None)
async def latest_alfacrm_import_route(actor: ActorDep, session: SessionDep):
    return await latest_alfacrm_import(session, actor)


@router.get("/alfacrm/branches")
async def alfacrm_branches_route(actor: ActorDep, session: SessionDep) -> list[dict[str, str]]:
    return await list_alfacrm_branches(session, actor)


@router.get("")
async def list_route(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    return await list_integrations(session, actor)


@router.post("/waha", status_code=status.HTTP_201_CREATED)
async def connect_waha_route(
    data: WahaConnectRequest, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    """Connect the tenant's WhatsApp channel. The webhook token is returned only here."""
    return await connect_waha(session, actor, data)


@router.post("/instagram", status_code=status.HTTP_201_CREATED)
async def connect_instagram_route(
    data: InstagramConnectRequest, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    """Connect an Instagram Professional account for inbound-first messaging."""
    return await connect_instagram(session, actor, data)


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
