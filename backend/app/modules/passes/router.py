from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from app.api.deps import ActorDep, SessionDep
from app.modules.passes.schemas import PassAdjustment, PassKind, PassRecordPatch, PassRecordWrite
from app.modules.passes.service import (
    adjust_record,
    create_record,
    delete_record,
    list_records,
    summary,
    update_record,
)

router = APIRouter(prefix="/passes", tags=["passes"])

@router.get("/summary")
async def summary_route(actor: ActorDep, session: SessionDep, branch_id: str | None = None): return await summary(session, actor, branch_id)

@router.get("/records")
async def list_route(actor: ActorDep, session: SessionDep, kind: PassKind = "SUBSCRIPTION", branch_id: str | None = None, query: str = "", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100)):
    return await list_records(session, actor, kind=kind, branch_id=branch_id, query=query, page=page, page_size=page_size)

@router.post("/records", status_code=status.HTTP_201_CREATED)
async def create_route(data: PassRecordWrite, actor: ActorDep, session: SessionDep): return await create_record(session, actor, data)

@router.put("/records/{record_id}")
async def update_route(record_id: UUID, data: PassRecordPatch, actor: ActorDep, session: SessionDep): return await update_record(session, actor, record_id, data)

@router.post("/records/{record_id}/adjust")
async def adjust_route(record_id: UUID, data: PassAdjustment, actor: ActorDep, session: SessionDep): return await adjust_record(session, actor, record_id, data)

@router.delete("/records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route(record_id: UUID, actor: ActorDep, session: SessionDep):
    await delete_record(session, actor, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
