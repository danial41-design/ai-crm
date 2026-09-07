"""The autopilot engine: fact-gap questions, safety stops, stage advance, templates.

This is the one component that autonomously sends WhatsApp messages to real clients,
so the safety-critical paths (a refusal stops it, a question is never re-asked, a
manual reply yields control back) get the same weight as the happy path.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.core.permissions import WILDCARD_PERMISSION
from app.models import (
    Base,
    Contact,
    Integration,
    KnowledgeAsset,
    KnowledgeStatus,
    Lead,
    LeadAutopilotState,
    Message,
    Organization,
    OrganizationMembership,
    Permission,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    Role,
    SemanticFact,
    Template,
    User,
    UserRole,
)
from app.modules.engine import relay as relay_module
from app.modules.engine import touch as touch_module
from app.modules.engine import turn as turn_module
from app.modules.engine.schemas import ExtractedFact, TurnResult
from app.modules.integrations import waha
from app.modules.integrations.schemas import WahaConnectRequest
from app.modules.integrations.service import connect_waha
from app.modules.messages import service as messages_service
from app.modules.messages.schemas import MessageSend
from app.modules.messages.service import record_inbound, send_message
from app.modules.pipelines.stage_config import SETTINGS_KEY, StageConfig
from app.shared.time import utcnow

QUESTION = "Какой у вас бюджет на этот проект?"


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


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
        )
        user = User(email="owner@acme.test", full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()
        # A real Role/Permission grant, not just a synthetic ActorContext: the
        # engine re-resolves its principal from the database on every turn (the
        # same way the worker's automations do), so the DB rows are what matters.
        wildcard = Permission(key=WILDCARD_PERMISSION)
        self.session.add(wildcard)
        await self.session.flush()
        role = Role(
            organization_id=organization.id, key="OWNER", name="Owner", permissions=[wildcard]
        )
        self.session.add(role)
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()
        self.session.add(UserRole(membership_id=membership.id, role_id=role.id))
        self.organization = organization
        self.actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=organization.id,
            permissions=frozenset({"*"}),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )
        await self.session.commit()
        return self

    async def connect_waha(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A connected WhatsApp that answers — including the number check."""
        monkeypatch.setenv("WAHA_TEST_KEY", "secret-api-key")
        stub_whatsapp_registry(monkeypatch)
        await connect_waha(
            self.session,
            self.actor,
            WahaConnectRequest(
                base_url="http://waha.internal:3000",
                session="default",
                credential_ref="env:WAHA_TEST_KEY",
            ),
        )

    async def add_pipeline(
        self, stage1_config: StageConfig, stage2_config: StageConfig | None = None
    ) -> tuple[Pipeline, PipelineStage, PipelineStage]:
        pipeline = Pipeline(
            organization_id=self.organization.id, name="Sales", entity_type="lead", settings={}
        )
        self.session.add(pipeline)
        await self.session.flush()
        stage1 = PipelineStage(
            organization_id=self.organization.id,
            pipeline_id=pipeline.id,
            name="Первичный контакт",
            position=0,
            probability=10,
            type="OPEN",
            settings={SETTINGS_KEY: stage1_config.to_settings()},
        )
        stage2 = PipelineStage(
            organization_id=self.organization.id,
            pipeline_id=pipeline.id,
            name="Успех",
            position=1,
            probability=100,
            type="WON",
            settings={SETTINGS_KEY: (stage2_config or StageConfig.disabled()).to_settings()},
        )
        self.session.add_all([stage1, stage2])
        await self.session.flush()
        self.session.add(
            PipelineTransition(
                organization_id=self.organization.id,
                pipeline_id=pipeline.id,
                source_stage_id=stage1.id,
                target_stage_id=stage2.id,
                enabled=True,
                conditions={},
            )
        )
        await self.session.commit()
        return pipeline, stage1, stage2

    async def add_lead(
        self, pipeline: Pipeline, stage: PipelineStage, *, paused: bool = False
    ) -> tuple[Contact, Lead]:
        contact = Contact(
            organization_id=self.organization.id, first_name="Айгуль", phone="+77010000001"
        )
        self.session.add(contact)
        await self.session.flush()
        lead = Lead(
            organization_id=self.organization.id,
            contact_id=contact.id,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            title="Айгуль",
            status="OPEN",
            ai_paused=paused,
            custom_data={},
        )
        self.session.add(lead)
        await self.session.commit()
        return contact, lead

    async def inbound(self, contact: Contact, lead: Lead, body: str) -> Message:
        message = Message(
            organization_id=self.organization.id,
            channel="whatsapp",
            direction="IN",
            contact_id=contact.id,
            lead_id=lead.id,
            body=body,
        )
        self.session.add(message)
        await self.session.commit()
        return message

    async def add_knowledge_asset(
        self,
        *,
        sendable: bool = True,
        auto_attach_first_contact: bool = True,
        status: KnowledgeStatus = KnowledgeStatus.READY,
    ) -> KnowledgeAsset:
        asset = KnowledgeAsset(
            organization_id=self.organization.id,
            title="Видео о клинике",
            kind="video",
            media_type="video/mp4",
            file_name="clinic.mp4",
            storage_key="unused/in-tests",
            byte_size=1,
            checksum="deadbeef",
            status=status,
            sendable=sendable,
            auto_attach_first_contact=auto_attach_first_contact,
        )
        self.session.add(asset)
        await self.session.commit()
        return asset

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


