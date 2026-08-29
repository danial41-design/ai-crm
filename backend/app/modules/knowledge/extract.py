"""Turn an uploaded material into text the AI can actually read.

The binary never reaches a language model. A PDF becomes its text, a spreadsheet its
rows, an image its OCR, a recording its transcript — and only that text is retrieved,
scored and put in a prompt. That is what makes a 40 MB catalogue affordable to consult.

Every extractor here is local and free except transcription, which calls a paid API and
is therefore behind ``KNOWLEDGE_TRANSCRIBE_MEDIA``. Optional dependencies are imported
inside their functions: a deployment without Tesseract installed should lose OCR, not
fail to boot.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.modules.knowledge import media, storage

#: Target size of one retrievable fragment. Large enough to carry a whole answer
#: ("доставка 2-3 дня, самовывоз бесплатно"), small enough that four of them fit in a
#: prompt without crowding out the conversation.
CHUNK_CHARS = 800
CHUNK_OVERLAP = 120
MAX_CHUNKS = 400

#: Ceiling on the text kept per material. Beyond this a document is a data source, not
#: a sales material, and storing all of it only inflates every retrieval scan.
MAX_TEXT_CHARS = 400_000

#: Whisper refuses larger uploads outright, so there is no point paying to find out.
TRANSCRIBE_MAX_BYTES = 25 * 1024 * 1024

_WHITESPACE = re.compile(r"[ \t ]+")
_BLANK_LINES = re.compile(r"\n{3,}")
#: Splitting on blank lines keeps paragraphs whole; falling back to sentence ends keeps
#: a wall-of-text PDF from becoming one unusable chunk.
_PARAGRAPH = re.compile(r"\n\s*\n")
_SENTENCE = re.compile(r"(?<=[.!?…])\s+")


class ExtractionError(RuntimeError):
    """The material could not be turned into text."""


@dataclass(slots=True)
class Extraction:
    text: str
    #: Human-readable note shown next to the material when the result needs explaining
    #: ("OCR не установлен"), rather than a silent empty result.
    note: str = ""


def normalize(raw: str) -> str:
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _WHITESPACE.sub(" ", text)
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip()[:MAX_TEXT_CHARS]


def extract(storage_key: str, kind: str, extension: str) -> Extraction:
    """Dispatch to the extractor for one material kind."""
    if kind == media.TEXT:
        return Extraction(normalize(_decode(storage.read_bytes(storage_key))))
    if kind == media.SPREADSHEET:
        return _spreadsheet(storage_key, extension)
    if kind == media.DOCUMENT:
        return _document(storage_key, extension)
    if kind == media.IMAGE:
        return _image(storage_key)
    if kind in {media.AUDIO, media.VIDEO}:
        return _transcribe(storage_key, extension)
    raise ExtractionError(f"Нет обработчика для типа {kind}")


def _decode(payload: bytes) -> str:
    """Decode text of unknown encoding without ever raising.

    Russian-language material arrives as UTF-8, cp1251 or (from older exports) UTF-16.
    Guessing wrong produces mojibake, which is bad; raising loses the material entirely,
    which is worse — so the last attempt replaces undecodable bytes.
    """
    for encoding in ("utf-8-sig", "utf-8", "cp1251", "utf-16"):
        try:
            return payload.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return payload.decode("utf-8", errors="replace")


def _document(storage_key: str, extension: str) -> Extraction:
    if extension == ".pdf":
        return _pdf(storage_key)
    if extension == ".docx":
        return _docx(storage_key)
    # .doc is a binary OLE format with no pure-Python reader worth shipping. The file
    # is still stored and still sendable; only its text is unavailable.
    return Extraction(
        "",
        "Старый формат .doc: текст не извлекается. "
        "Пересохраните файл как .docx или заполните описание вручную.",
    )


def _pdf(storage_key: str) -> Extraction:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise ExtractionError("Библиотека для чтения PDF недоступна") from exc

    try:
        reader = PdfReader(io.BytesIO(storage.read_bytes(storage_key)))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise ExtractionError(f"PDF не читается: {type(exc).__name__}") from exc
    text = normalize("\n\n".join(pages))
    if not text:
        # A scanned catalogue is a real and common case; saying so is more useful than
        # a material that is silently empty.
        return Extraction(
            "", "В PDF нет текстового слоя (вероятно, скан). Добавьте описание вручную."
        )
    return Extraction(text)


def _docx(storage_key: str) -> Extraction:
    try:
        import docx
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise ExtractionError("Библиотека для чтения DOCX недоступна") from exc

    try:
        document = docx.Document(io.BytesIO(storage.read_bytes(storage_key)))
    except Exception as exc:
        raise ExtractionError(f"DOCX не читается: {type(exc).__name__}") from exc

    parts = [paragraph.text for paragraph in document.paragraphs]
    # Prices and terms usually live in tables rather than paragraphs, so a reader that
    # skipped them would miss exactly what a client asks about.
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return Extraction(normalize("\n".join(parts)))


def _spreadsheet(storage_key: str, extension: str) -> Extraction:
    if extension == ".csv":
        return Extraction(_rows_to_text(_csv_rows(_decode(storage.read_bytes(storage_key)))))
    if extension == ".xlsx":
        return _xlsx(storage_key)
    return Extraction(
        "",
        "Старый формат .xls: текст не извлекается. "
        "Пересохраните файл как .xlsx или CSV.",
    )


def _csv_rows(payload: str) -> list[list[str]]:
    sample = payload[:4096]
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [row for row in csv.reader(io.StringIO(payload), dialect) if any(row)]


def _xlsx(storage_key: str) -> Extraction:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise ExtractionError("Библиотека для чтения XLSX недоступна") from exc

    try:
        workbook = load_workbook(
            io.BytesIO(storage.read_bytes(storage_key)), read_only=True, data_only=True
        )
    except Exception as exc:
        raise ExtractionError(f"XLSX не читается: {type(exc).__name__}") from exc

    blocks: list[str] = []
    try:
        for sheet in workbook.worksheets:
            rows = [
                [("" if value is None else str(value)).strip() for value in row]
                for row in sheet.iter_rows(values_only=True)
            ]
            body = _rows_to_text(rows)
            if body:
                blocks.append(f"Лист «{sheet.title}»\n{body}")
    finally:
        workbook.close()
    return Extraction(normalize("\n\n".join(blocks)))


def _rows_to_text(rows: list[list[str]]) -> str:
    """Render tabular data as pipe-separated lines.

    One row per line keeps a price list retrievable row by row: a query about a single
    service matches the line that names it instead of the whole sheet.
    """
    lines = []
    for row in rows:
        cells = [cell.strip() for cell in row]
        if any(cells):
            lines.append(" | ".join(cells))
    return normalize("\n".join(lines))


def _image(storage_key: str) -> Extraction:
    """OCR an image, degrading to a note when Tesseract is not installed."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return Extraction(
            "", "OCR недоступен на этом сервере. Опишите изображение в поле «Описание»."
        )

    try:
        with Image.open(io.BytesIO(storage.read_bytes(storage_key))) as image:
            # Russian first, English as the fallback pack; either may be missing.
            text = pytesseract.image_to_string(image, lang="rus+eng")
    except Exception as exc:
        name = type(exc).__name__
        if "TesseractNotFound" in name:
            return Extraction(
                "", "OCR недоступен на этом сервере. Опишите изображение в поле «Описание»."
            )
        return Extraction("", f"Распознать текст на изображении не удалось ({name}).")

    cleaned = normalize(text)
    if not cleaned:
        return Extraction("", "На изображении не найден текст. Добавьте описание вручную.")
    return Extraction(cleaned)


