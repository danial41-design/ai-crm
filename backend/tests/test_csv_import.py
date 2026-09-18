"""CSV import: parsing, planning, preview and atomic apply.

Planning is deterministic — header meaning and sampled contact values are mapped
without depending on column position, so no model is consulted and the same file
always imports the same way. Tests that need
a particular plan pin it at `service.build_import_plan`; the rest run end to end
with no stub at all.

The invariants are unchanged: a preview must create zero CRM objects, and apply
must be atomic — cancelled, invalid or failed leaves nothing behind.
"""

from __future__ import annotations

import base64
from typing import Any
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
    Base,
    Company,
    Contact,
    CustomField,
    Lead,
    Organization,
    OrganizationMembership,
    PendingAction,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    User,
)
from app.modules.csv_import import planner as planner_module
from app.modules.csv_import import service as csv_service
from app.modules.csv_import.parsing import (
    MAX_ROWS,
    ParsedCSV,
    parse_csv,
    parse_upload,
    parse_xlsx,
)
from app.modules.csv_import.planner import deterministic_plan
from app.modules.csv_import.schemas import (
    ImportPlan,
    ImportPreviewRequest,
    StageMapping,
    StageRule,
)
from app.modules.csv_import.service import (
    _normalize,
    _resolve_stage_name,
    apply_preview,
    create_preview,
)
from app.modules.hitl.service import cancel_pending_action

CSV_UTF8 = (
    "Имя;Телефон;Email;Статус\n"
    "Айгуль;+77010000001;aigul@example.kz;новый\n"
    "Бауржан;+77010000002;baur@example.kz;в работе\n"
)


def b64(text: str, encoding: str = "utf-8") -> str:
    return base64.b64encode(text.encode(encoding)).decode("ascii")


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


