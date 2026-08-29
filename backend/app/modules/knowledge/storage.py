"""Where knowledge-base originals live on disk.

The storage key is built entirely from server-side values — the tenant id, a fresh
UUID and the canonical extension resolved in :mod:`media`. The uploaded filename never
appears in it, so there is no traversal to defend against rather than an escape to
detect. :func:`resolve` still re-checks containment, because a key read back from the
database is only as trustworthy as the row it came from.

Files are written outside the database on purpose: a 60 MB video in a JSONB column
would be paid for on every unrelated query of that table.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

from app.core.config import settings

#: How much is read at a time when hashing or streaming a stored file.
CHUNK_BYTES = 1024 * 1024


class StorageError(RuntimeError):
    """The file could not be written, read or removed."""


def root() -> Path:
    return Path(settings.knowledge_storage_dir).resolve()


def build_key(organization_id: UUID, extension: str) -> str:
    """A fresh storage key. Two uploads never collide, whatever they are called."""
    return f"{organization_id}/{uuid4().hex}{extension}"


def resolve(key: str) -> Path:
    """Turn a stored key into an absolute path, refusing anything outside the root.

    A row whose ``storage_key`` was tampered with — by a bug, a bad migration or a
    compromised write path — must not be able to make this function read ``/etc/shadow``.
    """
    base = root()
    candidate = (base / str(key or "")).resolve()
    if candidate != base and base not in candidate.parents:
        raise StorageError("Storage key escapes the knowledge base root")
    return candidate


def write(key: str, source: Iterator[bytes], *, limit: int) -> tuple[int, str]:
    """Stream an upload to disk, returning ``(byte_size, sha256)``.

    The size is enforced while writing rather than from ``Content-Length``: the header
    is client-supplied, so trusting it would let one request fill the disk. A partial
    file is removed before the error propagates, so a refused upload leaves nothing.
    """
    path = resolve(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    written = 0
    try:
        with path.open("wb") as handle:
            for block in source:
                if not block:
                    continue
                written += len(block)
                if written > limit:
                    raise StorageError(
                        f"Файл больше допустимых {limit // (1024 * 1024)} МБ"
                    )
                digest.update(block)
                handle.write(block)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if written == 0:
        path.unlink(missing_ok=True)
        raise StorageError("Файл пустой")
    return written, digest.hexdigest()


def read_head(key: str, size: int = CHUNK_BYTES) -> bytes:
    path = resolve(key)
    if not path.is_file():
        raise StorageError("Файл материала не найден в хранилище")
    with path.open("rb") as handle:
        return handle.read(size)


def read_bytes(key: str) -> bytes:
    path = resolve(key)
    if not path.is_file():
        raise StorageError("Файл материала не найден в хранилище")
    return path.read_bytes()


def stream(key: str) -> Iterator[bytes]:
    path = resolve(key)
    if not path.is_file():
        raise StorageError("Файл материала не найден в хранилище")
    with path.open("rb") as handle:
        while block := handle.read(CHUNK_BYTES):
            yield block


def exists(key: str) -> bool:
    try:
        return resolve(key).is_file()
    except StorageError:
        return False


def size(key: str) -> int:
    path = resolve(key)
    return path.stat().st_size if path.is_file() else 0


def remove(key: str) -> None:
    """Delete one stored original. Absence is success: this runs after the row is gone."""
    try:
        resolve(key).unlink(missing_ok=True)
    except StorageError:
        # A key that does not resolve cannot point at a file this system wrote, so
        # there is nothing to delete and nothing to report.
        return


def purge_organization(organization_id: UUID) -> None:
    """Remove every stored original for one tenant."""
    directory = resolve(str(organization_id))
    if directory.is_dir():
        shutil.rmtree(directory, ignore_errors=True)


def free_bytes() -> int:
    """Space left on the volume, for the pre-upload guard."""
    base = root()
    base.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(base)
    return int(usage.free)


def ensure_root() -> Path:
    base = root()
    base.mkdir(parents=True, exist_ok=True)
    if not os.access(base, os.W_OK):
        raise StorageError(f"Knowledge storage directory is not writable: {base}")
    return base
