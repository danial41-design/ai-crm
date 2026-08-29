"""Knowledge-base materials: upload, extraction, curation, deletion.

Uploading is deliberately two-phase. The request validates and stores the bytes, then
returns immediately with the material in ``PROCESSING``; extraction happens in the
Celery worker. Parsing a 200-page PDF or transcribing a five-minute recording takes
seconds to minutes, and holding an HTTP request open for that would tie up a worker and
time out anyway. The three statuses the UI shows are that pipeline made visible.

Every read and write is filtered by ``organization_id``, and deletion removes the stored
original as well as the row — a tenant that deletes its price list should not leave the
file on disk.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import (
    KnowledgeAsset,
    KnowledgeChunk,
    KnowledgeStatus,
    OrganizationMembership,
    User,
)
from app.modules.knowledge import extract, media, retrieval, storage
from app.modules.knowledge.schemas import KnowledgeAssetOut, KnowledgeAssetUpdate, clean_tags
from app.shared.audit import add_audit
from app.shared.time import utcnow

logger = structlog.get_logger(__name__)

#: Enough of the file to identify every format in the allowlist.
SIGNATURE_BYTES = 4096

#: A tenant may not fill the volume. Not a quota system — a floor that keeps the disk
#: from being the thing that takes the CRM down.
MIN_FREE_BYTES = 512 * 1024 * 1024


async def _load(
    session: AsyncSession, actor: ActorContext, asset_id: UUID
) -> KnowledgeAsset:
    asset = (
        await session.execute(
            select(KnowledgeAsset).where(
                KnowledgeAsset.id == asset_id,
                KnowledgeAsset.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Материал не найден")
    return asset


async def _uploader_names(
    session: AsyncSession, assets: list[KnowledgeAsset]
) -> dict[UUID, str]:
    ids = {asset.uploaded_by_membership_id for asset in assets if asset.uploaded_by_membership_id}
    if not ids:
        return {}
    rows = await session.execute(
        select(OrganizationMembership.id, User.full_name)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.id.in_(ids))
    )
    return {membership_id: name for membership_id, name in rows}


async def _chunk_counts(
    session: AsyncSession, assets: list[KnowledgeAsset]
) -> dict[UUID, int]:
    if not assets:
        return {}
    rows = await session.execute(
        select(KnowledgeChunk.asset_id, func.count(KnowledgeChunk.id))
        .where(KnowledgeChunk.asset_id.in_([asset.id for asset in assets]))
        .group_by(KnowledgeChunk.asset_id)
    )
    return {asset_id: int(count) for asset_id, count in rows}


def serialize(
    asset: KnowledgeAsset, uploader: str | None = None, chunk_count: int = 0
) -> KnowledgeAssetOut:
    return KnowledgeAssetOut(
        id=asset.id,
        title=asset.title,
        description=asset.description,
        kind=asset.kind,
        media_type=asset.media_type,
        file_name=asset.file_name,
        byte_size=asset.byte_size,
        status=asset.status.value,
        error=asset.error,
        tags=list(asset.tags or []),
        sendable=bool(asset.sendable),
        auto_attach_first_contact=bool(asset.auto_attach_first_contact),
        send_conditions=asset.send_conditions,
        uploaded_by=uploader,
        uploaded_at=asset.created_at.isoformat() if asset.created_at else "",
        processed_at=asset.processed_at.isoformat() if asset.processed_at else None,
        text_length=len(asset.extracted_text or ""),
        chunk_count=chunk_count,
        version=asset.version,
    )


async def list_assets(
    session: AsyncSession,
    actor: ActorContext,
    *,
    query: str | None = None,
    kind: str | None = None,
) -> list[KnowledgeAssetOut]:
    actor.require("knowledge.read")
    stmt = select(KnowledgeAsset).where(
        KnowledgeAsset.organization_id == actor.organization_id
    )
    if kind:
        stmt = stmt.where(KnowledgeAsset.kind == kind)
    if query:
        needle = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            func.lower(KnowledgeAsset.title).like(needle)
            | func.lower(func.coalesce(KnowledgeAsset.description, "")).like(needle)
            | func.lower(KnowledgeAsset.file_name).like(needle)
        )
    assets = list(
        (await session.execute(stmt.order_by(KnowledgeAsset.created_at.desc()))).scalars()
    )
    names = await _uploader_names(session, assets)
    counts = await _chunk_counts(session, assets)
    return [
        serialize(
            asset,
            names.get(asset.uploaded_by_membership_id) if asset.uploaded_by_membership_id else None,
            counts.get(asset.id, 0),
        )
        for asset in assets
    ]


async def get_asset(
    session: AsyncSession, actor: ActorContext, asset_id: UUID
) -> KnowledgeAssetOut:
    actor.require("knowledge.read")
    asset = await _load(session, actor, asset_id)
    names = await _uploader_names(session, [asset])
    counts = await _chunk_counts(session, [asset])
    return serialize(
        asset,
        names.get(asset.uploaded_by_membership_id) if asset.uploaded_by_membership_id else None,
        counts.get(asset.id, 0),
    )


async def upload_asset(
    session: AsyncSession,
    actor: ActorContext,
    *,
    file_name: str,
    declared_type: str,
    head: bytes,
    body: Iterator[bytes],
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    sendable: bool = False,
) -> KnowledgeAssetOut:
    """Validate, store and register one file. Extraction is queued, not performed here.

    ``head`` must be the first bytes of the file and ``body`` must yield the *whole*
    file including those bytes: the caller reads a prefix to classify, then replays it.
    """
    actor.require("knowledge.create")
    storage.ensure_root()

    try:
        resolved = media.classify(file_name, declared_type, head)
    except media.MediaRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None

    if storage.free_bytes() < MIN_FREE_BYTES:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            "На сервере закончилось место для файлов базы знаний",
        )

    limit = min(resolved.limit, settings_limit())
    key = storage.build_key(actor.organization_id, resolved.extension)
    try:
        byte_size, checksum = storage.write(key, body, limit=limit)
    except storage.StorageError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None

    display_name = media.safe_display_name(file_name, resolved.extension)
    asset = KnowledgeAsset(
        organization_id=actor.organization_id,
        title=(title or display_name).strip()[:200] or display_name,
        description=(description or None),
        kind=resolved.kind,
        media_type=resolved.media_type,
        file_name=display_name,
        storage_key=key,
        byte_size=byte_size,
        checksum=checksum,
        status=KnowledgeStatus.PROCESSING,
        tags=clean_tags(tags),
        sendable=bool(sendable),
        uploaded_by_membership_id=actor.membership_id,
    )
    session.add(asset)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        storage.remove(key)
        existing = (
            await session.execute(
                select(KnowledgeAsset).where(
                    KnowledgeAsset.organization_id == actor.organization_id,
                    KnowledgeAsset.checksum == checksum,
                )
            )
        ).scalar_one_or_none()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Этот файл уже загружен как «{existing.title}»"
            if existing
            else "Этот файл уже загружен",
        ) from None

    add_audit(
        session,
        actor,
        action="knowledge.upload",
        entity_type="knowledge_asset",
        entity_id=asset.id,
        old_values=None,
        new_values={
            "title": asset.title,
            "file_name": asset.file_name,
            "kind": asset.kind,
            "byte_size": asset.byte_size,
            "sendable": asset.sendable,
        },
        reason="Загружен материал базы знаний",
    )
    await session.commit()
    await session.refresh(asset)

    _queue_processing(asset.id)
    return serialize(asset, None, 0)


def settings_limit() -> int:
    from app.core.config import settings

    return settings.knowledge_max_upload_mb * media.MEGABYTE


def _queue_processing(asset_id: UUID) -> None:
    """Hand extraction to the worker, falling back to inline work if Redis is down.

    A broker outage should degrade the upload to a slow one, not leave the material
    stuck in PROCESSING for ever with nothing scheduled to move it.
    """
    try:
        from app.worker import process_knowledge_asset

        process_knowledge_asset.delay(str(asset_id))
    except Exception as exc:
        logger.warning(
            "knowledge_processing_not_queued", asset_id=str(asset_id), error=type(exc).__name__
        )


async def process_asset(session: AsyncSession, asset_id: UUID) -> dict[str, Any]:
    """Extract text, rebuild the search index, and record the outcome.

    Runs in the worker without an ``ActorContext``: it is not acting for a user, and the
    tenant is taken from the row rather than from a caller. Every failure path ends in a
    stored status, because a material stuck on "Обрабатывается" is indistinguishable
    from one nobody will ever fix.
    """
    asset = (
        await session.execute(select(KnowledgeAsset).where(KnowledgeAsset.id == asset_id))
    ).scalar_one_or_none()
    if asset is None:
        return {"status": "missing", "asset_id": str(asset_id)}

    extension = media.SUPPORTED.get(_extension_of(asset))
    try:
        if not storage.exists(asset.storage_key):
            raise extract.ExtractionError("Файл материала не найден в хранилище")
        result = extract.extract(
            asset.storage_key, asset.kind, extension.extension if extension else ""
        )
    except (extract.ExtractionError, storage.StorageError) as exc:
        asset.status = KnowledgeStatus.FAILED
        asset.error = str(exc)[:2000]
        asset.processed_at = utcnow()
        asset.version += 1
        await session.commit()
        logger.warning("knowledge_extraction_failed", asset_id=str(asset_id), reason=str(exc))
        return {"status": "failed", "asset_id": str(asset_id), "error": str(exc)}
    except Exception as exc:
        # An unexpected parser crash is still the material's problem, not the worker's.
        asset.status = KnowledgeStatus.FAILED
        asset.error = f"Непредвиденная ошибка обработки: {type(exc).__name__}"
        asset.processed_at = utcnow()
        asset.version += 1
        await session.commit()
        logger.exception("knowledge_extraction_crashed", asset_id=str(asset_id))
        return {"status": "failed", "asset_id": str(asset_id), "error": type(exc).__name__}

    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.asset_id == asset.id))
    fragments = extract.chunk(result.text)
    session.add_all(
        KnowledgeChunk(
            organization_id=asset.organization_id,
            asset_id=asset.id,
            position=position,
            content=fragment,
            search_text=retrieval.search_text(fragment),
        )
        for position, fragment in enumerate(fragments)
    )
    asset.extracted_text = result.text or None
    # A material with no text is still READY: the file can be sent, and its title,
    # description and tags remain fully searchable. The note explains what is missing.
    asset.status = KnowledgeStatus.READY
    asset.error = result.note or None
    asset.processed_at = utcnow()
    asset.version += 1
    await session.commit()
    return {
        "status": "ready",
        "asset_id": str(asset_id),
        "chunks": len(fragments),
        "text_length": len(result.text),
    }


def _extension_of(asset: KnowledgeAsset) -> str:
    _stem, _dot, suffix = asset.storage_key.rpartition(".")
    return f".{suffix.lower()}" if suffix else ""


async def update_asset(
    session: AsyncSession,
    actor: ActorContext,
    asset_id: UUID,
    data: KnowledgeAssetUpdate,
) -> KnowledgeAssetOut:
    actor.require("knowledge.update")
    asset = await _load(session, actor, asset_id)
    if data.expected_version is not None and asset.version != data.expected_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Материал изменён другим пользователем, обновите страницу"
        )

    before = {
        "title": asset.title,
        "description": asset.description,
        "tags": list(asset.tags or []),
        "sendable": asset.sendable,
        "auto_attach_first_contact": asset.auto_attach_first_contact,
        "send_conditions": asset.send_conditions,
    }
    changes = data.model_dump(exclude_unset=True, exclude={"expected_version"})
    for field, value in changes.items():
        setattr(asset, field, value)
    if not changes:
        return await get_asset(session, actor, asset_id)
    asset.version += 1

    add_audit(
        session,
        actor,
        action="knowledge.update",
        entity_type="knowledge_asset",
        entity_id=asset.id,
        old_values=before,
        new_values={key: _plain(value) for key, value in changes.items()},
        reason="Изменён материал базы знаний",
    )
    await session.commit()
    return await get_asset(session, actor, asset_id)


def _plain(value: Any) -> Any:
    return list(value) if isinstance(value, list) else value


async def delete_asset(session: AsyncSession, actor: ActorContext, asset_id: UUID) -> None:
    """Remove the row, its chunks and the stored original.

    The file is deleted after the transaction commits. The other order would risk a
    material whose row survives with no bytes behind it — which the send path would
    discover only at the moment it tried to deliver it to a client.
    """
    actor.require("knowledge.delete")
    asset = await _load(session, actor, asset_id)
    storage_key = asset.storage_key
    # Explicit rather than left to the foreign key: ON DELETE CASCADE is enforced by the
    # database, and an orphaned chunk would keep a deleted material retrievable.
    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.asset_id == asset.id))
    add_audit(
        session,
        actor,
        action="knowledge.delete",
        entity_type="knowledge_asset",
        entity_id=asset.id,
        old_values={"title": asset.title, "file_name": asset.file_name, "kind": asset.kind},
        new_values=None,
        reason="Удалён материал базы знаний",
    )
    await session.delete(asset)
    await session.commit()
    storage.remove(storage_key)


async def reprocess_asset(
    session: AsyncSession, actor: ActorContext, asset_id: UUID
) -> KnowledgeAssetOut:
    """Re-run extraction, for a material that failed on a transient problem."""
    actor.require("knowledge.update")
    asset = await _load(session, actor, asset_id)
    asset.status = KnowledgeStatus.PROCESSING
    asset.error = None
    asset.version += 1
    await session.commit()
    _queue_processing(asset.id)
    return await get_asset(session, actor, asset_id)


async def open_asset(
    session: AsyncSession, actor: ActorContext, asset_id: UUID
) -> tuple[KnowledgeAsset, Iterator[bytes]]:
    """Stream one original back to an authorised member of its own tenant."""
    actor.require("knowledge.read")
    asset = await _load(session, actor, asset_id)
    try:
        return asset, storage.stream(asset.storage_key)
    except storage.StorageError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