def _transcribe(storage_key: str, extension: str) -> Extraction:
    """Transcribe a recording through the OpenAI audio API.

    The only extractor here that spends money, so it checks three things before it does:
    the feature is on, a key exists, and the file is inside the provider's own limit.
    """
    if not settings.knowledge_transcribe_media:
        return Extraction("", "Транскрипция отключена (KNOWLEDGE_TRANSCRIBE_MEDIA=false).")
    if not settings.openai_api_key:
        return Extraction("", "Транскрипция недоступна: не настроен OPENAI_API_KEY.")

    payload = storage.read_bytes(storage_key)
    if len(payload) > TRANSCRIBE_MAX_BYTES:
        return Extraction(
            "",
            f"Файл больше {TRANSCRIBE_MAX_BYTES // (1024 * 1024)} МБ — "
            "транскрипция пропущена. Заполните описание вручную.",
        )

    media_type = media.SUPPORTED.get(extension)
    try:
        response = httpx.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            files={
                "file": (
                    f"material{extension}",
                    payload,
                    media_type.media_type if media_type else "application/octet-stream",
                )
            },
            data={"model": settings.knowledge_transcribe_model, "response_format": "text"},
            timeout=300,
        )
    except httpx.HTTPError as exc:
        # The exception text can echo the request, including the key.
        raise ExtractionError(f"Сервис транскрипции недоступен ({type(exc).__name__})") from None
    if response.status_code >= 400:
        raise ExtractionError(f"Сервис транскрипции вернул {response.status_code}")

    text = normalize(response.text)
    if not text:
        return Extraction("", "В записи не распознана речь.")
    return Extraction(text)


def chunk(text: str) -> list[str]:
    """Split text into overlapping fragments on the largest boundary that fits.

    Paragraphs are kept whole where possible, because a fragment cut mid-sentence
    retrieves badly and reads worse when it lands in a prompt. The overlap exists so a
    fact spanning a boundary is still wholly present in one of the two fragments.
    """
    body = normalize(text)
    if not body:
        return []

    fragments: list[str] = []
    for paragraph in _PARAGRAPH.split(body):
        block = paragraph.strip()
        if not block:
            continue
        if len(block) <= CHUNK_CHARS:
            fragments.append(block)
            continue
        fragments.extend(_split_long(block))
    return _merge(fragments)[:MAX_CHUNKS]


def _split_long(block: str) -> list[str]:
    """Break one oversized paragraph on sentence ends, then on width as a last resort."""
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE.split(block):
        if not sentence:
            continue
        if len(current) + len(sentence) + 1 <= CHUNK_CHARS:
            current = f"{current} {sentence}".strip()
            continue
        if current:
            pieces.append(current)
        while len(sentence) > CHUNK_CHARS:
            pieces.append(sentence[:CHUNK_CHARS])
            sentence = sentence[CHUNK_CHARS - CHUNK_OVERLAP :]
        current = sentence
    if current:
        pieces.append(current)
    return pieces


def _merge(fragments: list[str]) -> list[str]:
    """Pack short neighbouring fragments together.

    A price list is dozens of one-line rows; kept separate they would each be a chunk,
    and retrieval would return one line with no context around it.
    """
    merged: list[str] = []
    for fragment in fragments:
        if merged and len(merged[-1]) + len(fragment) + 1 <= CHUNK_CHARS:
            merged[-1] = f"{merged[-1]}\n{fragment}"
        else:
            merged.append(fragment)
    return merged
