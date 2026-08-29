from typing import Any
from uuid import UUID

from fastapi import APIRouter

from app.api.deps import ActorDep, SessionDep
from app.modules.ai_agent.executor import confirm_and_execute
from app.modules.hitl.schemas import Decision, DecisionRequest, PendingActionOut
from app.modules.hitl.service import (
    cancel_pending_action,
    get_pending_action,
    list_pending_actions,
)

router = APIRouter(prefix="/pending-actions", tags=["hitl"])


@router.get("")
async def list_actions(
    actor: ActorDep, session: SessionDep, include_resolved: bool = False
) -> list[PendingActionOut]:
    actions = await list_pending_actions(session, actor, only_pending=not include_resolved)
    return [PendingActionOut.of(action) for action in actions]


@router.get("/{action_id}")
async def read_action(action_id: UUID, actor: ActorDep, session: SessionDep) -> PendingActionOut:
    """Re-reading a resolved action returns its stored outcome; it never re-executes."""
    return PendingActionOut.of(await get_pending_action(session, actor, action_id))


@router.post("/{action_id}/decision")
async def decide(
    action_id: UUID, payload: DecisionRequest, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    if payload.decision == Decision.CANCEL:
        action = await cancel_pending_action(session, actor, action_id, payload.expected_version)
        return {"status": "cancelled", "pending_action_id": str(action.id)}
    return await confirm_and_execute(session, actor, action_id, payload.expected_version)
