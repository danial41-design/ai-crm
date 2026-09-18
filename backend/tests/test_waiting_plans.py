"""Waiting deadlines, independent stage moves and recoverable no-response outcomes."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import AuditLog, Contact, Lead, LeadAutopilotState
from app.modules.engine import schedule, touch
from app.modules.engine.schemas import TurnResult
from app.modules.organizations.schemas import AutopilotOrgSettings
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


async def lead_with_plan(fixture, *, rules=None):
    config = StageConfig.model_validate(
        {
            "goal": "Согласовать встречу",
            "scenarios": rules or [],
            "touch": {"enabled": True, "delay_hours": 48, "max_touches": 3},
        }
    )
    pipeline, stage, target = await fixture.add_pipeline(config)
    contact, lead = await fixture.add_lead(pipeline, stage)
    state = await schedule.ensure_state(fixture.session, lead, stage)
    state.first_touch_at = utcnow() - timedelta(days=3)
    state.last_touch_at = state.first_touch_at
    state.scheduled_for = utcnow() - timedelta(minutes=1)
    state.next_attempt_at = state.scheduled_for
    await fixture.session.commit()
    return contact, lead, stage, target, state


async def test_delivery_failure_moves_later_autonomous_queue_but_keeps_explicit_dates(fixture):
    fixture.organization.settings = {
        "autopilot": {"send_pause_min_minutes": 5, "send_pause_max_minutes": 5}
    }
    config = StageConfig.model_validate(
        {"goal": "Согласовать встречу", "touch": {"enabled": True, "max_touches": 3}}
    )
    pipeline, stage, _ = await fixture.add_pipeline(config)
    now = utcnow()
    states = []
    for index, offset in enumerate((0, 12, 25, 40, 50), start=1):
        contact = Contact(
            organization_id=fixture.organization.id,
            first_name=f"Очередь {index}",
            phone=f"+7701000{index:04d}",
        )
        fixture.session.add(contact)
        await fixture.session.flush()
        lead = Lead(
            organization_id=fixture.organization.id,
            contact_id=contact.id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            title=f"Очередь {index}",
            status="OPEN",
            custom_data={},
        )
        fixture.session.add(lead)
        await fixture.session.flush()
        state = await schedule.ensure_state(fixture.session, lead, stage, now=now)
        state.scheduled_for = now + timedelta(minutes=offset)
        state.next_attempt_at = state.scheduled_for
        state.schedule_source = "IMPORT_QUEUE"
        states.append(state)
    failed, first_later, second_later, manual, client_time = states
    manual.schedule_source = "MANUAL"
    client_time.followup_plan = {"mode": "client_time"}

    first_original = as_utc(first_later.next_attempt_at)
    second_original = as_utc(second_later.next_attempt_at)
    manual_original = as_utc(manual.next_attempt_at)
    client_time_original = as_utc(client_time.next_attempt_at)

    await schedule.record_failure(fixture.session, failed, "temporary DNS failure")

    assert as_utc(first_later.next_attempt_at) == first_original + timedelta(minutes=5)
    assert as_utc(second_later.next_attempt_at) == second_original + timedelta(minutes=5)
    assert first_later.schedule_source == "QUEUE_SHIFTED_FAILURE"
    assert second_later.schedule_source == "QUEUE_SHIFTED_FAILURE"
    assert as_utc(manual.next_attempt_at) == manual_original
    assert as_utc(client_time.next_attempt_at) == client_time_original


async def test_separate_imports_append_to_one_queue_without_reusing_slots(fixture, monkeypatch):
    fixture.organization.settings = {
        "autopilot": {
            "active_hours": None,
            "send_pause_min_minutes": 5,
            "send_pause_max_minutes": 5,
        }
    }
    config = StageConfig.model_validate(
        {"goal": "Заинтересовать", "touch": {"enabled": True, "max_touches": 3}}
    )
    pipeline, stage, _ = await fixture.add_pipeline(config)
    now = utcnow()
    entries = []
    for index in range(4):
        contact = Contact(
            organization_id=fixture.organization.id,
            first_name=f"Импорт {index}",
            phone=f"+77020000{index:03d}",
        )
        fixture.session.add(contact)
        await fixture.session.flush()
        lead = Lead(
            organization_id=fixture.organization.id,
            contact_id=contact.id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            title=f"Импорт {index}",
            status="OPEN",
            custom_data={},
        )
        fixture.session.add(lead)
        await fixture.session.flush()
        entries.append((lead, stage))
    monkeypatch.setattr(schedule.random, "randint", lambda _minimum, _maximum: 5)

    await schedule.schedule_import_queue(
        fixture.session,
        entries[:2],
        settings=AutopilotOrgSettings(
            active_hours=None,
            send_pause_min_minutes=5,
            send_pause_max_minutes=5,
        ),
        timezone_name=fixture.organization.timezone,
        now=now,
    )
    await schedule.schedule_import_queue(
        fixture.session,
        entries[2:],
        settings=AutopilotOrgSettings(
            active_hours=None,
            send_pause_min_minutes=5,
            send_pause_max_minutes=5,
        ),
        timezone_name=fixture.organization.timezone,
        now=now,
    )

    states = [
        await fixture.session.scalar(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
        for lead, _stage in entries
    ]
    slots = [as_utc(state.next_attempt_at) for state in states if state is not None]
    assert len(slots) == 4
    assert all(
        later - earlier >= timedelta(minutes=5)
        for earlier, later in zip(slots, slots[1:], strict=False)
    )


async def test_queue_spacing_repair_removes_preexisting_collisions(fixture):
    fixture.organization.settings = {
        "autopilot": {
            "active_hours": None,
            "send_pause_min_minutes": 5,
            "send_pause_max_minutes": 10,
        }
    }
    config = StageConfig.model_validate(
        {"goal": "Заинтересовать", "touch": {"enabled": True, "max_touches": 3}}
    )
    pipeline, stage, _ = await fixture.add_pipeline(config)
    now = utcnow() + timedelta(minutes=10)
    states = []
    for index, offset in enumerate((0, 1, 3)):
        contact = Contact(
            organization_id=fixture.organization.id,
            first_name=f"Коллизия {index}",
            phone=f"+77030000{index:03d}",
        )
        fixture.session.add(contact)
        await fixture.session.flush()
        lead = Lead(
            organization_id=fixture.organization.id,
            contact_id=contact.id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            title=f"Коллизия {index}",
            status="OPEN",
            custom_data={},
        )
        fixture.session.add(lead)
        await fixture.session.flush()
        state = await schedule.ensure_state(fixture.session, lead, stage, now=now)
        state.scheduled_for = now + timedelta(minutes=offset)
        state.next_attempt_at = state.scheduled_for
        state.schedule_source = "IMPORT_QUEUE"
        states.append(state)

    repaired = await schedule.repair_organization_queue_spacing(
        fixture.session, fixture.organization, now=now
    )

    slots = [as_utc(state.next_attempt_at) for state in states]
    assert repaired == 2
    assert slots[0] == now
    assert slots[1] - slots[0] >= timedelta(minutes=5)
    assert slots[2] - slots[1] >= timedelta(minutes=5)


async def test_default_archive_waits_and_inbound_restores_preserved_lead(fixture):
    contact, lead, stage, _, state = await lead_with_plan(fixture)
    at = utcnow()
    settings = AutopilotOrgSettings(progressive_intervals_days=[1], progressive_final_wait_days=2)
    assert not settings.delete_after_progressive
    await schedule.apply_scenario_plan(fixture.session, lead, stage, settings, "progressive", at=at)
    sent = at + timedelta(days=1)
    await schedule.schedule_after_success(fixture.session, lead, stage, sent_at=sent)
    assert state.touch_status == schedule.ARCHIVE_PENDING
    await fixture.session.commit()
    assert (
        await schedule.finalize_exhausted_lead(
            fixture.session, fixture.organization.id, lead.id, now=sent
        )
        is None
    )
    assert (
        await schedule.finalize_exhausted_lead(
            fixture.session, fixture.organization.id, lead.id, now=sent + timedelta(days=2)
        )
        == "archived"
    )
    assert await fixture.session.get(Lead, lead.id) is lead
    assert state.touch_status == schedule.ARCHIVED
    assert await fixture.session.scalar(
        select(AuditLog.id).where(AuditLog.action == "lead.archive")
    )
    await schedule.schedule_after_inbound(fixture.session, lead, stage, sent + timedelta(days=3))
    assert state.touch_status == schedule.PLANNED
    assert not lead.ai_paused and lead.contact_id == contact.id


@pytest.mark.parametrize("action", ["after_delay", "client_time"])
async def test_one_off_message_is_first_progressive_reminder_not_double_wait(fixture, action):
    _, lead, stage, _, state = await lead_with_plan(fixture)
    at = utcnow()
    promised = at + timedelta(days=2)
    settings = AutopilotOrgSettings(progressive_intervals_days=[1, 3, 7], followup_delay_minutes=30)
    await schedule.apply_scenario_plan(
        fixture.session,
        lead,
        stage,
        settings,
        action,
        at=at,
        client_time=promised,
        after_wait_action="progressive",
    )
    due = promised if action == "client_time" else at + timedelta(minutes=30)
    assert as_utc(state.next_attempt_at) == due
    await schedule.record_failure(fixture.session, state, "temporary connection error")
    assert state.touches_sent == 0
    await schedule.schedule_after_success(fixture.session, lead, stage, sent_at=due)
    assert state.followup_plan["completed"] == 1 and state.touches_sent == 1
    assert as_utc(state.next_attempt_at) == due + timedelta(days=3)


async def test_failed_transition_keeps_progressive_plan(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="high_interest", reply="Расскажу подробнее."))
    contact, lead, stage, _, state = await lead_with_plan(
        fixture,
        rules=[
            {
                "trigger": "high_interest",
                "action": "reply",
                "next_action": "progressive",
                "target_stage": "Удалённый этап",
            }
        ],
    )
    incoming = await fixture.inbound(contact, lead, "Мне интересно")
    outcome = await run(fixture, lead, incoming)
    assert outcome.reply_sent and not outcome.stage_moved
    assert lead.stage_id == stage.id and state.next_attempt_at is not None
    assert state.followup_plan["mode"] == "progressive"
    assert state.followup_plan["transition_error"]


async def test_successful_move_and_waiting_are_independent(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="high_interest", reply="Расскажу подробнее."))
    contact, lead, _, target, state = await lead_with_plan(
        fixture,
        rules=[
            {
                "trigger": "high_interest",
                "action": "reply",
                "next_action": "progressive",
                "target_stage": "Успех",
            }
        ],
    )
    target.type = "OPEN"
    target.settings = {"ai": StageConfig(goal="Согласовать встречу").to_settings()}
    await fixture.session.commit()
    incoming = await fixture.inbound(contact, lead, "Мне интересно")
    outcome = await run(fixture, lead, incoming)
    assert outcome.stage_moved and lead.stage_id == target.id
    assert state.touch_status == schedule.PLANNED and state.followup_plan["mode"] == "progressive"


async def test_missing_date_is_visible_and_watchdog_does_not_invent_it(fixture):
    _, lead, stage, _, state = await lead_with_plan(fixture)
    await schedule.apply_scenario_plan(
        fixture.session, lead, stage, AutopilotOrgSettings(), "client_time", at=utcnow()
    )
    await fixture.session.commit()
    await touch.scan_due(fixture.session)
    assert state.touch_status == schedule.NEEDS_DATE and state.next_attempt_at is None
    assert schedule.describe_state(state, lead, stage)["schedule_reason"]
    assert not state.attention_required
    when = utcnow() + timedelta(days=4)
    await schedule.schedule_manual(fixture.session, lead, stage, when)
    assert state.touch_status == schedule.PLANNED and as_utc(state.next_attempt_at) == when


async def test_watchdog_repairs_attempt_but_never_replaces_lost_client_date(fixture):
    _, lead, stage, _, state = await lead_with_plan(fixture)
    when = utcnow() + timedelta(days=4)
    await schedule.apply_scenario_plan(
        fixture.session,
        lead,
        stage,
        AutopilotOrgSettings(),
        "client_time",
        at=utcnow(),
        client_time=when,
    )
    state.next_attempt_at = None
    await fixture.session.commit()
    await touch.scan_due(fixture.session)
    assert as_utc(state.next_attempt_at) == when
    state.scheduled_for = None
    state.next_attempt_at = None
    await fixture.session.commit()
    await touch.scan_due(fixture.session)
    assert state.touch_status == schedule.NEEDS_PLAN and state.next_attempt_at is None


async def test_completed_rows_do_not_starve_new_leads_in_watchdog(fixture, monkeypatch):
    contact, lead, stage, _, state = await lead_with_plan(fixture)
    schedule.finish_plan(state, "Лимит исчерпан")
    for index in range(5):
        old = Lead(
            organization_id=lead.organization_id,
            pipeline_id=lead.pipeline_id,
            stage_id=stage.id,
            contact_id=contact.id,
            title=f"Finished {index}",
            status="OPEN",
        )
        fixture.session.add(old)
        await fixture.session.flush()
        schedule.finish_plan(await schedule.ensure_state(fixture.session, old, stage), "Завершён")
    fresh = Lead(
        organization_id=lead.organization_id,
        pipeline_id=lead.pipeline_id,
        stage_id=stage.id,
        contact_id=contact.id,
        title="Fresh",
        status="OPEN",
    )
    fixture.session.add(fresh)
    await fixture.session.commit()
    called = []

    async def fake_touch(_session, _organization_id, lead_id):
        called.append(lead_id)
        return touch.TouchOutcome("skipped", "test")

    monkeypatch.setattr(touch, "run_touch", fake_touch)
    await touch.scan_due(fixture.session, limit=1)
    assert called == [fresh.id]
    assert state.touch_status == schedule.COMPLETED


async def test_inbound_during_drafting_prevents_stale_reminder(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    contact, lead, _, _, state = await lead_with_plan(fixture)

    async def draft(**_kwargs):
        await fixture.inbound(contact, lead, "Я уже ответил, давайте обсудим")
        return "Вы ещё думаете?"

    monkeypatch.setattr(touch, "_draft", draft)
    outcome = await touch.run_touch(fixture.session, fixture.organization.id, lead.id)
    assert not sent and outcome.status == "skipped"
    assert state.touches_sent == 0 and as_utc(state.next_attempt_at) > utcnow()


async def test_pause_does_not_turn_deliberate_silence_into_new_campaign(fixture):
    _, lead, stage, _, state = await lead_with_plan(fixture)
    await schedule.apply_scenario_plan(
        fixture.session, lead, stage, AutopilotOrgSettings(), "stop", at=utcnow()
    )
    lead.ai_paused = True
    await schedule.set_paused(fixture.session, lead, stage, True)
    lead.ai_paused = False
    await schedule.set_paused(fixture.session, lead, stage, False)
    assert state.touch_status == schedule.CANCELLED and state.next_attempt_at is None
