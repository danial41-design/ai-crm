from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import Base, ExternalImportRecord, Organization
from app.modules.education.schemas import EducationResourceCreate, EducationResourceUpdate
from app.modules.education.service import (
    create_resource,
    delete_resource,
    list_resources,
    update_resource,
)
from app.modules.integrations.alfacrm import _record


@pytest.mark.asyncio
async def test_informer_resolves_relations_and_preserves_local_crud() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    organization = Organization(
        name="Alfa",
        country="KZ",
        city="Шымкент",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="Учебный центр",
        settings={"workspace_profile": "ALFA"},
    )
    session.add(organization)
    await session.flush()
    actor = ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=organization.id,
        permissions=frozenset({"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=RecordScope.ALL,
    )

    async def imported(kind: str, external_id: str, source: dict) -> ExternalImportRecord:
        row = ExternalImportRecord(
            organization_id=organization.id,
            provider="alfacrm",
            entity_type=kind,
            branch_external_id="1",
            external_id=external_id,
            data={"source": source, "_iflow": {}},
        )
        session.add(row)
        return row

    await imported("branch", "1", {"id": 1, "name": "Главный филиал"})
    await imported(
        "customer",
        "191",
        {"id": 191, "name": "Бакдаулет", "phone": [{"phone": "77010000000"}]},
    )
    await imported("user", "2", {"id": 2, "name": "Администратор"})
    comment = await imported(
        "communication",
        "17",
        {
            "id": 17,
            "added": "2025-09-16 15:23:49",
            "class": "Customer",
            "comment": "Позвонить преподавателю",
            "type_id": 1,
            "user_id": 2,
            "related_id": 191,
        },
    )
    await session.commit()

    rows = await list_resources(session, actor, "communication")
    assert rows[0]["display"] == {
        "date": "2025-09-16 15:23:49",
        "name": "Бакдаулет",
        "phone": "77010000000",
        "comment": "Позвонить преподавателю",
        "user": "Администратор",
        "branch": "Главный филиал",
        "related_id": "191",
        "user_id": "2",
    }

    changed = dict(rows[0]["data"])
    changed["comment"] = "Комментарий изменён"
    await update_resource(
        session,
        actor,
        "communication",
        comment.id,
        EducationResourceUpdate(data=changed),
    )
    await _record(
        session,
        organization.id,
        "communication",
        "1",
        {**rows[0]["data"], "comment": "Старое значение из AlfaCRM"},
    )
    await session.commit()
    assert (await list_resources(session, actor, "communication"))[0]["data"][
        "comment"
    ] == "Комментарий изменён"

    await delete_resource(session, actor, "communication", comment.id)
    await _record(
        session,
        organization.id,
        "communication",
        "1",
        rows[0]["data"],
    )
    await session.commit()
    assert await list_resources(session, actor, "communication") == []

    created = await create_resource(
        session,
        actor,
        "communication",
        EducationResourceCreate(
            branch_external_id="1",
            data={
                "added": "2026-09-18 17:00:00",
                "class": "Customer",
                "related_id": 191,
                "user_id": 2,
                "type_id": 1,
                "comment": "Новый комментарий",
            },
        ),
    )
    assert created["external_id"].startswith("local_")
    assert (await list_resources(session, actor, "communication"))[0]["display"][
        "name"
    ] == "Бакдаулет"

    await session.close()
    await engine.dispose()
