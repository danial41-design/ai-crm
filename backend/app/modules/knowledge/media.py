"""What a knowledge-base upload is allowed to be.

Three independent things have to agree before a file is accepted: the extension, the
declared MIME type, and the bytes themselves. Any one of them alone is attacker
controlled — a browser sends whatever ``Content-Type`` the client wants, and a filename
is just a string — so ``payload.exe`` renamed to ``price.pdf`` fails on its signature
and a real PDF sent as ``application/x-msdownload`` fails on its declared type.

Nothing here touches the filesystem. Deciding what a file *is* stays separate from
deciding where it goes, so the path derivation in :mod:`storage` never has to reason
about untrusted input.
"""

from __future__ import annotations

from dataclasses import dataclass

MEGABYTE = 1024 * 1024

DOCUMENT = "document"
SPREADSHEET = "spreadsheet"
TEXT = "text"
IMAGE = "image"
AUDIO = "audio"
VIDEO = "video"

#: Per-kind ceilings. Video is the largest because WhatsApp will carry roughly this
#: much; text is tiny because a multi-megabyte .txt is not a company material.
KIND_LIMITS = {
    DOCUMENT: 25 * MEGABYTE,
    SPREADSHEET: 15 * MEGABYTE,
    TEXT: 2 * MEGABYTE,
    IMAGE: 10 * MEGABYTE,
    AUDIO: 25 * MEGABYTE,
    VIDEO: 100 * MEGABYTE,
}


@dataclass(frozen=True, slots=True)
class MediaType:
    extension: str
    media_type: str
    kind: str

    @property
    def limit(self) -> int:
        return KIND_LIMITS[self.kind]


def _t(extension: str, media_type: str, kind: str) -> MediaType:
    return MediaType(extension, media_type, kind)


#: The allowlist. A type absent from here cannot be uploaded, whatever it claims to be.
SUPPORTED: dict[str, MediaType] = {
    ".pdf": _t(".pdf", "application/pdf", DOCUMENT),
    ".doc": _t(".doc", "application/msword", DOCUMENT),
    ".docx": _t(
        ".docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        DOCUMENT,
    ),
    ".xls": _t(".xls", "application/vnd.ms-excel", SPREADSHEET),
    ".xlsx": _t(
        ".xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        SPREADSHEET,
    ),
    ".csv": _t(".csv", "text/csv", SPREADSHEET),
    ".txt": _t(".txt", "text/plain", TEXT),
    ".md": _t(".md", "text/markdown", TEXT),
    ".jpg": _t(".jpg", "image/jpeg", IMAGE),
    ".jpeg": _t(".jpeg", "image/jpeg", IMAGE),
    ".png": _t(".png", "image/png", IMAGE),
    ".webp": _t(".webp", "image/webp", IMAGE),
    ".mp3": _t(".mp3", "audio/mpeg", AUDIO),
    ".wav": _t(".wav", "audio/wav", AUDIO),
    ".m4a": _t(".m4a", "audio/mp4", AUDIO),
    ".mp4": _t(".mp4", "video/mp4", VIDEO),
    ".mov": _t(".mov", "video/quicktime", VIDEO),
    ".webm": _t(".webm", "video/webm", VIDEO),
}

#: Browsers, phones and office suites all label the same file differently. These are
#: accepted as synonyms of the canonical type; the canonical one is what gets stored,
#: so a client cannot smuggle a media type of its own choosing into the database.
ALIASES: dict[str, set[str]] = {
    "application/pdf": {"application/x-pdf", "application/acrobat"},
    # Windows registers .csv as an Excel type, so Chrome and Edge send
    # `application/vnd.ms-excel` for a plain CSV. Refusing that would block CSV upload
    # for most of the people this CRM is for.
    "text/csv": {
        "application/csv",
        "text/comma-separated-values",
        "text/plain",
        "application/vnd.ms-excel",
        "application/vnd.msexcel",
        "application/x-csv",
    },
    "text/plain": {"text/x-log"},
    "text/markdown": {"text/x-markdown", "text/plain"},
    "image/jpeg": {"image/jpg", "image/pjpeg"},
    "audio/mpeg": {"audio/mp3", "audio/mpeg3", "audio/x-mpeg-3"},
    "audio/wav": {"audio/x-wav", "audio/wave", "audio/vnd.wave"},
    "audio/mp4": {"audio/x-m4a", "audio/m4a", "video/mp4"},
    "video/mp4": {"application/mp4", "video/x-m4v"},
    "video/quicktime": {"video/mov", "video/x-quicktime"},
    "application/msword": {"application/vnd.ms-word"},
    "application/vnd.ms-excel": {"application/excel", "application/x-excel"},
}

