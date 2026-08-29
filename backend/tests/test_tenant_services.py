from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import Base, Lead, Organization, Pipeline, PipelineStage
from app.modules.leads.schemas import LeadMove
from app.modules.leads.service import get_lead, move_lead


@pytest.mark.asyncio
async def test_cross_tenant_read_and_stage_reference_are_denied() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        org_a = Organization(
            name="A",
            country="KZ",
            city="A",
            timezone="UTC",
            currency="KZT",
            business_type="test",
        )
        org_b = Organization(
            name="B",
            country="KZ",
            city="B",
            timezone="UTC",
            currency="KZT",
            business_type="test",
        )
        session.add_all([org_a, org_b])
        await session.flush()
        pipeline_a = Pipeline(organization_id=org_a.id, name="A", entity_type="lead")
        pipeline_b = Pipeline(organization_id=org_b.id, name="B", entity_type="lead")
        session.add_all([pipeline_a, pipeline_b])
        await session.flush()
        stage_a = PipelineStage(
            organization_id=org_a.id,
            pipeline_id=pipeline_a.id,
            name="A1",
            position=0,
        )
        stage_b = PipelineStage(
            organization_id=org_b.id,
            pipeline_id=pipeline_b.id,
            name="B1",
            position=0,
        )
        session.add_all([stage_a, stage_b])
        await session.flush()
        lead = Lead(
            organization_id=org_a.id,
            title="Private A lead",
            pipeline_id=pipeline_a.id,
            stage_id=stage_a.id,
        )
        session.add(lead)
        await session.commit()

        actor_a = ActorContext(
            uuid4(), uuid4(), org_a.id, frozenset({"*"}), frozenset(), RecordScope.ALL
        )
        actor_b = ActorContext(
            uuid4(), uuid4(), org_b.id, frozenset({"*"}), frozenset(), RecordScope.ALL
        )

        with pytest.raises(HTTPException) as read_error:
            await get_lead(session, actor_b, lead.id)
        assert read_error.value.status_code == 404

        with pytest.raises(HTTPException) as move_error:
            await move_lead(
                session,
                actor_a,
                lead.id,
                LeadMove(
                    target_pipeline_id=pipeline_b.id,
                    target_stage_id=stage_b.id,
                    reason="forged cross-tenant target",
                ),
            )
        assert move_error.value.status_code == 422
    await engine.dispose()
