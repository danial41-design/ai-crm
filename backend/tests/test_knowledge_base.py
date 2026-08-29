"""Knowledge base: upload validation, extraction, retrieval and attachment delivery.

The claims worth pinning here are the ones a reviewer cannot verify by reading:

* an executable cannot be uploaded under any name, extension or declared type;
* a storage path is never derived from the uploaded filename;
* a material a tenant did not upload is invisible and undownloadable to them;
* the AI may only ever attach a material that is ready, marked sendable, and not
  already sent to that client — enforced at execution time, not just at preview;
* generating a draft writes nothing to the conversation.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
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
    KnowledgeAsset,
    KnowledgeChunk,
    KnowledgeDelivery,
    Message,
    Organization,
    OrganizationMembership,
    User,
)
from app.modules.knowledge import extract, media, retrieval, storage
from app.modules.knowledge.schemas import KnowledgeAssetUpdate, clean_tags
from app.modules.knowledge.service import (
    delete_asset,
    get_asset,
    list_assets,
    open_asset,
    process_asset,
    update_asset,
    upload_asset,
)

PDF = b"%PDF-1.4\n" + b"stream content\n" * 4
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def actor_for(
    organization_id: UUID,
    user_id: UUID,
    membership_id: UUID,
    *,
    permissions: set[str] | None = None,
) -> ActorContext:
    return ActorContext(
        user_id=user_id,
        membership_id=membership_id,
        organization_id=organization_id,
        permissions=frozenset(
            permissions
            or {
                "knowledge.read",
                "knowledge.create",
                "knowledge.update",
                "knowledge.delete",
                "messages.read",
                "messages.send",
                "contacts.read",
                "ai.use",
            }
        ),
        role_keys=frozenset({"MANAGER"}),
        record_scope=RecordScope.ALL,
    )


class Fixture:
    """Two tenants sharing one database, which is what tenancy claims need."""

    def __init__(self) -> None:
        self.session: AsyncSession
        self.engine: AsyncEngine
        self.actor: ActorContext
        self.other: ActorContext

    async def setup(self, tmp_path: Path) -> Fixture:
        from app.core.config import settings

        settings.knowledge_storage_dir = str(tmp_path / "knowledge")
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.engine = engine
        self.session = async_sessionmaker(engine, expire_on_commit=False)()
        self.actor = await self._tenant("Первая", "one@example.com")
        self.other = await self._tenant("Вторая", "two@example.com")
        return self

    async def _tenant(self, name: str, email: str) -> ActorContext:
        organization = Organization(
            name=name,
            country="KZ",
            city="Алматы",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="Услуги",
        )
        user = User(email=email, password_hash="x", full_name=f"Владелец {name}")
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.commit()
        return actor_for(organization.id, user.id, membership.id)

    async def contact(self, actor: ActorContext, phone: str = "77081669347") -> Contact:
        contact = Contact(
            organization_id=actor.organization_id,
            first_name="Клиент",
            phone=phone,
            whatsapp=phone,
        )
        self.session.add(contact)
        await self.session.commit()
        return contact

    async def upload(
        self, actor: ActorContext, name: str, payload: bytes, **kwargs: Any
    ) -> Any:
        return await upload_asset(
            self.session,
            actor,
            file_name=name,
            declared_type=kwargs.pop("declared_type", ""),
            head=payload[:4096],
            body=iter([payload]),
            **kwargs,
        )

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


@pytest.fixture
async def fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    # Uploading normally enqueues a Celery task; the tests drive extraction directly so
    # they observe the pipeline rather than a broker.
    monkeypatch.setattr("app.modules.knowledge.service._queue_processing", lambda asset_id: None)
    item = await Fixture().setup(tmp_path)
    try:
        yield item
    finally:
        await item.close()


# --- what may be uploaded ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "declared", "payload"),
    [
        ("payload.exe", "application/octet-stream", b"MZ\x90\x00" + b"\x00" * 64),
        # The dangerous case: a real executable wearing an allowed extension.
        ("price.pdf", "application/pdf", b"MZ\x90\x00" + b"\x00" * 64),
        ("script.txt", "text/plain", b"#!/bin/sh\nrm -rf /\n"),
        ("linux.png", "image/png", b"\x7fELF\x02\x01\x01" + b"\x00" * 64),
    ],
)
def test_executables_are_refused_whatever_they_are_called(
    name: str, declared: str, payload: bytes
) -> None:
    with pytest.raises(media.MediaRejected):
        media.classify(name, declared, payload)


def test_unsupported_extensions_are_refused() -> None:
    for name in ("archive.zip", "page.html", "app.js", "noextension"):
        with pytest.raises(media.MediaRejected):
            media.classify(name, "", b"whatever")


def test_a_renamed_file_fails_its_signature() -> None:
    """A PNG renamed to .pdf is not a PDF, whatever the browser says it is."""
    with pytest.raises(media.MediaRejected, match="не похоже"):
        media.classify("catalogue.pdf", "application/pdf", PNG)


def test_a_mismatched_declared_type_is_refused() -> None:
    with pytest.raises(media.MediaRejected, match="не совпадает"):
        media.classify("price.pdf", "application/x-msdownload", PDF)


def test_common_type_aliases_are_accepted() -> None:
    """Phones and office suites label the same file differently; that is not an attack."""
    assert media.classify("photo.jpg", "image/jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 32).kind
    assert media.classify("price.csv", "application/csv", b"a,b\n1,2\n").kind
    assert media.classify("doc.pdf", "application/octet-stream", PDF).kind


def test_traversal_in_a_filename_is_read_as_a_name_not_a_path() -> None:
    resolved = media.classify("../../../etc/passwd.pdf", "application/pdf", PDF)
    assert resolved.extension == ".pdf"
    assert media.safe_display_name("../../../etc/passwd.pdf", ".pdf") == "passwd.pdf"


def test_storage_keys_never_contain_the_uploaded_name() -> None:
    organization_id = uuid4()
    key = storage.build_key(organization_id, ".pdf")
    assert key.startswith(f"{organization_id}/")
    assert key.endswith(".pdf")
    assert storage.build_key(organization_id, ".pdf") != key, "keys must not collide"


def test_a_tampered_storage_key_cannot_escape_the_root(tmp_path: Path) -> None:
    from app.core.config import settings

    settings.knowledge_storage_dir = str(tmp_path / "knowledge")
    for key in ("../../etc/passwd", "/etc/passwd", "a/../../../../secret"):
        with pytest.raises(storage.StorageError):
            storage.resolve(key)


async def test_an_oversized_upload_is_refused_and_leaves_no_file(fixture: Fixture) -> None:
    """The limit is enforced while writing, so a lying Content-Length changes nothing."""
    oversized = b"%PDF-1.4\n" + b"x" * (media.KIND_LIMITS[media.DOCUMENT] + 1)
    with pytest.raises(HTTPException) as raised:
        await fixture.upload(fixture.actor, "huge.pdf", oversized)
    assert raised.value.status_code == 422
    assert not any(storage.root().rglob("*.pdf"))


async def test_the_same_file_twice_is_one_material(fixture: Fixture) -> None:
    await fixture.upload(fixture.actor, "price.pdf", PDF)
    with pytest.raises(HTTPException) as raised:
        await fixture.upload(fixture.actor, "price-copy.pdf", PDF)
    assert raised.value.status_code == 409


async def test_two_tenants_may_upload_the_same_file(fixture: Fixture) -> None:
    """Deduplication is per tenant: two companies can own the same public PDF."""
    await fixture.upload(fixture.actor, "price.pdf", PDF)
    assert await fixture.upload(fixture.other, "price.pdf", PDF)


# --- extraction --------------------------------------------------------------------


async def test_upload_starts_in_processing_and_becomes_ready(fixture: Fixture) -> None:
    asset = await fixture.upload(fixture.actor, "policy.txt", "Диагностика бесплатная.".encode())
    assert asset.status == "PROCESSING"

    result = await process_asset(fixture.session, asset.id)
    assert result["status"] == "ready"

    stored = await get_asset(fixture.session, fixture.actor, asset.id)
    assert stored.status == "READY"
    assert stored.chunk_count >= 1
    assert "бесплатная" in (
        (
            await fixture.session.execute(
                select(KnowledgeAsset).where(KnowledgeAsset.id == asset.id)
            )
        )
        .scalar_one()
        .extracted_text
        or ""
    )


async def test_a_missing_file_fails_the_material_rather_than_hanging(
    fixture: Fixture,
) -> None:
    """A material stuck on PROCESSING is indistinguishable from one nobody will fix."""
    asset = await fixture.upload(fixture.actor, "policy.txt", b"text")
    row = (
        await fixture.session.execute(select(KnowledgeAsset).where(KnowledgeAsset.id == asset.id))
    ).scalar_one()
    storage.remove(row.storage_key)

    assert (await process_asset(fixture.session, asset.id))["status"] == "failed"
    stored = await get_asset(fixture.session, fixture.actor, asset.id)
    assert stored.status == "FAILED"
    assert stored.error


async def test_csv_becomes_row_per_line_so_one_price_is_retrievable(
    fixture: Fixture,
) -> None:
    payload = "Услуга;Цена\nДиагностика;бесплатно\nЗамена экрана;25000\n".encode()
    asset = await fixture.upload(fixture.actor, "price.csv", payload)
    await process_asset(fixture.session, asset.id)
    row = (
        await fixture.session.execute(select(KnowledgeAsset).where(KnowledgeAsset.id == asset.id))
    ).scalar_one()
    assert "Замена экрана | 25000" in (row.extracted_text or "")


def test_text_of_unknown_encoding_still_decodes() -> None:
    assert "Прайс" in extract._decode("Прайс".encode("cp1251"))
    assert "Прайс" in extract._decode("Прайс".encode())


def test_chunking_keeps_paragraphs_whole_and_splits_only_when_it_must() -> None:
    short = extract.chunk("Первый абзац.\n\nВторой абзац.")
    assert len(short) == 1, "short paragraphs are packed together, not fragmented"

    long_block = ". ".join(f"Предложение номер {index} про услугу" for index in range(400))
    pieces = extract.chunk(long_block)
    assert len(pieces) > 1
    assert all(len(piece) <= extract.CHUNK_CHARS for piece in pieces)


def test_chunking_an_empty_extraction_produces_nothing() -> None:
    assert extract.chunk("") == []
    assert extract.chunk("   \n\n  ") == []


# --- retrieval ---------------------------------------------------------------------


def test_the_stemmer_folds_russian_inflection() -> None:
    """Query and index must stem identically, or matching fails silently."""
    assert retrieval.tokenize("прайс")[0] == retrieval.tokenize("прайсом")[0]
    assert retrieval.tokenize("презентация")[0] == retrieval.tokenize("презентацию")[0]
    assert retrieval.tokenize("и в на для") == [], "stopwords carry no signal"


def test_a_query_is_widened_to_the_words_a_document_would_use() -> None:
    """Found live: a client asked «сколько по времени?» while the material said
    «занимает от 1 до 3 рабочих дней». No shared token, nothing retrieved, and the
    model invented a duration to fill the gap."""
    widened = set(retrieval.expand(retrieval.tokenize("сколько по времени")))
    assert retrieval.stem("занимает") in widened
    assert retrieval.stem("дней") in widened
    assert retrieval.stem("срок") in widened
    # Price vocabulary comes along because «сколько» belongs to that group too.
    assert retrieval.stem("прайс") in widened


def test_expansion_only_touches_the_query() -> None:
    """Expanding the stored index instead would make every price list also look like a
    document about deadlines."""
    indexed = retrieval.search_text("Замена экрана 25000 тенге")
    assert retrieval.stem("срок") not in indexed.split()
    assert retrieval.stem("гарантия") not in indexed.split()


def test_expansion_leaves_unrelated_queries_alone() -> None:
    original = retrieval.tokenize("замена экрана айфон")
    assert retrieval.expand(original) == original


def test_two_concepts_in_one_question_both_reach_the_prefilter() -> None:
    """«Сколько будет стоить и сколько по времени?» triggers price and duration. Drained
    one group at a time, price filled the whole probe budget and the duration words
    never reached SQL — so the document saying «занимает от 1 до 3 дней» stayed
    invisible. Round-robin is what fixes it, and only the probe slice proves it.
    """
    core = list(dict.fromkeys(retrieval.tokenize(
        "iPhone 12. Сколько будет стоить и сколько по времени? "
        "Здравствуйте! У меня разбился экран на айфоне. Меня зовут Марат."
    )))
    expansion = [term for term in retrieval.expand(core) if term not in set(core)]
    probes = expansion[: retrieval.EXPANSION_PROBES]
    assert retrieval.stem("прайс") in probes, "price vocabulary must survive"
    assert retrieval.stem("занимает") in probes, "duration vocabulary must survive too"
    assert retrieval.stem("дней") in probes


def test_expansion_leads_with_the_words_a_document_uses() -> None:
    """The client's own synonyms are already in the query; what retrieval is missing is
    the vocabulary of the document."""
    widened = retrieval.expand(retrieval.tokenize("долго"))
    duration = [term for term in widened if term != retrieval.stem("долго")]
    assert duration[:2] == [retrieval.stem("срок"), retrieval.stem("занимает")]


async def test_a_paraphrased_question_finds_the_material(fixture: Fixture) -> None:
    await _ready_asset(
        fixture,
        fixture.actor,
        "hours.txt",
        "Ремонт занимает от 1 до 3 рабочих дней. Диагностика бесплатная.".encode(),
        title="Условия обслуживания",
    )
    found = await retrieval.search(
        fixture.session, fixture.actor.organization_id, "а сколько по времени?"
    )
    assert found, "the client's words and the document's words never overlap here"
    assert "рабочих дней" in found[0].content


async def test_a_two_part_question_retrieves_both_materials(fixture: Fixture) -> None:
    """The live failure in full: asked for price and duration together, the model got
    only the price list and invented "около 1-2 часов" for the rest."""
    await _ready_asset(
        fixture,
        fixture.actor,
        "price.txt",
        "Замена экрана iPhone 25000 тг. Замена аккумулятора 9000 тг.".encode(),
        title="Прайс-лист",
        tags=["прайс"],
    )
    await _ready_asset(
        fixture,
        fixture.actor,
        "hours.txt",
        "Адрес: Алматы, Абая 150. Ремонт занимает от 1 до 3 рабочих дней.".encode(),
        title="Адрес и график",
    )
    found = await retrieval.search(
        fixture.session,
        fixture.actor.organization_id,
        "iPhone 12. Сколько будет стоить и сколько по времени? "
        "Здравствуйте! У меня разбился экран на айфоне.",
    )
    assert {item.title for item in found} == {"Прайс-лист", "Адрес и график"}


async def _ready_asset(
    fixture: Fixture,
    actor: ActorContext,
    name: str,
    body: bytes,
    **kwargs: Any,
) -> UUID:
    asset = await fixture.upload(actor, name, body, **kwargs)
    await process_asset(fixture.session, asset.id)
    return asset.id


async def test_retrieval_ranks_the_relevant_material_first(fixture: Fixture) -> None:
    await _ready_asset(
        fixture,
        fixture.actor,
        "price.txt",
        "Замена экрана 25000 тенге. Диагностика бесплатная.".encode(),
        title="Прайс-лист",
        tags=["прайс"],
    )
    await _ready_asset(
        fixture,
        fixture.actor,
        "delivery.txt",
        "Доставка по городу занимает один рабочий день.".encode(),
        title="Условия доставки",
    )

    found = await retrieval.search(
        fixture.session, fixture.actor.organization_id, "сколько стоит замена экрана"
    )
    assert found, "a matching material must be retrievable"
    assert found[0].title == "Прайс-лист"


async def test_retrieval_never_crosses_tenants(fixture: Fixture) -> None:
    await _ready_asset(
        fixture, fixture.actor, "secret.txt", "Внутренняя маржа 40 процентов".encode()
    )
    leaked = await retrieval.search(
        fixture.session, fixture.other.organization_id, "внутренняя маржа"
    )
    assert leaked == []


async def test_a_processing_material_is_not_retrievable(fixture: Fixture) -> None:
    """Half-parsed text is not something to quote to a client."""
    await fixture.upload(fixture.actor, "draft.txt", "Скидка 90 процентов".encode())
    assert await retrieval.search(fixture.session, fixture.actor.organization_id, "скидка") == []


async def test_only_sendable_unsent_materials_may_be_offered(fixture: Fixture) -> None:
    contact = await fixture.contact(fixture.actor)
    open_id = await _ready_asset(
        fixture,
        fixture.actor,
        "public.txt",
        "Каталог услуг: ремонт техники".encode(),
        title="Каталог",
        sendable=True,
    )
    await _ready_asset(
        fixture,
        fixture.actor,
        "internal.txt",
        "Каталог услуг для внутреннего пользования".encode(),
        title="Внутренний каталог",
        sendable=False,
    )

    found = await retrieval.search(
        fixture.session, fixture.actor.organization_id, "каталог услуг", contact_id=contact.id
    )
    offerable = await retrieval.sendable_candidates(
        fixture.session, fixture.actor.organization_id, contact.id, found
    )
    assert [item.asset_id for item in offerable] == [open_id]

    # Once it has been sent, it stops being offerable while remaining quotable.
    fixture.session.add(
        KnowledgeDelivery(
            organization_id=fixture.actor.organization_id,
            asset_id=open_id,
            contact_id=contact.id,
        )
    )
    await fixture.session.commit()

    found = await retrieval.search(
        fixture.session, fixture.actor.organization_id, "каталог услуг", contact_id=contact.id
    )
    assert any(item.asset_id == open_id for item in found), "still quotable"
    assert (
        await retrieval.sendable_candidates(
            fixture.session, fixture.actor.organization_id, contact.id, found
        )
        == []
    ), "but no longer attachable"


async def test_retrieval_returns_one_fragment_per_material(fixture: Fixture) -> None:
    """Three passages from one catalogue would crowd out every other material."""
    body = "\n\n".join(f"Услуга ремонт номер {index}." * 20 for index in range(8))
    await _ready_asset(fixture, fixture.actor, "big.txt", body.encode(), title="Каталог")
    found = await retrieval.search(fixture.session, fixture.actor.organization_id, "услуга ремонт")
    assert len({item.asset_id for item in found}) == len(found)


# --- tenancy and curation ----------------------------------------------------------


async def test_a_material_is_invisible_to_another_tenant(fixture: Fixture) -> None:
    asset = await fixture.upload(fixture.actor, "price.pdf", PDF)
    assert await list_assets(fixture.session, fixture.other) == []
    for call in (get_asset, open_asset, delete_asset):
        with pytest.raises(HTTPException) as raised:
            await call(fixture.session, fixture.other, asset.id)
        assert raised.value.status_code == 404


async def test_reading_requires_the_read_permission(fixture: Fixture) -> None:
    stripped = actor_for(
        fixture.actor.organization_id,
        fixture.actor.user_id,
        fixture.actor.membership_id,
        permissions={"messages.read"},
    )
    with pytest.raises(HTTPException) as raised:
        await list_assets(fixture.session, stripped)
    assert raised.value.status_code == 403


async def test_curation_edits_metadata_under_optimistic_concurrency(
    fixture: Fixture,
) -> None:
    asset = await fixture.upload(fixture.actor, "price.pdf", PDF)
    updated = await update_asset(
        fixture.session,
        fixture.actor,
        asset.id,
        KnowledgeAssetUpdate(
            title="Прайс 2026",
            tags=["Прайс", "ПРАЙС", "услуги"],
            sendable=True,
            expected_version=asset.version,
        ),
    )
    assert updated.title == "Прайс 2026"
    assert updated.tags == ["прайс", "услуги"], "tags are normalised and de-duplicated"
    assert updated.sendable is True

    with pytest.raises(HTTPException) as raised:
        await update_asset(
            fixture.session,
            fixture.actor,
            asset.id,
            KnowledgeAssetUpdate(title="Ещё раз", expected_version=asset.version),
        )
    assert raised.value.status_code == 409


def test_tag_normalisation_is_bounded() -> None:
    assert clean_tags(["  Прайс  ", "прайс", ""]) == ["прайс"]
    assert len(clean_tags([f"тег{index}" for index in range(50)])) == 12


async def test_deleting_a_material_removes_its_chunks_and_its_file(
    fixture: Fixture,
) -> None:
    asset_id = await _ready_asset(
        fixture, fixture.actor, "price.txt", "Диагностика бесплатная".encode()
    )
    row = (
        await fixture.session.execute(select(KnowledgeAsset).where(KnowledgeAsset.id == asset_id))
    ).scalar_one()
    key = row.storage_key
    assert storage.exists(key)

    await delete_asset(fixture.session, fixture.actor, asset_id)

    assert not storage.exists(key), "the original must not survive the row"
    remaining = (
        await fixture.session.execute(
            select(KnowledgeChunk).where(KnowledgeChunk.asset_id == asset_id)
        )
    ).scalars()
    assert list(remaining) == []


async def test_download_serves_the_stored_type_as_an_attachment(fixture: Fixture) -> None:
    asset = await fixture.upload(fixture.actor, "price.pdf", PDF)
    row, body = await open_asset(fixture.session, fixture.actor, asset.id)
    assert row.media_type == "application/pdf"
    assert b"".join(body) == PDF


# --- sending ------------------------------------------------------------------------


async def test_the_ai_cannot_attach_a_material_that_is_not_sendable(
    fixture: Fixture,
) -> None:
    from app.modules.outreach.service import _resolve_assets

    contact = await fixture.contact(fixture.actor)
    asset_id = await _ready_asset(
        fixture, fixture.actor, "internal.txt", b"internal", sendable=False
    )
    with pytest.raises(HTTPException) as raised:
        await _resolve_assets(fixture.session, fixture.actor, contact, [asset_id])
    assert raised.value.status_code == 403


async def test_the_ai_cannot_attach_a_material_twice_to_one_client(
    fixture: Fixture,
) -> None:
    from app.modules.outreach.service import _resolve_assets

    contact = await fixture.contact(fixture.actor)
    asset_id = await _ready_asset(
        fixture, fixture.actor, "catalogue.txt", b"catalogue", sendable=True
    )
    assert await _resolve_assets(fixture.session, fixture.actor, contact, [asset_id])

    fixture.session.add(
        KnowledgeDelivery(
            organization_id=fixture.actor.organization_id,
            asset_id=asset_id,
            contact_id=contact.id,
        )
    )
    await fixture.session.commit()

    with pytest.raises(HTTPException) as raised:
        await _resolve_assets(fixture.session, fixture.actor, contact, [asset_id])
    assert raised.value.status_code == 409


async def test_an_unprocessed_material_cannot_be_attached(fixture: Fixture) -> None:
    from app.modules.outreach.service import _resolve_assets

    contact = await fixture.contact(fixture.actor)
    asset = await fixture.upload(fixture.actor, "draft.txt", b"draft", sendable=True)
    with pytest.raises(HTTPException) as raised:
        await _resolve_assets(fixture.session, fixture.actor, contact, [asset.id])
    assert raised.value.status_code == 409


async def test_another_tenants_material_cannot_be_attached(fixture: Fixture) -> None:
    from app.modules.outreach.service import _resolve_assets

    contact = await fixture.contact(fixture.actor)
    foreign = await _ready_asset(
        fixture, fixture.other, "theirs.txt", b"theirs", sendable=True
    )
    with pytest.raises(HTTPException) as raised:
        await _resolve_assets(fixture.session, fixture.actor, contact, [foreign])
    assert raised.value.status_code == 404


async def test_sending_records_the_file_in_history_and_in_the_ledger(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One send produces a text message, a file message and one delivery row."""
    from app.modules.integrations.waha import WahaConfig
    from app.modules.outreach import service as outreach_service

    contact = await fixture.contact(fixture.actor)
    asset_id = await _ready_asset(
        fixture, fixture.actor, "catalogue.txt", b"catalogue", sendable=True, title="Каталог"
    )

    async def fake_waha(*args: Any, **kwargs: Any) -> tuple[Any, WahaConfig, str]:
        return object(), WahaConfig("http://waha:3000", "default"), "key"

    sent: list[dict[str, Any]] = []

    async def fake_text(config: Any, key: str, chat_id: str, text: str) -> str:
        sent.append({"kind": "text", "chat_id": chat_id, "text": text})
        return "wamid.text"

    async def fake_file(config: Any, key: str, chat_id: str, **kwargs: Any) -> str:
        sent.append({"kind": "file", "chat_id": chat_id, **kwargs})
        return "wamid.file"

    monkeypatch.setattr("app.modules.messages.service.require_waha", fake_waha)
    monkeypatch.setattr(outreach_service, "require_waha", fake_waha)
    monkeypatch.setattr("app.modules.messages.service.send_text", fake_text)
    monkeypatch.setattr(outreach_service, "send_file", fake_file)

    result = await outreach_service.send_client_message(
        fixture.session,
        fixture.actor,
        contact_id=contact.id,
        body="Отправляю каталог.",
        attachment_ids=[asset_id],
    )

    assert [item["kind"] for item in sent] == ["text", "file"], "text first, then the file"
    assert result["attachments_failed"] == []
    assert result["attachments_sent"][0]["external_id"] == "wamid.file"

    messages = list(
        (
            await fixture.session.execute(
                select(Message).where(Message.contact_id == contact.id).order_by(Message.created_at)
            )
        ).scalars()
    )
    assert len(messages) == 2
    assert "Каталог" in messages[1].body

    ledger = list(
        (
            await fixture.session.execute(
                select(KnowledgeDelivery).where(KnowledgeDelivery.contact_id == contact.id)
            )
        ).scalars()
    )
    assert len(ledger) == 1
    assert ledger[0].asset_id == asset_id
    assert ledger[0].external_id == "wamid.file"


