"""Owner descriptions reach classification and dispatch the persisted scenario."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models import LeadAutopilotState
from app.modules.engine import llm
from app.modules.pipelines.stage_config import ScenarioRule, StageConfig
from app.shared.time import as_utc
from tests.test_engine import Fixture, run, stub_send


@pytest.fixture
async def fixture():
    instance = await Fixture().setup()
    try:
        yield instance
    finally:
        await instance.close()


def test_custom_events_roundtrip_without_breaking_legacy_rules():
    old = ScenarioRule(trigger="objection", action="reply")
    assert old.event_description == ""
    legacy_custom = ScenarioRule(trigger="event_old_rule")
    assert legacy_custom.event_description == "event old rule"
    rule = ScenarioRule(trigger="event_price", event_description="Дорого, просит скидку")
    assert ScenarioRule.model_validate(rule.model_dump()) == rule
    with pytest.raises(ValidationError):
        ScenarioRule(trigger="event_new", event_description="   ")


async def create_custom_lead(fixture, description, *, action="reply", next_action="after_delay"):
    config = StageConfig.model_validate(
        {
            "goal": "Согласовать демо",
            "scenarios": [
                {
                    "trigger": "event_custom_price",
                    "event_description": description,
                    "action": action,
                    "next_action": next_action,
                }
            ],
        }
    )
    pipeline, stage, _ = await fixture.add_pipeline(config)
    contact, lead = await fixture.add_lead(pipeline, stage)
    return contact, lead


def provider_reply(monkeypatch, output):
    calls = []

    async def fake_provider(**kwargs):
        calls.append(kwargs)
        return output

    monkeypatch.setattr(llm, "structured_response", fake_provider)
    return calls


@pytest.mark.parametrize(
    "message,description",
    [
        ("У конкурента дешевле", "Возражение о цене: дорого, есть дешевле, просит скидку"),
        ("ок", "Клиент коротко подтвердил получение материалов: ок, понял, спасибо"),
    ],
)
async def test_description_reaches_provider_and_dispatches_even_for_short_message(
    fixture,
    monkeypatch,
    message,
    description,
):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    calls = provider_reply(
        monkeypatch,
        {
            "trigger": "event_custom_price",
            "reply": "Могу уточнить детали.",
        },
    )
    contact, lead = await create_custom_lead(fixture, description)
    incoming = await fixture.inbound(contact, lead, message)
    result = await run(fixture, lead, incoming)
    assert len(calls) == 1
    assert description in calls[0]["instructions"]
    assert '"trigger": "event_custom_price"' in calls[0]["instructions"]
    assert message in calls[0]["user_input"]
    assert result.trigger == "event_custom_price" and result.reply_sent
    assert sent == ["Могу уточнить детали."]
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert state.followup_plan["mode"] == "after_delay"
    assert state.followup_plan["delay_minutes"] == 60


async def test_unknown_model_event_cannot_start_the_custom_progressive_chain(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    provider_reply(monkeypatch, {"trigger": "event_does_not_exist", "reply": "Понял."})
    contact, lead = await create_custom_lead(fixture, "Сомнение в цене", next_action="progressive")
    incoming = await fixture.inbound(contact, lead, "Как это работает?")
    result = await run(fixture, lead, incoming)
    assert result.trigger == "neutral"
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert state.followup_plan.get("mode") != "progressive"
    assert state.touch_status == "PLANNED"


async def test_custom_date_event_schedules_without_immediate_reply(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    when = datetime.now(UTC) + timedelta(days=2)
    provider_reply(
        monkeypatch,
        {
            "trigger": "event_custom_price",
            "reply": "unused",
            "followup_at": when.isoformat(),
        },
    )
    contact, lead = await create_custom_lead(
        fixture,
        "Просит написать в конкретное время",
        action="silent",
        next_action="client_time",
    )
    incoming = await fixture.inbound(contact, lead, "Напишите послезавтра в 15:00")
    await run(fixture, lead, incoming)
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert not sent
    assert as_utc(state.next_attempt_at) == when


async def test_refusal_still_stops_instead_of_running_custom_followup(fixture, monkeypatch):
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    provider_reply(monkeypatch, {"trigger": "never_contact", "reply": "unused"})
    contact, lead = await create_custom_lead(fixture, "Любое возражение", next_action="progressive")
    incoming = await fixture.inbound(contact, lead, "Не пишите мне больше")
    await run(fixture, lead, incoming)
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    )
    assert lead.ai_paused and not sent
    assert state.next_attempt_at is None
    assert state.followup_plan.get("mode") != "progressive"
    assert state.touch_status == "PAUSED"
