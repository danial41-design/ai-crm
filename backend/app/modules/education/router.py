from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.modules.education.schemas import EducationResource
from app.modules.education.service import list_resources, resource_summary

router = APIRouter(prefix="/education", tags=["education"])


@router.get("/summary")
async def summary_route(actor: ActorDep, session: SessionDep):
    return await resource_summary(session, actor)


@router.get("/resources/{entity_type}")
async def resources_route(
    entity_type: EducationResource,
    actor: ActorDep,
    session: SessionDep,
    branch_id: str | None = None,
    query: str = "",
    limit: int = Query(default=500, ge=1, le=2000),
):
    return await list_resources(
        session, actor, entity_type, branch_id=branch_id, query=query, limit=limit
    )
