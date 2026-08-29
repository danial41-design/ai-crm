from typing import Any
from uuid import UUID

from fastapi import APIRouter

from app.api.deps import ActorDep, SessionDep
from app.modules.automations.service import list_executions

router = APIRouter(prefix="/automations", tags=["automations"])


@router.get("/executions")
async def executions(
    actor: ActorDep,
    session: SessionDep,
    automation_id: UUID | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Execution history, including skipped and failed runs with their reason."""
    return [
        {
            "id": str(row.id),
            "automation_id": str(row.automation_id),
            "trigger_event": row.trigger_event,
            "state": row.state.value,
            "scheduled_at": row.scheduled_at.isoformat(),
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
            "attempts": row.attempts,
            "action_results": row.action_results,
            "error": (
                {"code": row.error_code, "message": row.error_message}
                if row.error_code
                else None
            ),
        }
        for row in await list_executions(session, actor, automation_id, min(limit, 200))
    ]