def stub_reply(monkeypatch: pytest.MonkeyPatch, result: TurnResult | None) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake(**kwargs: Any) -> TurnResult | None:
        calls.append(kwargs)
        return result

    monkeypatch.setattr(turn_module, "generate_turn", fake)
    return calls


def stub_send(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []

    async def fake_send(config: Any, api_key: str, chat_id: str, text: str) -> str:
        sent.append(text)
        # Globally unique, not just within this closure's own count: a test may
        # call stub_send more than once (e.g. after a turn already sent one reply
        # via an earlier stub), and external_id is unique per organization.
        return f"wamid.out.{uuid4().hex}"

    monkeypatch.setattr(messages_service, "send_text", fake_send)
    return sent


def stub_whatsapp_registry(
    monkeypatch: pytest.MonkeyPatch, *, registered: bool = True
) -> list[str]:
    """Answer the "is this number on WhatsApp?" check a first contact now makes.

    `run_touch` verifies the number against WAHA before the first cold message,
    and an unreachable WAHA is deliberately not the same as an absent number — it
    raises rather than deleting the lead. With no WAHA in the tests that check is
    a connection error, so every first-contact test would skip. Returns the list
    of numbers that were checked.
    """
    checked: list[str] = []

    async def fake_check(config: Any, api_key: str, phone: str) -> str | None:
        checked.append(phone)
        return waha.chat_id_for_phone(phone) if registered else None

    monkeypatch.setattr(touch_module, "check_phone_exists", fake_check)
    return checked


async def run(fixture: Fixture, lead: Lead, message: Message) -> turn_module.TurnOutcome:
    return await turn_module.run_turn(fixture.session, fixture.organization.id, lead.id, message.id)


def stage_with_question(**overrides: Any) -> StageConfig:
    return StageConfig.model_validate(
        {
            "goal": "Узнать бюджет клиента",
            "required_fields": [
                {
                    "key": "budget",
                    "scope": "lead",
                    "question": QUESTION,
                    "accept_inferred": True,
                    "min_confidence": 0.6,
                }
            ],
            "transition": {"on_complete": "next", "require_all_fields": True},
            **overrides,
        }
    )


@pytest.fixture
async def fixture() -> Any:
    created = await Fixture().setup()
    try:
        yield created
    finally:
        await created.close()


# --- facts without questionnaire ------------------------------------------------


@pytest.mark.asyncio
async def test_legacy_required_field_does_not_force_a_question(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    calls = stub_reply(
        monkeypatch,
        TurnResult(
            trigger="neutral", reply="Рад помочь! Кстати, какой у вас бюджет на этот проект?"
        ),
    )
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Здравствуйте")

    outcome = await run(fixture, lead, message)

    assert outcome.status == "handled"
    assert outcome.reply_sent is True
    # required_fields are retained only for backward-compatible JSON reads. The
    # new scenario engine never turns them into a questionnaire or stage gate.
    assert calls[0]["pending_question"] is None
    assert sent == ["Рад помочь! Кстати, какой у вас бюджет на этот проект?"]
    state = (
        await fixture.session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one()
    assert state.asked_question_keys == []


@pytest.mark.asyncio
async def test_never_re_asks_a_question_already_asked_this_stage(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Понял, спасибо"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    fixture.session.add(
        LeadAutopilotState(
            organization_id=fixture.organization.id,
            lead_id=lead.id,
            stage_id=stage1.id,
            asked_question_keys=["budget"],
        )
    )
    await fixture.session.commit()
    message = await fixture.inbound(contact, lead, "Не готов сказать сумму")

    outcome = await run(fixture, lead, message)

    assert outcome.status == "handled"
    assert sent == ["Понял, спасибо"]  # falls back to the free reply, not the question again


@pytest.mark.asyncio
async def test_an_explicit_fact_is_saved_without_implicit_stage_transition(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(
        monkeypatch,
        TurnResult(
            trigger="neutral",
            reply="Отлично, беру в работу",
            facts=[
                ExtractedFact(
                    scope="lead", key="budget", value="500000", confidence=1.0, source="explicit"
                )
            ],
        ),
    )
    pipeline, stage1, stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Бюджет 500000 тенге")

    outcome = await run(fixture, lead, message)

    assert outcome.stage_moved is False
    moved = await fixture.session.get(Lead, lead.id)
    assert moved.stage_id == stage1.id
    fact = (
        await fixture.session.execute(select(SemanticFact).where(SemanticFact.fact_key == "budget"))
    ).scalar_one()
    assert fact.value == "500000" and fact.source == "explicit"


@pytest.mark.asyncio
async def test_an_inferred_fact_below_confidence_does_not_resolve_the_field(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(
        monkeypatch,
        TurnResult(
            trigger="neutral",
            reply="ignored",
            facts=[
                ExtractedFact(
                    scope="lead",
                    key="budget",
                    value="maybe a lot",
                    confidence=0.3,
                    source="inferred",
                )
            ],
        ),
    )
    pipeline, stage1, stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Наверное дорого может быть")

    outcome = await run(fixture, lead, message)

    assert outcome.stage_moved is False
    # The field is still open (confidence too low to resolve it), so the model's
    # reply -- which was told to weave the question in -- is what gets sent.
    assert sent == ["ignored"]


# --- safety --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_refusal_stops_the_conversation_and_pauses_the_lead(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="never_contact", reply="ignored"))
    config = StageConfig.model_validate(
        {
            "goal": "Продать",
            "scenarios": [{"trigger": "never_contact", "action": "stop"}],
        }
    )
    pipeline, stage1, _stage2 = await fixture.add_pipeline(config)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Больше не пишите мне никогда")

    outcome = await run(fixture, lead, message)

    assert outcome.reply_sent is False
    assert sent == []
    paused = await fixture.session.get(Lead, lead.id)
    assert paused.ai_paused is True


@pytest.mark.asyncio
async def test_reply_stop_sends_one_message_then_pauses(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="hard_refusal", reply="ignored"))
    config = StageConfig.model_validate(
        {
            "goal": "Продать",
            "scenarios": [
                {
                    "trigger": "hard_refusal",
                    "action": "reply_stop",
                    "instruction": "Понял, больше не побеспокою.",
                }
            ],
        }
    )
    pipeline, stage1, _stage2 = await fixture.add_pipeline(config)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Нет, не интересно, отстаньте")

    outcome = await run(fixture, lead, message)

    assert outcome.reply_sent is True
    assert sent == ["Понял, больше не побеспокою."]
    paused = await fixture.session.get(Lead, lead.id)
    assert paused.ai_paused is True


@pytest.mark.asyncio
async def test_paused_lead_is_skipped_without_calling_the_model(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="should not be seen"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1, paused=True)
    message = await fixture.inbound(contact, lead, "Привет")

    outcome = await run(fixture, lead, message)

    assert outcome.status == "skipped"
    assert calls == []


@pytest.mark.asyncio
async def test_acknowledgement_is_skipped_without_calling_the_model(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="should not be seen"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Ок, спасибо")

    outcome = await run(fixture, lead, message)

    assert outcome.status == "skipped"
    assert outcome.reason == "low-value inbound message"
    assert calls == []


@pytest.mark.asyncio
async def test_yes_or_no_still_reaches_the_model(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Спасибо за ответ."))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Да")

    await run(fixture, lead, message)

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_the_business_context_reaches_the_reply_call(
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
    stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Здравствуйте!"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Привет")

    await run(fixture, lead, message)

    assert calls[0]["business_context"] == "Стоматология: имплантация и лечение"


@pytest.mark.asyncio
async def test_a_handled_turn_is_recorded_in_the_human_readable_activity_log(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.engine.activity import list_activity

    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Здравствуйте!"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Привет")

    await run(fixture, lead, message)

    entries = await list_activity(fixture.session, fixture.actor)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.lead_id == lead.id
    assert entry.phone == contact.phone
    assert entry.outcome == "handled"
    assert entry.reply == "Здравствуйте!"
    assert entry.instructions  # the actual prompt text, non-empty
    assert any("neutral" in c for c in entry.conditions)
    assert not any(QUESTION in c for c in entry.conditions)


@pytest.mark.asyncio
async def test_a_reply_attaches_the_material_the_client_asked_for(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without this the model had no way to know whether a file would actually go
    out, and would promise to "send the video again" while nothing was ever
    attached -- the trigger classification 'materials_requested' existed in the
    vocabulary but nothing ever acted on it."""
    from app.models import KnowledgeChunk
    from app.modules.knowledge import storage
    from app.modules.outreach import service as outreach_service

    await fixture.connect_waha(monkeypatch)
    asset = await fixture.add_knowledge_asset()
    fixture.session.add(
        KnowledgeChunk(
            organization_id=fixture.organization.id,
            asset_id=asset.id,
            position=0,
            content="Видео обзор клиники",
            search_text="видео обзор клиники",
        )
    )
    await fixture.session.commit()
    stub_send(monkeypatch)
    stub_reply(
        monkeypatch,
        TurnResult(trigger="materials_requested", reply="Конечно, отправляю видео!"),
    )
    pipeline, stage1, _stage2 = await fixture.add_pipeline(
        StageConfig.model_validate(
            {"goal": "Продать", "questions_enabled": False, "transition": {"on_complete": "manual"}}
        )
    )
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Скиньте видео ещё раз")

    files_sent: list[dict[str, Any]] = []

    async def fake_send_file(config: Any, api_key: str, chat_id: str, **kwargs: Any) -> str:
        files_sent.append({"chat_id": chat_id, **kwargs})
        return "wamid.file"

    monkeypatch.setattr(outreach_service, "send_file", fake_send_file)
    monkeypatch.setattr(storage, "exists", lambda _key: True)
    monkeypatch.setattr(storage, "read_bytes", lambda _key: b"video-bytes")

    outcome = await run(fixture, lead, message)

    assert outcome.status == "handled"
    assert len(files_sent) == 1
    assert files_sent[0]["filename"] == asset.file_name


@pytest.mark.asyncio
async def test_stage_with_autopilot_disabled_is_skipped(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    calls = stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="x"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(StageConfig.disabled())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Привет")

    outcome = await run(fixture, lead, message)

    assert outcome.status == "skipped"
    assert calls == []


# --- manual takeover -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_manual_reply_pauses_the_lead(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)

    await send_message(
        fixture.session,
        fixture.actor,
        MessageSend(contact_id=contact.id, body="Я перезвоню сам"),
        source="USER",
    )

    refreshed = await fixture.session.get(Lead, lead.id)
    assert refreshed.ai_paused is True


@pytest.mark.asyncio
async def test_the_autopilots_own_send_does_not_pause_itself(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    stub_send(monkeypatch)
    pipeline, stage1, _stage2 = await fixture.add_pipeline(stage_with_question())
    contact, lead = await fixture.add_lead(pipeline, stage1)

    await send_message(
        fixture.session,
        fixture.actor,
        MessageSend(contact_id=contact.id, body=QUESTION),
        source="AI_AUTOPILOT",
    )

    refreshed = await fixture.session.get(Lead, lead.id)
    assert refreshed.ai_paused is False


# --- templates -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_template_renders_and_sends_the_configured_template(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="price_requested", reply="ignored"))
    fixture.session.add(
        Template(
            organization_id=fixture.organization.id,
            name="price_list",
            type="message",
            channel="whatsapp",
            content="Здравствуйте, {{contact_first_name}}! Прайс во вложении.",
            active=True,
        )
    )
    await fixture.session.commit()
    config = StageConfig.model_validate(
        {
            "goal": "Продать",
            "scenarios": [
                {"trigger": "price_requested", "action": "send_template", "template": "price_list"}
            ],
        }
    )
    pipeline, stage1, _stage2 = await fixture.add_pipeline(config)
    contact, lead = await fixture.add_lead(pipeline, stage1)
    message = await fixture.inbound(contact, lead, "Скиньте прайс")

    outcome = await run(fixture, lead, message)

    assert outcome.reply_sent is True
    assert sent == ["Здравствуйте, Айгуль! Прайс во вложении."]


# --- relay -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_relay_handles_an_inbound_message_exactly_once(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    stub_reply(monkeypatch, TurnResult(trigger="neutral", reply="Здравствуйте!"))
    pipeline, stage1, _stage2 = await fixture.add_pipeline(
        StageConfig.model_validate(
            {
                "goal": "Поздороваться",
                "questions_enabled": False,
                "transition": {"on_complete": "manual"},
            }
        )
    )
    contact, lead = await fixture.add_lead(pipeline, stage1)
    # The relay holds a bubble for `reply_after_inbound_seconds` so a client typing
    # in several parts gets one answer to the assembled thought. That debounce has
    # its own test below; here it would just make the batch return nothing.
    fixture.organization.settings = {"autopilot": {"reply_after_inbound_seconds": 0}}
    await fixture.session.commit()

    row = (await fixture.session.execute(select(Integration))).scalar_one()
    await record_inbound(
        fixture.session,
        fixture.actor,
        row,
        chat_id="77010000001@c.us",
        body="Добрый день",
        external_id="wamid.1",
        display_name="Айгуль",
    )

    first = await relay_module.relay_batch(fixture.session)
    second = await relay_module.relay_batch(fixture.session)

    assert first["handled"] == 1
    assert second["handled"] == 0 and second["skipped"] == 0 and second["failed"] == 0
    assert sent == ["Здравствуйте!"]


@pytest.mark.asyncio
async def test_relay_waits_for_the_last_message_in_a_client_burst(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    fixture.organization.settings = {"autopilot": {"reply_after_inbound_seconds": 0}}
    await fixture.session.commit()
    pipeline, stage1, _stage2 = await fixture.add_pipeline(
        StageConfig.model_validate({"goal": "Ответить", "transition": {"on_complete": "manual"}})
    )
    contact, lead = await fixture.add_lead(pipeline, stage1)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()
    first = await record_inbound(
        fixture.session, fixture.actor, integration, "77010000001@c.us", "Нужна", "burst-1", None
    )
    second = await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        "77010000001@c.us",
        "автоматизация",
        "burst-2",
        None,
    )
    assert first is not None and second is not None
    # Every timestamp column defaults to the database's `now()`, which on Postgres
    # is the transaction start -- so two rows written in one transaction carry the
    # same instant and "which bubble is latest" would fall to a random UUID. Real
    # bubbles arrive as separate webhooks in separate transactions; spacing them
    # here reproduces that instead of depending on primary-key ordering.
    first.occurred_at = utcnow() - timedelta(seconds=2)
    second.occurred_at = utcnow()
    await fixture.session.commit()
    handled: list[object] = []

    async def fake_turn(*args: object, **kwargs: object) -> turn_module.TurnOutcome:
        del kwargs
        handled.append(args[-1])
        return turn_module.TurnOutcome("handled")

    monkeypatch.setattr(relay_module, "run_turn", fake_turn)
    result = await relay_module.relay_batch(fixture.session)

    assert result == {"handled": 1, "skipped": 1, "failed": 0}
    assert handled == [second.id]
