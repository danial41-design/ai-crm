from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import (
    AuditLog,
    Base,
    Company,
    Contact,
    CustomField,
    Lead,
    Organization,
    OrganizationMembership,
    Pipeline,
    PipelineStage,
    User,
)
from app.modules.entities.schemas import ContactPayload
from app.modules.entities.service import create_entity, get_entity, list_entities
from app.modules.leads.schemas import LeadClientCreate, LeadCreate, LeadMove
from app.modules.leads.service import create_client, create_lead, get_lead, list_leads, move_lead
from app.modules.pipelines.schemas import TransitionCreate
from app.modules.pipelines.service import create_transition


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return session_factory(), engine


def organization(name: str) -> Organization:
    return Organization(
        name=name,
        country="KZ",
        city="Almaty",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="test",
    )


def actor(
    organization_id: UUID,
    membership_id: UUID | None = None,
    scope: RecordScope = RecordScope.ALL,
) -> ActorContext:
    permissions = (
        frozenset({"*"})
        if scope == RecordScope.ALL
        else frozenset(
            {"leads.read", "leads.create", "leads.update", "leads.move", "contacts.read"}
        )
    )
    role_keys = frozenset({"OWNER"}) if scope == RecordScope.ALL else frozenset({"EMPLOYEE"})
    return ActorContext(
        user_id=uuid4(),
        membership_id=membership_id or uuid4(),
        organization_id=organization_id,
        permissions=permissions,
        role_keys=role_keys,
        record_scope=scope,
    )


@pytest.mark.asyncio
async def test_create_client_persists_contact_lead_audit_and_events_together() -> None:
    from app.models import OutboxEvent

    session, engine = await make_session()
    async with session:
        org = organization("Atomic client")
        session.add(org)
        await session.flush()
        pipeline = Pipeline(organization_id=org.id, name="Sales", entity_type="lead")
        session.add(pipeline)
        await session.flush()
        stage = PipelineStage(
            organization_id=org.id, pipeline_id=pipeline.id, name="New", position=0
        )
        session.add(stage)
        await session.commit()

        lead = await create_client(
            session,
            actor(org.id),
            LeadClientCreate.model_validate(
                {
                    "contact": {"first_name": "Айжан", "phone": "+77010000000"},
                    "lead": {
                        "title": "Айжан",
                        "pipeline_id": str(pipeline.id),
                        "stage_id": str(stage.id),
                        "notes": "Перезвонить после обеда",
                    },
                }
            ),
        )

        contact = await session.get(Contact, lead.contact_id)
        assert contact is not None and contact.phone == "+77010000000"
        assert lead.notes == "Перезвонить после обеда"
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 2
        assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 2
    await engine.dispose()


@pytest.mark.asyncio
async def test_move_lead_requires_explicit_fsm_transition_and_audits_atomically() -> None:
    session, engine = await make_session()
    async with session:
        org = organization("A")
        session.add(org)
        await session.flush()
        pipeline = Pipeline(organization_id=org.id, name="Sales", entity_type="lead")
        session.add(pipeline)
        await session.flush()
        source_stage = PipelineStage(
            organization_id=org.id, pipeline_id=pipeline.id, name="New", position=0
        )
        target_stage = PipelineStage(
            organization_id=org.id, pipeline_id=pipeline.id, name="Qualified", position=1
        )
        session.add_all([source_stage, target_stage])
        await session.flush()
        lead = Lead(
            organization_id=org.id,
            title="Lead",
            pipeline_id=pipeline.id,
            stage_id=source_stage.id,
        )
        session.add(lead)
        await session.commit()
        owner = actor(org.id)

        move = LeadMove(
            target_pipeline_id=pipeline.id,
            target_stage_id=target_stage.id,
            reason="Qualified by sales",
            expected_version=1,
        )
        with pytest.raises(HTTPException) as denied:
            await move_lead(session, owner, lead.id, move)
        assert denied.value.status_code == 409
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 0

        await create_transition(
            session,
            owner,
            pipeline.id,
            TransitionCreate(
                source_stage_id=source_stage.id,
                target_stage_id=target_stage.id,
            ),
        )
        moved, _, _, audit_id = await move_lead(session, owner, lead.id, move)
        assert moved.stage_id == target_stage.id
        assert moved.version == 2
        assert await session.get(AuditLog, audit_id) is not None
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 2

        with pytest.raises(HTTPException):
            await move_lead(
                session,
                owner,
                lead.id,
                LeadMove(
                    target_pipeline_id=pipeline.id,
                    target_stage_id=source_stage.id,
                    reason="Unconfigured reverse move",
                    expected_version=2,
                ),
            )
        assert moved.stage_id == target_stage.id
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 2
    await engine.dispose()


