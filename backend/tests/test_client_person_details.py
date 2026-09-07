"""Person details on a client card, and the PATCH path that writes them.

Covers migration 0020 (``contacts.birth_date`` / ``contacts.gender``), the
company link that makes a client a "юр. лицо", and the two failure modes the
clients screen hits first: a duplicate phone and a date arriving as a string.
"""

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import (
    Base,
    Company,
    Contact,
    Organization,
    Pipeline,
    PipelineStage,
    Task,
)
from app.modules.entities.service import serialize, update_entity
from app.modules.leads.schemas import LeadClientCreate
from app.modules.leads.service import create_client


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


def organization(name: str) -> Organization:
    return Organization(
        name=name,
        country="KZ",
        city="Almaty",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="test",
    )


def actor(organization_id: UUID) -> ActorContext:
    return ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=organization_id,
        permissions=frozenset({"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=RecordScope.ALL,
    )


async def funnel(session: AsyncSession, org: Organization) -> PipelineStage:
    pipeline = Pipeline(organization_id=org.id, name="Sales", entity_type="lead")
    session.add(pipeline)
    await session.flush()
    stage = PipelineStage(organization_id=org.id, pipeline_id=pipeline.id, name="New", position=0)
    session.add(stage)
    await session.commit()
    return stage


def client_payload(stage: PipelineStage, **contact: object) -> LeadClientCreate:
    return LeadClientCreate.model_validate(
        {
            "contact": {"first_name": "Айжан", **contact},
            "lead": {
                "title": "Айжан",
                "pipeline_id": str(stage.pipeline_id),
                "stage_id": str(stage.id),
            },
        }
    )


@pytest.mark.asyncio
async def test_create_client_stores_birth_date_gender_and_company() -> None:
    """The three fields the client form adds all reach the contact row."""
    session, engine = await make_session()
    async with session:
        org = organization("Person details")
        session.add(org)
        await session.flush()
        company = Company(organization_id=org.id, name="ТОО «Білім»")
        session.add(company)
        stage = await funnel(session, org)

        lead = await create_client(
            session,
            actor(org.id),
            client_payload(
                stage,
                phone="+77010000001",
                birth_date="1994-04-12",
                gender="female",
                company_id=str(company.id),
            ),
        )

        contact = await session.get(Contact, lead.contact_id)
        assert contact is not None
        # Stored as a real date, not the string it arrived as: the birthday-month
        # filter compares against the column, and a string cannot be indexed by month.
        assert contact.birth_date == date(1994, 4, 12)
        assert contact.gender == "female"
        assert contact.company_id == company.id
        # And it survives the trip back out, since the list reads the serialized row.
        assert serialize(contact)["birth_date"] == "1994-04-12"
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_client_without_person_details_leaves_them_empty() -> None:
    """The new columns are optional; nothing invents a value for them."""
    session, engine = await make_session()
    async with session:
        org = organization("Optional")
        session.add(org)
        await session.flush()
        stage = await funnel(session, org)

        lead = await create_client(session, actor(org.id), client_payload(stage))

        contact = await session.get(Contact, lead.contact_id)
        assert contact is not None
        assert contact.birth_date is None
        assert contact.gender is None
        assert contact.company_id is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_client_rejects_a_company_from_another_tenant() -> None:
    """A client cannot be filed under someone else's organization."""
    session, engine = await make_session()
    async with session:
        mine = organization("Mine")
        theirs = organization("Theirs")
        session.add_all([mine, theirs])
        await session.flush()
        foreign = Company(organization_id=theirs.id, name="Чужое ТОО")
        session.add(foreign)
        stage = await funnel(session, mine)

        with pytest.raises(HTTPException) as rejected:
            await create_client(
                session,
                actor(mine.id),
                client_payload(stage, company_id=str(foreign.id)),
            )
        assert rejected.value.status_code == 422

        # Nothing was written on the way to the rejection.
        assert (await session.execute(select(Contact))).scalars().all() == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_duplicate_phone_is_a_conflict_not_a_crash() -> None:
    """`contacts` is unique on (organization, phone).

    Without an explicit check the insert raises an IntegrityError that reaches
    the operator as a 500 and a stack trace. The second attempt has to be a 409
    that names the existing card instead.
    """
    session, engine = await make_session()
    async with session:
        org = organization("Duplicates")
        session.add(org)
        await session.flush()
        stage = await funnel(session, org)

        first = await create_client(
            session, actor(org.id), client_payload(stage, phone="+77476294829")
        )

        with pytest.raises(HTTPException) as conflict:
            await create_client(
                session, actor(org.id), client_payload(stage, phone="+77476294829")
            )
        assert conflict.value.status_code == 409
        assert conflict.value.detail["contact_id"] == str(first.contact_id)

        # The same number in a different organization is a different person.
        other = organization("Elsewhere")
        session.add(other)
        await session.flush()
        elsewhere = await funnel(session, other)
        await create_client(
            session, actor(other.id), client_payload(elsewhere, phone="+77476294829")
        )
    await engine.dispose()


@pytest.mark.asyncio
async def test_patch_coerces_an_iso_date_onto_a_date_column() -> None:
    """`EntityPatch.values` is untyped JSON, so a date arrives as a string.

    Handed to ``setattr`` unchanged it reaches the driver as a `str` and fails at
    flush time — a 500 for a well-formed request.
    """
    session, engine = await make_session()
    async with session:
        org = organization("Patch dates")
        session.add(org)
        await session.flush()
        contact = Contact(organization_id=org.id, first_name="Айжан")
        session.add(contact)
        await session.commit()

        updated = await update_entity(
            session,
            actor(org.id),
            "contacts",
            contact.id,
            {"birth_date": "1994-04-12", "gender": "female"},
            reason="Изменено в карточке клиента",
        )

        assert updated["birth_date"] == "1994-04-12"
        assert updated["gender"] == "female"
        assert (await session.get(Contact, contact.id)).birth_date == date(1994, 4, 12)
    await engine.dispose()


@pytest.mark.asyncio
async def test_patch_coerces_datetimes_too() -> None:
    """The same bug applied to every DateTime column reachable through a PATCH."""
    session, engine = await make_session()
    async with session:
        org = organization("Patch datetimes")
        session.add(org)
        await session.flush()
        task = Task(organization_id=org.id, title="Перезвонить")
        session.add(task)
        await session.commit()

        await update_entity(
            session,
            actor(org.id),
            "tasks",
            task.id,
            {"due_at": "2030-01-02T10:30:00+00:00"},
            reason="Срок задачи",
        )

        stored = (await session.get(Task, task.id)).due_at
        assert stored is not None
        # SQLite has no timezone-aware type and hands the value back naive; Postgres
        # keeps the offset. Compare the instant so the test is about the coercion
        # rather than about which driver is underneath it.
        assert (stored if stored.tzinfo else stored.replace(tzinfo=UTC)) == datetime(
            2030, 1, 2, 10, 30, tzinfo=UTC
        )
    await engine.dispose()


@pytest.mark.asyncio
async def test_patch_rejects_a_malformed_date_with_422() -> None:
    """A bad date is the caller's mistake, and has to be reported as one."""
    session, engine = await make_session()
    async with session:
        org = organization("Bad dates")
        session.add(org)
        await session.flush()
        contact = Contact(organization_id=org.id, first_name="Айжан")
        session.add(contact)
        await session.commit()

        with pytest.raises(HTTPException) as rejected:
            await update_entity(
                session,
                actor(org.id),
                "contacts",
                contact.id,
                {"birth_date": "12.04.1994"},
                reason="Изменено в карточке клиента",
            )
        assert rejected.value.status_code == 422
        assert "birth_date" in rejected.value.detail

        assert (await session.get(Contact, contact.id)).birth_date is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_patch_leaves_non_temporal_strings_alone() -> None:
    """The coercion is keyed off the column type, not off the value looking datish."""
    session, engine = await make_session()
    async with session:
        org = organization("Strings")
        session.add(org)
        await session.flush()
        contact = Contact(organization_id=org.id, first_name="Айжан")
        session.add(contact)
        await session.commit()

        updated = await update_entity(
            session,
            actor(org.id),
            "contacts",
            contact.id,
            {"first_name": "2024-01-01", "telegram": "@user"},
            reason="Изменено в карточке клиента",
        )

        assert updated["first_name"] == "2024-01-01"
        assert updated["telegram"] == "@user"
    await engine.dispose()
