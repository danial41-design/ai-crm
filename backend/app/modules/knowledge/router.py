"""Knowledge-base HTTP surface.

Uploads come in as multipart. Each file is classified from its first block and then
streamed to disk, so a rejected 60 MB video costs a few kilobytes of reading rather
than a full buffer in memory.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import StreamingResponse

from app.api.deps import ActorDep, SessionDep
from app.modules.knowledge.media import SUPPORTED
from app.modules.knowledge.schemas import (
    SUGGESTED_TAGS,
    KnowledgeAssetOut,
    KnowledgeAssetUpdate,
    KnowledgeUploadResult,
)
from app.modules.knowledge.service import (
    SIGNATURE_BYTES,
    delete_asset,
    get_asset,
    list_assets,
    open_asset,
    reprocess_asset,
    update_asset,
    upload_asset,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

#: How much is read from the network at a time while storing an upload.
STREAM_BYTES = 1024 * 1024


@router.get("/meta")
async def meta_route(actor: ActorDep) -> dict[str, Any]:
    """What the upload form is allowed to offer. Server-owned so the two cannot drift."""
    actor.require("knowledge.read")
    return {
        "extensions": sorted(SUPPORTED),
        "accept": ",".join(sorted(SUPPORTED)),
        "kinds": sorted({item.kind for item in SUPPORTED.values()}),
        "limits_mb": {
            item.kind: item.limit // (1024 * 1024) for item in SUPPORTED.values()
        },
        "suggested_tags": list(SUGGESTED_TAGS),
    }


@router.get("")
async def list_route(
    actor: ActorDep,
    session: SessionDep,
    query: Annotated[str | None, Query(max_length=200)] = None,
    kind: Annotated[str | None, Query(max_length=16)] = None,
) -> list[KnowledgeAssetOut]:
    return await list_assets(session, actor, query=query, kind=kind)


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_route(
    actor: ActorDep,
    session: SessionDep,
    files: Annotated[list[UploadFile], File()],
    title: Annotated[str | None, Form()] = None,
    description: Annotated[str | None, Form()] = None,
    tags: Annotated[str | None, Form()] = None,
    sendable: Annotated[bool, Form()] = False,
) -> list[KnowledgeUploadResult]:
    """Store one or more materials.

    Failures are reported per file rather than raised: rejecting a whole batch because
    one file is the wrong format would make the operator re-pick the other nine. The
    shared ``title`` only applies when a single file is uploaded — naming five files the
    same thing helps nobody.
    """
    tag_list = [item for item in (tags or "").split(",") if item.strip()]
    results: list[KnowledgeUploadResult] = []
    for upload in files:
        name = upload.filename or "file"
        try:
            head = await upload.read(SIGNATURE_BYTES)
            asset = await upload_asset(
                session,
                actor,
                file_name=name,
                declared_type=upload.content_type or "",
                head=head,
                body=_replay(head, upload),
                title=title if len(files) == 1 else None,
                description=description,
                tags=tag_list,
                sendable=sendable,
            )
            results.append(
                KnowledgeUploadResult(file_name=name, status="accepted", asset=asset)
            )
        except Exception as exc:
            await session.rollback()
            results.append(
                KnowledgeUploadResult(
                    file_name=name, status="rejected", error=_reason(exc)
                )
            )
        finally:
            await upload.close()
    return results


def _replay(head: bytes, upload: UploadFile) -> Iterator[bytes]:
    """Yield the whole file: the prefix already read for classification, then the rest.

    ``UploadFile`` is async, but ``storage.write`` is synchronous file I/O. Reading
    through the underlying ``SpooledTemporaryFile`` keeps one streaming path instead of
    buffering the upload in memory to bridge the two.
    """
    yield head
    handle = upload.file
    while block := handle.read(STREAM_BYTES):
        yield block


def _reason(exc: Exception) -> str:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    return "Файл загрузить не удалось"


@router.get("/{asset_id}")
async def get_route(asset_id: UUID, actor: ActorDep, session: SessionDep) -> KnowledgeAssetOut:
    return await get_asset(session, actor, asset_id)


@router.get("/{asset_id}/file")
async def download_route(
    asset_id: UUID, actor: ActorDep, session: SessionDep
) -> StreamingResponse:
    """Serve one original to its own tenant.

    The stored media type is used verbatim and the response is forced to download:
    serving an uploaded file inline under the API origin would turn any accepted image
    or text file into a same-origin script vector.
    """
    asset, body = await open_asset(session, actor, asset_id)
    return StreamingResponse(
        body,
        media_type=asset.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{asset.file_name}"',
            "Content-Length": str(asset.byte_size),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.patch("/{asset_id}")
async def update_route(
    asset_id: UUID, data: KnowledgeAssetUpdate, actor: ActorDep, session: SessionDep
) -> KnowledgeAssetOut:
    return await update_asset(session, actor, asset_id, data)


@router.post("/{asset_id}/reprocess")
async def reprocess_route(
    asset_id: UUID, actor: ActorDep, session: SessionDep
) -> KnowledgeAssetOut:
    return await reprocess_asset(session, actor, asset_id)


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route(asset_id: UUID, actor: ActorDep, session: SessionDep) -> None:
    await delete_asset(session, actor, asset_id)
