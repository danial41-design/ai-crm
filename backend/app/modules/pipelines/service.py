from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.context import ActorContext
from app.models import Deal, Lead, Pipeline, PipelineStage, PipelineTransition
from app.modules.entities.service import serialize
from app.modules.pipelines.defaults import default_stage_presets
from app.modules.pipelines.schemas import PipelineCreate, StageCreate, TransitionCreate
from app.modules.pipelines.stage_config import (
    SETTINGS_KEY,
    parse_stage_config,
    unknown_target_stages,
)
from app.shared.audit import add_audit


def _check_stage_targets(settings: dict[str, object] | None, stage_names: set[str]) -> None:
    """Reject an agent configuration that routes to a stage the pipeline lacks.

    The stage schema validates everything it can see on its own. A ``target_stage``
    is the exception: only the caller knows which stages the pipeline actually has,
    and a dangling route would silently strand every lead that hits it.
    """
    block = (settings or {}).get(SETTINGS_KEY)
    if not isinstance(block, dict):
        return
    missing = unknown_target_stages(parse_stage_config(block), stage_names)
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Agent configuration routes to unknown stages: {', '.join(missing)}",
        )


#: Stage types that never route forward: a won or lost card has nowhere further to go.
TERMINAL_STAGE_TYPES = frozenset({"WON", "LOST"})


def default_fsm_transitions(
    actor: ActorContext, pipeline_id: UUID, stages: list[PipelineStage]
) -> list[PipelineTransition]:
    """Give a freshly created pipeline a usable FSM.

    Without transitions every ``move_lead`` is denied, so a pipeline built by AI
    onboarding or CSV import would be unusable the moment it exists. The default is
    deliberately conservative: step forward, step back, or close from any open
    stage. Closed stages have no outgoing edges.
    """
    open_stages = [stage for stage in stages if stage.type not in TERMINAL_STAGE_TYPES]
    terminal_stages = [stage for stage in stages if stage.type in TERMINAL_STAGE_TYPES]
    pairs: list[tuple[UUID, UUID]] = []

    for index, stage in enumerate(open_stages):
        if index + 1 < len(open_stages):
            pairs.append((stage.id, open_stages[index + 1].id))
        if index > 0:
            pairs.append((stage.id, open_stages[index - 1].id))
        for terminal in terminal_stages:
            pairs.append((stage.id, terminal.id))

    seen: set[tuple[UUID, UUID]] = set()
    transitions = []
    for source_id, target_id in pairs:
        if source_id == target_id or (source_id, target_id) in seen:
            continue
        seen.add((source_id, target_id))
        transitions.append(
            PipelineTransition(
                organization_id=actor.organization_id,
                pipeline_id=pipeline_id,
                source_stage_id=source_id,
                target_stage_id=target_id,
                enabled=True,
                conditions={},
            )
        )
    return transitions


async def list_pipelines(session: AsyncSession, actor: ActorContext) -> list[Pipeline]:
    actor.require("pipelines.read")
    stmt = (
        select(Pipeline)
        .where(Pipeline.organization_id == actor.organization_id)
        .options(selectinload(Pipeline.stages))
        .order_by(Pipeline.name)
    )
    return list((await session.execute(stmt)).scalars().unique())


async def _get_pipeline(session: AsyncSession, actor: ActorContext, pipeline_id: UUID) -> Pipeline:
    stmt = (
        select(Pipeline)
        .where(Pipeline.id == pipeline_id, Pipeline.organization_id == actor.organization_id)
        .options(selectinload(Pipeline.stages))
    )
    pipeline = (await session.execute(stmt)).scalar_one_or_none()
    if not pipeline:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pipeline not found")
    return pipeline


async def get_pipeline(session: AsyncSession, actor: ActorContext, pipeline_id: UUID) -> Pipeline:
    actor.require("pipelines.read")
    return await _get_pipeline(session, actor, pipeline_id)


async def create_pipeline(
    session: AsyncSession, actor: ActorContext, data: PipelineCreate, source: str = "USER"
) -> Pipeline:
    actor.require("pipelines.create")
    if data.use_default_stages:
        if data.stages or data.entity_type != "lead":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Default stages require a lead pipeline without explicit stages",
            )
        data = data.model_copy(
            update={
                "stages": [
                    StageCreate(
                        name=preset["name"],
                        position=position,
                        probability=preset["probability"],
                        type=preset["type"],
                        settings={SETTINGS_KEY: preset["ai"]},
                    )
                    for position, preset in enumerate(default_stage_presets())
                ]
            }
        )
    if len({stage.position for stage in data.stages}) != len(data.stages):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Stage positions must be unique")
    stage_names = {stage.name for stage in data.stages}
    for stage in data.stages:
        _check_stage_targets(stage.settings, stage_names)
    pipeline = Pipeline(
        organization_id=actor.organization_id,
        name=data.name,
        description=data.description,
        entity_type=data.entity_type,
        settings=data.settings,
    )
    session.add(pipeline)
    await session.flush()
    if bool((data.settings or {}).get("is_default")):
        others = list(
            (
                await session.execute(
                    select(Pipeline).where(
                        Pipeline.organization_id == actor.organization_id,
                        Pipeline.entity_type == data.entity_type,
                        Pipeline.id != pipeline.id,
                    )
                )
            ).scalars()
        )
        for other in others:
            other.settings = {**(other.settings or {}), "is_default": False}
    created_stages = [
        PipelineStage(
            organization_id=actor.organization_id, pipeline_id=pipeline.id, **stage.model_dump()
        )
        for stage in data.stages
    ]
    session.add_all(created_stages)
    if data.use_default_stages:
        await session.flush()
        session.add_all(default_fsm_transitions(actor, pipeline.id, created_stages))
    add_audit(
        session,
        actor,
        action="pipeline.create",
        entity_type="pipeline",
        entity_id=pipeline.id,
        old_values=None,
        new_values=data.model_dump(mode="json"),
        reason="Created pipeline",
        source=source,
    )
    await session.commit()
    return await _get_pipeline(session, actor, pipeline.id)


