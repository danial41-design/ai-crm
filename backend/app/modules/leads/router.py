from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import ActorDep, SessionDep
from app.models import Lead
from app.modules.leads.schemas import (
    LeadAIControl,
    LeadAttentionControl,
    LeadClientCreate,
    LeadCreate,
    FirstTouchPreview,
    LeadMove,
    LeadOut,
    LeadTouchEventOut,
    LeadTouchOut,
    LeadTouchSchedule,
    LeadUpdate,
    MoveResult,
)
from app.modules.leads.service import (
    clear_lead_attention,
    enqueue_lead_touch,
    create_client,
    get_first_touch_preview,
    create_lead,
    delete_lead,
    get_lead,
    get_lead_touch_plan,
    get_lead_workspace,
    list_lead_touch_events,
    list_leads,
    prioritize_lead_touch,
    move_lead,
    set_lead_ai_control,
    set_lead_touch_schedule,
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


@router.get("/first-touch-preview", response_model=FirstTouchPreview)
async def first_touch_preview_route(
    stage_id: UUID, actor: ActorDep, session: SessionDep
) -> dict[str, object]:
    return await get_first_touch_preview(session, actor, stage_id)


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


@router.delete("/{lead_id}")
async def delete_route(lead_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, object]:
    return await delete_lead(session, actor, lead_id, reason="Deleted from client card")


@router.post("/{lead_id}/ai-control", response_model=LeadOut)
async def ai_control_route(
    lead_id: UUID, data: LeadAIControl, actor: ActorDep, session: SessionDep
) -> Lead:
    return await set_lead_ai_control(session, actor, lead_id, data)


@router.get("/{lead_id}/touch-plan", response_model=LeadTouchOut)
async def touch_plan_route(lead_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, object]:
    return await get_lead_touch_plan(session, actor, lead_id)


@router.put("/{lead_id}/touch-plan", response_model=LeadTouchOut)
async def set_touch_plan_route(
    lead_id: UUID, data: LeadTouchSchedule, actor: ActorDep, session: SessionDep
) -> dict[str, object]:
    return await set_lead_touch_schedule(session, actor, lead_id, data.scheduled_for)


@router.post("/{lead_id}/touch-now", response_model=LeadTouchOut)
async def touch_now_route(lead_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, object]:
    return await prioritize_lead_touch(session, actor, lead_id)


@router.post("/{lead_id}/touch-queue", response_model=LeadTouchOut)
async def touch_queue_route(lead_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, object]:
    return await enqueue_lead_touch(session, actor, lead_id)


@router.get("/{lead_id}/touch-events", response_model=list[LeadTouchEventOut])
async def touch_events_route(lead_id: UUID, actor: ActorDep, session: SessionDep) -> list[object]:
    return await list_lead_touch_events(session, actor, lead_id)


@router.post("/{lead_id}/attention", response_model=LeadTouchOut)
async def clear_attention_route(
    lead_id: UUID, data: LeadAttentionControl, actor: ActorDep, session: SessionDep
) -> dict[str, object]:
    if not data.clear:
        return await get_lead_touch_plan(session, actor, lead_id)
    return await clear_lead_attention(session, actor, lead_id)


@router.post("/{lead_id}/move", response_model=MoveResult)
async def move_route(
    lead_id: UUID, data: LeadMove, actor: ActorDep, session: SessionDep
) -> MoveResult:
    lead, old_pipeline, old_stage, audit_id = await move_lead(session, actor, lead_id, data)
    return MoveResult(
        lead=lead, old_pipeline_id=old_pipeline, old_stage_id=old_stage, audit_id=audit_id
    )
