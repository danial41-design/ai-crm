from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext, RecordScope
from app.models import Deal, Pipeline, PipelineStage, PipelineTransition
from app.modules.entities.service import serialize
from app.modules.outbox.service import emit
from app.shared.audit import add_audit


async def move_deal(
    session: AsyncSession,
    actor: ActorContext,
    deal_id: UUID,
    *,
    target_pipeline_id: UUID,
    target_stage_id: UUID,
    reason: str,
    expected_version: int | None = None,
    source: str = "USER",
) -> dict[str, object]:
    actor.require("deals.move")
    stmt = select(Deal).where(
        Deal.id == deal_id,
        Deal.organization_id == actor.tenant.organization_id,
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Deal.responsible_membership_id == actor.membership_id)
    deal = (await session.execute(stmt.with_for_update())).scalar_one_or_none()
    if deal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Deal not found")
    if expected_version is not None and deal.version != expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "Deal changed; request a new preview")
    stage = (
        await session.execute(
            select(PipelineStage)
            .join(Pipeline, Pipeline.id == PipelineStage.pipeline_id)
            .where(
                PipelineStage.id == target_stage_id,
                PipelineStage.pipeline_id == target_pipeline_id,
                PipelineStage.organization_id == actor.tenant.organization_id,
                Pipeline.organization_id == actor.tenant.organization_id,
                Pipeline.entity_type == "deal",
            )
        )
    ).scalar_one_or_none()
    if stage is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid deal stage")
    if deal.stage_id is not None:
        transition = (
            await session.execute(
                select(PipelineTransition.id).where(
                    PipelineTransition.organization_id == actor.tenant.organization_id,
                    PipelineTransition.pipeline_id == deal.pipeline_id,
                    PipelineTransition.source_stage_id == deal.stage_id,
                    PipelineTransition.target_stage_id == target_stage_id,
                    PipelineTransition.enabled.is_(True),
                )
            )
        ).scalar_one_or_none()
        if transition is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "FSM_TRANSITION_DENIED")
    old_values = {"pipeline_id": str(deal.pipeline_id), "stage_id": str(deal.stage_id)}
    deal.pipeline_id = target_pipeline_id
    deal.stage_id = target_stage_id
    deal.version += 1
    audit = add_audit(
        session,
        actor,
        action="deal.move",
        entity_type="deal",
        entity_id=deal.id,
        old_values=old_values,
        new_values={
            "pipeline_id": str(target_pipeline_id),
            "stage_id": str(target_stage_id),
        },
        reason=reason,
        source=source,
    )
    emit(
        session,
        actor,
        event_type="deal.moved",
        aggregate_type="deal",
        aggregate_id=deal.id,
        payload={
            **serialize(deal),
            "entity_type": "deal",
            "id": str(deal.id),
            "from_pipeline_id": old_values["pipeline_id"],
            "from_stage_id": old_values["stage_id"],
            "reason": reason,
        },
        source=source,
    )
    await session.commit()
    return {"deal": serialize(deal), "audit_id": str(audit.id)}
