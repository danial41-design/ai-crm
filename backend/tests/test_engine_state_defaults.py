"""LeadAutopilotState must be usable the moment it is created, without a flush.

app.core.database builds sessions with ``autoflush=False``; the engine tests build
theirs with SQLAlchemy's default (``autoflush=True``). That difference hid a real
crash: ``_load_or_reset_state`` creates the row with ``session.add`` and the very
next reads touch ``asked_question_keys`` / ``touches_sent``. Under autoflush those
attributes are populated by the INSERT's Python-side ``default=``; with autoflush
off nothing has flushed yet, so they are still ``None`` and ``set(None)`` raises --
on the first autopilot turn of every lead.
"""

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.models import Base, Contact, Lead, Organization, Pipeline, PipelineStage
from app.modules.engine.turn import _load_or_reset_state


async def _production_like_session() -> tuple[AsyncSession, AsyncEngine]:
    """Mirrors app.core.database.SessionLocal, autoflush included."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)()
    return session, engine


@pytest.mark.asyncio
async def test_fresh_state_has_usable_collections_without_autoflush() -> None:
    session, engine = await _production_like_session()
    try:
        organization = Organization(
            name="Acme",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="Consulting",
        )
        session.add(organization)
        await session.flush()

        pipeline = Pipeline(
            organization_id=organization.id, name="Продажи", entity_type="lead", settings={}
        )
        session.add(pipeline)
        await session.flush()

        stage = PipelineStage(
            organization_id=organization.id,
            pipeline_id=pipeline.id,
            name="Новый лид",
            position=0,
            probability=10,
            type="OPEN",
            settings={},
        )
        contact = Contact(organization_id=organization.id, first_name="Тест", phone="77010000001")
        session.add_all([stage, contact])
        await session.flush()

        lead = Lead(
            organization_id=organization.id,
            title="Тест",
            contact_id=contact.id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
        )
        session.add(lead)
        await session.flush()

        state = await _load_or_reset_state(session, organization.id, lead)

        # These are read by facts.next_question() and the touch budget immediately
        # after creation, before anything flushes.
        assert state.asked_question_keys is not None
        assert list(state.asked_question_keys) == []
        assert state.touches_sent == 0
        assert set(state.asked_question_keys) == set()
    finally:
        await session.close()
        await engine.dispose()
