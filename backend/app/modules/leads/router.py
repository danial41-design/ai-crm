from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.models import Lead
from app.modules.leads.schemas import (
    LeadAIControl,
    LeadClientCreate,
    LeadCreate,
    LeadMove,
    LeadOut,
    LeadUpdate,
    MoveResult,
)
from app.modules.leads.service import (
    create_client,
    create_lead,
    get_lead,
    get_lead_workspace,
    list_leads,
    move_lead,
    set_lead_ai_control,
    update_lead,
)

router = APIRouter(prefix="/leads", tags=["leads"])


@router.get("", response_model=list[LeadOut])
async def list_route(
    actor: ActorDep, session: SessionDep, q: str | None = Query(default=None, max_length=200)
) -> list[Lead]:
    return await list_leads(session, actor, q)


@router.post("", response_model=LeadOut, status_code=201)
async def create_route(data: LeadCreate, actor: ActorDep, session: SessionDep) -> Lead:
    return await create_lead(session, actor, data)


@router.post("/client", response_model=LeadOut, status_code=201)
async def create_client_route(
    data: LeadClientCreate, actor: ActorDep, session: SessionDep
) -> Lead:
    return await create_client(session, actor, data)


@router.get("/{lead_id}", response_model=LeadOut)
async def get_route(lead_id: UUID, actor: ActorDep, session: SessionDep) -> Lead:
    return await get_lead(session, actor, lead_id)


@router.get("/{lead_id}/workspace")
async def workspace_route(
    lead_id: UUID, actor: ActorDep, session: SessionDep
) -> dict[str, object]:
    return await get_lead_workspace(session, actor, lead_id)


@router.patch("/{lead_id}", response_model=LeadOut)
async def update_route(
    lead_id: UUID, data: LeadUpdate, actor: ActorDep, session: SessionDep
) -> Lead:
    return await update_lead(session, actor, lead_id, data)


@router.post("/{lead_id}/ai-control", response_model=LeadOut)
async def ai_control_route(
    lead_id: UUID, data: LeadAIControl, actor: ActorDep, session: SessionDep
) -> Lead:
    return await set_lead_ai_control(session, actor, lead_id, data)


@router.post("/{lead_id}/move", response_model=MoveResult)
async def move_route(
    lead_id: UUID, data: LeadMove, actor: ActorDep, session: SessionDep
) -> MoveResult:
    lead, old_pipeline, old_stage, audit_id = await move_lead(session, actor, lead_id, data)
    return MoveResult(
        lead=lead, old_pipeline_id=old_pipeline, old_stage_id=old_stage, audit_id=audit_id
    )