async def _count(session: AsyncSession, model: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


class Fixture:
    async def setup(self) -> Fixture:
        self.session, self.engine = await make_session()
        organization = Organization(
            name="Acme",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="agency",
            settings={},
        )
        user = User(email="owner@acme-crm.example", full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.commit()
        self.organization = organization
        self.user_id = user.id
        self.membership_id = membership.id
        self.actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=organization.id,
            permissions=frozenset({"*"}),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )
        return self

    async def add_pipeline(self, *stage_names: str) -> tuple[Pipeline, list[PipelineStage]]:
        pipeline = Pipeline(
            organization_id=self.organization.id, name="Продажи", entity_type="lead", settings={}
        )
        self.session.add(pipeline)
        await self.session.flush()
        stages = [
            PipelineStage(
                organization_id=self.organization.id,
                pipeline_id=pipeline.id,
                name=name,
                position=index,
                probability=0,
                type="OPEN",
                settings={},
            )
            for index, name in enumerate(stage_names)
        ]
        self.session.add_all(stages)
        await self.session.flush()
        self.session.add_all(
            [
                PipelineTransition(
                    organization_id=self.organization.id,
                    pipeline_id=pipeline.id,
                    source_stage_id=stages[index].id,
                    target_stage_id=stages[index + 1].id,
                    enabled=True,
                    conditions={},
                )
                for index in range(len(stages) - 1)
            ]
        )
        await self.session.commit()
        return pipeline, stages

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


def stub_plan(monkeypatch: pytest.MonkeyPatch, plan: dict[str, Any]) -> None:
    """Pin the plan the import runs against.

    The planner used to ask a model and was stubbed at its own `structured_response`.
    It is deterministic now, so the seam moved out one level: these tests are about
    what the *import* does with a given plan, and they still need to choose it.
    `service` imports the function by name, so the patch has to land there.
    """

    async def fake(**_: Any) -> tuple[ImportPlan, str, str | None]:
        return ImportPlan.model_validate(plan), "stubbed", None

    monkeypatch.setattr(csv_service, "build_import_plan", fake)


def new_pipeline_plan(**overrides: Any) -> dict[str, Any]:
    plan: dict[str, Any] = {
        "pipeline_mode": "new",
        "pipeline_name": "Импортированные клиенты",
        "stages": [
            {
                "name": "Новые",
                "probability": 10,
                "type": "OPEN",
                "ai": {"goal": "Связаться с клиентом", "transition": {"on_complete": "next"}},
            },
            {
                "name": "Клиент",
                "probability": 100,
                "type": "WON",
                # A closing stage has to switch off touches as well as replies.
                # `TouchPolicy.enabled` defaults to True, and a stage that still
                # writes first needs a goal to write towards — which is why
                # `default_stage_config` disables both for WON and LOST.
                "ai": {
                    "ai_enabled": False,
                    "questions_enabled": False,
                    "goal": "",
                    "touch": {"enabled": False, "max_touches": 0},
                },
            },
        ],
        "custom_fields": [],
        "columns": [
            {"header": "Имя", "maps_to": "contact.first_name"},
            {"header": "Телефон", "maps_to": "contact.phone"},
            {"header": "Email", "maps_to": "contact.email"},
            {"header": "Статус", "maps_to": "skip"},
        ],
        "dedupe_key": "phone",
        "stage_rule": {"default_stage_name": "Новые"},
        "notes": "",
    }
    plan.update(overrides)
    return plan


# --- parsing -----------------------------------------------------------------


def test_parses_semicolon_delimited_utf8() -> None:
    parsed = parse_csv(CSV_UTF8.encode("utf-8"))
    assert parsed.headers == ["Имя", "Телефон", "Email", "Статус"]
    assert len(parsed.rows) == 2
    assert parsed.rows[0]["Имя"] == "Айгуль"


def test_parses_windows_1251_cyrillic_export() -> None:
    parsed = parse_csv(CSV_UTF8.encode("cp1251"))
    assert parsed.rows[0]["Имя"] == "Айгуль"


def test_blank_trailing_rows_are_skipped() -> None:
    parsed = parse_csv((CSV_UTF8 + "\n\n").encode("utf-8"))
    assert len(parsed.rows) == 2


def test_empty_file_is_rejected() -> None:
    with pytest.raises(HTTPException) as error:
        parse_csv(b"   ")
    assert error.value.status_code == 422


def test_duplicate_headers_are_rejected() -> None:
    with pytest.raises(HTTPException):
        parse_csv(b"a,a,b\n1,2,3\n")


def test_too_many_rows_is_rejected() -> None:
    body = "name\n" + "\n".join(f"row{i}" for i in range(MAX_ROWS + 1))
    with pytest.raises(HTTPException) as error:
        parse_csv(body.encode("utf-8"))
    assert "split it" in str(error.value.detail)


def test_stage_routing_matches_a_mapped_value_case_insensitively() -> None:
    rule = StageRule(
        column="Статус",
        value_map=[
            StageMapping(value="в работе", stage_name="Переговоры"),
            StageMapping(value="закрыт", stage_name="Успешно"),
        ],
        default_stage_name="Новые",
    ).model_dump(mode="json")
    assert _resolve_stage_name(rule, {"Статус": "В Работе"}) == "Переговоры"
    assert _resolve_stage_name(rule, {"Статус": "закрыт"}) == "Успешно"


def test_stage_routing_falls_back_to_the_default_stage() -> None:
    """An unmapped value, a missing column and an empty rule all land on the default."""
    mapped = StageRule(
        column="Статус",
        value_map=[StageMapping(value="в работе", stage_name="Переговоры")],
        default_stage_name="Новые",
    ).model_dump(mode="json")
    assert _resolve_stage_name(mapped, {"Статус": "нечто иное"}) == "Новые"
    assert _resolve_stage_name(mapped, {}) == "Новые"

    unmapped = StageRule(default_stage_name="Новые").model_dump(mode="json")
    assert _resolve_stage_name(unmapped, {"Статус": "в работе"}) == "Новые"


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    import io

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_parses_xlsx_workbook() -> None:
    raw = _xlsx_bytes(
        [
            ["Имя", "Телефон", "Email"],
            ["Айгуль", "+77010000001", "aigul@example.kz"],
            ["Бауржан", "+77010000002", "baur@example.kz"],
        ]
    )
    parsed = parse_upload(raw, "clients.xlsx")
    assert parsed.headers == ["Имя", "Телефон", "Email"]
    assert len(parsed.rows) == 2
    assert parsed.rows[0]["Имя"] == "Айгуль"


def test_parse_upload_detects_xlsx_by_content_even_with_csv_name() -> None:
    raw = _xlsx_bytes([["name", "phone"], ["Aigul", "+77010000001"]])
    parsed = parse_upload(raw, "export.csv")
    assert parsed.headers == ["name", "phone"]


def test_parse_upload_falls_back_to_csv() -> None:
    parsed = parse_upload(CSV_UTF8.encode("utf-8"), "clients.csv")
    assert parsed.rows[0]["Имя"] == "Айгуль"


def test_xlsx_with_blank_trailing_header_column_is_ignored() -> None:
    raw = _xlsx_bytes([["name", "phone", None], ["Aigul", "+77010000001", "stray"]])
    parsed = parse_upload(raw, "clients.xlsx")
    assert parsed.headers == ["name", "phone"]
    assert parsed.rows[0] == {"name": "Aigul", "phone": "+77010000001"}


def test_invalid_xlsx_bytes_are_rejected() -> None:
    with pytest.raises(HTTPException) as error:
        parse_xlsx(b"PK\x03\x04not a real workbook")
    assert error.value.status_code == 422


# --- deterministic fallback ----------------------------------------------------


def test_deterministic_plan_maps_headers_by_keyword_and_proposes_a_funnel() -> None:
    plan = deterministic_plan(
        headers=["Имя", "Телефон", "Email", "Статус"], pipeline_id=None, existing_pipeline=None
    )
    mapped = {c.header: c.maps_to for c in plan.columns}
    assert mapped["Имя"] == "contact.first_name"
    assert mapped["Телефон"] == "contact.phone"
    assert mapped["Email"] == "contact.email"
    assert plan.pipeline_mode == "new"
    assert len(plan.stages) >= 2
    assert plan.dedupe_key == "phone"


def test_column_order_does_not_change_mapping() -> None:
    rows = [
        {
            "Рабочая почта": "aigul@example.kz",
            "Контактное лицо": "Айгуль",
            "Номер для связи": "+77010000001",
        }
    ]
    first = deterministic_plan(
        headers=["Рабочая почта", "Контактное лицо", "Номер для связи"],
        rows=rows,
        pipeline_id=None,
        existing_pipeline=None,
    )
    shuffled = deterministic_plan(
        headers=["Номер для связи", "Рабочая почта", "Контактное лицо"],
        rows=rows,
        pipeline_id=None,
        existing_pipeline=None,
    )
    first_mapping = {column.header: column.maps_to for column in first.columns}
    shuffled_mapping = {column.header: column.maps_to for column in shuffled.columns}
    assert first_mapping == shuffled_mapping == {
        "Рабочая почта": "contact.email",
        "Контактное лицо": "contact.first_name",
        "Номер для связи": "contact.phone",
    }


def test_unknown_nonempty_column_is_preserved_as_custom_field() -> None:
    plan = deterministic_plan(
        headers=["ФИО клиента", "Связаться", "БИН", "Сфера деятельности"],
        rows=[
            {
                "ФИО клиента": "Айгуль",
                "Связаться": "+77010000001",
                "БИН": "001234567890",
                "Сфера деятельности": "Оптовая торговля",
            }
        ],
        pipeline_id=None,
        existing_pipeline=None,
    )
    mapped = {column.header: column.maps_to for column in plan.columns}
    assert mapped["Связаться"] == "contact.phone"
    assert mapped["Сфера деятельности"] == "company.okved"
    assert mapped["БИН"].startswith("custom:import_")
    custom = next(field for field in plan.custom_fields if field.name == "БИН")
    assert custom.field_type == "text"


def test_deterministic_plan_targets_the_fixed_pipeline_when_one_is_given() -> None:
    plan = deterministic_plan(
        headers=["Имя"],
        pipeline_id=uuid4(),
        existing_pipeline={"name": "Продажи", "stages": [{"name": "Новый"}, {"name": "Успех"}]},
    )
    assert plan.pipeline_mode == "existing"
    assert plan.stages == []
    assert plan.stage_rule.default_stage_name == "Новый"


# --- schema invariants ----------------------------------------------------------


def test_a_new_pipeline_plan_needs_a_name_and_two_stages() -> None:
    with pytest.raises(Exception, match="pipeline_name"):
        ImportPlan.model_validate(new_pipeline_plan(pipeline_name=""))
    with pytest.raises(Exception, match="two stages"):
        ImportPlan.model_validate(new_pipeline_plan(stages=new_pipeline_plan()["stages"][:1]))


def test_custom_column_must_reference_a_declared_field() -> None:
    with pytest.raises(Exception, match="undeclared"):
        ImportPlan.model_validate(
            new_pipeline_plan(
                columns=[{"header": "Заметка", "maps_to": "custom:note"}],
            )
        )


def test_custom_fields_must_be_scoped_to_the_lead() -> None:
    with pytest.raises(Exception, match="entity_type 'lead'"):
        ImportPlan.model_validate(
            new_pipeline_plan(
                columns=[{"header": "Заметка", "maps_to": "custom:note"}],
                custom_fields=[
                    {
                        "key": "note",
                        "name": "Note",
                        "entity_type": "contact",
                        "field_type": "text",
                    }
                ],
            )
        )


# --- end to end: new pipeline ---------------------------------------------------


@pytest.mark.asyncio
async def test_preview_creates_no_crm_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_plan(monkeypatch, new_pipeline_plan())
        await create_preview(
            fixture.session,
            fixture.actor,
            ImportPreviewRequest(csv_base64=b64(CSV_UTF8)),
        )
        assert await _count(fixture.session, Pipeline) == 0
        assert await _count(fixture.session, Contact) == 0
        assert await _count(fixture.session, Lead) == 0
        assert await _count(fixture.session, PendingAction) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_apply_creates_pipeline_stages_contacts_and_leads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_plan(monkeypatch, new_pipeline_plan())
        preview = await create_preview(
            fixture.session,
            fixture.actor,
            ImportPreviewRequest(csv_base64=b64(CSV_UTF8), filename="clients.csv"),
        )
        assert preview["counts"]["to_import"] == 2
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["counts"]["leads_created"] == 2
        assert result["counts"]["contacts_created"] == 2
        assert result["counts"]["pipelines_created"] == 1
        assert await _count(fixture.session, Pipeline) == 1
        assert await _count(fixture.session, PipelineStage) == 2
        assert await _count(fixture.session, PipelineTransition) >= 1
        contacts = list((await fixture.session.execute(select(Contact))).scalars())
        assert {c.first_name for c in contacts} == {"Айгуль", "Бауржан"}
        leads = list((await fixture.session.execute(select(Lead))).scalars())
        stage = (await fixture.session.execute(select(PipelineStage))).scalars().first()
        assert all(lead.stage_id == stage.pipeline_id or lead.pipeline_id for lead in leads)
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_cancel_leaves_zero_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_plan(monkeypatch, new_pipeline_plan())
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(CSV_UTF8))
        )
        await cancel_pending_action(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        with pytest.raises(HTTPException):
            await apply_preview(
                fixture.session,
                fixture.actor,
                UUID(preview["pending_action_id"]),
            )
        assert await _count(fixture.session, Pipeline) == 0
        assert await _count(fixture.session, Contact) == 0
    finally:
        await fixture.close()


# --- dedup, invalid rows, existing pipeline -------------------------------------


@pytest.mark.asyncio
async def test_existing_contact_is_skipped_not_duplicated(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        fixture.session.add(
            Contact(
                organization_id=fixture.organization.id,
                first_name="Айгуль",
                phone="+77010000001",
                custom_data={},
            )
        )
        await fixture.session.commit()
        stub_plan(monkeypatch, new_pipeline_plan())
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(CSV_UTF8))
        )
        assert preview["counts"]["duplicates_in_crm"] == 1
        assert preview["counts"]["to_import"] == 1
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["counts"]["contacts_created"] == 1
        assert await _count(fixture.session, Contact) == 2
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_duplicate_rows_within_the_file_import_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        csv_text = (
            "Имя;Телефон\nАйгуль;+77010000001\nАйгуль;+77010000001\n"
        )
        stub_plan(
            monkeypatch,
            new_pipeline_plan(
                columns=[
                    {"header": "Имя", "maps_to": "contact.first_name"},
                    {"header": "Телефон", "maps_to": "contact.phone"},
                ]
            ),
        )
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(csv_text))
        )
        assert preview["counts"]["duplicates_in_file"] == 1
        assert preview["counts"]["to_import"] == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_rows_with_no_name_and_no_identifier_are_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        # The first data row has a status but no name and no way to reach the
        # client: it is not blank (parse_csv keeps it), but _normalize must still
        # refuse to turn it into a contact.
        csv_text = "Имя;Телефон;Статус\n;;новый\nАйгуль;+77010000001;новый\n"
        stub_plan(
            monkeypatch,
            new_pipeline_plan(
                columns=[
                    {"header": "Имя", "maps_to": "contact.first_name"},
                    {"header": "Телефон", "maps_to": "contact.phone"},
                    {"header": "Статус", "maps_to": "skip"},
                ]
            ),
        )
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(csv_text))
        )
        assert preview["counts"]["invalid"] == 1
        assert preview["counts"]["to_import"] == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_import_into_an_existing_pipeline_uses_its_real_stages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        pipeline, stages = await fixture.add_pipeline("Новый", "Работа", "Успех")
        target_stage = stages[1]
        stub_plan(
            monkeypatch,
            new_pipeline_plan(
                pipeline_mode="existing",
                pipeline_name="",
                stages=[],
                columns=[
                    {"header": "Имя", "maps_to": "contact.first_name"},
                    {"header": "Телефон", "maps_to": "contact.phone"},
                    {"header": "Email", "maps_to": "contact.email"},
                    {"header": "Статус", "maps_to": "skip"},
                ],
                stage_rule={"default_stage_name": "Работа"},
            ),
        )
        preview = await create_preview(
            fixture.session,
            fixture.actor,
            ImportPreviewRequest(csv_base64=b64(CSV_UTF8), pipeline_id=pipeline.id),
        )
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["counts"]["pipelines_created"] == 0
        assert result["pipeline_id"] == str(pipeline.id)
        leads = list((await fixture.session.execute(select(Lead))).scalars())
        assert all(lead.stage_id == target_stage.id for lead in leads)
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_import_needs_no_ai_provider_at_all() -> None:
    """Planning is deterministic, so an import cannot fail on a missing API key.

    This used to be "the AI is unavailable, fall back". There is no AI in this
    path any more: the supported export has stable headers, and asking a model to
    guess them made the same file import differently on different days. Nothing
    is stubbed here — a real end-to-end run with no provider configured.
    """
    fixture = await Fixture().setup()
    try:
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(CSV_UTF8))
        )
        assert preview["provider"] == "deterministic"
        assert preview["counts"]["to_import"] == 2
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["counts"]["leads_created"] == 2
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_nonstandard_columns_import_end_to_end_without_order_dependency() -> None:
    fixture = await Fixture().setup()
    try:
        csv_text = (
            "БИН;Связаться;ФИО клиента;Сфера деятельности\n"
            "001234567890;+77010000001;Айгуль;Оптовая торговля\n"
        )
        preview = await create_preview(
            fixture.session,
            fixture.actor,
            ImportPreviewRequest(csv_base64=b64(csv_text), filename="any-order.csv"),
        )
        mapping = {
            column["header"]: column["maps_to"]
            for column in preview["preview"]["column_mapping"]
        }
        assert mapping["Связаться"] == "contact.phone"
        assert mapping["ФИО клиента"] == "contact.first_name"
        assert mapping["Сфера деятельности"] == "company.okved"
        assert mapping["БИН"].startswith("custom:import_")

        await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        contact = (await fixture.session.execute(select(Contact))).scalars().one()
        lead = (await fixture.session.execute(select(Lead))).scalars().one()
        assert contact.first_name == "Айгуль"
        assert contact.phone == "+77010000001"
        assert "001234567890" in lead.custom_data.values()
        assert "Основной ОКЭД: Оптовая торговля" in (lead.notes or "")
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_the_same_file_always_produces_the_same_plan() -> None:
    """The property the deterministic planner exists to guarantee."""
    headers = ["Имя", "Телефон", "Email", "Компания", "Источник"]
    plans = [
        await planner_module.build_import_plan(
            headers=headers,
            rows=[{header: "x" for header in headers}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context=context,
        )
        for context in ("", "стоматология", "автосалон в Астане")
    ]
    # `business_context` and `rows` stay in the signature for the API contract but
    # must not change the answer.
    assert {plan.model_dump_json() for plan, _, _ in plans} == {plans[0][0].model_dump_json()}
    assert [provider for _, provider, _ in plans] == ["deterministic"] * 3
    assert [warning for _, _, warning in plans] == [None] * 3


@pytest.mark.asyncio
async def test_custom_field_values_are_coerced_and_persisted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        csv_text = "Имя;Телефон;Бюджет\nАйгуль;+77010000001;150000\n"
        stub_plan(
            monkeypatch,
            new_pipeline_plan(
                columns=[
                    {"header": "Имя", "maps_to": "contact.first_name"},
                    {"header": "Телефон", "maps_to": "contact.phone"},
                    {"header": "Бюджет", "maps_to": "custom:budget"},
                ],
                custom_fields=[
                    {
                        "key": "budget",
                        "name": "Бюджет",
                        "entity_type": "lead",
                        "field_type": "number",
                    }
                ],
            ),
        )
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(csv_text))
        )
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["counts"]["custom_fields_created"] == 1
        assert await _count(fixture.session, CustomField) == 1
        lead = (await fixture.session.execute(select(Lead))).scalars().first()
        assert lead is not None
        assert lead.custom_data == {"budget": 150000.0}
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_company_name_column_creates_or_reuses_a_company(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        csv_text = (
            "Имя;Телефон;Компания\n"
            "Айгуль;+77010000001;ТОО Ромашка\n"
            "Бауржан;+77010000002;ТОО Ромашка\n"
        )
        stub_plan(
            monkeypatch,
            new_pipeline_plan(
                columns=[
                    {"header": "Имя", "maps_to": "contact.first_name"},
                    {"header": "Телефон", "maps_to": "contact.phone"},
                    {"header": "Компания", "maps_to": "company.name"},
                ],
            ),
        )
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(csv_text))
        )
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["counts"]["companies_created"] == 1
        assert await _count(fixture.session, Company) == 1
        contacts = list((await fixture.session.execute(select(Contact))).scalars())
        assert all(c.company_id is not None for c in contacts)
        assert len({c.company_id for c in contacts}) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_wrong_tool_key_cannot_be_applied_through_csv_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_plan(monkeypatch, new_pipeline_plan())
        from app.models import RiskLevel
        from app.modules.hitl.service import create_pending_action

        pending = await create_pending_action(
            fixture.session,
            fixture.actor,
            "some_other_tool",
            {},
            RiskLevel.BULK,
            "unrelated",
        )
        with pytest.raises(HTTPException) as error:
            await apply_preview(fixture.session, fixture.actor, pending.id)
        assert error.value.status_code == 409
    finally:
        await fixture.close()


