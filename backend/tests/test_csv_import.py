"""AI-assisted CSV import: parsing, planning, preview and atomic apply.

Mirrors test_onboarding.py's shape: the AI call is stubbed at the planner's own
imported name, a preview must create zero CRM objects, and apply must be atomic --
cancelled, invalid or failed leaves nothing behind.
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
from app.modules.ai_agent.provider import AIProviderUnavailable
from app.modules.csv_import import planner as planner_module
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
    async def fake(**_: Any) -> dict[str, Any]:
        return plan

    monkeypatch.setattr(planner_module, "structured_response", fake)


def stub_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(**_: Any) -> dict[str, Any]:
        raise AIProviderUnavailable("no key in tests")

    monkeypatch.setattr(planner_module, "structured_response", fake)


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
                "ai": {"ai_enabled": False, "questions_enabled": False, "goal": ""},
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


async def test_an_invalid_plan_is_retried_with_the_validation_errors() -> None:
    """A cross-field rule (template only for send_template) cannot live in the
    schema, so the model can only learn it from the rejection. One correction
    round must save the funnel instead of discarding it for the fallback."""
    seen: list[str] = []
    broken = new_pipeline_plan()
    broken["stages"][0]["ai"] = {
        "goal": "Связаться",
        "scenarios": [{"trigger": "greeting", "action": "reply", "template": "hello"}],
    }

    async def fake(**kwargs: Any) -> dict[str, Any]:
        seen.append(str(kwargs["user_input"]))
        return broken if len(seen) == 1 else new_pipeline_plan()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, provider, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert (provider, warning) == ("openai", None)
    assert plan.pipeline_name == "Импортированные клиенты"
    assert len(seen) == 2
    assert "template is only valid" in seen[1]
    assert "rejected" in seen[1]


async def test_a_still_broken_scenario_is_dropped_rather_than_the_whole_funnel() -> None:
    """One malformed scenario says nothing about the other stages, the column
    mapping, or the clients waiting behind them. After the correction round, the
    offending element alone is given up -- falling back to three generic stages
    would throw away work that is entirely valid."""
    calls = 0

    def broken() -> dict[str, Any]:
        plan = new_pipeline_plan()
        plan["stages"][0]["ai"] = {
            "goal": "Связаться",
            "transition": {"on_complete": "next"},
            "scenarios": [
                {"trigger": "greeting", "action": "reply", "template": "hello"},
                {"trigger": "price_requested", "action": "reply"},
            ],
        }
        return plan

    async def fake(**_: Any) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return broken()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, provider, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert calls == 2, "the model still gets exactly one correction round"
    assert provider == "openai"
    # The funnel, the goal and the valid scenario all survive; only the rejected
    # scenario is gone, and the owner is told which stage to check.
    assert [stage.name for stage in plan.stages] == ["Новые", "Клиент"]
    assert plan.stages[0].ai.goal == "Связаться"
    assert [rule.trigger for rule in plan.stages[0].ai.scenarios] == ["price_requested"]
    assert warning is not None and "Новые" in warning


async def test_a_stage_broken_as_a_whole_keeps_its_place_in_the_funnel() -> None:
    """When the failure is about the stage rather than one of its lists, its
    agent configuration is neutralised -- the stage stays, visibly inert, where
    the owner can fix it, instead of vanishing from the funnel."""

    def broken() -> dict[str, Any]:
        plan = new_pipeline_plan()
        # ai_enabled with no required_fields and on_complete 'stay' can never advance.
        plan["stages"][0]["ai"] = {"goal": "Связаться", "transition": {"on_complete": "stay"}}
        return plan

    async def fake(**_: Any) -> dict[str, Any]:
        return broken()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, provider, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert provider == "openai"
    assert [stage.name for stage in plan.stages] == ["Новые", "Клиент"]
    assert plan.stages[0].ai.goal == "Связаться"
    assert warning is not None and "Новые" in warning


async def test_a_plan_broken_beyond_repair_still_falls_back() -> None:
    """Salvaging is for slips, not for a plan that is wrong throughout: past the
    repair budget the conservative fallback is still the right answer."""

    async def fake(**_: Any) -> dict[str, Any]:
        plan = new_pipeline_plan()
        plan["columns"] = [{"header": "Имя", "maps_to": "custom:never_declared"}]
        return plan

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        _, provider, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert provider == "deterministic_fallback"
    assert warning is not None and "invalid" in warning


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
async def test_ai_unavailable_falls_back_to_deterministic_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_unavailable(monkeypatch)
        preview = await create_preview(
            fixture.session, fixture.actor, ImportPreviewRequest(csv_base64=b64(CSV_UTF8))
        )
        assert preview["provider"] == "deterministic_fallback"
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


async def test_a_repair_records_why_the_element_was_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The dropped element is gone from the plan, so the rejection that explains
    which prompt rule the model missed exists only in the log."""

    def broken() -> dict[str, Any]:
        plan = new_pipeline_plan()
        plan["stages"][0]["ai"] = {
            "goal": "Связаться",
            "transition": {"on_complete": "next"},
            "scenarios": [{"trigger": "moved_closed", "action": "reply"}],
        }
        return plan

    async def fake(**_: Any) -> dict[str, Any]:
        return broken()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    logged = capsys.readouterr().out
    assert "csv_import_plan_repaired" in logged
    # The path and the rule are what make the log actionable: they name the field
    # and the prompt rule the model missed.
    assert "stages.0.ai.scenarios.0" in logged
    assert "must stop the conversation" in logged