@pytest.mark.asyncio
async def test_employee_record_scope_only_returns_assigned_leads() -> None:
    session, engine = await make_session()
    async with session:
        org = organization("A")
        user_a = User(email="a@example.com", password_hash="hash", full_name="A")
        user_b = User(email="b@example.com", password_hash="hash", full_name="B")
        session.add_all([org, user_a, user_b])
        await session.flush()
        membership_a = OrganizationMembership(organization_id=org.id, user_id=user_a.id)
        membership_b = OrganizationMembership(organization_id=org.id, user_id=user_b.id)
        session.add_all([membership_a, membership_b])
        pipeline = Pipeline(organization_id=org.id, name="Sales", entity_type="lead")
        session.add(pipeline)
        await session.flush()
        stage = PipelineStage(
            organization_id=org.id, pipeline_id=pipeline.id, name="New", position=0
        )
        session.add(stage)
        await session.flush()
        own_lead = Lead(
            organization_id=org.id,
            title="Own",
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            responsible_membership_id=membership_a.id,
        )
        other_lead = Lead(
            organization_id=org.id,
            title="Other",
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            responsible_membership_id=membership_b.id,
        )
        own_contact = Contact(
            organization_id=org.id,
            first_name="Own",
            responsible_membership_id=membership_a.id,
        )
        other_contact = Contact(
            organization_id=org.id,
            first_name="Other",
            responsible_membership_id=membership_b.id,
        )
        session.add_all([own_lead, other_lead, own_contact, other_contact])
        await session.commit()
        employee = actor(org.id, membership_a.id, RecordScope.ASSIGNED)

        assert [row.id for row in await list_leads(session, employee)] == [own_lead.id]
        with pytest.raises(HTTPException) as denied:
            await get_lead(session, employee, other_lead.id)
        assert denied.value.status_code == 404
        contacts = await list_entities(session, employee, "contacts")
        assert [row["id"] for row in contacts] == [str(own_contact.id)]
        with pytest.raises(HTTPException) as contact_denied:
            await get_entity(session, employee, "contacts", other_contact.id)
        assert contact_denied.value.status_code == 404
        with pytest.raises(HTTPException) as assignment_denied:
            await create_lead(
                session,
                employee,
                LeadCreate(
                    title="Forged assignment",
                    pipeline_id=pipeline.id,
                    stage_id=stage.id,
                    responsible_membership_id=membership_b.id,
                ),
            )
        assert assignment_denied.value.status_code == 403
    await engine.dispose()


@pytest.mark.asyncio
async def test_cross_tenant_relations_and_transition_targets_are_rejected() -> None:
    session, engine = await make_session()
    async with session:
        org_a = organization("A")
        org_b = organization("B")
        session.add_all([org_a, org_b])
        await session.flush()
        company_b = Company(organization_id=org_b.id, name="Private B")
        pipeline_a = Pipeline(organization_id=org_a.id, name="A", entity_type="lead")
        pipeline_b = Pipeline(organization_id=org_b.id, name="B", entity_type="lead")
        session.add_all([company_b, pipeline_a, pipeline_b])
        await session.flush()
        stage_a = PipelineStage(
            organization_id=org_a.id, pipeline_id=pipeline_a.id, name="A1", position=0
        )
        stage_b = PipelineStage(
            organization_id=org_b.id, pipeline_id=pipeline_b.id, name="B1", position=0
        )
        session.add_all([stage_a, stage_b])
        await session.commit()
        owner_a = actor(org_a.id)

        with pytest.raises(HTTPException) as relation_error:
            await create_entity(
                session,
                owner_a,
                "contacts",
                ContactPayload(first_name="A", company_id=company_b.id),
            )
        assert relation_error.value.status_code == 422

        with pytest.raises(HTTPException) as transition_error:
            await create_transition(
                session,
                owner_a,
                pipeline_a.id,
                TransitionCreate(source_stage_id=stage_a.id, target_stage_id=stage_b.id),
            )
        assert transition_error.value.status_code == 422
    await engine.dispose()


@pytest.mark.asyncio
async def test_custom_data_is_validated_against_tenant_definitions() -> None:
    session, engine = await make_session()
    async with session:
        org = organization("A")
        session.add(org)
        await session.flush()
        session.add(
            CustomField(
                organization_id=org.id,
                entity_type="contact",
                key="segment",
                name="Segment",
                field_type="select",
                required=True,
                config={"options": ["vip", "standard"]},
                active=True,
            )
        )
        await session.commit()
        owner = actor(org.id)

        with pytest.raises(HTTPException):
            await create_entity(session, owner, "contacts", ContactPayload(first_name="Missing"))
        with pytest.raises(HTTPException):
            await create_entity(
                session,
                owner,
                "contacts",
                ContactPayload(first_name="Invalid", custom_data={"segment": "unknown"}),
            )
        created = await create_entity(
            session,
            owner,
            "contacts",
            ContactPayload(first_name="Valid", custom_data={"segment": "vip"}),
        )
        assert created["custom_data"] == {"segment": "vip"}
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_full_client_book_is_not_silently_truncated() -> None:
    """An imported book of several hundred clients is exactly what the board has
    to show; a cap below that hides paid-for data with no indication it did."""
    session, engine = await make_session()
    async with session:
        org = organization("A")
        user = User(email="owner@example.com", password_hash="hash", full_name="Owner")
        session.add_all([org, user])
        await session.flush()
        membership = OrganizationMembership(organization_id=org.id, user_id=user.id)
        pipeline = Pipeline(organization_id=org.id, name="Sales", entity_type="lead")
        session.add_all([membership, pipeline])
        await session.flush()
        stage = PipelineStage(
            organization_id=org.id, pipeline_id=pipeline.id, name="New", position=0
        )
        session.add(stage)
        await session.flush()
        session.add_all(
            [
                Lead(
                    organization_id=org.id,
                    title=f"Client {index}",
                    pipeline_id=pipeline.id,
                    stage_id=stage.id,
                    responsible_membership_id=membership.id,
                )
                for index in range(650)
            ]
        )
        await session.commit()

        owner = actor(org.id, membership.id, RecordScope.ALL)
        assert len(await list_leads(session, owner)) == 650
        # The cap is still a cap, and a caller may ask for fewer.
        assert len(await list_leads(session, owner, limit=10)) == 10
    await engine.dispose()