async def create_stage(
    session: AsyncSession,
    actor: ActorContext,
    pipeline_id: UUID,
    data: StageCreate,
    source: str = "USER",
) -> PipelineStage:
    actor.require("pipelines.update")
    pipeline = await _get_pipeline(session, actor, pipeline_id)
    _check_stage_targets(data.settings, {item.name for item in pipeline.stages} | {data.name})
    stage = PipelineStage(
        organization_id=actor.organization_id, pipeline_id=pipeline.id, **data.model_dump()
    )
    session.add(stage)
    await session.flush()
    add_audit(
        session,
        actor,
        action="stage.create",
        entity_type="pipeline_stage",
        entity_id=stage.id,
        old_values=None,
        new_values=data.model_dump(mode="json"),
        reason="Created stage",
        source=source,
    )
    await session.commit()
    await session.refresh(stage)
    return stage


async def list_transitions(
    session: AsyncSession, actor: ActorContext, pipeline_id: UUID
) -> list[PipelineTransition]:
    actor.require("pipelines.read")
    await get_pipeline(session, actor, pipeline_id)
    return list(
        (
            await session.execute(
                select(PipelineTransition)
                .where(
                    PipelineTransition.organization_id == actor.tenant.organization_id,
                    PipelineTransition.pipeline_id == pipeline_id,
                )
                .order_by(PipelineTransition.source_stage_id, PipelineTransition.target_stage_id)
            )
        ).scalars()
    )