def test_a_whatsapp_only_sheet_still_produces_a_reachable_phone() -> None:
    """The two columns hold the same digits, and which one the planner picked is a
    judgement call -- a contact must not end up with a blank phone because of it."""
    plan = ImportPlan.model_validate(
        new_pipeline_plan(
            columns=[
                {"header": "Имя", "maps_to": "contact.first_name"},
                {"header": "Телефон", "maps_to": "contact.whatsapp"},
            ],
            dedupe_key="none",
        )
    )
    parsed = ParsedCSV(
        headers=["Имя", "Телефон"], rows=[{"Имя": "Айгуль", "Телефон": "+7 701 000 00 01"}]
    )
    contact = _normalize(parsed, plan).rows[0].contact
    assert contact["phone"] == "+7 701 000 00 01"
    assert contact["whatsapp"] == "+7 701 000 00 01"


def test_a_phone_only_sheet_is_reachable_on_whatsapp() -> None:
    plan = ImportPlan.model_validate(new_pipeline_plan(dedupe_key="none"))
    parsed = ParsedCSV(
        headers=["Имя", "Телефон", "Email", "Статус"],
        rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
    )
    assert _normalize(parsed, plan).rows[0].contact["whatsapp"] == "+77010000001"


def test_a_whatsapp_handle_is_not_mistaken_for_a_phone_number() -> None:
    """A WhatsApp column may hold a link or a handle; copying that into `phone`
    would put an undialable value in front of the operator."""
    plan = ImportPlan.model_validate(
        new_pipeline_plan(
            columns=[
                {"header": "Имя", "maps_to": "contact.first_name"},
                {"header": "Телефон", "maps_to": "contact.whatsapp"},
            ],
            dedupe_key="none",
        )
    )
    parsed = ParsedCSV(
        headers=["Имя", "Телефон"], rows=[{"Имя": "Айгуль", "Телефон": "wa.me/aigul"}]
    )
    assert "phone" not in _normalize(parsed, plan).rows[0].contact