async def test_a_failed_attachment_does_not_lose_the_text(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client has already read the message; reporting total failure would be a lie."""
    from app.modules.integrations.waha import WahaConfig, WahaError
    from app.modules.outreach import service as outreach_service

    contact = await fixture.contact(fixture.actor)
    asset_id = await _ready_asset(
        fixture, fixture.actor, "catalogue.txt", b"catalogue", sendable=True, title="Каталог"
    )

    async def fake_waha(*args: Any, **kwargs: Any) -> tuple[Any, WahaConfig, str]:
        return object(), WahaConfig("http://waha:3000", "default"), "key"

    async def fake_text(*args: Any, **kwargs: Any) -> str:
        return "wamid.text"

    async def broken_file(*args: Any, **kwargs: Any) -> str:
        raise WahaError("WAHA returned 500")

    monkeypatch.setattr("app.modules.messages.service.require_waha", fake_waha)
    monkeypatch.setattr(outreach_service, "require_waha", fake_waha)
    monkeypatch.setattr("app.modules.messages.service.send_text", fake_text)
    monkeypatch.setattr(outreach_service, "send_file", broken_file)

    result = await outreach_service.send_client_message(
        fixture.session,
        fixture.actor,
        contact_id=contact.id,
        body="Отправляю каталог.",
        attachment_ids=[asset_id],
    )
    assert result["message_id"], "the text was delivered"
    assert result["attachments_failed"][0]["asset_id"] == str(asset_id)

    # Nothing is recorded as delivered, so the next draft may offer the file again.
    ledger = (
        await fixture.session.execute(
            select(KnowledgeDelivery).where(KnowledgeDelivery.asset_id == asset_id)
        )
    ).scalars()
    assert list(ledger) == []


async def test_the_preview_names_every_file_and_warns_about_blocked_ones(
    fixture: Fixture,
) -> None:
    from app.modules.ai_agent.registry import REGISTRY
    from app.modules.hitl.preview import build_preview

    contact = await fixture.contact(fixture.actor)
    blocked = await _ready_asset(
        fixture, fixture.actor, "internal.txt", b"internal", sendable=False, title="Внутренний"
    )
    plan = await build_preview(
        fixture.session,
        fixture.actor,
        REGISTRY["send_client_message"],
        {
            "contact_id": str(contact.id),
            "body": "Держите материалы.",
            "attachment_ids": [str(blocked)],
        },
    )
    assert plan.summary["body"] == "Держите материалы."
    assert plan.summary["attachments"][0]["title"] == "Внутренний"
    assert any("запрещён" in warning for warning in plan.warnings)
    # Re-checking the material at confirmation time depends on it being an anchor.
    assert any(item["type"] == "knowledge_asset" for item in plan.affected_entities)


def test_extraction_of_an_unknown_kind_is_an_error_not_silence() -> None:
    with pytest.raises(extract.ExtractionError):
        extract.extract("whatever", "archive", ".zip")


def test_xlsx_reader_reports_a_corrupt_file(tmp_path: Path) -> None:
    """A ZIP header is not enough to make a file a spreadsheet."""
    from app.core.config import settings

    settings.knowledge_storage_dir = str(tmp_path)
    key = "corrupt.xlsx"
    (tmp_path / key).write_bytes(b"PK\x03\x04" + b"\x00" * 128)
    with pytest.raises(extract.ExtractionError):
        extract.extract(key, media.SPREADSHEET, ".xlsx")


def test_pdf_without_a_text_layer_is_reported_rather_than_silently_empty(
    tmp_path: Path,
) -> None:
    from app.core.config import settings

    try:
        from pypdf import PdfWriter
    except ImportError:  # pragma: no cover - dependency is declared
        pytest.skip("pypdf is not installed")

    settings.knowledge_storage_dir = str(tmp_path)
    buffer = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(buffer)
    (tmp_path / "scan.pdf").write_bytes(buffer.getvalue())

    result = extract.extract("scan.pdf", media.DOCUMENT, ".pdf")
    assert result.text == ""
    assert "скан" in result.note.lower() or "текстов" in result.note.lower()
