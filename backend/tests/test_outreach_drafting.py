"""Drafting a client message: conversation state, context economy, and no-repeat rules.

The model is stubbed throughout. What is under test is everything around it — which
state the conversation is read as, how much of the thread reaches the prompt, and what
the server does with an answer that breaks the rules. A test that needed a real model
would be measuring the model, not this code.

The load-bearing claim is that generating writes nothing: a draft the manager rejects
must leave no trace in the client's history.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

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
from app.models import (
    Base,
    Contact,
    ConversationSummary,
    KnowledgeAsset,
    KnowledgeStatus,
    Message,
    Organization,
    OrganizationMembership,
    User,
)
from app.modules.knowledge.schemas import DraftRequest
from app.modules.outreach import conversation as conversation_module
from app.modules.outreach import drafting
from app.modules.outreach.conversation import AWAITING, NEW, REPLY

CALLS: list[dict[str, Any]] = []


def stub_model(answer: dict[str, Any]) -> Any:
    """Record the prompt and return a fixed answer, so the prompt itself is assertable."""

    async def call(**kwargs: Any) -> dict[str, Any]:
        CALLS.append(kwargs)
        return answer

    return call


class Fixture:
    def __init__(self) -> None:
        self.session: AsyncSession
        self.engine: AsyncEngine
        self.actor: ActorContext
        self.contact: Contact
        #: Messages are stamped explicitly and one minute apart. SQLite's CURRENT_TIMESTAMP
        #: has one-second resolution, so rows written in the same second would tie and the
        #: only tiebreaker is a random UUID - which would make thread order, and therefore
        #: the conversation state under test, non-deterministic. Real threads carry
        #: provider timestamps and do not have this problem.
        self.clock = datetime(2026, 8, 1, 9, 0, tzinfo=UTC)

    async def setup(self, tmp_path: Path) -> Fixture:
        from app.core.config import settings

        settings.knowledge_storage_dir = str(tmp_path / "knowledge")
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.engine = engine
        self.session = async_sessionmaker(engine, expire_on_commit=False)()

        organization = Organization(
            name="Сервис Плюс",
            country="KZ",
            city="Алматы",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="Ремонт техники",
        )
        user = User(email="owner@example.com", password_hash="x", full_name="Владелец")
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()
        self.actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=organization.id,
            permissions=frozenset(
                {"ai.use", "messages.read", "messages.send", "knowledge.read", "contacts.read"}
            ),
            role_keys=frozenset({"MANAGER"}),
            record_scope=RecordScope.ALL,
        )
        self.contact = Contact(
            organization_id=organization.id,
            first_name="Айгуль",
            phone="77081669347",
            whatsapp="77081669347",
        )
        self.session.add(self.contact)
        await self.session.commit()
        return self

    async def say(self, direction: str, body: str) -> Message:
        self.clock += timedelta(minutes=1)
        message = Message(
            organization_id=self.actor.organization_id,
            channel="whatsapp",
            direction=direction,
            contact_id=self.contact.id,
            body=body,
            external_id=uuid4().hex,
            occurred_at=self.clock,
        )
        self.session.add(message)
        await self.session.commit()
        return message

    async def material(
        self, title: str, text: str, *, sendable: bool = True, tags: list[str] | None = None
    ) -> UUID:
        from app.models import KnowledgeChunk
        from app.modules.knowledge import extract, retrieval

        asset = KnowledgeAsset(
            organization_id=self.actor.organization_id,
            title=title,
            kind="text",
            media_type="text/plain",
            file_name=f"{title}.txt",
            storage_key=f"{self.actor.organization_id}/{uuid4().hex}.txt",
            byte_size=len(text.encode()),
            checksum=uuid4().hex,
            status=KnowledgeStatus.READY,
            extracted_text=text,
            tags=tags or [],
            sendable=sendable,
        )
        self.session.add(asset)
        await self.session.flush()
        for position, fragment in enumerate(extract.chunk(text)):
            self.session.add(
                KnowledgeChunk(
                    organization_id=self.actor.organization_id,
                    asset_id=asset.id,
                    position=position,
                    content=fragment,
                    search_text=retrieval.search_text(fragment),
                )
            )
        await self.session.commit()
        return asset.id

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


@pytest.fixture
async def fixture(tmp_path: Path) -> Any:
    CALLS.clear()
    item = await Fixture().setup(tmp_path)
    try:
        yield item
    finally:
        await item.close()


ANSWER = {
    "message": "Диагностика бесплатная.",
    "attachment_ids": [],
    "reason": "Ответ есть в базе знаний",
    "should_send": True,
    "warning": None,
}


# --- conversation state -------------------------------------------------------------


async def test_an_empty_thread_is_read_as_a_first_contact(fixture: Fixture) -> None:
    thread = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert thread.state == NEW
    assert thread.recent == []


async def test_a_client_message_last_means_they_are_waiting(fixture: Fixture) -> None:
    await fixture.say("OUT", "Здравствуйте!")
    await fixture.say("IN", "Сколько стоит диагностика?")
    thread = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert thread.state == REPLY
    assert thread.last_client_message == "Сколько стоит диагностика?"


async def test_our_message_last_means_the_client_has_not_answered(fixture: Fixture) -> None:
    await fixture.say("IN", "Здравствуйте")
    await fixture.say("OUT", "Добрый день! Чем помочь?")
    thread = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert thread.state == AWAITING


async def test_the_transcript_labels_each_side(fixture: Fixture) -> None:
    await fixture.say("IN", "Здравствуйте")
    await fixture.say("OUT", "Добрый день")
    thread = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert thread.transcript() == "Клиент: Здравствуйте\nМенеджер: Добрый день"


# --- token economy ------------------------------------------------------------------


async def test_only_the_recent_turns_go_to_the_model_verbatim(fixture: Fixture) -> None:
    """A long thread must not grow the prompt without bound (ТЗ §5)."""
    for index in range(40):
        await fixture.say("IN" if index % 2 else "OUT", f"Сообщение {index}")

    thread = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert len(thread.recent) == conversation_module.RECENT_TURNS
    assert thread.total_messages == 40
    assert "Сообщение 39" in thread.transcript()
    assert "Сообщение 0" not in thread.transcript()


async def test_a_short_thread_costs_no_summary_call(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(conversation_module, "structured_response", stub_model({"summary": "x"}))
    for index in range(4):
        await fixture.say("IN", f"Сообщение {index}")
    await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert CALLS == [], "summarising four messages would cost more than it saves"


async def test_the_summary_is_generated_once_and_then_reused(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse is keyed on the last covered message, so an unchanged thread is free."""
    monkeypatch.setattr(
        conversation_module,
        "structured_response",
        stub_model({"summary": "Клиент спрашивал про ремонт."}),
    )
    for index in range(30):
        await fixture.say("IN" if index % 2 else "OUT", f"Сообщение {index}")

    first = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert first.summary == "Клиент спрашивал про ремонт."
    assert len(CALLS) == 1

    second = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert second.summary == first.summary
    assert len(CALLS) == 1, "an unchanged thread must not be re-summarised"

    # A new message pushes an older one out of the recent window, so the cache is stale.
    await fixture.say("IN", "Ещё вопрос")
    await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert len(CALLS) == 2

    cached = (
        await fixture.session.execute(
            select(ConversationSummary).where(
                ConversationSummary.contact_id == fixture.contact.id
            )
        )
    ).scalars()
    assert len(list(cached)) == 1, "one cached summary per contact, not one per generation"