async def test_a_plan_mapping_no_contact_channel_is_repaired_from_the_data() -> None:
    """Every row needs a phone, email or WhatsApp. A plan that maps none rejects
    the entire file -- and the data settles what the planner got wrong: a column
    of phone numbers is a phone column whatever it was labelled."""

    async def fake(**_: Any) -> dict[str, Any]:
        return new_pipeline_plan(
            columns=[
                {"header": "clinic_name", "maps_to": "company.name"},
                {"header": "contact_name", "maps_to": "contact.first_name"},
                {"header": "whatsapp", "maps_to": "skip"},
            ],
            dedupe_key="none",
        )

    rows = [
        {"clinic_name": "Demokrat", "contact_name": "Жакупов Рашид", "whatsapp": "77711360858"},
        {"clinic_name": "VIP Dent", "contact_name": "Утегенов Айбек", "whatsapp": "77071778989"},
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, provider, warning = await planner_module.build_import_plan(
            headers=["clinic_name", "contact_name", "whatsapp"],
            rows=rows,
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert provider == "openai"
    assert {column.header: column.maps_to for column in plan.columns}["whatsapp"] == (
        "contact.whatsapp"
    )
    assert warning is not None and "whatsapp" in warning

    # And the file now imports instead of being rejected whole.
    parsed = ParsedCSV(headers=["clinic_name", "contact_name", "whatsapp"], rows=rows)
    normalized = _normalize(parsed, plan)
    assert len(normalized.rows) == 2
    assert normalized.invalid == []


async def test_an_already_mapped_contact_channel_is_left_alone() -> None:
    """The repair exists for a plan with no channel at all; it must not second-
    guess a planner that already mapped one."""

    async def fake(**_: Any) -> dict[str, Any]:
        return new_pipeline_plan()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, _, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": "новый"}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert {column.header: column.maps_to for column in plan.columns}["Статус"] == "skip"
    assert warning is None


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


async def test_an_organisation_column_filed_as_a_custom_field_is_promoted() -> None:
    """The column naming the client's business is what a card is titled by. Left
    in a custom field it is invisible everywhere that matters, and every card
    falls back to the contact person's name."""

    async def fake(**_: Any) -> dict[str, Any]:
        return new_pipeline_plan(
            columns=[
                {"header": "clinic_name", "maps_to": "custom:clinic_names"},
                {"header": "contact_name", "maps_to": "contact.first_name"},
                {"header": "whatsapp", "maps_to": "contact.whatsapp"},
            ],
            custom_fields=[
                {
                    "key": "clinic_names",
                    "name": "Клиника",
                    "entity_type": "lead",
                    "field_type": "text",
                }
            ],
            dedupe_key="whatsapp",
        )

    rows = [{"clinic_name": "Demokrat", "contact_name": "Жакупов Рашид", "whatsapp": "77711360858"}]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, _, warning = await planner_module.build_import_plan(
            headers=["clinic_name", "contact_name", "whatsapp"],
            rows=rows,
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert {column.header: column.maps_to for column in plan.columns}["clinic_name"] == (
        "company.name"
    )
    assert warning is not None and "clinic_name" in warning

    # And the card is now titled by the clinic rather than by the person.
    parsed = ParsedCSV(headers=["clinic_name", "contact_name", "whatsapp"], rows=rows)
    row = _normalize(parsed, plan).rows[0]
    assert row.lead_title == "Demokrat"
    assert row.contact["first_name"] == "Жакупов Рашид"


async def test_a_company_column_the_planner_mapped_correctly_is_left_alone() -> None:
    async def fake(**_: Any) -> dict[str, Any]:
        return new_pipeline_plan(
            columns=[
                {"header": "clinic_name", "maps_to": "company.name"},
                {"header": "contact_name", "maps_to": "contact.first_name"},
                {"header": "whatsapp", "maps_to": "contact.whatsapp"},
            ],
            dedupe_key="whatsapp",
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        _, _, warning = await planner_module.build_import_plan(
            headers=["clinic_name", "contact_name", "whatsapp"],
            rows=[{"clinic_name": "Demokrat", "contact_name": "Ж", "whatsapp": "77711360858"}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert warning is None


async def test_a_closing_stage_falling_silent_is_not_reported_as_lost_work() -> None:
    """A WON/LOST stage is meant to be silent -- there is nothing left to pursue
    once a deal closes. Reaching that state is the intended configuration, so
    sending the owner to the editor over it is a false alarm."""

    async def fake(**_: Any) -> dict[str, Any]:
        plan = new_pipeline_plan()
        # A closing stage the model wrongly left driving: ai_enabled with no
        # required_fields and on_complete 'stay' can never advance.
        plan["stages"][1]["ai"] = {"goal": "Дожать", "transition": {"on_complete": "stay"}}
        return plan

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        plan, provider, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert provider == "openai"
    assert warning is None, "the owner has nothing to check on a closed-deal stage"
    # The stage is still there, and now correctly silent.
    assert [stage.name for stage in plan.stages] == ["Новые", "Клиент"]
    assert plan.stages[1].ai.ai_enabled is False


async def test_silent_repairs_still_consume_the_repair_budget() -> None:
    """A plan needing endless repairs must stop at the budget even when none of
    them are worth reporting -- otherwise it loops instead of falling back."""

    async def fake(**_: Any) -> dict[str, Any]:
        plan = new_pipeline_plan()
        plan["stages"] = [
            {
                "name": f"Этап {index}",
                "probability": 0,
                "type": "LOST",
                "ai": {"goal": "Дожать", "transition": {"on_complete": "stay"}},
            }
            for index in range(planner_module.MAX_REPAIRS + 2)
        ]
        return plan

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(planner_module, "structured_response", fake)
        _, provider, warning = await planner_module.build_import_plan(
            headers=["Имя", "Телефон", "Email", "Статус"],
            rows=[{"Имя": "Айгуль", "Телефон": "+77010000001", "Email": "", "Статус": ""}],
            pipeline_id=None,
            existing_pipeline=None,
            business_context="",
        )

    assert provider == "deterministic_fallback"
    assert warning is not None and "invalid" in warning
