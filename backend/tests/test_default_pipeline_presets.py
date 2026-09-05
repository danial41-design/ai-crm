"""The same tenant-editable scenarios drive setup, CSV import, UI and execution."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models import LeadAutopilotState, PipelineStage, PipelineTransition
from app.modules.ai_agent.provider import AIProviderUnavailable
from app.modules.csv_import import planner
from app.modules.csv_import.service import _resolve_or_create_pipeline
from app.modules.engine import llm
from app.modules.engine.schemas import TurnResult
from app.modules.onboarding.service import apply_preview, create_preview, fallback_blueprint
from app.modules.pipelines.defaults import (
    DEFAULT_STAGES,
    default_stage_config,
    default_stage_presets,
)
from app.modules.pipelines.router import agent_config_vocabulary
from app.modules.pipelines.schemas import PipelineCreate
from app.modules.pipelines.service import create_pipeline, update_stage
from app.modules.pipelines.stage_config import StageConfig, read_stage_config, unknown_target_stages
from app.shared.time import as_utc, utcnow
from tests.test_engine import Fixture, run, stub_reply, stub_send
from tests.test_onboarding import Fixture as OnboardingFixture


@pytest.fixture
async def fixture():
    instance = await Fixture().setup()
    try:
        yield instance
    finally:
        await instance.close()


def test_presets_are_valid_complete_isolated_and_use_only_visible_actions():
    presets = default_stage_presets()
    names = {item["name"] for item in presets}
    assert [item["name"] for item in presets] == [item[0] for item in DEFAULT_STAGES]
    for item in presets:
        config = StageConfig.model_validate(item["ai"])
        assert not unknown_target_stages(config, names)
        assert config.goal and not config.required_fields and not config.strategy_steps
        assert config.transition.on_complete == "stay"
        assert not config.transition.require_all_fields
        if item["type"] != "OPEN":
            assert not config.scenarios and not config.ai_enabled and not config.touch.enabled
            continue
        assert len(config.scenarios) == 15
        assert config.ai_enabled and config.touch.enabled
        assert config.touch.delay_hours == 24 and config.touch.max_touches == 3
        assert {rule.action.value for rule in config.scenarios} <= {
            "reply",
            "send_template",
            "silent",
            "reply_stop",
            "stop",
            "handoff",
        }
        assert {rule.next_action for rule in config.scenarios} <= {
            "stage_interval",
            "progressive",
            "stop",
            "client_time",
            "after_delay",
        }
        assert all(rule.event_description for rule in config.scenarios)
        assert config.scenario_for("materials_requested") is None
        assert config.scenario_for("price_requested") is not None
        assert config.scenario_for("trial_agreed").target_stage == "Успех"
        assert config.scenario_for("trial_agreed").next_action == "stop"
    presets[0]["ai"]["scenarios"][0]["event_description"] = "Tenant A changed it"
    presets[0]["ai"]["touch"]["delay_hours"] = 72
    fresh = default_stage_presets()[0]["ai"]
    assert fresh["scenarios"][0]["event_description"] != "Tenant A changed it"
    assert fresh["touch"]["delay_hours"] == 24
    assert not default_stage_config("Произвольный этап").ai_enabled


def test_onboarding_and_csv_fallback_share_the_exact_configurations():
    blueprint = fallback_blueprint()
    imported = planner.deterministic_plan(
        headers=["phone"], pipeline_id=None, existing_pipeline=None
    )
    assert [stage.model_dump(mode="json") for stage in blueprint.stages] == default_stage_presets()
    assert [stage.model_dump(mode="json") for stage in imported.stages] == default_stage_presets()


@pytest.mark.parametrize("available", [True, False])
async def test_csv_uses_presets_with_or_without_provider(monkeypatch, available):
    raw = planner.deterministic_plan(
        headers=["phone"], pipeline_id=None, existing_pipeline=None
    ).model_dump(mode="json")
    raw["stages"][0]["ai"]["goal"] = "An LLM should not replace the agreed goal"
    raw["stages"][0]["ai"]["scenarios"] = []

    async def provider(**kwargs):
        if not available:
            raise AIProviderUnavailable("offline test")
        return raw

    monkeypatch.setattr(planner, "structured_response", provider)
    plan, _, _ = await planner.build_import_plan(
        headers=["phone"],
        rows=[{"phone": "+77010000001"}],
        pipeline_id=None,
        existing_pipeline=None,
        business_context="Компания теста",
    )
    assert [stage.model_dump(mode="json") for stage in plan.stages] == default_stage_presets()


async def test_real_onboarding_persists_defaults_and_business_context():
    fixture = await OnboardingFixture().setup()
    try:
        description = "Компания продаёт услуги. Цель — согласовать демонстрацию продукта."
        preview = await create_preview(fixture.session, fixture.actor, description)
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        stages = list(
            (
                await fixture.session.scalars(
                    select(PipelineStage)
                    .where(PipelineStage.pipeline_id == UUID(result["pipeline_id"]))
                    .order_by(PipelineStage.position)
                )
            ).all()
        )
        assert [stage.settings["ai"] for stage in stages] == [
            item["ai"] for item in default_stage_presets()
        ]
        assert fixture.organization.settings["autopilot"]["business_context"] == description
    finally:
        await fixture.close()


async def make_pipeline(fixture):
    pipeline = await create_pipeline(
        fixture.session,
        fixture.actor,
        PipelineCreate(name=f"Тестовая воронка {uuid4().hex}", use_default_stages=True),
    )
    return pipeline, {stage.name: stage for stage in pipeline.stages}


async def test_ui_vocabulary_and_manual_creation_use_same_defaults(fixture):
    vocabulary = await agent_config_vocabulary(fixture.actor)
    assert vocabulary["stage_presets"] == default_stage_presets()
    pipeline, stages = await make_pipeline(fixture)
    assert len(stages) == 5
    for item in default_stage_presets():
        assert stages[item["name"]].settings["ai"] == item["ai"]
    edges = list(
        (
            await fixture.session.scalars(
                select(PipelineTransition).where(PipelineTransition.pipeline_id == pipeline.id)
            )
        ).all()
    )
    for name in ("Новые", "Первый контакт", "Привлечение"):
        for rule in read_stage_config(stages[name].settings).scenarios:
            if rule.target_stage:
                assert any(
                    edge.enabled
                    and edge.source_stage_id == stages[name].id
                    and edge.target_stage_id == stages[rule.target_stage].id
                    for edge in edges
                )


async def test_existing_settings_survive_new_pipelines_and_csv_import(fixture):
    pipeline, stages = await make_pipeline(fixture)
    changed = default_stage_config("Новые")
    changed.goal = "Собственная цель пользователя"
    changed.scenarios = []
    changed.touch.delay_hours = 72
    await update_stage(
        fixture.session,
        fixture.actor,
        stages["Новые"].id,
        values={"settings": {"ai": changed.to_settings(), "color": "green"}},
        reason="Tenant customization",
    )
    _, new_stages = await make_pipeline(fixture)
    plan = planner.deterministic_plan(
        headers=["phone"],
        pipeline_id=pipeline.id,
        existing_pipeline={"stages": [{"name": name} for name in stages]},
    )
    _, reused = await _resolve_or_create_pipeline(fixture.session, fixture.actor, pipeline.id, plan)
    assert reused["Новые"].settings == {"ai": changed.to_settings(), "color": "green"}
    assert new_stages["Новые"].settings["ai"] == default_stage_config("Новые").to_settings()


async def test_default_stage_flag_cannot_override_an_explicit_pipeline(fixture):
    for payload in (
        {"entity_type": "deal"},
        {"stages": [{"name": "Custom", "position": 0}]},
    ):
        with pytest.raises(HTTPException) as error:
            await create_pipeline(
                fixture.session,
                fixture.actor,
                PipelineCreate(name="Custom", use_default_stages=True, **payload),
            )
        assert error.value.status_code == 422


@pytest.mark.parametrize(
    "stage_name,trigger,target",
    [
        ("Новые", "price_requested", "Первый контакт"),
        ("Новые", "high_interest", "Первый контакт"),
        ("Первый контакт", "price_requested", "Первый контакт"),
        ("Первый контакт", "facts_learned", "Привлечение"),
        ("Первый контакт", "objection", "Привлечение"),
        ("Привлечение", "facts_learned", "Привлечение"),
        ("Привлечение", "price_requested", "Привлечение"),
        ("Новые", "trial_agreed", "Успех"),
        ("Первый контакт", "trial_agreed", "Успех"),
        ("Привлечение", "trial_agreed", "Успех"),
    ],
)
async def test_persisted_scenario_executes_its_stage_transition(
    fixture,
    monkeypatch,
    stage_name,
    trigger,
    target,
):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger=trigger, reply="Согласуем детали."))
    pipeline, stages = await make_pipeline(fixture)
    contact, lead = await fixture.add_lead(pipeline, stages[stage_name])
    incoming = await fixture.inbound(contact, lead, "Хочу обсудить предложение")
    result = await run(fixture, lead, incoming)
    assert result.reply_sent and sent == ["Согласуем детали."]
    assert result.stage_moved == (target != stage_name)
    assert lead.stage_id == stages[target].id
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    if target == "Успех":
        # Lead.status is independent from the pipeline stage type in this CRM.
        assert stages[target].type == "WON" and state.next_attempt_at is None
        later = await fixture.inbound(contact, lead, "Спасибо")
        stopped = await run(fixture, lead, later)
        assert stopped.status == "skipped" and not stopped.reply_sent
        assert sent == ["Согласуем детали."]
    else:
        assert lead.status == "OPEN" and state.next_attempt_at is not None
        assert state.followup_plan.get("mode", "stage_interval") == (
            "progressive" if trigger == "objection" else "stage_interval"
        )


@pytest.mark.parametrize(
    "trigger,reply_expected,paused,mode",
    [
        ("hard_refusal", False, True, None),
        ("never_contact", False, True, None),
        ("wrong_contact", True, True, None),
        ("event_human_requested", False, True, None),
        ("will_review", True, False, "progressive"),
        ("event_auto_reply", False, False, "progressive"),
        ("acknowledgement", False, False, "stage_interval"),
        ("client_time_requested", True, False, "client_time"),
    ],
)
async def test_default_reply_silence_pause_and_waiting_are_real_backend_actions(
    fixture,
    monkeypatch,
    trigger,
    reply_expected,
    paused,
    mode,
):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    date = utcnow() + timedelta(days=2)
    stub_reply(
        monkeypatch, TurnResult(trigger=trigger, reply="Понял.", followup_at=date.isoformat())
    )
    pipeline, stages = await make_pipeline(fixture)
    contact, lead = await fixture.add_lead(pipeline, stages["Новые"])
    incoming = await fixture.inbound(contact, lead, "Сообщение клиента")
    result = await run(fixture, lead, incoming)
    assert result.reply_sent == reply_expected
    assert bool(sent) == reply_expected and lead.ai_paused == paused
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert state.attention_required == (trigger == "event_human_requested")
    if paused:
        assert state.next_attempt_at is None
    else:
        assert state.followup_plan.get("mode", "stage_interval") == mode
    if mode == "client_time":
        assert as_utc(state.next_attempt_at) == date
    if trigger == "wrong_contact":
        assert sent == ["Извините за беспокойство. Больше не будем писать."]


def test_classifier_receives_reply_guidance_without_overlapping_legacy_categories():
    config = default_stage_config("Новые")
    triggers = llm.allowed_triggers(config)
    assert "materials_requested" not in triggers
    assert "reschedule_requested" not in triggers
    assert "no_current_need" not in triggers
    instructions = llm.build_instructions(config, triggers, "Business context")
    for rule in config.scenarios:
        assert rule.event_description in instructions
        assert rule.instruction in instructions
    assert "conditional 'I will buy if...'" in instructions
    assert "exactly one event" in instructions
    assert "Do not pretend to be human" in instructions


async def test_price_rule_gets_knowledge_content_not_only_a_file_title(fixture, monkeypatch):
    from app.modules.engine import turn
    from app.modules.knowledge.retrieval import Fragment

    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="price_requested", reply="Тариф 15000 KZT."))
    pipeline, stages = await make_pipeline(fixture)
    contact, lead = await fixture.add_lead(pipeline, stages["Новые"])

    async def search(session, organization_id, query, **kwargs):
        assert organization_id == fixture.organization.id
        return [
            Fragment(
                asset_id=lead.id,
                title="Прайс",
                kind="text",
                tags=[],
                content="Тариф 15000 KZT в месяц",
                score=1.0,
                sendable=False,
                send_conditions=None,
                file_name="price.txt",
                media_type="text/plain",
                byte_size=25,
                already_sent=False,
            )
        ]

    monkeypatch.setattr(turn, "search_materials", search)
    incoming = await fixture.inbound(contact, lead, "Сколько стоит?")
    await run(fixture, lead, incoming)
    assert "Тариф 15000 KZT в месяц" in calls[0]["knowledge_context"]
    assert calls[0]["available_material"] is None