async def create_transition(
    session: AsyncSession,
    actor: ActorContext,
    pipeline_id: UUID,
    data: TransitionCreate,
    source: str = "USER",
) -> PipelineTransition:
    actor.require("pipelines.update")
    source_pipeline = await _get_pipeline(session, actor, pipeline_id)
    source_stage = (
        await session.execute(
            select(PipelineStage).where(
                PipelineStage.id == data.source_stage_id,
                PipelineStage.organization_id == actor.tenant.organization_id,
                PipelineStage.pipeline_id == pipeline_id,
            )
        )
    ).scalar_one_or_none()
    target_stage = (
        await session.execute(
            select(PipelineStage).where(
                PipelineStage.id == data.target_stage_id,
                PipelineStage.organization_id == actor.tenant.organization_id,
            )
        )
    ).scalar_one_or_none()
    if source_stage is None or target_stage is None or source_stage.id == target_stage.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid transition stages")
    target_pipeline = (
        await session.execute(
            select(Pipeline).where(
                Pipeline.id == target_stage.pipeline_id,
                Pipeline.organization_id == actor.tenant.organization_id,
                Pipeline.entity_type == source_pipeline.entity_type,
            )
        )
    ).scalar_one_or_none()
    if target_pipeline is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Transition target pipeline has a different entity type",
        )
    duplicate = (
        await session.execute(
            select(PipelineTransition.id).where(
                PipelineTransition.source_stage_id == data.source_stage_id,
                PipelineTransition.target_stage_id == data.target_stage_id,
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Transition already exists")
    transition = PipelineTransition(
        organization_id=actor.tenant.organization_id,
        pipeline_id=pipeline_id,
        source_stage_id=data.source_stage_id,
        target_stage_id=data.target_stage_id,
        enabled=data.enabled,
        conditions={},
    )
    session.add(transition)
    await session.flush()
    add_audit(
        session,
        actor,
        action="pipeline_transition.create",
        entity_type="pipeline_transition",
        entity_id=transition.id,
        old_values=None,
        new_values=data.model_dump(mode="json"),
        reason="Created pipeline transition",
        source=source,
    )
    await session.commit()
    await session.refresh(transition)
    return transition


async def update_transition(
    session: AsyncSession,
    actor: ActorContext,
    pipeline_id: UUID,
    transition_id: UUID,
    *,
    enabled: bool,
    source: str = "USER",
) -> PipelineTransition:
    actor.require("pipelines.update")
    transition = (
        await session.execute(
            select(PipelineTransition).where(
                PipelineTransition.id == transition_id,
                PipelineTransition.pipeline_id == pipeline_id,
                PipelineTransition.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if transition is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transition not found")
    old_enabled = transition.enabled
    transition.enabled = enabled
    add_audit(
        session,
        actor,
        action="pipeline_transition.update",
        entity_type="pipeline_transition",
        entity_id=transition.id,
        old_values={"enabled": old_enabled},
        new_values={"enabled": enabled},
        reason="Updated FSM transition",
        source=source,
    )
    await session.commit()
    await session.refresh(transition)
    return transition


async def update_pipeline(
    session: AsyncSession,
    actor: ActorContext,
    pipeline_id: UUID,
    *,
    values: dict[str, object],
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    actor.require("pipelines.update")
    pipeline = await _get_pipeline(session, actor, pipeline_id)
    if not values or set(values) - {"name", "description", "settings"}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unsafe update fields")
    old = {field: getattr(pipeline, field) for field in values}
    next_settings = values.get("settings")
    if isinstance(next_settings, dict) and bool(next_settings.get("is_default")):
        others = list(
            (
                await session.execute(
                    select(Pipeline).where(
                        Pipeline.organization_id == actor.organization_id,
                        Pipeline.entity_type == pipeline.entity_type,
                        Pipeline.id != pipeline.id,
                    )
                )
            ).scalars()
        )
        for other in others:
            other.settings = {**(other.settings or {}), "is_default": False}
    for field, value in values.items():
        setattr(pipeline, field, value)
    add_audit(
        session,
        actor,
        action="pipeline.update",
        entity_type="pipeline",
        entity_id=pipeline.id,
        old_values=old,
        new_values=values,
        reason=reason,
        source=source,
    )
    await session.commit()
    await session.refresh(pipeline)
    return serialize(pipeline)


async def update_stage(
    session: AsyncSession,
    actor: ActorContext,
    stage_id: UUID,
    *,
    values: dict[str, object],
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    actor.require("pipelines.update")
    stage = (
        await session.execute(
            select(PipelineStage).where(
                PipelineStage.id == stage_id,
                PipelineStage.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if stage is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stage not found")
    if not values or set(values) - {"name", "position", "probability", "type", "settings"}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unsafe update fields")
    next_settings = values.get("settings")
    if isinstance(next_settings, dict):
        siblings = await _get_pipeline(session, actor, stage.pipeline_id)
        names = {item.name for item in siblings.stages}
        names.discard(stage.name)
        names.add(str(values.get("name") or stage.name))
        _check_stage_targets(next_settings, names)
    old = {field: getattr(stage, field) for field in values}
    for field, value in values.items():
        setattr(stage, field, value)
    add_audit(
        session,
        actor,
        action="stage.update",
        entity_type="pipeline_stage",
        entity_id=stage.id,
        old_values=old,
        new_values=values,
        reason=reason,
        source=source,
    )
    await session.commit()
    await session.refresh(stage)
    return serialize(stage)


async def _delete_pipeline_object(
    session: AsyncSession,
    actor: ActorContext,
    object_id: UUID,
    *,
    stage: bool,
    reason: str,
    source: str,
) -> dict[str, object]:
    actor.require("pipelines.delete_stage" if stage else "pipelines.delete")
    model = PipelineStage if stage else Pipeline
    row = (
        await session.execute(
            select(model).where(
                model.id == object_id,
                model.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Stage not found" if stage else "Pipeline not found"
        )
    lead_field = Lead.stage_id if stage else Lead.pipeline_id
    deal_field = Deal.stage_id if stage else Deal.pipeline_id
    lead_ids = list(
        (
            await session.execute(
                select(Lead.id).where(
                    Lead.organization_id == actor.organization_id, lead_field == object_id
                )
            )
        ).scalars()
    )
    deal_ids = list(
        (
            await session.execute(
                select(Deal.id).where(
                    Deal.organization_id == actor.organization_id, deal_field == object_id
                )
            )
        ).scalars()
    )
    if lead_ids or deal_ids:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot delete: {len(lead_ids)} leads and {len(deal_ids)} deals must be moved first",
        )
    kind = "stage" if stage else "pipeline"
    add_audit(
        session,
        actor,
        action=f"{kind}.delete",
        entity_type=kind,
        entity_id=object_id,
        old_values=serialize(row),
        new_values=None,
        reason=reason,
        source=source,
    )
    await session.delete(row)
    await session.commit()
    return {"id": str(object_id), "deleted": True}


async def delete_pipeline(
    session: AsyncSession,
    actor: ActorContext,
    pipeline_id: UUID,
    *,
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    return await _delete_pipeline_object(
        session, actor, pipeline_id, stage=False, reason=reason, source=source
    )


async def delete_stage(
    session: AsyncSession, actor: ActorContext, stage_id: UUID, *, reason: str, source: str = "USER"
) -> dict[str, object]:
    return await _delete_pipeline_object(
        session, actor, stage_id, stage=True, reason=reason, source=source
    )
