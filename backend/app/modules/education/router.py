from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.deps import ActorDep, SessionDep
from app.modules.education.schemas import (
    EducationResource,
    EducationResourceCreate,
    EducationResourceUpdate,
)
from app.modules.education.service import (
    create_resource,
    delete_resource,
    list_resources,
    resource_summary,
    update_resource,
)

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


@router.post("/resources/{entity_type}", status_code=status.HTTP_201_CREATED)
async def create_resource_route(
    entity_type: EducationResource,
    data: EducationResourceCreate,
    actor: ActorDep,
    session: SessionDep,
):
    return await create_resource(session, actor, entity_type, data)


@router.put("/resources/{entity_type}/{record_id}")
async def update_resource_route(
    entity_type: EducationResource,
    record_id: UUID,
    data: EducationResourceUpdate,
    actor: ActorDep,
    session: SessionDep,
):
    return await update_resource(session, actor, entity_type, record_id, data)


@router.delete(
    "/resources/{entity_type}/{record_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_resource_route(
    entity_type: EducationResource,
    record_id: UUID,
    actor: ActorDep,
    session: SessionDep,
) -> None:
    await delete_resource(session, actor, entity_type, record_id)