async def test_the_summary_uses_the_cheap_model(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(conversation_module, "structured_response", stub_model({"summary": "s"}))
    for index in range(30):
        await fixture.say("IN", f"Сообщение {index}")
    await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert CALLS[0]["model"] == settings.ai_summary_model


async def test_an_unavailable_summariser_degrades_instead_of_failing(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.ai_agent.provider import AIProviderUnavailable

    async def unavailable(**kwargs: Any) -> dict[str, Any]:
        raise AIProviderUnavailable("no key")

    monkeypatch.setattr(conversation_module, "structured_response", unavailable)
    for index in range(30):
        await fixture.say("IN", f"Сообщение {index}")

    thread = await conversation_module.load(fixture.session, fixture.actor, fixture.contact.id)
    assert thread.summary == ""
    assert len(thread.recent) == conversation_module.RECENT_TURNS, "recent context survives"


# --- the draft ----------------------------------------------------------------------


async def _draft(
    fixture: Fixture,
    monkeypatch: pytest.MonkeyPatch,
    answer: dict[str, Any],
    **kwargs: Any,
) -> Any:
    monkeypatch.setattr(drafting, "structured_response", stub_model(answer))
    return await drafting.build_draft(
        fixture.session,
        fixture.actor,
        DraftRequest(contact_id=fixture.contact.id, **kwargs),
    )


async def test_generating_a_draft_writes_nothing_to_the_conversation(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The safety property of the whole feature: a rejected draft leaves no trace."""
    await fixture.say("IN", "Сколько стоит диагностика?")
    before = len(
        list(
            (
                await fixture.session.execute(
                    select(Message).where(Message.contact_id == fixture.contact.id)
                )
            ).scalars()
        )
    )

    draft = await _draft(fixture, monkeypatch, ANSWER)
    assert draft.message == "Диагностика бесплатная."

    after = list(
        (
            await fixture.session.execute(
                select(Message).where(Message.contact_id == fixture.contact.id)
            )
        ).scalars()
    )
    assert len(after) == before


async def test_an_unanswered_outbound_message_produces_a_warning_not_a_repeat(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ТЗ §3: enforced server-side, so it holds even when the model says otherwise."""
    await fixture.say("IN", "Здравствуйте")
    await fixture.say("OUT", "Добрый день! Подскажите модель устройства.")

    draft = await _draft(
        fixture,
        monkeypatch,
        {**ANSWER, "message": "Добрый день! Подскажите модель устройства.", "warning": None},
    )
    assert draft.conversation_state == AWAITING
    assert draft.should_send is False
    assert draft.warning and "не ответил" in draft.warning


async def test_an_explicit_follow_up_request_is_allowed_to_send(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.say("OUT", "Добрый день! Подскажите модель устройства.")
    draft = await _draft(
        fixture,
        monkeypatch,
        {**ANSWER, "message": "Напоминаю о своём вопросе."},
        follow_up=True,
    )
    assert draft.conversation_state == AWAITING
    assert draft.should_send is True


async def test_an_empty_message_is_never_sendable(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.say("IN", "Здравствуйте")
    draft = await _draft(fixture, monkeypatch, {**ANSWER, "message": "   "})
    assert draft.should_send is False


async def test_a_first_contact_is_told_to_introduce_itself(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft = await _draft(fixture, monkeypatch, {**ANSWER, "message": "Здравствуйте! Меня зовут…"})
    assert draft.conversation_state == NEW
    assert "представься" in CALLS[0]["instructions"]
    assert "ПЕРЕПИСКА\nПереписки ещё не было." in CALLS[0]["user_input"]


# --- grounding and attachments ------------------------------------------------------


async def test_retrieved_material_reaches_the_prompt(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.material("Прайс", "Замена экрана стоит 25000 тенге.", tags=["прайс"])
    await fixture.say("IN", "Сколько стоит замена экрана?")

    await _draft(fixture, monkeypatch, ANSWER)
    assert "25000" in CALLS[0]["user_input"]
    assert "БАЗА ЗНАНИЙ" in CALLS[0]["user_input"]


async def test_no_material_found_tells_the_model_to_ask_rather_than_invent(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.say("IN", "Сколько стоит замена экрана?")
    await _draft(fixture, monkeypatch, ANSWER)
    assert "Не придумывай факты" in CALLS[0]["user_input"]


async def test_a_hallucinated_attachment_id_is_dropped(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model is asked to choose from a list; this is what makes it have to."""
    await fixture.material("Каталог", "Каталог услуг по ремонту.", sendable=True)
    await fixture.say("IN", "Пришлите каталог услуг")

    draft = await _draft(
        fixture, monkeypatch, {**ANSWER, "attachment_ids": [str(uuid4()), str(uuid4())]}
    )
    assert draft.attachments == []


async def test_a_material_marked_unsendable_is_never_offered(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    internal = await fixture.material(
        "Внутренний каталог", "Каталог услуг по ремонту.", sendable=False
    )
    await fixture.say("IN", "Пришлите каталог услуг")

    draft = await _draft(fixture, monkeypatch, {**ANSWER, "attachment_ids": [str(internal)]})
    assert draft.attachments == []
    assert "ДОСТУПНЫЕ ВЛОЖЕНИЯ\nНет." in CALLS[0]["user_input"]


async def test_at_most_one_attachment_survives(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await fixture.material("Каталог", "Каталог услуг по ремонту техники.")
    second = await fixture.material("Прайс", "Прайс на услуги по ремонту техники.")
    await fixture.say("IN", "Пришлите каталог и прайс на услуги")

    draft = await _draft(
        fixture, monkeypatch, {**ANSWER, "attachment_ids": [str(first), str(second)]}
    )
    assert len(draft.attachments) == 1


async def test_an_already_sent_material_is_not_offered_again(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import KnowledgeDelivery

    asset_id = await fixture.material("Каталог", "Каталог услуг по ремонту техники.")
    fixture.session.add(
        KnowledgeDelivery(
            organization_id=fixture.actor.organization_id,
            asset_id=asset_id,
            contact_id=fixture.contact.id,
        )
    )
    await fixture.session.commit()
    await fixture.say("IN", "Пришлите каталог услуг")

    draft = await _draft(fixture, monkeypatch, {**ANSWER, "attachment_ids": [str(asset_id)]})
    assert draft.attachments == []
    assert "УЖЕ ОТПРАВЛЕНО ЭТОМУ КЛИЕНТУ" in CALLS[0]["user_input"]
    assert "Каталог" in CALLS[0]["user_input"]


async def test_a_manager_instruction_is_labelled_as_guidance(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Placed after the transcript and labelled, so a client quoting an instruction
    cannot be mistaken for the manager giving one."""
    await fixture.say("IN", "Здравствуйте")
    await _draft(fixture, monkeypatch, ANSWER, instruction="Предложи встречу в четверг")
    prompt = CALLS[0]["user_input"]
    assert prompt.index("ПЕРЕПИСКА") < prompt.index("ПОЖЕЛАНИЕ МЕНЕДЖЕРА")


async def test_the_output_is_capped_so_a_runaway_reply_cannot_be_sent(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings

    await fixture.say("IN", "Здравствуйте")
    await _draft(fixture, monkeypatch, ANSWER)
    assert CALLS[0]["max_output_tokens"] == settings.ai_draft_max_tokens


async def test_drafting_requires_permissions(fixture: Fixture) -> None:
    from fastapi import HTTPException

    stripped = ActorContext(
        user_id=fixture.actor.user_id,
        membership_id=fixture.actor.membership_id,
        organization_id=fixture.actor.organization_id,
        permissions=frozenset({"messages.read"}),
        role_keys=frozenset({"EMPLOYEE"}),
        record_scope=RecordScope.ALL,
    )
    with pytest.raises(HTTPException) as raised:
        await drafting.build_draft(
            fixture.session, stripped, DraftRequest(contact_id=fixture.contact.id)
        )
    assert raised.value.status_code == 403


async def test_another_tenants_contact_cannot_be_drafted_for(fixture: Fixture) -> None:
    from fastapi import HTTPException

    other = ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=uuid4(),
        permissions=fixture.actor.permissions,
        role_keys=frozenset({"MANAGER"}),
        record_scope=RecordScope.ALL,
    )
    with pytest.raises(HTTPException) as raised:
        await drafting.build_draft(
            fixture.session, other, DraftRequest(contact_id=fixture.contact.id)
        )
    assert raised.value.status_code == 404


def test_the_shipped_prompt_carries_the_specified_rules() -> None:
    """The prompt is a module constant precisely so it can be asserted on."""
    for phrase in (
        "Не придумывай цены",
        "Не повторяй приветствия",
        "не более одного вложения",
        "один уточняющий вопрос",
    ):
        assert phrase in drafting.SYSTEM_PROMPT
    assert set(drafting.DRAFT_SCHEMA["required"]) == {
        "message",
        "attachment_ids",
        "reason",
        "should_send",
        "warning",
    }


def test_the_draft_schema_survives_geminis_stricter_validator() -> None:
    """Gemini 400s the whole request on `additionalProperties`, which strict-mode
    OpenAI requires. Both vendors get the same schema, so the sanitiser has to hold."""
    import json

    from app.modules.ai_agent.provider import gemini_schema

    cleaned = gemini_schema(drafting.DRAFT_SCHEMA)
    assert "additionalProperties" not in json.dumps(cleaned)
    assert set(cleaned["properties"]) == set(drafting.DRAFT_SCHEMA["properties"])
