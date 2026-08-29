"""Stage agent configuration: the write path fails loudly, the read path fails closed."""

from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import Base, Organization, Pipeline, PipelineStage
from app.modules.pipelines.schemas import StageCreate, StageUpdate
from app.modules.pipelines.service import create_stage, update_stage
from app.modules.pipelines.stage_config import (
    SETTINGS_KEY,
    FactScope,
    ScenarioPriority,
    StageConfig,
    consistency_rules,
    language_rule,
    priority_for,
    read_stage_config,
    unknown_target_stages,
    vocabulary,
    write_stage_config,
)

VALID: dict[str, object] = {
    "goal": "Установить контакт и понять задачу",
    "strategy_steps": ["Представиться", "Выяснить роль", "Выяснить задачу"],
    "required_fields": [
        {
            "key": "contact_role",
            "scope": "contact",
            "question": "Подскажите, вы принимаете решение по закупкам?",
            "priority": 10,
        },
        {
            "key": "budget",
            "scope": "lead",
            "question": "На какой бюджет ориентируетесь?",
            "priority": 50,
            "askable": False,
        },
    ],
    "scenarios": [
        {"trigger": "price_requested", "action": "send_template", "template": "price"},
        {"trigger": "never_contact", "action": "stop"},
    ],
    "transition": {"require_all_fields": True, "on_complete": "next"},
    "touch": {"delay_hours": 24, "max_touches": 3, "quiet_hours": [22, 9]},
}


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


