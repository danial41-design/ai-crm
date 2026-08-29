from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.modules.engine.activity import ActivityView, list_activity
from app.modules.engine.drafts import DraftView, list_pending_drafts, reject_draft, send_draft

router = APIRouter(prefix="/autopilot/drafts", tags=["autopilot"])
activity_router = APIRouter(prefix="/autopilot/activity", tags=["autopilot"])


@router.get("")
async def list_route(actor: ActorDep, session: SessionDep) -> list[DraftView]:
    return await list_pending_drafts(session, actor)


@router.post("/{draft_id}/send")
async def send_route(draft_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, str]:
    """Sends the draft's text verbatim -- there is no edit-in-place; a different
    message is a rejection plus a normal send."""
    draft = await send_draft(session, actor, draft_id)
    return {"id": str(draft.id), "status": draft.status.value}


@router.post("/{draft_id}/reject")
async def reject_route(draft_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, str]:
    draft = await reject_draft(session, actor, draft_id)
    return {"id": str(draft.id), "status": draft.status.value}


@activity_router.get("")
async def activity_route(
    actor: ActorDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ActivityView]:
    """What the autopilot actually did on each reply/touch: the exact prompt sent,
    which WhatsApp number, what strategy and which conditions were checked."""
    return await list_activity(session, actor, limit=limit)
