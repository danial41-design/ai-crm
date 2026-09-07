from datetime import date, time

import pytest

from app.core.context import ActorContext, RecordScope
from app.models import Organization
from app.modules.education.service import list_resources
from app.modules.integrations.alfacrm import AlfaClient, _record
from app.modules.lessons.schemas import LessonCreate
from app.modules.lessons.service import create_lesson, list_lessons
from tests.test_engine import Fixture


@pytest.fixture
async def fixture():
    value = await Fixture().setup()
    try:
        yield value
    finally:
        await value.close()


async def test_lessons_are_tenant_scoped(fixture):
    await create_lesson(
        fixture.session,
        fixture.actor,
        LessonCreate(
            name="Математика",
            lesson_date=date(2026, 9, 7),
            time_from=time(9),
            time_to=time(10),
            teacher_names=["Анна"],
        ),
    )
    other = Organization(
        name="Other",
        country="KZ",
        city="Astana",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="school",
    )
    fixture.session.add(other)
    await fixture.session.commit()
    other_actor = ActorContext(
        user_id=fixture.actor.user_id,
        membership_id=fixture.actor.membership_id,
        organization_id=other.id,
        permissions=frozenset({"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=RecordScope.ALL,
    )
    own = await list_lessons(fixture.session, fixture.actor, date(2026, 9, 1), date(2026, 9, 30))
    foreign = await list_lessons(fixture.session, other_actor, date(2026, 9, 1), date(2026, 9, 30))
    assert [item["name"] for item in own] == ["Математика"]
    assert foreign == []


async def test_external_snapshot_is_idempotent(fixture):
    first = await _record(
        fixture.session, fixture.organization.id, "lesson", "1", {"id": 15, "name": "Old"}
    )
    await fixture.session.flush()
    second = await _record(
        fixture.session, fixture.organization.id, "lesson", "1", {"id": 15, "name": "New"}
    )
    await fixture.session.flush()
    assert first.id == second.id
    assert second.data["source"]["name"] == "New"


async def test_external_resources_are_tenant_scoped(fixture):
    await _record(
        fixture.session, fixture.organization.id, "group", "1", {"id": 7, "name": "Своя группа"}
    )
    other = Organization(
        name="Other",
        country="KZ",
        city="Astana",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="school",
    )
    fixture.session.add(other)
    await fixture.session.flush()
    await _record(fixture.session, other.id, "group", "1", {"id": 8, "name": "Чужая группа"})
    await fixture.session.commit()

    rows = await list_resources(fixture.session, fixture.actor, "group")
    assert [row["data"]["name"] for row in rows] == ["Своя группа"]


async def test_alfacrm_pagination_continues_when_total_is_missing():
    client = object.__new__(AlfaClient)
    calls: list[int] = []

    async def fake_post(_path, payload, **_kwargs):
        calls.append(payload["page"])
        if payload["page"] == 0:
            return {"items": [{"id": value} for value in range(500)]}
        return {"items": [{"id": 500}]}

    client._post = fake_post
    rows = await client.all("1/group/index")
    assert len(rows) == 501
    assert calls == [0, 1]
