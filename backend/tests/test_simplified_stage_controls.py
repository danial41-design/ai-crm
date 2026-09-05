from datetime import UTC, datetime, timedelta

import pytest

from app.modules.engine import schedule, touch
from app.modules.engine.llm import allowed_triggers, build_instructions
from app.modules.engine.schemas import TurnResult
from app.modules.organizations import service as org_service
from app.modules.pipelines.stage_config import StageConfig
from app.shared.time import as_utc, utcnow
from tests.test_engine import Fixture, run, stub_reply, stub_send


@pytest.fixture
async def fixture():
    instance = await Fixture().setup()
    try:
        yield instance
    finally:
        await instance.close()


def config_with_legacy_controls():
    return StageConfig.model_validate(
        {
            "goal": "Согласовать встречу",
            "strategy_steps": ["LEGACY_STRATEGY_MUST_NOT_REACH_MODEL"],
            "touch": {"enabled": True, "delay_hours": 24, "max_touches": 3, "quiet_hours": [0, 23]},
        }
    )


def test_legacy_strategy_is_absent_from_both_message_prompts():
    config = config_with_legacy_controls()
    reply = build_instructions(config, allowed_triggers(config), "BUSINESS_CONTEXT")
    followup = touch._instructions(
        config, 1, 3, is_first_contact=False, business_context="BUSINESS_CONTEXT"
    )
    for prompt in (reply, followup):
        assert "LEGACY_STRATEGY_MUST_NOT_REACH_MODEL" not in prompt
        assert "BUSINESS_CONTEXT" in prompt and config.goal in prompt


async def due_lead(fixture):
    pipeline, stage, _ = await fixture.add_pipeline(config_with_legacy_controls())
    contact, lead = await fixture.add_lead(pipeline, stage)
    state = await schedule.ensure_state(fixture.session, lead, stage)
    state.first_touch_at = utcnow() - timedelta(days=2)
    state.last_touch_at = state.first_touch_at
    state.scheduled_for = utcnow() - timedelta(minutes=1)
    state.next_attempt_at = state.scheduled_for
    await fixture.session.commit()
    return contact, lead, stage


async def test_legacy_stage_night_flag_does_not_block_proactive_send(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    _, lead, _ = await due_lead(fixture)

    def obsolete_guard(*args):
        raise AssertionError("Stage quiet hours must no longer be consulted")

    async def draft(**kwargs):
        return "Удобно обсудить встречу?"

    monkeypatch.setattr(touch, "in_quiet_hours", obsolete_guard)
    monkeypatch.setattr(touch, "_draft", draft)
    result = await touch.run_touch(fixture.session, fixture.organization.id, lead.id)
    assert result.status == "sent", result.reason
    assert sent == ["Удобно обсудить встречу?"]


async def test_only_organization_hours_block_initiative(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    _, lead, _ = await due_lead(fixture)
    fixture.organization.timezone = "UTC"
    fixture.organization.settings = {"autopilot": {"active_hours": [9, 18]}}
    await fixture.session.commit()
    monkeypatch.setattr(org_service, "utcnow", lambda: datetime(2026, 9, 3, 2, tzinfo=UTC))
    result = await touch.run_touch(fixture.session, fixture.organization.id, lead.id)
    assert result.reason == "outside organization active hours"
    assert not sent


async def test_autoresponder_replies_outside_initiative_hours(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Могу рассказать подробнее."))
    contact, lead, _ = await due_lead(fixture)
    fixture.organization.timezone = "UTC"
    fixture.organization.settings = {"autopilot": {"active_hours": [9, 18]}}
    await fixture.session.commit()
    monkeypatch.setattr(org_service, "utcnow", lambda: datetime(2026, 9, 3, 2, tzinfo=UTC))
    assert not org_service.in_active_hours((9, 18), "UTC")
    incoming = await fixture.inbound(contact, lead, "Расскажите подробнее")
    outcome = await run(fixture, lead, incoming)
    assert outcome.reply_sent
    assert sent == ["Могу рассказать подробнее."]


async def test_24_hour_interval_with_limit_three_stops_without_deleting(fixture):
    pipeline, stage, _ = await fixture.add_pipeline(config_with_legacy_controls())
    _, lead = await fixture.add_lead(pipeline, stage)
    start = utcnow()
    state = await schedule.schedule_after_success(
        fixture.session,
        lead,
        stage,
        sent_at=start,
        is_initial=True,
    )
    assert state.touches_sent == 0
    for day in range(1, 4):
        assert as_utc(state.next_attempt_at) == start + timedelta(days=day)
        await schedule.schedule_after_success(
            fixture.session,
            lead,
            stage,
            sent_at=start + timedelta(days=day),
        )
    assert state.touches_sent == 3
    assert state.next_attempt_at is None
    assert state.touch_status == schedule.COMPLETED
    assert lead in fixture.session


def test_new_funnels_no_longer_generate_strategy_steps():
    from app.modules.csv_import.planner import deterministic_plan
    from app.modules.onboarding.service import fallback_blueprint

    imported = deterministic_plan(headers=["phone"], pipeline_id=None, existing_pipeline=None)
    for plan in (imported, fallback_blueprint()):
        assert all(stage.ai.strategy_steps == [] for stage in plan.stages)


def test_removed_first_touch_delay_is_ignored_for_old_stage_json():
    config = StageConfig.model_validate(
        {"goal": "Согласовать встречу", "touch": {"initial_delay_minutes": 240}}
    )
    assert not hasattr(config.touch, "initial_delay_minutes")
