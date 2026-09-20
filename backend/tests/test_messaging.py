"""Messaging channel tests: WAHA integration, inbound webhook and outbound sending.

The security-relevant claims here are that a channel secret never lands in the
database or an API response, that the inbound webhook authenticates before it writes
anything and derives the tenant from its own row rather than the payload, and that
record scope applies to conversations exactly as it applies to the contacts they
belong to.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import (
    AuditLog,
    Base,
    Contact,
    Integration,
    Lead,
    Message,
    Organization,
    OrganizationMembership,
    OutboxEvent,
    RiskLevel,
    User,
)
from app.modules.ai_agent.executor import invoke_tool
from app.modules.ai_agent.registry import REGISTRY
from app.modules.hitl.preview import build_preview
from app.modules.integrations import service as integrations_service
from app.modules.integrations import waha
from app.modules.integrations.schemas import WahaConnectRequest
from app.modules.integrations.service import (
    authenticate_webhook,
    connect_waha,
    list_integrations,
    refresh_status,
    resolve_secret,
    serialize,
    verify_instagram_signature,
)
from app.modules.messages import service as messages_service
from app.modules.messages.router import _conversation_chat_id
from app.modules.messages.schemas import MessageSend
from app.modules.messages.service import (
    delete_thread,
    list_thread,
    list_threads,
    record_inbound,
    send_message,
)
from app.shared.time import utcnow


async def _instagram_integration(
    fixture: "Fixture", monkeypatch: pytest.MonkeyPatch
) -> Integration:
    monkeypatch.setenv("INSTAGRAM_TEST_TOKEN", "instagram-access-token")
    monkeypatch.setenv("META_TEST_SECRET", "meta-app-secret")
    integration = Integration(
        organization_id=fixture.actor.organization_id,
        provider="instagram",
        status="CONNECTED",
        credential_ref="env:INSTAGRAM_TEST_TOKEN",
        config={
            "account_id": "17841400000000000",
            "api_version": "v25.0",
            "app_secret_ref": "env:META_TEST_SECRET",
            "connected_by_membership_id": str(fixture.actor.membership_id),
        },
    )
    fixture.session.add(integration)
    await fixture.session.commit()
    return integration


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


def actor_for(
    organization_id: UUID,
    user_id: UUID,
    membership_id: UUID,
    *,
    permissions: set[str] | None = None,
    scope: RecordScope = RecordScope.ALL,
) -> ActorContext:
    return ActorContext(
        user_id=user_id,
        membership_id=membership_id,
        organization_id=organization_id,
        permissions=frozenset(permissions or {"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=scope,
    )


class Fixture:
    """Two tenants, so every isolation claim has a real neighbour to be tested against."""

    def __init__(self) -> None:
        self.session: AsyncSession
        self.engine: AsyncEngine
        self.actor: ActorContext
        self.other_actor: ActorContext
        self.contact: Contact
        self.other_contact: Contact

    async def _tenant(self, name: str, email: str) -> tuple[ActorContext, Contact]:
        organization = Organization(
            name=name,
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="test",
        )
        user = User(email=email, full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()
        contact = Contact(
            organization_id=organization.id,
            first_name=name,
            phone="77010000001" if name == "Acme" else "77020000002",
            responsible_membership_id=membership.id,
        )
        self.session.add(contact)
        await self.session.flush()
        return actor_for(organization.id, user.id, membership.id), contact

    async def setup(self) -> "Fixture":
        self.session, self.engine = await make_session()
        self.actor, self.contact = await self._tenant("Acme", "owner@acme.test")
        self.other_actor, self.other_contact = await self._tenant("Globex", "owner@globex.test")
        await self.session.commit()
        return self

    async def add_message(
        self, actor: ActorContext, contact: Contact, body: str, direction: str, minutes: int = 0
    ) -> Message:
        message = Message(
            organization_id=actor.organization_id,
            channel="whatsapp",
            direction=direction,
            contact_id=contact.id,
            body=body,
            occurred_at=utcnow().replace(microsecond=minutes * 1000),
        )
        self.session.add(message)
        await self.session.flush()
        await self.session.commit()
        return message

    async def connect(self, actor: ActorContext, monkeypatch: pytest.MonkeyPatch) -> str:
        monkeypatch.setenv("WAHA_TEST_KEY", "secret-api-key")
        result = await connect_waha(
            self.session,
            actor,
            WahaConnectRequest(
                base_url="http://waha.internal:3000",
                session="default",
                credential_ref="env:WAHA_TEST_KEY",
            ),
        )
        return str(result["webhook_token"])

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


@pytest.fixture
async def fixture() -> Any:
    created = await Fixture().setup()
    try:
        yield created
    finally:
        await created.close()


# --------------------------------------------------------------------------------------
# Credential and connection handling
# --------------------------------------------------------------------------------------


async def test_connect_stores_no_secret_and_issues_a_token_once(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await fixture.connect(fixture.actor, monkeypatch)
    assert token

    row = (await fixture.session.execute(select(Integration))).scalar_one()
    stored = str(row.config) + str(row.credential_ref)
    assert "secret-api-key" not in stored
    assert token not in stored, "only the hash of the webhook token may be stored"

    listed = await list_integrations(fixture.session, fixture.actor)
    # No phone key at all until WAHA reports one -- an empty string would read as
    # "connected with no number", which is not the same thing as not yet connected.
    assert listed[0]["config"] == {
        "base_url": "http://waha.internal:3000",
        "session": "default",
    }
    assert "webhook_token_hash" not in str(listed[0])


async def test_session_status_reports_the_connected_phone_number() -> None:
    async def working(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"name": "default", "status": "WORKING", "me": {"id": "77010000001@c.us"}}]

    import app.modules.integrations.waha as waha_module

    original = waha_module._request
    waha_module._request = working
    try:
        state = await waha.session_status(waha.WahaConfig("http://waha:3000", "default"), "key")
    finally:
        waha_module._request = original
    assert state == {"ok": True, "status": "WORKING", "session": "default", "phone": "77010000001"}


async def test_session_status_omits_phone_before_authentication() -> None:
    async def starting(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"name": "default", "status": "SCAN_QR_CODE"}]

    import app.modules.integrations.waha as waha_module

    original = waha_module._request
    waha_module._request = starting
    try:
        state = await waha.session_status(waha.WahaConfig("http://waha:3000", "default"), "key")
    finally:
        waha_module._request = original
    assert state["phone"] is None


async def test_checking_the_channel_persists_the_connected_phone_number(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()

    async def working(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"name": "default", "status": "WORKING", "me": {"id": "77010000001@c.us"}}]

    monkeypatch.setattr(waha, "_request", working)
    updated = await refresh_status(fixture.session, fixture.actor, integration.id)

    assert updated["status"] == "CONNECTED"
    assert updated["config"]["phone"] == "77010000001"


async def test_reconnect_rotates_the_webhook_token(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await fixture.connect(fixture.actor, monkeypatch)
    second = await fixture.connect(fixture.actor, monkeypatch)
    assert first != second

    integration = (await fixture.session.execute(select(Integration))).scalar_one()
    with pytest.raises(HTTPException) as exc:
        await authenticate_webhook(fixture.session, integration.id, first)
    assert exc.value.status_code == 404


async def test_resolve_secret_refuses_inline_values_and_missing_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WAHA_ABSENT_KEY", raising=False)
    for reference in ("sk-live-inline-secret", "", None, "env:WAHA_ABSENT_KEY"):
        with pytest.raises(HTTPException) as exc:
            resolve_secret(reference)
        assert exc.value.status_code == 503

    monkeypatch.setenv("WAHA_PRESENT_KEY", "value")
    assert resolve_secret("env:WAHA_PRESENT_KEY") == "value"


def test_base_url_validation_refuses_metadata_and_non_http() -> None:
    for candidate in ("http://169.254.169.254", "file:///etc/passwd", "not-a-url"):
        with pytest.raises(waha.WahaError):
            waha.normalise_base_url(candidate)
    assert waha.normalise_base_url("http://waha:3000/") == "http://waha:3000"


def test_chat_id_requires_a_reachable_phone_number() -> None:
    assert waha.chat_id_for_phone("+7 (701) 000-00-01") == "77010000001@c.us"
    for bad in (None, "", "123", "1" * 20):
        with pytest.raises(waha.WahaError):
            waha.chat_id_for_phone(bad)


async def test_send_refuses_an_opaque_lid_target() -> None:
    with pytest.raises(waha.WahaError):
        await waha.send_text(waha.WahaConfig("http://waha:3000", "default"), "k", "77@lid", "hi")


def test_an_opaque_lid_is_never_read_as_a_phone_number() -> None:
    """A LID's digits can collide with a real phone; identifying by them would
    attribute a stranger's message to that contact."""
    assert waha.phone_from_chat_id("77010000001@c.us") == "77010000001"
    assert waha.phone_from_chat_id("77010000001@s.whatsapp.net") == "77010000001"
    for opaque in ("77010000001@lid", "77010000001", "@c.us", "abc@c.us"):
        assert waha.phone_from_chat_id(opaque) == ""


