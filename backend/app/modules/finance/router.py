from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from app.api.deps import ActorDep, SessionDep
from app.modules.finance.schemas import FinanceKind, FinanceRecordPatch, FinanceRecordWrite
from app.modules.finance.service import (
    create_record,
    delete_record,
    list_records,
    summary,
    update_record,
)

router = APIRouter(prefix="/finance", tags=["finance"])


@router.get("/summary")
async def summary_route(actor: ActorDep, session: SessionDep, branch_id: str | None = None):
    return await summary(session, actor, branch_id)


@router.get("/records")
async def list_route(
    actor: ActorDep,
    session: SessionDep,
    kind: FinanceKind = "PAYMENT",
    branch_id: str | None = None,
    query: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    return await list_records(
        session,
        actor,
        kind=kind,
        branch_id=branch_id,
        query=query,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@router.post("/records", status_code=status.HTTP_201_CREATED)
async def create_route(data: FinanceRecordWrite, actor: ActorDep, session: SessionDep):
    return await create_record(session, actor, data)


@router.put("/records/{record_id}")
async def update_route(
    record_id: UUID, data: FinanceRecordPatch, actor: ActorDep, session: SessionDep
):
    return await update_record(session, actor, record_id, data)


@router.delete("/records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route(record_id: UUID, actor: ActorDep, session: SessionDep) -> Response:
    await delete_record(session, actor, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
