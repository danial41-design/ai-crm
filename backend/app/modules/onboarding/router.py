from typing import Any
from uuid import UUID

from fastapi import APIRouter

from app.api.deps import ActorDep, SessionDep
from app.modules.hitl.schemas import ApplyRequest
from app.modules.onboarding.schemas import PreviewRequest
from app.modules.onboarding.service import apply_preview, create_preview

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.post("/preview")
async def preview(data: PreviewRequest, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    return await create_preview(session, actor, data.description)


@router.post("/{pending_action_id}/apply")
async def apply(
    pending_action_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    payload: ApplyRequest | None = None,
) -> dict[str, Any]:
    """Atomically apply a previewed blueprint. Cancel or expiry creates zero CRM objects."""
    return await apply_preview(
        session, actor, pending_action_id, payload.expected_version if payload else None
    )