def test_webhook_uses_the_other_party_for_each_direction() -> None:
    assert _conversation_chat_id(
        {"fromMe": False, "from": "client@c.us", "to": "owner@c.us"}
    ) == "client@c.us"
    assert _conversation_chat_id(
        {"fromMe": True, "from": "owner@c.us", "to": "client@lid"}
    ) == "client@lid"


async def test_lid_is_resolved_only_through_waha_phone_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def mapped(*args: Any, **kwargs: Any) -> dict[str, str]:
        return {"lid": "216548006486267@lid", "pn": "77770000009@c.us"}

    monkeypatch.setattr(waha, "_request", mapped)
    resolved = await waha.resolve_phone_chat_id(
        waha.WahaConfig("http://waha:3000", "default"),
        "key",
        "216548006486267@lid",
    )
    assert resolved == "77770000009@c.us"

    async def untrusted(*args: Any, **kwargs: Any) -> dict[str, str]:
        return {"lid": "216548006486267@lid", "pn": "216548006486267@lid"}

    monkeypatch.setattr(waha, "_request", untrusted)
    assert not await waha.resolve_phone_chat_id(
        waha.WahaConfig("http://waha:3000", "default"),
        "key",
        "216548006486267@lid",
    )


async def test_history_normalizes_direction_time_and_failed_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def history(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        seen.update(kwargs)
        return [
            {
                "id": "wamid.out",
                "fromMe": True,
                "body": "Ку",
                "timestamp": 1_700_000_000,
                "ack": 2,
            },
            {
                "id": "wamid.failed",
                "fromMe": True,
                "body": "Не доставлено",
                "timestamp": 1_700_000_001,
                "ack": -1,
            },
        ]

    monkeypatch.setattr(waha, "_request", history)
    rows = await waha.fetch_chat_history(
        waha.WahaConfig("http://waha:3000", "default"),
        "key",
        "77010000001@c.us",
    )

    assert [(row["external_id"], row["direction"], row["body"]) for row in rows] == [
        ("wamid.out", "OUT", "Ку")
    ]
    assert rows[0]["occurred_at"].isoformat() == "2023-11-14T22:13:20+00:00"
    assert seen["params"]["chatId"] == "77010000001@c.us"


# --------------------------------------------------------------------------------------
# Webhook authentication and ingest
# --------------------------------------------------------------------------------------


async def test_webhook_rejects_wrong_missing_and_unknown_credentials(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await fixture.connect(fixture.actor, monkeypatch)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()

    for candidate in (None, "", "wrong-token"):
        with pytest.raises(HTTPException) as exc:
            await authenticate_webhook(fixture.session, integration.id, candidate)
        # 404 rather than 403: probing must not confirm that the id exists.
        assert exc.value.status_code == 404

    with pytest.raises(HTTPException):
        await authenticate_webhook(fixture.session, uuid4(), token)

    assert await authenticate_webhook(fixture.session, integration.id, token)


async def test_unknown_inbound_is_ignored_without_creating_a_contact_lead_or_thread(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()

    first = await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        chat_id="77770000009@c.us",
        body="Здравствуйте!",
        external_id="wamid.1",
        display_name="Аскар",
    )
    assert first is None
    assert not (
        await fixture.session.execute(select(Contact).where(Contact.phone == "77770000009"))
    ).scalar_one_or_none()

    # Providers retry webhooks; the provider id must make that a no-op.
    assert await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        chat_id="77770000009@c.us",
        body="Здравствуйте!",
        external_id="wamid.1",
        display_name="Аскар",
    ) is None
    assert not list((await fixture.session.execute(select(Message))).scalars())
    assert await list_threads(fixture.session, fixture.actor) == []

    events = (await fixture.session.execute(select(OutboxEvent))).scalars().all()
    assert not list(events)


async def test_whatsapp_originated_outbound_is_saved_as_sent(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()

    async def resolve_known(*args: Any, **kwargs: Any) -> str:
        return "77010000001@c.us"

    monkeypatch.setattr(messages_service, "resolve_phone_chat_id", resolve_known)
    message = await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        chat_id="77770000001@lid",
        body="Ручной ответ из WhatsApp",
        external_id="wamid.manual-out",
        display_name=None,
        direction="OUT",
    )

    assert message is not None and message.direction == "OUT"
    events = list((await fixture.session.execute(select(OutboxEvent))).scalars())
    assert "message.sent" in {event.event_type for event in events}


async def test_database_rejects_concurrent_provider_duplicates(fixture: Fixture) -> None:
    first = Message(
        organization_id=fixture.actor.organization_id,
        channel="whatsapp",
        direction="IN",
        contact_id=fixture.contact.id,
        body="first",
        external_id="same-provider-id",
    )
    fixture.session.add(first)
    await fixture.session.commit()

    fixture.session.add(
        Message(
            organization_id=fixture.actor.organization_id,
            channel="whatsapp",
            direction="IN",
            contact_id=fixture.contact.id,
            body="duplicate",
            external_id="same-provider-id",
        )
    )
    with pytest.raises(IntegrityError):
        await fixture.session.commit()
    await fixture.session.rollback()


async def test_database_rejects_duplicate_contact_phone_per_tenant(fixture: Fixture) -> None:
    fixture.session.add(
        Contact(
            organization_id=fixture.actor.organization_id,
            first_name="Duplicate",
            phone=fixture.contact.phone,
        )
    )
    with pytest.raises(IntegrityError):
        await fixture.session.commit()
    await fixture.session.rollback()


async def test_inbound_to_a_known_contact_never_creates_a_lead(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()

    message = await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        chat_id="77010000001@c.us",
        body="Хочу узнать цену",
        external_id="wamid.default-pipeline",
        display_name="Acme",
    )

    assert message is not None and message.lead_id is None
    assert not list((await fixture.session.execute(select(Lead))).scalars())
    events = list((await fixture.session.execute(select(OutboxEvent))).scalars())
    assert {event.event_type for event in events} == {"message.received"}


async def test_inbound_reuses_a_known_contact_and_ignores_unusable_payloads(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    integration = (await fixture.session.execute(select(Integration))).scalar_one()

    await record_inbound(
        fixture.session, fixture.actor, integration, "77010000001@c.us", "Привет", "w1", None
    )
    contacts = (await fixture.session.execute(select(Contact))).scalars().all()
    assert len(contacts) == 2, "an existing phone must not spawn a duplicate contact"

    async def resolve_known(*args: Any, **kwargs: Any) -> str:
        return "77010000001@c.us"

    monkeypatch.setattr(messages_service, "resolve_phone_chat_id", resolve_known)
    resolved = await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        "77770000001@lid",
        "Сообщение через LID",
        "w-lid",
        None,
    )
    assert resolved is not None and resolved.contact_id == fixture.contact.id

    assert await record_inbound(
        fixture.session,
        fixture.actor,
        integration,
        "77010000001@c.us",
        "   ",
        None,
        None,
    ) is None


# --------------------------------------------------------------------------------------
# Threads and record scope
# --------------------------------------------------------------------------------------


async def test_threads_group_by_contact_and_flag_waiting_replies(fixture: Fixture) -> None:
    await fixture.add_message(fixture.actor, fixture.contact, "первое", "IN", minutes=1)
    await fixture.add_message(fixture.actor, fixture.contact, "ответ", "OUT", minutes=2)

    waiting = Contact(
        organization_id=fixture.actor.organization_id, first_name="Ждёт", phone="77015550000"
    )
    fixture.session.add(waiting)
    await fixture.session.flush()
    await fixture.add_message(fixture.actor, waiting, "когда ответите?", "IN", minutes=3)

    threads = await list_threads(fixture.session, fixture.actor)
    assert len(threads) == 2
    assert threads[0]["last_message"] == "когда ответите?"
    assert threads[0]["needs_reply"] is True
    answered = next(item for item in threads if item["contact_id"] == str(fixture.contact.id))
    assert answered["last_message"] == "ответ"
    assert answered["needs_reply"] is False

    only_waiting = await list_threads(fixture.session, fixture.actor, needs_reply=True)
    assert [item["name"] for item in only_waiting] == ["Ждёт"]


async def test_opening_inbound_thread_marks_it_read(fixture: Fixture) -> None:
    await fixture.add_message(fixture.actor, fixture.contact, "Подскажите условия", "IN", minutes=1)
    assert (await list_threads(fixture.session, fixture.actor))[0]["needs_reply"] is True

    await list_thread(fixture.session, fixture.actor, fixture.contact.id)

    assert (await list_threads(fixture.session, fixture.actor))[0]["needs_reply"] is False
    assert await list_threads(fixture.session, fixture.actor, needs_reply=True) == []


async def test_deleting_a_thread_keeps_the_contact_but_removes_its_messages(
    fixture: Fixture,
) -> None:
    await fixture.add_message(fixture.actor, fixture.contact, "Первое", "IN")
    await fixture.add_message(fixture.actor, fixture.contact, "Ответ", "OUT")

    result = await delete_thread(fixture.session, fixture.actor, fixture.contact.id)

    assert result == {"deleted": 2}
    assert await fixture.session.get(Contact, fixture.contact.id) is not None
    assert await list_threads(fixture.session, fixture.actor) == []


async def test_threads_and_history_are_tenant_scoped(fixture: Fixture) -> None:
    await fixture.add_message(fixture.other_actor, fixture.other_contact, "чужое", "IN")

    assert await list_threads(fixture.session, fixture.actor) == []
    with pytest.raises(HTTPException) as exc:
        await list_thread(fixture.session, fixture.actor, fixture.other_contact.id)
    assert exc.value.status_code == 404


async def test_assigned_scope_hides_other_peoples_conversations(fixture: Fixture) -> None:
    await fixture.add_message(fixture.actor, fixture.contact, "мой клиент", "IN")
    stranger = actor_for(
        fixture.actor.organization_id,
        fixture.actor.user_id,
        uuid4(),
        scope=RecordScope.ASSIGNED,
    )

    assert await list_threads(fixture.session, stranger) == []
    with pytest.raises(HTTPException):
        await list_thread(fixture.session, stranger, fixture.contact.id)

    owner = actor_for(
        fixture.actor.organization_id,
        fixture.actor.user_id,
        fixture.contact.responsible_membership_id or uuid4(),
        scope=RecordScope.ASSIGNED,
    )
    assert len(await list_threads(fixture.session, owner)) == 1


async def test_history_is_returned_oldest_first(fixture: Fixture) -> None:
    await fixture.add_message(fixture.actor, fixture.contact, "старое", "IN", minutes=1)
    await fixture.add_message(fixture.actor, fixture.contact, "новое", "OUT", minutes=2)

    thread = await list_thread(fixture.session, fixture.actor, fixture.contact.id)
    assert [item["body"] for item in thread["messages"]] == ["старое", "новое"]
    assert thread["contact"]["phone"] == "77010000001"


async def test_opening_thread_reconciles_provider_history(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    old = utcnow().replace(year=2025)
    new = utcnow().replace(year=2026)

    async def provider_history(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "external_id": "wamid.in",
                "direction": "IN",
                "body": "Добрый",
                "occurred_at": old,
            },
            {
                "external_id": "wamid.missed-out",
                "direction": "OUT",
                "body": "Ку",
                "occurred_at": new,
            },
        ]

    monkeypatch.setattr(messages_service, "fetch_chat_history", provider_history)
    first = await list_thread(fixture.session, fixture.actor, fixture.contact.id)
    second = await list_thread(fixture.session, fixture.actor, fixture.contact.id)

    assert [item["body"] for item in first["messages"]] == ["Добрый", "Ку"]
    assert [item["body"] for item in second["messages"]] == ["Добрый", "Ку"]
    rows = list((await fixture.session.execute(select(Message))).scalars())
    assert len(rows) == 2


# --------------------------------------------------------------------------------------
# Outbound sending
# --------------------------------------------------------------------------------------


async def test_send_without_a_connected_channel_is_refused(fixture: Fixture) -> None:
    with pytest.raises(HTTPException) as exc:
        await send_message(
            fixture.session, fixture.actor, MessageSend(contact_id=fixture.contact.id, body="hi")
        )
    assert exc.value.status_code == 503
    assert "INTEGRATION_UNAVAILABLE" in str(exc.value.detail)


async def test_delivery_follows_the_channel_handle_not_the_filed_phone(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A client filed under an office number can still write from a mobile."""
    await fixture.connect(fixture.actor, monkeypatch)
    fixture.contact.whatsapp = "77019998877"
    await fixture.session.commit()

    seen: dict[str, Any] = {}

    async def fake_send(config: Any, api_key: str, chat_id: str, text: str) -> str:
        seen["chat_id"] = chat_id
        return "wamid.handle.1"

    monkeypatch.setattr(messages_service, "send_text", fake_send)
    await send_message(
        fixture.session, fixture.actor, MessageSend(contact_id=fixture.contact.id, body="hi")
    )
    assert seen["chat_id"] == "77019998877@c.us"


def test_the_filed_phone_is_used_when_no_handle_is_set() -> None:
    assert messages_service.whatsapp_chat_id(Contact(phone="77010000001")) == "77010000001@c.us"
    assert (
        messages_service.whatsapp_chat_id(Contact(phone="77010000001", whatsapp="77029998877"))
        == "77029998877@c.us"
    )


async def test_send_records_message_audit_and_event(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    seen: dict[str, Any] = {}

    async def fake_send(config: Any, api_key: str, chat_id: str, text: str) -> str:
        seen.update({"chat_id": chat_id, "text": text, "api_key": api_key})
        return "wamid.out.1"

    monkeypatch.setattr(messages_service, "send_text", fake_send)
    result = await send_message(
        fixture.session,
        fixture.actor,
        MessageSend(contact_id=fixture.contact.id, body="Добрый день"),
    )

    assert seen == {
        "chat_id": "77010000001@c.us",
        "text": "Добрый день",
        "api_key": "secret-api-key",
    }
    assert result["external_id"] == "wamid.out.1"

    message = (
        await fixture.session.execute(select(Message).where(Message.direction == "OUT"))
    ).scalar_one()
    assert message.organization_id == fixture.actor.organization_id
    audit = (
        await fixture.session.execute(select(AuditLog).where(AuditLog.action == "message.send"))
    ).scalar_one()
    assert audit.organization_id == fixture.actor.organization_id
    events = (
        await fixture.session.execute(
            select(OutboxEvent).where(OutboxEvent.event_type == "message.sent")
        )
    ).scalars().all()
    assert len(events) == 1


async def test_a_failed_provider_send_records_nothing(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)

    async def failing(config: Any, api_key: str, chat_id: str, text: str) -> str:
        raise waha.WahaError("session is not ready")

    monkeypatch.setattr(messages_service, "send_text", failing)
    with pytest.raises(HTTPException) as exc:
        await send_message(
            fixture.session, fixture.actor, MessageSend(contact_id=fixture.contact.id, body="hi")
        )
    assert exc.value.status_code == 502
    assert (await fixture.session.execute(select(Message))).scalars().all() == []


async def test_send_cannot_target_another_tenants_contact(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    monkeypatch.setattr(
        messages_service,
        "send_text",
        lambda *args, **kwargs: pytest.fail("must not reach the provider"),
    )
    with pytest.raises(HTTPException) as exc:
        await send_message(
            fixture.session,
            fixture.actor,
            MessageSend(contact_id=fixture.other_contact.id, body="hi"),
        )
    assert exc.value.status_code == 404


async def test_send_requires_the_send_permission(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    reader = actor_for(
        fixture.actor.organization_id,
        fixture.actor.user_id,
        fixture.actor.membership_id,
        permissions={"messages.read"},
    )
    with pytest.raises(HTTPException) as exc:
        await send_message(
            fixture.session, reader, MessageSend(contact_id=fixture.contact.id, body="hi")
        )
    assert exc.value.status_code == 403


# --------------------------------------------------------------------------------------
# AI path
# --------------------------------------------------------------------------------------


async def test_ai_send_is_write_risk_and_requires_confirmation(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect(fixture.actor, monkeypatch)
    monkeypatch.setattr(
        messages_service,
        "send_text",
        lambda *args, **kwargs: pytest.fail("the model must not send before confirmation"),
    )
    descriptor = REGISTRY["send_message"]
    assert descriptor.risk_level is RiskLevel.WRITE

    result = await invoke_tool(
        fixture.session,
        fixture.actor,
        "send_message",
        {"contact_id": str(fixture.contact.id), "body": "AI-черновик", "reason": "follow up"},
    )
    assert result["status"] == "confirmation_required"
    assert (await fixture.session.execute(select(Message))).scalars().all() == []


async def test_preview_shows_the_recipient_and_the_exact_text(fixture: Fixture) -> None:
    plan = await build_preview(
        fixture.session,
        fixture.actor,
        REGISTRY["send_message"],
        {"contact_id": str(fixture.contact.id), "body": "Точный текст", "reason": "follow up"},
    )
    assert plan.summary["to"]["phone"] == "77010000001"
    assert plan.summary["body"] == "Точный текст"
    assert plan.affected_count == 1


async def test_preview_warns_when_the_contact_cannot_be_reached(fixture: Fixture) -> None:
    unreachable = Contact(
        organization_id=fixture.actor.organization_id, first_name="Без телефона"
    )
    fixture.session.add(unreachable)
    await fixture.session.flush()

    plan = await build_preview(
        fixture.session,
        fixture.actor,
        REGISTRY["send_message"],
        {"contact_id": str(unreachable.id), "body": "hi", "reason": "follow up"},
    )
    assert plan.warnings

    foreign = await build_preview(
        fixture.session,
        fixture.actor,
        REGISTRY["send_message"],
        {"contact_id": str(fixture.other_contact.id), "body": "hi", "reason": "follow up"},
    )
    assert foreign.affected_count == 0


def test_integration_serialisation_never_carries_a_secret() -> None:
    integration = Integration(
        organization_id=uuid4(),
        provider=integrations_service.WAHA_PROVIDER,
        status="CONNECTED",
        credential_ref="env:WAHA_TEST_KEY",
        config={
            "base_url": "http://waha:3000",
            "session": "default",
            "webhook_token_hash": "deadbeef",
            "connected_by_membership_id": str(uuid4()),
        },
    )
    payload = serialize(integration)
    assert "deadbeef" not in str(payload)
    assert "connected_by_membership_id" not in str(payload)


async def test_instagram_inbound_binds_only_an_existing_tenant_contact(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    integration = await _instagram_integration(fixture, monkeypatch)
    fixture.contact.instagram = "@acme_client"
    fixture.other_contact.instagram = "@acme_client"
    await fixture.session.commit()

    async def profile(*args: Any, **kwargs: Any) -> dict[str, str]:
        return {"id": "ig-scoped-1", "username": "acme_client", "name": "Acme"}

    monkeypatch.setattr(messages_service, "get_sender_profile", profile)
    message = await messages_service.record_instagram_inbound(
        fixture.session,
        fixture.actor,
        integration,
        sender_id="ig-scoped-1",
        body="Здравствуйте",
        external_id="mid-instagram-1",
    )

    assert message is not None
    assert message.organization_id == fixture.actor.organization_id
    assert message.contact_id == fixture.contact.id
    assert message.channel == "instagram"
    assert fixture.contact.custom_data["instagram_scoped_id"] == "ig-scoped-1"


async def test_instagram_cannot_start_a_conversation(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _instagram_integration(fixture, monkeypatch)
    fixture.contact.custom_data = {"instagram_scoped_id": "ig-scoped-1"}
    await fixture.session.commit()

    with pytest.raises(HTTPException) as raised:
        await send_message(
            fixture.session,
            fixture.actor,
            MessageSend(
                contact_id=fixture.contact.id,
                body="Холодное сообщение",
                channel="instagram",
            ),
        )
    assert raised.value.status_code == 409
    assert "после входящего" in str(raised.value.detail)


async def test_instagram_reply_uses_scoped_id_inside_the_response_window(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _instagram_integration(fixture, monkeypatch)
    fixture.contact.custom_data = {"instagram_scoped_id": "ig-scoped-1"}
    fixture.session.add(
        Message(
            organization_id=fixture.actor.organization_id,
            contact_id=fixture.contact.id,
            channel="instagram",
            direction="IN",
            body="Можно подробнее?",
            occurred_at=utcnow(),
        )
    )
    await fixture.session.commit()
    delivered: dict[str, str] = {}

    async def send(*args: Any) -> str:
        delivered["recipient"] = str(args[2])
        delivered["body"] = str(args[3])
        return "mid-out-1"

    monkeypatch.setattr(messages_service, "send_instagram_text", send)
    result = await send_message(
        fixture.session,
        fixture.actor,
        MessageSend(
            contact_id=fixture.contact.id,
            body="Конечно, расскажу.",
            channel="instagram",
        ),
    )
    assert delivered == {"recipient": "ig-scoped-1", "body": "Конечно, расскажу."}
    assert result["channel"] == "instagram"


def test_instagram_webhook_signature_is_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    import hmac

    monkeypatch.setenv("META_TEST_SECRET", "meta-app-secret")
    integration = Integration(
        organization_id=uuid4(),
        provider="instagram",
        status="CONNECTED",
        config={"app_secret_ref": "env:META_TEST_SECRET"},
    )
    body = b'{"object":"instagram"}'
    digest = hmac.new(b"meta-app-secret", body, hashlib.sha256).hexdigest()
    assert verify_instagram_signature(integration, body, f"sha256={digest}")
    assert not verify_instagram_signature(integration, body + b" ", f"sha256={digest}")