#: Leading bytes that identify something executable. These are refused before the
#: allowlist is even consulted: no combination of extension and declared type makes a
#: Windows PE, an ELF binary, a Mach-O image, a Java class or a shell script acceptable.
EXECUTABLE_SIGNATURES = (
    b"MZ",
    b"\x7fELF",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"#!",
    b"\x00asm",
)


class MediaRejected(ValueError):
    """The upload is not something this system is willing to store."""


def _matches_signature(head: bytes, kind: str, extension: str) -> bool:
    """Does the byte prefix look like the format the extension claims?

    Formats without a signature (plain text, CSV, Markdown) return ``True`` here; they
    are guarded instead by the executable check and the NUL-byte test below.
    """
    if extension in {".pdf"}:
        return head.startswith(b"%PDF-")
    if extension in {".docx", ".xlsx"}:
        # Both are ZIP containers. Which one it really is gets settled by the extractor,
        # which fails loudly rather than silently producing empty text.
        return head.startswith(b"PK\x03\x04")
    if extension in {".doc", ".xls"}:
        return head.startswith(b"\xd0\xcf\x11\xe0")
    if extension in {".jpg", ".jpeg"}:
        return head.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return head.startswith(b"RIFF") and head[8:12] == b"WEBP"
    if extension == ".wav":
        return head.startswith(b"RIFF") and head[8:12] == b"WAVE"
    if extension == ".mp3":
        # Either an ID3 tag or a raw MPEG frame header.
        return head.startswith(b"ID3") or (
            len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0
        )
    if extension in {".mp4", ".m4a", ".mov"}:
        return head[4:8] == b"ftyp"
    if extension == ".webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if kind == TEXT or extension == ".csv":
        # A NUL byte in the first block means this is not the text file it claims to be.
        return b"\x00" not in head
    return True


def classify(file_name: str, declared_type: str, head: bytes) -> MediaType:
    """Resolve one upload to a supported type, or refuse it.

    ``head`` is the first block of the file — enough for every signature checked here.
    The returned type is canonical: callers store *its* extension and media type, never
    the ones the client supplied.
    """
    for signature in EXECUTABLE_SIGNATURES:
        if head.startswith(signature):
            raise MediaRejected("Исполняемые файлы загружать нельзя")

    extension = _extension(file_name)
    if not extension:
        raise MediaRejected("У файла нет расширения, тип определить невозможно")
    supported = SUPPORTED.get(extension)
    if supported is None:
        raise MediaRejected(f"Формат {extension} не поддерживается")

    declared = declared_type.split(";")[0].strip().lower()
    permitted = {supported.media_type} | ALIASES.get(supported.media_type, set())
    # An empty or generic type is not evidence of anything, so it is neither trusted
    # nor treated as an attack; the signature check below still has to pass.
    if declared and declared not in permitted and declared != "application/octet-stream":
        raise MediaRejected(
            f"Тип {declared} не совпадает с расширением {extension}"
        )

    if not _matches_signature(head, supported.kind, extension):
        raise MediaRejected(
            f"Содержимое файла не похоже на {extension}. "
            "Проверьте, что файл не переименован из другого формата."
        )
    return supported


def _extension(file_name: str) -> str:
    """Last suffix of the *base* name, lowercased.

    Path separators are stripped first: this runs on a client-supplied string, and
    ``../../etc/passwd.pdf`` must be read as a name, never as a path.
    """
    base = str(file_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    _stem, dot, suffix = base.rpartition(".")
    if not dot or not suffix:
        return ""
    return f".{suffix.strip().lower()}"


def safe_display_name(file_name: str, fallback_extension: str) -> str:
    """A filename fit to show in the UI and hand to WhatsApp.

    Directory components and control characters are removed. This is presentation only —
    it never becomes part of a storage path.
    """
    base = str(file_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(
        character for character in base if character.isprintable() and character not in '"/\\'
    ).strip()
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return f"file{fallback_extension}"
    return cleaned[:255]