def actor(organization_id: UUID) -> ActorContext:
    return ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=organization_id,
        permissions=frozenset({"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=RecordScope.ALL,
    )


# --- schema ---------------------------------------------------------------


def test_full_configuration_round_trips_through_settings() -> None:
    config = StageConfig.model_validate(VALID)
    settings = write_stage_config({"color": "#fff"}, config)

    assert settings["color"] == "#fff", "unrelated presentation state must survive"
    assert read_stage_config(settings) == config


def test_question_key_defaults_to_key_so_rewording_does_not_re_ask() -> None:
    config = StageConfig.model_validate(VALID)
    assert [item.question_key for item in config.required_fields] == ["contact_role", "budget"]


def test_askable_fields_are_ordered_by_priority_and_exclude_unaskable() -> None:
    config = StageConfig.model_validate(VALID)
    assert [item.key for item in config.askable_fields()] == ["contact_role"]


def test_questions_disabled_stage_answers_scenarios_but_asks_nothing() -> None:
    config = StageConfig.model_validate({**VALID, "questions_enabled": False})
    assert config.askable_fields() == []
    assert config.scenario_for("price_requested") is not None


def test_goal_is_required_while_the_agent_is_enabled() -> None:
    with pytest.raises(ValidationError, match="goal is required"):
        StageConfig.model_validate({**VALID, "goal": "   "})


def test_duplicate_required_field_keys_are_rejected() -> None:
    duplicated = [VALID["required_fields"][0], VALID["required_fields"][0]]  # type: ignore[index]
    with pytest.raises(ValidationError, match="unique keys"):
        StageConfig.model_validate({**VALID, "required_fields": duplicated})


def test_duplicate_scenario_triggers_are_rejected() -> None:
    rule = {"trigger": "objection", "action": "reply"}
    with pytest.raises(ValidationError, match="unique triggers"):
        StageConfig.model_validate({**VALID, "scenarios": [rule, rule]})


def test_duplicate_strategy_steps_are_rejected_case_insensitively() -> None:
    with pytest.raises(ValidationError, match="unique"):
        StageConfig.model_validate({**VALID, "strategy_steps": ["Спросить", "спросить"]})


def test_send_template_without_a_template_is_rejected() -> None:
    with pytest.raises(ValidationError, match="requires a template"):
        StageConfig.model_validate(
            {**VALID, "scenarios": [{"trigger": "price_requested", "action": "send_template"}]}
        )


def test_template_on_a_non_sending_action_is_rejected() -> None:
    with pytest.raises(ValidationError, match="only valid for action"):
        StageConfig.model_validate(
            {**VALID, "scenarios": [{"trigger": "objection", "action": "reply", "template": "x"}]}
        )


def test_a_refusal_cannot_be_configured_to_keep_selling() -> None:
    """Safety triggers are not negotiable, whatever the tenant configures."""
    with pytest.raises(ValidationError, match="must stop the conversation"):
        StageConfig.model_validate(
            {**VALID, "scenarios": [{"trigger": "hard_refusal", "action": "reply"}]}
        )


def test_defer_without_a_delay_is_rejected() -> None:
    with pytest.raises(ValidationError, match="requires delay_value and delay_unit"):
        StageConfig.model_validate(
            {
                **VALID,
                "scenarios": [
                    {"trigger": "will_review", "action": "defer", "schedule": {"mode": "defer"}}
                ],
            }
        )


def test_quiet_hours_must_be_a_real_window() -> None:
    with pytest.raises(ValidationError, match="must differ"):
        StageConfig.model_validate({**VALID, "touch": {"quiet_hours": [9, 9]}})
    with pytest.raises(ValidationError):
        StageConfig.model_validate({**VALID, "touch": {"quiet_hours": [22, 25]}})


def test_unknown_keys_are_rejected_rather_than_silently_ignored() -> None:
    with pytest.raises(ValidationError):
        StageConfig.model_validate({**VALID, "gaol": "typo"})


def test_custom_triggers_are_allowed_for_any_vertical() -> None:
    config = StageConfig.model_validate(
        {**VALID, "scenarios": [{"trigger": "asked_for_showroom_visit", "action": "reply"}]}
    )
    rule = config.scenario_for("asked_for_showroom_visit")
    assert rule is not None and rule.priority == ScenarioPriority.NORMAL


def test_scopes_cover_organization_contact_and_lead_lifetimes() -> None:
    assert {scope.value for scope in FactScope} == {"organization", "contact", "lead"}


# --- priority -------------------------------------------------------------


def test_safety_outranks_every_configurable_directive() -> None:
    assert priority_for("never_contact", "reply") == ScenarioPriority.SAFETY
    assert priority_for("objection", "handoff") == ScenarioPriority.SAFETY
    assert priority_for("price_requested", "reply") == ScenarioPriority.EXPLICIT_REQUEST
    assert priority_for("trial_agreed", "reply") == ScenarioPriority.CONCRETE_ACTION
    assert priority_for("neutral", "reply") == ScenarioPriority.CONTEXTUAL_CONFIRMATION
    assert priority_for("acknowledgement", "silent") == ScenarioPriority.PASSIVE_ACK
    assert ScenarioPriority.SAFETY < ScenarioPriority.NORMAL


def test_a_stage_move_counts_as_a_concrete_action_only_when_it_speaks() -> None:
    assert priority_for("custom", "reply", "Переговоры") == ScenarioPriority.CONCRETE_ACTION
    assert priority_for("custom", "silent", "Переговоры") == ScenarioPriority.NORMAL


# --- read path fails closed ----------------------------------------------


@pytest.mark.parametrize(
    "settings",
    [None, {}, {SETTINGS_KEY: None}, {SETTINGS_KEY: "not-a-dict"}, {SETTINGS_KEY: {"goal": 42}}],
    ids=["none", "empty", "null-block", "wrong-type", "corrupt"],
)
def test_unreadable_configuration_makes_the_agent_silent(settings: dict[str, object]) -> None:
    config = read_stage_config(settings)

    assert config == StageConfig.disabled()
    assert config.ai_enabled is False
    assert config.askable_fields() == []
    assert config.scenario_for("price_requested") is None
    assert config.touch.enabled is False


def test_a_configuration_from_a_newer_schema_is_not_guessed_at() -> None:
    assert read_stage_config({SETTINGS_KEY: {**VALID, "version": 99}}).ai_enabled is False


# --- vocabulary -----------------------------------------------------------


def test_vocabulary_defaults_are_themselves_valid() -> None:
    """The editor's starting point must not be a configuration the API rejects."""
    published = vocabulary()
    assert StageConfig.model_validate(published["defaults"]).goal == "—"


def test_vocabulary_marks_safety_triggers_so_the_editor_can_lock_them() -> None:
    triggers = {item["value"]: item for item in vocabulary()["triggers"]}
    assert triggers["never_contact"]["safety"] is True
    assert triggers["never_contact"]["priority"] == "SAFETY"
    assert triggers["price_requested"]["safety"] is False


def test_vocabulary_actions_declare_whether_they_speak() -> None:
    actions = {item["value"]: item["sends_message"] for item in vocabulary()["actions"]}
    assert actions["reply"] is True
    assert actions["silent"] is False
    assert actions["stop"] is False


# --- cross-stage references ----------------------------------------------


def test_dangling_target_stages_are_reported() -> None:
    config = StageConfig.model_validate(
        {
            **VALID,
            "scenarios": [{"trigger": "high_interest", "action": "reply", "target_stage": "Тест"}],
            "transition": {"on_complete": "next", "target_stage": "Отказ"},
        }
    )
    assert unknown_target_stages(config, {"Новый", "Тест"}) == ["Отказ"]
    assert unknown_target_stages(config, {"Новый", "Тест", "отказ"}) == []


@pytest.mark.asyncio
async def test_creating_a_stage_that_routes_nowhere_is_rejected() -> None:
    session, engine = await make_session()
    async with session:
        org = Organization(
            name="Acme",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="test",
        )
        session.add(org)
        await session.flush()
        pipeline = Pipeline(organization_id=org.id, name="Sales", entity_type="lead")
        session.add(pipeline)
        await session.flush()
        session.add(
            PipelineStage(
                organization_id=org.id, pipeline_id=pipeline.id, name="Новый", position=0
            )
        )
        await session.commit()

        routed = {
            **VALID,
            "scenarios": [
                {"trigger": "high_interest", "action": "reply", "target_stage": "Не существует"}
            ],
        }
        with pytest.raises(HTTPException) as caught:
            await create_stage(
                session,
                actor(org.id),
                pipeline.id,
                StageCreate.model_validate(
                    {"name": "Переговоры", "position": 1, "settings": {SETTINGS_KEY: routed}}
                ),
            )
        assert caught.value.status_code == 422
        assert "Не существует" in str(caught.value.detail)

        stage = await create_stage(
            session,
            actor(org.id),
            pipeline.id,
            StageCreate.model_validate(
                {
                    "name": "Переговоры",
                    "position": 1,
                    "settings": {
                        SETTINGS_KEY: {
                            **VALID,
                            "scenarios": [
                                {
                                    "trigger": "high_interest",
                                    "action": "reply",
                                    "target_stage": "Новый",
                                }
                            ],
                        }
                    },
                }
            ),
        )
        assert read_stage_config(stage.settings).ai_enabled is True

        updated = await update_stage(
            session,
            actor(org.id),
            stage.id,
            values=StageUpdate.model_validate(
                {"settings": {SETTINGS_KEY: {**VALID, "scenarios": []}}, "reason": "Убрал маршрут"}
            ).model_dump(exclude_unset=True, exclude={"reason"}),
            reason="Убрал маршрут",
        )
        assert read_stage_config(dict(updated["settings"])).scenarios == []  # type: ignore[arg-type]
    await engine.dispose()


def test_every_prompt_that_asks_for_a_stage_config_carries_the_same_rules() -> None:
    """These rules live in @model_validators, so a model can only learn them from
    the prompt. Two callers drifting apart is exactly how a stage that "never
    advances" reached production: the onboarding prompt named the rule and the
    import prompt did not."""
    from app.modules.csv_import.planner import _instructions
    from app.modules.onboarding.service import _stage_ai_instructions

    rules = consistency_rules()
    assert rules in _instructions()
    assert rules in _stage_ai_instructions()


def test_the_rules_cover_the_validators_that_reject_a_whole_plan() -> None:
    """A validator without a matching sentence here is one no model is told about."""
    rules = consistency_rules().casefold()
    for phrase in (
        "never advance",
        "send_template",
        "snake_case",
        "unique",
        "delay_hours",
        "stop, reply_stop, handoff or silent",
        "won or lost",
    ):
        assert phrase.casefold() in rules, phrase


def test_every_prompt_that_asks_for_a_stage_config_sets_the_language() -> None:
    """A funnel is text the owner reads daily and wording the agent sends to their
    clients, so no caller may quietly let the model answer in English."""
    from app.modules.csv_import.planner import _instructions
    from app.modules.onboarding.service import _stage_ai_instructions

    rule = language_rule()
    assert rule in _instructions()
    assert rule in _stage_ai_instructions()


def test_a_required_field_carries_a_human_label_beside_its_identifier() -> None:
    """`key` is an ASCII identifier by construction and names the stored fact, so
    it cannot double as the owner's own wording -- without a label the editor has
    nothing to show a Russian-speaking owner but "interest_in_rent"."""
    config = StageConfig.model_validate(
        {
            **VALID,
            "required_fields": [
                {
                    "key": "interest_in_rent",
                    "label": "Интерес к аренде",
                    "scope": "lead",
                    "question": "Интересует ли вас аренда клиники?",
                }
            ],
        }
    )
    assert config.required_fields[0].label == "Интерес к аренде"
    # And it survives the settings round-trip the editor reads back.
    assert read_stage_config(write_stage_config({}, config)) == config


def test_a_stage_saved_before_labels_existed_still_reads() -> None:
    """Existing tenants' stages have no label; the read path must not fail closed
    on them and silence a working agent."""
    config = StageConfig.model_validate(VALID)
    assert read_stage_config(write_stage_config({}, config)).required_fields[0].label == ""
