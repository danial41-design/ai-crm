"""Proactive follow-ups: due-timing, quiet hours, the touch budget and idempotency."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.models import Contact, Lead, LeadAutopilotState, Message
from app.modules.engine import schedule as touch_schedule
from app.modules.engine import touch as touch_module
from app.modules.engine.schemas import TurnResult
from app.modules.organizations.schemas import write_workspace_profile
from app.modules.pipelines.stage_config import StageConfig
from app.shared.time import as_utc, utcnow
from tests.test_engine import Fixture, stub_reply, stub_send

#: One scan's worth of work in the fairness tests. The scheduler used to cap each
#: organization separately (`PER_ORG_BATCH_LIMIT`); it now takes a single global
#: capacity and reschedules whatever does not fit, so the tests pass the capacity
#: in explicitly rather than reaching for a constant that no longer exists.
CAPACITY = 25

TOUCH_STAGE = StageConfig.model_validate(
    {
        "goal": "Довести до встречи",
        "questions_enabled": False,
        "transition": {"on_complete": "manual"},
        "touch": {"delay_hours": 24, "max_touches": 2, "stop_after_max": True},
    }
)


def counts(**overrides: int) -> dict[str, int]:
    """The tally `scan_due` returns, with everything not named left at zero.

    Spelled out through a helper because the scheduler gained `deleted` and
    `archived` outcomes: a literal in each test would have to be edited again the
    next time a terminal outcome is added, and each edit is a chance to assert
    the wrong shape.
    """
    return {
        "sent": 0,
        "drafted": 0,
        "skipped": 0,
        "failed": 0,
        "deleted": 0,
        "archived": 0,
        **overrides,
    }


@pytest.fixture
async def fixture() -> Any:
    created = await Fixture().setup()
    try:
        yield created
    finally:
        await created.close()


@pytest.mark.asyncio
async def test_scan_due_does_not_load_alfa_only_leads(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    pipeline, stage, _ = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage)
    fixture.organization.settings = write_workspace_profile(
        fixture.organization.settings, "ALFA"
    )
    await fixture.session.commit()
    sent = stub_send(monkeypatch)

    result = await touch_module.scan_due(fixture.session)

    assert result["sent"] == 0
    assert sent == []
    assert await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
    ) is None


async def _run_a_turn(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> tuple[Contact, Lead]:
    """Give the lead a real LeadAutopilotState row the way an actual turn would."""
    from app.modules.engine import turn as turn_module

    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Здравствуйте!"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Привет")
    await turn_module.run_turn(fixture.session, fixture.organization.id, lead.id, message.id)
    return contact, lead


def stub_touch_draft(monkeypatch: pytest.MonkeyPatch, reply: str | None) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake(**kwargs: Any) -> str | None:
        calls.append(kwargs)
        return reply

    monkeypatch.setattr(touch_module, "_draft", fake)
    return calls


async def _age_last_message(fixture: Fixture, contact_id: Any, hours: float) -> None:
    """Move this contact's whole history ``hours`` into the past.

    A turn's own reply also creates a Message row, so aging only the newest one
    would leave whichever message that is not the reply still recent -- the
    autopilot measures silence from the most recent of *either* side.

    The schedule is aged with it. Due-ness used to be derived from the age of the
    last message; the scheduler now keeps a durable plan on `LeadAutopilotState`,
    so moving only the messages would say "a day has passed" while the stored
    `next_attempt_at` still pointed at tomorrow.
    """
    delta = timedelta(hours=hours)
    target = utcnow() - delta
    rows = list(
        (
            await fixture.session.execute(select(Message).where(Message.contact_id == contact_id))
        ).scalars()
    )
    for row in rows:
        row.occurred_at = target

    states = list(
        (
            await fixture.session.execute(
                select(LeadAutopilotState)
                .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                .where(Lead.contact_id == contact_id)
            )
        ).scalars()
    )
    for state in states:
        for field in ("scheduled_for", "next_attempt_at", "last_touch_at", "first_touch_at"):
            current = getattr(state, field)
            if current is not None:
                setattr(state, field, as_utc(current) - delta)
    await fixture.session.commit()


# --- pure quiet-hours check -------------------------------------------------------


def test_quiet_hours_wraps_midnight() -> None:
    assert touch_module.in_quiet_hours((22, 9), "UTC") == (utcnow().hour >= 22 or utcnow().hour < 9)


def test_no_quiet_hours_configured_never_blocks() -> None:
    assert touch_module.in_quiet_hours(None, "UTC") is False


def test_an_unknown_timezone_fails_open_rather_than_blocking_forever() -> None:
    assert touch_module.in_quiet_hours((22, 9), "Not/A_Real_Zone") is False


# --- run_touch ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_lead_whose_turn_never_ran_is_planned_rather_than_ignored(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lead with an inbound message but no `LeadAutopilotState` used to be
    skipped as "no progress recorded yet". That guard is gone on purpose: the
    scheduler backfills a durable plan for any eligible lead, which is what stops
    a lead whose turn never ran — an import, a message that arrived before the
    autopilot was switched on — from sitting untouched forever.
    """
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    calls = stub_touch_draft(monkeypatch, "follow up")
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    await fixture.inbound(contact, lead, "Привет")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "sent"
    assert sent == ["follow up"]
    # Nobody from the business has written yet, so this is still a first contact.
    assert calls[0]["is_first_contact"] is True
    state = (
        await fixture.session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one()
    assert state.first_touch_at is not None


@pytest.mark.asyncio
async def test_not_due_before_the_configured_delay(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact, lead = await _run_a_turn(fixture, monkeypatch)
    calls = stub_touch_draft(monkeypatch, "follow up")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "skipped"
    assert outcome.reason == "not due yet"
    assert calls == []


@pytest.mark.asyncio
async def test_sends_after_the_configured_delay_and_updates_state(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact, lead = await _run_a_turn(fixture, monkeypatch)
    await _age_last_message(fixture, contact.id, hours=25)
    sent = stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Всё ещё интересно обсудить встречу?")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "sent"
    assert sent == ["Всё ещё интересно обсудить встречу?"]
    state = (
        await fixture.session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one()
    assert state.touches_sent == 1
    assert state.last_touch_at is not None


@pytest.mark.asyncio
async def test_a_second_touch_waits_a_full_delay_after_the_first(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact, lead = await _run_a_turn(fixture, monkeypatch)
    await _age_last_message(fixture, contact.id, hours=25)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "follow up 1")
    first = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)
    assert first.status == "sent"

    # The client still has not replied: the anchor is now last_touch_at, which is
    # "now", so an immediate second poll must not fire again.
    second = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)
    assert second.status == "skipped"
    assert second.reason == "not due yet"


@pytest.mark.asyncio
async def test_stops_once_max_touches_is_reached(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact, lead = await _run_a_turn(fixture, monkeypatch)
    state = (
        await fixture.session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one()
    state.touches_sent = TOUCH_STAGE.touch.max_touches
    await fixture.session.commit()
    await _age_last_message(fixture, contact.id, hours=100)
    calls = stub_touch_draft(monkeypatch, "should not be drafted")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "skipped"
    assert outcome.reason == "max touches reached"
    assert calls == []


@pytest.mark.asyncio
async def test_a_paused_lead_never_gets_a_touch(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact, lead = await _run_a_turn(fixture, monkeypatch)
    lead.ai_paused = True
    await fixture.session.commit()
    await _age_last_message(fixture, contact.id, hours=25)
    calls = stub_touch_draft(monkeypatch, "x")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "skipped"
    assert calls == []


@pytest.mark.asyncio
async def test_touch_disabled_for_the_stage_is_skipped(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.engine import turn as turn_module

    no_touch_stage = StageConfig.model_validate(
        {
            "goal": "Довести до встречи",
            "questions_enabled": False,
            "transition": {"on_complete": "manual"},
            "touch": {"enabled": False},
        }
    )
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Здравствуйте!"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(no_touch_stage)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Привет")
    await turn_module.run_turn(fixture.session, fixture.organization.id, lead.id, message.id)
    await _age_last_message(fixture, contact.id, hours=25)
    calls = stub_touch_draft(monkeypatch, "x")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "skipped"
    assert outcome.reason == "touch disabled"
    assert calls == []


@pytest.mark.asyncio
async def test_scan_due_finds_and_touches_an_eligible_lead(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact, lead = await _run_a_turn(fixture, monkeypatch)
    await _age_last_message(fixture, contact.id, hours=25)
    sent = stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте, как продвигается решение?")

    result = await touch_module.scan_due(fixture.session)

    assert result == counts(sent=1)
    assert sent == ["Здравствуйте, как продвигается решение?"]


@pytest.mark.asyncio
async def test_scan_due_ignores_leads_whose_last_message_is_recent(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _run_a_turn(fixture, monkeypatch)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "x")

    result = await touch_module.scan_due(fixture.session)

    assert result == counts()


# --- first contact (writing first to a lead that has never been contacted) ---------


@pytest.mark.asyncio
async def test_run_touch_writes_first_to_a_brand_new_lead(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No turn, no message, no LeadAutopilotState -- exactly a freshly imported
    contact. The autopilot must write first without waiting on delay_hours: there
    is no silence to measure yet, only a client nobody has ever contacted."""
    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    sent = stub_send(monkeypatch)
    calls = stub_touch_draft(monkeypatch, "Здравствуйте! Меня зовут ассистент.")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "sent"
    assert sent == ["Здравствуйте! Меня зовут ассистент."]
    assert calls[0]["is_first_contact"] is True
    assert calls[0]["touch_number"] == 0

    state = (
        await fixture.session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one()
    # The first message is not a budgeted reminder: touches_sent stays at 0 so the
    # stage's max_touches counts only the reminders that follow it.
    assert state.touches_sent == 0
    assert state.last_touch_at is not None


@pytest.mark.asyncio
async def test_first_contact_pauses_a_second_card_with_the_same_whatsapp_number(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Imported duplicates must never send two cold messages to one WhatsApp chat."""
    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _first_contact, first_lead = await fixture.add_lead(pipeline, stage1)
    second_contact = Contact(
        organization_id=fixture.organization.id,
        first_name="Другая карточка",
        # Different stored string satisfies the contact constraint, while its
        # first candidate is the number already used by the first card.
        phone="+77010000001,+77010000002",
    )
    fixture.session.add(second_contact)
    await fixture.session.flush()
    second_lead = Lead(
        organization_id=fixture.organization.id,
        contact_id=second_contact.id,
        pipeline_id=pipeline.id,
        stage_id=stage1.id,
        title="Другая карточка",
        status="OPEN",
        custom_data={},
    )
    fixture.session.add(second_lead)
    await fixture.session.commit()

    sent = stub_send(monkeypatch)
    calls = stub_touch_draft(monkeypatch, "Первое сообщение")

    first = await touch_module.run_touch(
        fixture.session, fixture.organization.id, first_lead.id
    )
    duplicate = await touch_module.run_touch(
        fixture.session, fixture.organization.id, second_lead.id
    )

    assert first.status == "sent"
    assert duplicate == touch_module.TouchOutcome("skipped", "duplicate WhatsApp phone")
    assert sent == ["Первое сообщение"]
    assert len(calls) == 1
    await fixture.session.refresh(second_lead)
    assert second_lead.ai_paused is True
    state = await fixture.session.scalar(
        select(LeadAutopilotState).where(LeadAutopilotState.lead_id == second_lead.id)
    )
    assert state is not None
    assert state.touch_status == touch_schedule.PAUSED


@pytest.mark.asyncio
async def test_first_contact_does_not_wait_for_delay_hours(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "x")

    # TOUCH_STAGE configures delay_hours=24; a lead created moments ago must still
    # be written to on the very first poll.
    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "sent"


@pytest.mark.asyncio
async def test_an_orphaned_state_row_with_no_real_anchor_is_still_first_contact(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A LeadAutopilotState row can exist for this stage without anything having
    actually been sent -- an interrupted earlier attempt, a stray manual run.
    Its mere existence must not permanently block the lead: what matters is
    whether there is a real anchor (a message, a completed touch) to measure
    silence from, not whether some row happens to be present."""
    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    fixture.session.add(
        LeadAutopilotState(
            organization_id=fixture.organization.id,
            lead_id=lead.id,
            stage_id=lead.stage_id,
            asked_question_keys=[],
            touches_sent=0,
        )
    )
    await fixture.session.commit()
    stub_send(monkeypatch)
    calls = stub_touch_draft(monkeypatch, "x")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "sent"
    assert calls[0]["is_first_contact"] is True


@pytest.mark.asyncio
async def test_a_successful_touch_is_recorded_in_the_human_readable_activity_log(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.engine.activity import list_activity

    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте!")

    await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    entries = await list_activity(fixture.session, fixture.actor)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.lead_id == lead.id
    assert entry.phone == contact.phone
    assert entry.reply == "Здравствуйте!"
    assert entry.outcome == "sent"
    assert entry.instructions  # the actual prompt text, non-empty
    assert any("Первое сообщение" in c for c in entry.conditions)


@pytest.mark.asyncio
async def test_scan_due_finds_a_lead_with_no_messages_at_all(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The prefilter join used to be inner, so a lead whose contact has zero
    messages had no row to match and never reached run_touch."""
    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    sent = stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте!")

    result = await touch_module.scan_due(fixture.session)

    assert result == counts(sent=1)
    assert sent == ["Здравствуйте!"]


@pytest.mark.asyncio
async def test_scan_due_does_not_let_one_organizations_backlog_starve_another(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A single global ORDER BY + LIMIT used to fill the whole batch from whichever
    organization had the most untouched leads -- a tenant with a large backlog could
    starve every other tenant out of every scan indefinitely, since a lead that skips
    lands back in the exact same sort position next run."""
    from app.models import Contact, Lead, Organization, Pipeline, PipelineStage, PipelineTransition
    from app.modules.pipelines.stage_config import SETTINGS_KEY

    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    for i in range(CAPACITY + 20):
        contact = Contact(
            organization_id=fixture.organization.id,
            first_name="Клиент",
            phone=f"+7701000{i:04d}",
        )
        fixture.session.add(contact)
        await fixture.session.flush()
        fixture.session.add(
            Lead(
                organization_id=fixture.organization.id,
                contact_id=contact.id,
                pipeline_id=pipeline.id,
                stage_id=stage1.id,
                title="Клиент",
                status="OPEN",
                ai_paused=False,
                custom_data={},
            )
        )
    await fixture.session.commit()

    other_org = Organization(
        name="Other Co",
        country="KZ",
        city="Almaty",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="agency",
    )
    fixture.session.add(other_org)
    await fixture.session.flush()
    other_pipeline = Pipeline(
        organization_id=other_org.id, name="Sales", entity_type="lead", settings={}
    )
    fixture.session.add(other_pipeline)
    await fixture.session.flush()
    other_stage = PipelineStage(
        organization_id=other_org.id,
        pipeline_id=other_pipeline.id,
        name="Первичный контакт",
        position=0,
        probability=10,
        type="OPEN",
        settings={SETTINGS_KEY: TOUCH_STAGE.to_settings()},
    )
    fixture.session.add(other_stage)
    await fixture.session.flush()
    fixture.session.add(
        PipelineTransition(
            organization_id=other_org.id,
            pipeline_id=other_pipeline.id,
            source_stage_id=other_stage.id,
            target_stage_id=other_stage.id,
            enabled=True,
            conditions={},
        )
    )
    other_contact = Contact(
        organization_id=other_org.id, first_name="Клиент", phone="+77020000001"
    )
    fixture.session.add(other_contact)
    await fixture.session.flush()
    other_lead = Lead(
        organization_id=other_org.id,
        contact_id=other_contact.id,
        pipeline_id=other_pipeline.id,
        stage_id=other_stage.id,
        title="Клиент",
        status="OPEN",
        ai_paused=False,
        custom_data={},
    )
    fixture.session.add(other_lead)
    await fixture.session.commit()

    seen_lead_ids: list[Any] = []

    async def fake_run_touch(
        session: Any, organization_id: Any, lead_id: Any
    ) -> touch_module.TouchOutcome:
        seen_lead_ids.append(lead_id)
        return touch_module.TouchOutcome("skipped", "stub")

    monkeypatch.setattr(touch_module, "run_touch", fake_run_touch)

    await touch_module.scan_due(fixture.session, limit=CAPACITY)

    # Only capacity ran, and — this is the part that matters — every lead that did
    # not fit was pushed to a later attempt instead of being silently left at the
    # head of the queue. Without that, the same over-subscribed organization wins
    # the same slots on every scan and nobody behind it is ever reached.
    assert len(seen_lead_ids) == CAPACITY
    postponed = list(
        (
            await fixture.session.execute(
                select(LeadAutopilotState).where(
                    LeadAutopilotState.lead_id.not_in(seen_lead_ids),
                    LeadAutopilotState.next_attempt_at.is_not(None),
                )
            )
        ).scalars()
    )
    assert postponed, "leads that did not fit must be rescheduled, not dropped"
    now = utcnow()
    assert all(as_utc(state.next_attempt_at) > now for state in postponed)
    assert {state.touch_status for state in postponed} == {touch_schedule.RETRY}


@pytest.mark.asyncio
async def test_a_drafted_but_unsent_lead_does_not_block_fresh_leads_forever(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In drafts-only mode a "first contact" produces an ``AutopilotDraft``, never a
    real ``Message`` -- so the prefilter's old message-only anchor left a drafted lead
    permanently tied with a genuinely untouched one for first priority. Combined with
    the per-organization ranked window, a large enough pile of already-drafted leads
    could occupy every slot forever and a fresh lead behind them would never be
    reached at all, not merely delayed."""
    from app.models import AutopilotDraft, Contact, Lead
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings, Settings(drafts_only=True)
    )
    await fixture.session.commit()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)

    for i in range(CAPACITY):
        contact = Contact(
            organization_id=fixture.organization.id,
            first_name="Клиент",
            phone=f"+7702000{i:04d}",
        )
        fixture.session.add(contact)
        await fixture.session.flush()
        lead = Lead(
            organization_id=fixture.organization.id,
            contact_id=contact.id,
            pipeline_id=pipeline.id,
            stage_id=stage1.id,
            title="Клиент",
            status="OPEN",
            ai_paused=False,
            custom_data={},
        )
        fixture.session.add(lead)
        await fixture.session.flush()
        fixture.session.add(
            LeadAutopilotState(
                organization_id=fixture.organization.id,
                lead_id=lead.id,
                stage_id=stage1.id,
                asked_question_keys=[],
                touches_sent=0,
                last_touch_at=utcnow(),
            )
        )
    await fixture.session.commit()

    _fresh_contact, fresh_lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте!")

    await touch_module.scan_due(fixture.session, limit=CAPACITY)

    draft = (
        await fixture.session.execute(
            select(AutopilotDraft).where(AutopilotDraft.lead_id == fresh_lead.id)
        )
    ).scalar_one_or_none()
    assert draft is not None, "the fresh lead must still be reachable behind a full backlog"


# --- organization-wide autopilot gating ---------------------------------------------


@pytest.mark.asyncio
async def test_organization_autopilot_switch_off_blocks_a_touch(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings, Settings(ai_enabled=False)
    )
    await fixture.session.commit()
    calls = stub_touch_draft(monkeypatch, "x")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "skipped"
    assert outcome.reason == "autopilot disabled for organization"
    assert calls == []


@pytest.mark.asyncio
async def test_organization_autopilot_switch_off_blocks_a_reactive_reply(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.engine import turn as turn_module
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="should not send"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings, Settings(ai_enabled=False)
    )
    await fixture.session.commit()
    message = await fixture.inbound(contact, lead, "Привет")

    outcome = await turn_module.run_turn(
        fixture.session, fixture.organization.id, lead.id, message.id
    )

    assert outcome.status == "skipped"
    assert outcome.reason == "autopilot disabled for organization"
    assert calls == []


@pytest.mark.asyncio
async def test_active_hours_gate_matches_the_same_window_check_as_quiet_hours(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pure function, tested the same way in_quiet_hours is: against a window
    recomputed from the real clock rather than a fixed boolean, so the assertion
    holds regardless of what time the suite happens to run."""
    from app.modules.organizations.service import in_active_hours

    hour = utcnow().hour
    window = ((hour - 1) % 24, hour)  # excludes the current hour
    assert in_active_hours(window, "UTC") is False
    assert in_active_hours(None, "UTC") is True


@pytest.mark.asyncio
async def test_organization_active_hours_outside_the_window_blocks_a_touch(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    hour = utcnow().hour
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings,
        Settings(active_hours=((hour - 2) % 24, (hour - 1) % 24)),
    )
    await fixture.session.commit()
    calls = stub_touch_draft(monkeypatch, "x")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "skipped"
    assert outcome.reason == "outside organization active hours"
    assert calls == []


@pytest.mark.asyncio
async def test_organization_send_pause_blocks_a_second_send_immediately_after(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pause is what keeps a fresh import of hundreds of contacts from going
    out as one burst; it must apply across different leads in the same org, not
    just repeated attempts on the same one."""
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings,
        Settings(send_pause_min_minutes=5, send_pause_max_minutes=10),
    )
    await fixture.session.commit()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact_a, lead_a = await fixture.add_lead(pipeline, stage1)
    # add_lead always uses the same phone number; a second contact needs its own
    # to avoid the unique (organization_id, phone) constraint.
    contact_b = Contact(
        organization_id=fixture.organization.id, first_name="Бауржан", phone="+77010000002"
    )
    fixture.session.add(contact_b)
    await fixture.session.flush()
    lead_b = Lead(
        organization_id=fixture.organization.id,
        contact_id=contact_b.id,
        pipeline_id=pipeline.id,
        stage_id=stage1.id,
        title="Бауржан",
        status="OPEN",
        custom_data={},
    )
    fixture.session.add(lead_b)
    await fixture.session.commit()
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "x")

    first = await touch_module.run_touch(fixture.session, fixture.organization.id, lead_a.id)
    second = await touch_module.run_touch(fixture.session, fixture.organization.id, lead_b.id)

    assert first.status == "sent"
    assert second.status == "skipped"
    assert second.reason == "organization send pause not elapsed"


@pytest.mark.asyncio
async def test_the_business_context_reaches_the_drafting_call(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's own description of the business is the model's only source of
    identity now -- the engine no longer injects the organization's name itself."""
    from app.modules.organizations.schemas import AutopilotOrgSettings, write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings,
        AutopilotOrgSettings(business_context="Стоматология: имплантация и лечение"),
    )
    await fixture.session.commit()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    calls = stub_touch_draft(monkeypatch, "x")

    await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert calls[0]["business_context"] == "Стоматология: имплантация и лечение"


@pytest.mark.asyncio
async def test_drafts_only_mode_holds_the_message_instead_of_sending_it(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole point of the toggle: nothing reaches WhatsApp on its own."""
    from sqlalchemy import select as sa_select

    from app.models import AutopilotDraft
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings, Settings(drafts_only=True)
    )
    await fixture.session.commit()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    sent = stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте! Меня зовут ассистент.")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "drafted"
    assert sent == [], "drafts-only must never reach the WhatsApp send path"

    draft = (
        await fixture.session.execute(
            sa_select(AutopilotDraft).where(AutopilotDraft.lead_id == lead.id)
        )
    ).scalar_one()
    assert draft.status.value == "PENDING"
    assert draft.body == "Здравствуйте! Меня зовут ассистент."
    assert draft.kind == "first_contact"
    assert draft.contact_id == contact.id


@pytest.mark.asyncio
async def test_first_contact_draft_carries_the_flagged_attachment(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A material flagged auto_attach_first_contact reaches the drafts-only queue --
    without this the autopilot's own first message could never carry a file, only the
    manually-invoked draft dialog could."""
    from sqlalchemy import select as sa_select

    from app.models import AutopilotDraft
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings, Settings(drafts_only=True)
    )
    await fixture.session.commit()
    asset = await fixture.add_knowledge_asset()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте!")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "drafted"
    draft = (
        await fixture.session.execute(
            sa_select(AutopilotDraft).where(AutopilotDraft.lead_id == lead.id)
        )
    ).scalar_one()
    assert draft.attachment_asset_id == asset.id


@pytest.mark.asyncio
async def test_first_contact_attachment_is_ignored_when_not_flagged(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sendable material with the flag off must not be picked automatically -- the
    manual draft dialog is still the only way to offer it."""
    from sqlalchemy import select as sa_select

    from app.models import AutopilotDraft
    from app.modules.organizations.schemas import AutopilotOrgSettings as Settings
    from app.modules.organizations.schemas import write_autopilot_settings

    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = write_autopilot_settings(
        fixture.organization.settings, Settings(drafts_only=True)
    )
    await fixture.session.commit()
    await fixture.add_knowledge_asset(auto_attach_first_contact=False)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте!")

    await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    draft = (
        await fixture.session.execute(
            sa_select(AutopilotDraft).where(AutopilotDraft.lead_id == lead.id)
        )
    ).scalar_one()
    assert draft.attachment_asset_id is None


@pytest.mark.asyncio
async def test_first_contact_sends_the_flagged_attachment_directly_outside_drafts_only(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside drafts-only mode the file must reach the client with the very first
    message, through the same delivery path (and ledger) as a manual send."""
    from app.modules.knowledge import storage
    from app.modules.outreach import service as outreach_service

    await fixture.connect_waha(monkeypatch)
    asset = await fixture.add_knowledge_asset()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(TOUCH_STAGE)
    _contact, lead = await fixture.add_lead(pipeline, stage1)
    stub_send(monkeypatch)
    stub_touch_draft(monkeypatch, "Здравствуйте!")

    files_sent: list[dict[str, Any]] = []

    async def fake_send_file(config: Any, api_key: str, chat_id: str, **kwargs: Any) -> str:
        files_sent.append({"chat_id": chat_id, **kwargs})
        return "wamid.file"

    monkeypatch.setattr(outreach_service, "send_file", fake_send_file)
    monkeypatch.setattr(storage, "exists", lambda _key: True)
    monkeypatch.setattr(storage, "read_bytes", lambda _key: b"video-bytes")

    outcome = await touch_module.run_touch(fixture.session, fixture.organization.id, lead.id)

    assert outcome.status == "sent"
    assert len(files_sent) == 1
    assert files_sent[0]["filename"] == asset.file_name


@pytest.mark.asyncio
async def test_organization_send_pause_releases_once_the_scheduled_time_passes(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.organizations.service import claim_send_slot

    await fixture.connect_waha(monkeypatch)
    assert await claim_send_slot(fixture.session, fixture.organization) is True
    assert await claim_send_slot(fixture.session, fixture.organization) is False

    state = dict(fixture.organization.settings["autopilot_state"])
    state["next_send_at"] = (utcnow() - timedelta(minutes=1)).isoformat()
    fixture.organization.settings = {**fixture.organization.settings, "autopilot_state": state}

    assert await claim_send_slot(fixture.session, fixture.organization) is True
