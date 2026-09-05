from uuid import UUID

from fastapi import APIRouter, Body

from app.api.deps import ActorDep, SessionDep
from app.models import Pipeline, PipelineStage, PipelineTransition
from app.modules.pipelines.defaults import default_stage_presets
from app.modules.pipelines.schemas import (
    PipelineCreate,
    PipelineOut,
    PipelineUpdate,
    StageCreate,
    StageOut,
    StageUpdate,
    TransitionCreate,
    TransitionOut,
    TransitionUpdate,
)
from app.modules.pipelines.service import (
    create_pipeline,
    create_stage,
    create_transition,
    delete_pipeline,
    delete_stage,
    get_pipeline,
    list_pipelines,
    list_transitions,
    update_pipeline,
    update_stage,
    update_transition,
)
from app.modules.pipelines.stage_config import vocabulary

router = APIRouter(prefix="/pipelines", tags=["pipelines"])


@router.get("/agent-config/vocabulary")
async def agent_config_vocabulary(actor: ActorDep) -> dict[str, object]:
    """The allowed stage-agent vocabulary, for the stage editor and the AI architect."""
    actor.require("pipelines.read")
    return {**vocabulary(), "stage_presets": default_stage_presets()}


@router.get("", response_model=list[PipelineOut])
async def list_route(actor: ActorDep, session: SessionDep) -> list[Pipeline]:
    return await list_pipelines(session, actor)


@router.post("", response_model=PipelineOut, status_code=201)
async def create_route(data: PipelineCreate, actor: ActorDep, session: SessionDep) -> Pipeline:
    return await create_pipeline(session, actor, data)


@router.get("/{pipeline_id}", response_model=PipelineOut)
async def get_route(pipeline_id: UUID, actor: ActorDep, session: SessionDep) -> Pipeline:
    return await get_pipeline(session, actor, pipeline_id)


@router.patch("/{pipeline_id}")
async def update_route(
    pipeline_id: UUID, data: PipelineUpdate, actor: ActorDep, session: SessionDep
) -> dict[str, object]:
    values = data.model_dump(exclude_unset=True, exclude={"reason"})
    return await update_pipeline(session, actor, pipeline_id, values=values, reason=data.reason)


@router.delete("/{pipeline_id}")
async def delete_route(
    pipeline_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    reason: str = Body(embed=True, min_length=3, max_length=1000),
) -> dict[str, object]:
    return await delete_pipeline(session, actor, pipeline_id, reason=reason)


@router.post("/{pipeline_id}/stages", response_model=StageOut, status_code=201)
async def create_stage_route(
    pipeline_id: UUID, data: StageCreate, actor: ActorDep, session: SessionDep
) -> PipelineStage:
    return await create_stage(session, actor, pipeline_id, data)


@router.patch("/stages/{stage_id}")
async def update_stage_route(
    stage_id: UUID, data: StageUpdate, actor: ActorDep, session: SessionDep
) -> dict[str, object]:
    values = data.model_dump(exclude_unset=True, exclude={"reason"})
    return await update_stage(session, actor, stage_id, values=values, reason=data.reason)


@router.delete("/stages/{stage_id}")
async def delete_stage_route(
    stage_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    reason: str = Body(embed=True, min_length=3, max_length=1000),
) -> dict[str, object]:
    return await delete_stage(session, actor, stage_id, reason=reason)


@router.get("/{pipeline_id}/transitions", response_model=list[TransitionOut])
async def list_transitions_route(
    pipeline_id: UUID, actor: ActorDep, session: SessionDep
) -> list[PipelineTransition]:
    return await list_transitions(session, actor, pipeline_id)


@router.post("/{pipeline_id}/transitions", response_model=TransitionOut, status_code=201)
async def create_transition_route(
    pipeline_id: UUID,
    data: TransitionCreate,
    actor: ActorDep,
    session: SessionDep,
) -> PipelineTransition:
    return await create_transition(session, actor, pipeline_id, data)


@router.patch("/{pipeline_id}/transitions/{transition_id}", response_model=TransitionOut)
async def update_transition_route(
    pipeline_id: UUID,
    transition_id: UUID,
    data: TransitionUpdate,
    actor: ActorDep,
    session: SessionDep,
) -> PipelineTransition:
    return await update_transition(session, actor, pipeline_id, transition_id, enabled=data.enabled)
