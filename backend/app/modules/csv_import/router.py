from typing import Any
from uuid import UUID

from fastapi import APIRouter

from app.api.deps import ActorDep, SessionDep
from app.modules.csv_import.schemas import ImportPreviewRequest
from app.modules.csv_import.service import apply_preview, create_preview
from app.modules.hitl.schemas import ApplyRequest

router = APIRouter(prefix="/csv-import", tags=["csv-import"])


@router.post("/preview")
async def preview(
    data: ImportPreviewRequest, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await create_preview(session, actor, data)


@router.post("/{pending_action_id}/apply")
async def apply(
    pending_action_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    payload: ApplyRequest | None = None,
) -> dict[str, Any]:
    """Atomically apply a previewed import. Cancel or expiry creates zero CRM objects."""
    return await apply_preview(
        session, actor, pending_action_id, payload.expected_version if payload else None
    )