def test_a_business_to_business_sheet_is_titled_by_the_organisation() -> None:
    """A clinic list names both the clinic and a person. The deal is with the
    clinic, so titling the card by the person hides the client's identity -- the
    contact's name is already shown next to it."""
    plan = ImportPlan.model_validate(
        new_pipeline_plan(
            columns=[
                {"header": "clinic_name", "maps_to": "company.name"},
                {"header": "contact_name", "maps_to": "contact.first_name"},
                {"header": "whatsapp", "maps_to": "contact.whatsapp"},
            ],
            dedupe_key="whatsapp",
        )
    )
    parsed = ParsedCSV(
        headers=["clinic_name", "contact_name", "whatsapp"],
        rows=[
            {
                "clinic_name": "Genesis Denistry, Doctor Dent",
                "contact_name": "Жакупов Рашид Газизович",
                "whatsapp": "77022378030",
            }
        ],
    )
    row = _normalize(parsed, plan).rows[0]
    assert row.lead_title == "Genesis Denistry, Doctor Dent"
    assert row.contact["first_name"] == "Жакупов Рашид Газизович"
    assert row.company_name == "Genesis Denistry, Doctor Dent"


def test_a_sheet_with_only_people_still_titles_by_the_person() -> None:
    plan = ImportPlan.model_validate(new_pipeline_plan(dedupe_key="none"))
    parsed = ParsedCSV(
        headers=["Имя", "Телефон", "Email", "Статус"],
        rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
    )
    assert _normalize(parsed, plan).rows[0].lead_title == "Айгуль"


def test_a_skipped_row_says_which_half_is_missing() -> None:
    """A bare count leaves the owner with a file they can see is full and no way
    to tell what the import disagreed with."""
    plan = ImportPlan.model_validate(new_pipeline_plan(dedupe_key="none"))
    parsed = ParsedCSV(
        headers=["Имя", "Телефон", "Email", "Статус"],
        rows=[
            {"Имя": "Айгуль", "Телефон": "", "Email": "", "Статус": ""},
            {"Имя": "", "Телефон": "+77010000002", "Email": "", "Статус": ""},
        ],
    )
    reasons = [row["reason"] for row in _normalize(parsed, plan).invalid]
    assert reasons == ["Нет телефона, email или WhatsApp", "Нет имени клиента"]
