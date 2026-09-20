"""Voice notes: media extraction, the same-origin download guard, transcription,
and the inbound webhook path that turns a captionless voice note into a message.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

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
    Message,
    Organization,
    OrganizationMembership,
    Permission,
    Role,
    User,
    UserRole,
)
from app.modules.integrations import transcription as transcription_module
from app.modules.integrations import waha
from app.modules.messages import service as messages_service
from app.modules.messages.router import waha_webhook
from app.modules.messages.schemas import WahaWebhookEvent

VOICE_PAYLOAD = {
    "event": "message",
    "session": "default",
    "payload": {
        "id": "wamid.voice.1",
        "from": "77010000001@c.us",
        "fromMe": False,
        "body": "",
        "hasMedia": True,
        "media": {"url": "/api/files/voice1.ogg", "mimetype": "audio/ogg; codecs=opus"},
        "notifyName": "Айгуль",
    },
}


# --- extract_media -----------------------------------------------------------------


def test_extract_media_reads_nested_url_and_mimetype() -> None:
    result = waha.extract_media(
        {"hasMedia": True, "media": {"url": "/api/files/x.ogg", "mimetype": "audio/ogg"}}
    )
    assert result == ("/api/files/x.ogg", "audio/ogg")


def test_extract_media_falls_back_to_flat_media_url_fields() -> None:
    flat = waha.extract_media({"hasMedia": True, "mediaUrl": "/a.ogg", "mimetype": "audio/ogg"})
    assert flat == ("/a.ogg", "audio/ogg")
    assert waha.extract_media({"hasMedia": True, "media_url": "/b.ogg"}) == ("/b.ogg", "")


def test_extract_media_is_none_without_hasmedia_or_a_url() -> None:
    assert waha.extract_media({"media": {"url": "/x.ogg"}}) is None
    assert waha.extract_media({"hasMedia": True}) is None


# --- download_media: the SSRF guard -------------------------------------------------


async def test_download_media_refuses_a_foreign_origin() -> None:
    config = waha.WahaConfig("http://waha.internal:3000", "default")
    with pytest.raises(waha.WahaError, match="untrusted origin"):
        await waha.download_media(config, "key", "https://attacker.example/steal.ogg")


async def test_download_media_accepts_a_relative_path() -> None:
    config = waha.WahaConfig("http://waha.internal:3000", "default")

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "audio/ogg"}

        async def aiter_bytes(self) -> Any:
            yield b"abc"
            yield b"def"

    class FakeStream:
        async def __aenter__(self) -> FakeResponse:
            return FakeResponse()

        async def __aexit__(self, *args: object) -> None:
            return None

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        def stream(self, method: str, url: str, headers: dict[str, str]) -> FakeStream:
            assert url == "http://waha.internal:3000/api/files/voice1.ogg"
            assert headers == {"X-Api-Key": "secret"}
            return FakeStream()

    def fake_async_client(*, timeout: float) -> FakeClient:
        return FakeClient()

    import app.modules.integrations.waha as waha_module

    orig = waha_module.httpx.AsyncClient
    waha_module.httpx.AsyncClient = fake_async_client  # type: ignore[assignment]
    try:
        data, content_type = await waha.download_media(config, "secret", "/api/files/voice1.ogg")
    finally:
        waha_module.httpx.AsyncClient = orig  # type: ignore[assignment]
    assert data == b"abcdef"
    assert content_type == "audio/ogg"


async def test_download_media_rewrites_waha_localhost_url(monkeypatch: pytest.MonkeyPatch) -> None:
    config = waha.WahaConfig("http://waha.internal:3000", "default")

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "audio/ogg"}

        async def aiter_bytes(self) -> Any:
            yield b"voice"

    class FakeStream:
        async def __aenter__(self) -> FakeResponse:
            return FakeResponse()

        async def __aexit__(self, *args: object) -> None:
            return None

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        def stream(self, method: str, url: str, headers: dict[str, str]) -> FakeStream:
            assert url == "http://waha.internal:3000/api/files/voice.ogg?download=1"
            return FakeStream()

    monkeypatch.setattr(waha.httpx, "AsyncClient", lambda *, timeout: FakeClient())
    data, content_type = await waha.download_media(
        config, "secret", "http://localhost:3000/api/files/voice.ogg?download=1"
    )
    assert data == b"voice"
    assert content_type == "audio/ogg"


async def test_download_media_enforces_the_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    config = waha.WahaConfig("http://waha.internal:3000", "default")
    monkeypatch.setattr(waha, "MAX_MEDIA_BYTES", 4)

    class FakeResponse:
        status_code = 200
        headers: dict[str, str] = {}

        async def aiter_bytes(self) -> Any:
            yield b"12345"

    class FakeStream:
        async def __aenter__(self) -> FakeResponse:
            return FakeResponse()

        async def __aexit__(self, *args: object) -> None:
            return None

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        def stream(self, *args: object, **kwargs: object) -> FakeStream:
            return FakeStream()

    monkeypatch.setattr(waha.httpx, "AsyncClient", lambda **_: FakeClient())
    with pytest.raises(waha.WahaError, match="size limit"):
        await waha.download_media(config, "key", "/x.ogg")


# --- transcribe_voice ----------------------------------------------------------------


async def test_transcribe_voice_returns_none_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "openai_api_key", "")
    assert await transcription_module.transcribe_voice(b"data", "audio/ogg") is None


async def test_transcribe_voice_returns_none_on_empty_audio() -> None:
    assert await transcription_module.transcribe_voice(b"", "audio/ogg") is None


async def test_transcribe_voice_parses_the_text_field(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "openai_api_key", "sk-test")

    class FakeResponse:
        status_code = 200

        def json(self) -> dict[str, str]:
            return {"text": "  Здравствуйте, интересует ваш продукт  "}

    class FakeClient:
        request_data: dict[str, str] = {}

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            self.request_data = kwargs["data"]  # type: ignore[assignment]
            return FakeResponse()

    client = FakeClient()
    monkeypatch.setattr(transcription_module.httpx, "AsyncClient", lambda **_: client)
    monkeypatch.setattr(settings, "openai_transcription_model", "gpt-4o-transcribe")
    text = await transcription_module.transcribe_voice(
        b"audiobytes", "audio/ogg", context="IFlowCRM · нефтехимия"
    )
    assert text == "Здравствуйте, интересует ваш продукт"
    assert client.request_data["model"] == "gpt-4o-transcribe"
    assert client.request_data["temperature"] == "0"
    assert "русском, казахском" in client.request_data["prompt"]
    assert "нефтехимия" in client.request_data["prompt"]


async def test_transcribe_voice_returns_none_on_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "openai_api_key", "sk-test")

    class FakeResponse:
        status_code = 500

        def json(self) -> dict[str, str]:
            return {}

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr(transcription_module.httpx, "AsyncClient", lambda **_: FakeClient())
    assert await transcription_module.transcribe_voice(b"audiobytes", "audio/ogg") is None


# --- end-to-end: record_inbound and the webhook gate --------------------------------


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


class Fixture:
    async def setup(self) -> Fixture:
        self.session, self.engine = await make_session()
        organization = Organization(
            name="Acme", country="KZ", city="Almaty", timezone="Asia/Almaty",
            currency="KZT", business_type="test",
        )
        user = User(email="owner@acme.test", full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()
        # A real Role/Permission grant, not just a synthetic ActorContext: the
        # webhook resolves its principal from the database on every call.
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
        integration = Integration(
            organization_id=organization.id,
            provider="waha",
            status="CONNECTED",
            credential_ref="env:WAHA_TEST_KEY",
            config={
                "base_url": "http://waha.internal:3000",
                "session": "default",
                "connected_by_membership_id": str(membership.id),
            },
        )
        self.session.add(integration)
        # Inbound webhooks are deliberately accepted only for contacts that this
        # workspace already owns. The media tests exercise that allowed path.
        self.session.add(
            Contact(
                organization_id=organization.id,
                phone="77010000001",
                whatsapp="77010000001",
                first_name="Айгуль",
            )
        )
        await self.session.commit()
        self.organization = organization
        self.integration = integration
        self.actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=organization.id,
            permissions=frozenset({"*"}),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )
        return self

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


async def test_a_voice_note_is_transcribed_and_stored_as_text(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WAHA_TEST_KEY", "secret-api-key")

    async def fake_download(config: Any, api_key: str, url: str) -> tuple[bytes, str]:
        assert url == "/api/files/voice1.ogg"
        return b"audiobytes", "audio/ogg"

    async def fake_transcribe(
        data: bytes, mimetype: str, *, context: str | None = None
    ) -> str:
        assert data == b"audiobytes"
        assert mimetype == "audio/ogg"
        assert context is not None
        return "Здравствуйте, хочу узнать цену"

    monkeypatch.setattr(messages_service, "download_media", fake_download)
    monkeypatch.setattr(messages_service, "transcribe_voice", fake_transcribe)

    message = await messages_service.record_inbound(
        fixture.session,
        fixture.actor,
        fixture.integration,
        chat_id="77010000001@c.us",
        body="",
        external_id="wamid.voice.1",
        display_name="Айгуль",
        media=("/api/files/voice1.ogg", "audio/ogg"),
    )

    assert message is not None
    assert message.body == "Здравствуйте, хочу узнать цену"
    assert message.media_type == "voice"


async def test_a_failed_transcription_becomes_a_placeholder_not_a_dropped_message(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WAHA_TEST_KEY", "secret-api-key")

    async def fake_download(config: Any, api_key: str, url: str) -> tuple[bytes, str]:
        return b"audiobytes", "audio/ogg"

    async def fake_transcribe(
        data: bytes, mimetype: str, *, context: str | None = None
    ) -> None:
        del data, mimetype, context
        return None

    monkeypatch.setattr(messages_service, "download_media", fake_download)
    monkeypatch.setattr(messages_service, "transcribe_voice", fake_transcribe)

    message = await messages_service.record_inbound(
        fixture.session,
        fixture.actor,
        fixture.integration,
        chat_id="77010000001@c.us",
        body="",
        external_id="wamid.voice.2",
        display_name="Айгуль",
        media=("/api/files/voice2.ogg", "audio/ogg"),
    )

    assert message is not None
    assert "распознать не удалось" in message.body
    assert message.media_type == "voice"


async def test_a_non_audio_attachment_becomes_a_generic_placeholder(fixture: Fixture) -> None:
    message = await messages_service.record_inbound(
        fixture.session,
        fixture.actor,
        fixture.integration,
        chat_id="77010000001@c.us",
        body="",
        external_id="wamid.image.1",
        display_name="Айгуль",
        media=("/api/files/photo.jpg", "image/jpeg"),
    )

    assert message is not None
    assert message.body == "[Медиа-сообщение]"
    assert message.media_type is None


async def test_no_media_and_no_body_is_still_ignored(fixture: Fixture) -> None:
    message = await messages_service.record_inbound(
        fixture.session,
        fixture.actor,
        fixture.integration,
        chat_id="77010000001@c.us",
        body="",
        external_id="wamid.empty",
        display_name="Айгуль",
    )
    assert message is None


async def test_webhook_lets_a_captionless_voice_note_through(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WAHA_TEST_KEY", "secret-api-key")

    async def fake_download(config: Any, api_key: str, url: str) -> tuple[bytes, str]:
        return b"audiobytes", "audio/ogg"

    async def fake_transcribe(
        data: bytes, mimetype: str, *, context: str | None = None
    ) -> str:
        del data, mimetype, context
        return "Здравствуйте"

    monkeypatch.setattr(messages_service, "download_media", fake_download)
    monkeypatch.setattr(messages_service, "transcribe_voice", fake_transcribe)

    async def fake_authenticate(
        session: Any, integration_id: UUID, token: str | None
    ) -> Integration:
        return fixture.integration

    monkeypatch.setattr("app.modules.messages.router.authenticate_webhook", fake_authenticate)

    result = await waha_webhook(
        fixture.integration.id,
        WahaWebhookEvent.model_validate(VOICE_PAYLOAD),
        fixture.session,
        x_webhook_token="ignored",
    )

    assert result == {"status": "recorded"}
    stored = (
        await fixture.session.execute(select(Message).where(Message.external_id == "wamid.voice.1"))
    ).scalar_one()
    assert stored.body == "Здравствуйте"
    assert stored.media_type == "voice"


async def test_webhook_still_ignores_a_message_with_neither_body_nor_media(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_authenticate(
        session: Any, integration_id: UUID, token: str | None
    ) -> Integration:
        return fixture.integration

    monkeypatch.setattr("app.modules.messages.router.authenticate_webhook", fake_authenticate)

    payload = {
        "event": "message",
        "session": "default",
        "payload": {"id": "wamid.silent", "from": "77010000001@c.us", "fromMe": False, "body": ""},
    }
    result = await waha_webhook(
        fixture.integration.id,
        WahaWebhookEvent.model_validate(payload),
        fixture.session,
        x_webhook_token="ignored",
    )
    assert result == {"status": "ignored"}
