"""Scenario -> durable plan -> delivery -> retry/cancel/delete, with no live messaging."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models import AuditLog, Lead, LeadAutopilotState
from app.modules.engine import schedule
from app.modules.engine.schemas import TurnResult
from app.modules.organizations.schemas import AutopilotOrgSettings, read_autopilot_settings
from app.modules.pipelines.stage_config import ScenarioRule, StageConfig
from app.shared.time import as_utc, utcnow
from tests.test_engine import Fixture, run, stub_reply, stub_send

NOW = datetime(2026, 9, 3, 8, tzinfo=UTC)


@pytest.fixture
async def fixture():
    fixture = await Fixture().setup()
    try:
        yield fixture
    finally:
        await fixture.close()


async def setup_lead(fixture, *, rules=None):
    config = StageConfig.model_validate(
        {
            "goal": "Согласовать демо",
            "scenarios": rules or [],
            "touch": {"enabled": True, "sequence_days": [2, 4], "max_touches": 2},
        }
    )
    pipeline, stage, target = await fixture.add_pipeline(config)
    contact, lead = await fixture.add_lead(pipeline, stage)
    state = await schedule.ensure_state(fixture.session, lead, stage, now=NOW)
    state.first_touch_at = NOW - timedelta(days=1)
    state.last_touch_at = state.first_touch_at
    await fixture.session.commit()
    return contact, lead, stage, target


def test_transition_requires_destination_and_is_independent_from_waiting():
    with pytest.raises(ValidationError):
        ScenarioRule(trigger="high_interest", next_action="transition")
    rule = ScenarioRule(trigger="high_interest", next_action="progressive", target_stage="Успех")
    assert rule.next_action == "progressive" and rule.target_stage == "Успех"
    assert (
        ScenarioRule(trigger="high_interest", target_stage="Успех").next_action == "stage_interval"
    )


def test_refusal_always_stops_future_sends():
    rule = ScenarioRule(trigger="never_contact", action="silent", next_action="progressive")
    assert rule.next_action == "stop"


@pytest.mark.parametrize("intervals", [[0], [100], [7, 3], [1, 1], []])
def test_invalid_progressive_ladder_rejected(intervals):
    with pytest.raises(ValidationError):
        AutopilotOrgSettings(progressive_intervals_days=intervals)


def test_corrupt_org_config_never_enables_deletion():
    config = read_autopilot_settings({"autopilot": {"progressive_intervals_days": [0]}})
    assert not config.ai_enabled and not config.delete_after_progressive


def test_client_date_is_future_and_timezone_aware():
    assert schedule.validated_client_time("2026-09-04T14:00:00+05:00", now=NOW) == datetime(
        2026, 9, 4, 9, tzinfo=UTC
    )
    for value in (None, "tomorrow", "2026-09-04T14:00:00", "2025-01-01T00:00:00Z"):
        assert schedule.validated_client_time(value, now=NOW) is None


async def test_one_delay_then_stage_intervals_start_at_step_zero(fixture):
    _, lead, stage, _ = await setup_lead(fixture)
    state = await schedule.apply_scenario_plan(
        fixture.session,
        lead,
        stage,
        AutopilotOrgSettings(followup_delay_minutes=25),
        "after_delay",
        at=NOW,
    )
    assert as_utc(state.next_attempt_at) == NOW + timedelta(minutes=25)
    sent_at = NOW + timedelta(minutes=26)
    await schedule.schedule_after_success(fixture.session, lead, stage, sent_at=sent_at)
    assert state.followup_plan == {}
    assert state.touches_sent == 0
    assert as_utc(state.next_attempt_at) == sent_at + timedelta(days=2)


async def test_progression_advances_only_on_delivery_then_waits_before_deletion(fixture):
    fixture.organization.settings = {"autopilot": {"delete_after_progressive": True}}
    _, lead, stage, _ = await setup_lead(fixture)
    state = await schedule.apply_scenario_plan(
        fixture.session,
        lead,
        stage,
        AutopilotOrgSettings(delete_after_progressive=True),
        "progressive",
        at=NOW,
    )
    expected = NOW + timedelta(days=1)
    assert as_utc(state.next_attempt_at) == expected
    await schedule.record_failure(fixture.session, state, "WAHA timeout")
    assert state.followup_plan["completed"] == 0
    assert as_utc(state.scheduled_for) == expected
    await schedule.postpone_for_capacity(fixture.session, state)
    assert state.followup_plan["completed"] == 0
    for i, _days in enumerate([1, 3, 7, 15, 31, 63, 99]):
        await schedule.schedule_after_success(fixture.session, lead, stage, sent_at=expected)
        assert state.followup_plan["completed"] == i + 1
        if i < 6:
            expected += timedelta(days=[1, 3, 7, 15, 31, 63, 99][i + 1])
            assert as_utc(state.next_attempt_at) == expected
    assert state.touch_status == schedule.DELETE_PENDING
    assert as_utc(state.next_attempt_at) == expected + timedelta(days=7)
    await fixture.session.commit()
    assert not await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead.id, now=expected
    )
    lead_id = lead.id
    assert await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead_id, now=expected + timedelta(days=7)
    )
    assert await fixture.session.get(Lead, lead_id) is None
    audit = await fixture.session.scalar(select(AuditLog).where(AuditLog.action == "lead.delete"))
    assert audit.old_values["followup_plan"]["completed"] == 7


async def finished_chain(fixture):
    fixture.organization.settings = {"autopilot": {"delete_after_progressive": True}}
    contact, lead, stage, _ = await setup_lead(fixture)
    state = await schedule.apply_scenario_plan(
        fixture.session,
        lead,
        stage,
        AutopilotOrgSettings(
            progressive_intervals_days=[1],
            progressive_final_wait_days=1,
            delete_after_progressive=True,
        ),
        "progressive",
        at=NOW,
    )
    await schedule.schedule_after_success(
        fixture.session, lead, stage, sent_at=NOW + timedelta(days=1)
    )
    await fixture.session.commit()
    return contact, lead, stage, state


async def test_tenant_pause_and_new_inbound_protect_from_deletion(fixture):
    contact, lead, stage, state = await finished_chain(fixture)
    due = NOW + timedelta(days=3)
    assert not await schedule.delete_exhausted_lead(fixture.session, uuid4(), lead.id, now=due)
    await schedule.set_paused(fixture.session, lead, stage, True)
    lead.ai_paused = True
    await fixture.session.commit()
    assert not await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead.id, now=due
    )
    lead.ai_paused = False
    await schedule.set_paused(fixture.session, lead, stage, False)
    message = await fixture.inbound(contact, lead, "Давайте обсудим")
    message.occurred_at = NOW + timedelta(days=2)
    await fixture.session.commit()
    # The webhook/turn worker has not processed the message yet. The final guard
    # must inspect message history instead of trusting the old queue state.
    assert not await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead.id, now=due
    )
    # The protection is not a one-off: the client's reply is a fact about this lead
    # and does not expire, so a retry at any later time must refuse as well. This
    # replaces an assertion that the queue's own bookkeeping had been wiped —
    # resuming now re-bases the schedule on the real clock, so that field is
    # cleared on a different path and its contents here say nothing about safety.
    assert not await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead.id, now=utcnow() + timedelta(days=365)
    )
    assert await fixture.session.get(Lead, lead.id) is not None


async def test_manual_reschedule_cancels_deletion(fixture):
    _, lead, stage, state = await finished_chain(fixture)
    await schedule.schedule_manual(fixture.session, lead, stage, NOW + timedelta(days=4))
    assert state.followup_plan == {}
    await fixture.session.commit()
    assert not await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead.id, now=NOW + timedelta(days=5)
    )


async def test_disabling_global_deletion_cancels_existing_job(fixture):
    _, lead, _, state = await finished_chain(fixture)
    fixture.organization.settings = {"autopilot": {"delete_after_progressive": False}}
    await fixture.session.commit()
    assert not await schedule.delete_exhausted_lead(
        fixture.session, fixture.organization.id, lead.id, now=NOW + timedelta(days=3)
    )
    assert state.touch_status == schedule.ARCHIVED
    assert state.next_attempt_at is None


async def test_silent_ack_still_applies_followup_without_llm(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="unexpected"))
    contact, lead, _, _ = await setup_lead(
        fixture,
        rules=[
            {
                "trigger": "acknowledgement",
                "action": "silent",
                "next_action": "after_delay",
            }
        ],
    )
    message = await fixture.inbound(contact, lead, "ок")
    outcome = await run(fixture, lead, message)
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert not calls and not sent and not outcome.reply_sent
    assert state.followup_plan["mode"] == "after_delay"
    assert as_utc(state.next_attempt_at) == as_utc(message.occurred_at) + timedelta(minutes=60)


@pytest.mark.parametrize("action,moves", [("stage_interval", False), ("transition", True)])
async def test_only_explicit_transition_moves_lead(fixture, monkeypatch, action, moves):
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="high_interest", reply="Давайте выберем время"))
    rule = {"trigger": "high_interest", "action": "reply", "next_action": action}
    if moves:
        rule["target_stage"] = "Успех"
    contact, lead, stage, target = await setup_lead(fixture, rules=[rule])
    message = await fixture.inbound(contact, lead, "Мне интересно демо")
    result = await run(fixture, lead, message)
    assert result.stage_moved is moves
    assert lead.stage_id == (target.id if moves else stage.id)


async def test_client_time_can_schedule_without_reply(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    future = datetime.now(UTC) + timedelta(days=2)
    stub_reply(
        monkeypatch, TurnResult(trigger="client_time_requested", followup_at=future.isoformat())
    )
    contact, lead, _, _ = await setup_lead(
        fixture,
        rules=[
            {
                "trigger": "client_time_requested",
                "action": "silent",
                "next_action": "client_time",
            }
        ],
    )
    message = await fixture.inbound(contact, lead, "Напишите послезавтра в 15 часов")
    await run(fixture, lead, message)
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert not sent
    assert as_utc(state.next_attempt_at) == future
