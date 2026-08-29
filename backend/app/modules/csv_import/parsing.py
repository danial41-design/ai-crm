"""Encoding- and delimiter-tolerant CSV/XLSX parsing.

Business owners export contact lists from every tool imaginable, in whatever locale
and delimiter Excel happened to save with -- a Cyrillic Windows export in
``cp1251`` with semicolons is exactly as common here as UTF-8 with commas, and a
straight ``.xlsx`` export is at least as common as either. This module never
guesses at *meaning*; it only turns a raw upload into header names and row dicts
deterministically, so everything downstream can assume valid text and a stable
column set. Column semantics are the planner's job, not this one's.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

import openpyxl
from fastapi import HTTPException, status

#: Tried in order. The last one never raises, so decoding itself can never fail --
#: only an actively corrupt or empty upload does, and that is reported separately.
_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "cp1251", "latin-1")

#: Above this, applying the import means one HTTP request driving several validated
#: inserts per row (contact + lead + audit + outbox, each its own query) inside a
#: single transaction. A tenant with more contacts than this splits the export --
#: the response says so rather than silently truncating or timing out.
MAX_ROWS = 1000

#: The first four bytes of any .xlsx (it is a zip archive) -- sniffed instead of
#: trusting the filename extension alone, since a chat attachment can be renamed.
_XLSX_MAGIC = b"PK\x03\x04"


@dataclass(slots=True)
class ParsedCSV:
    headers: list[str]
    rows: list[dict[str, str]]


def _decode(raw: bytes) -> str:
    for encoding in _ENCODINGS[:-1]:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode(_ENCODINGS[-1])


def _dialect(sample: str) -> csv.Dialect | type[csv.Dialect]:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        return csv.excel


def _build(headers_raw: list[object], rows_raw: list[list[object]]) -> ParsedCSV:
    """Turn a raw header row + data grid (either source) into the shared shape.

    Blank header cells (common as trailing empty Excel columns) are dropped by
    position, and every row is read back at those same positions -- so a gap in
    the header row does not shift later columns' values into the wrong header.
    """
    kept = [i for i, header in enumerate(headers_raw) if str(header or "").strip()]
    headers = [str(headers_raw[i]).strip() for i in kept]
    if not headers:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No header row was found")
    if len(set(headers)) != len(headers):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Column headers must be unique"
        )

    rows: list[dict[str, str]] = []
    for raw_row in rows_raw:
        values = [
            str(raw_row[i]).strip() if i < len(raw_row) and raw_row[i] is not None else ""
            for i in kept
        ]
        if not any(values):
            continue  # A blank line (common as a trailing row) carries no client.
        if len(rows) >= MAX_ROWS:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"The file has more than {MAX_ROWS} data rows; split it and import in parts",
            )
        rows.append(dict(zip(headers, values, strict=True)))
    if not rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No data rows were found")
    return ParsedCSV(headers=headers, rows=rows)


def parse_csv(raw: bytes) -> ParsedCSV:
    """Parse raw CSV bytes into headers and row dicts. Raises 422 on unusable input."""
    if not raw.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is empty")
    text = _decode(raw)
    reader = csv.reader(io.StringIO(text), dialect=_dialect(text[:4096]))
    grid = [row for row in reader]
    if not grid:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No header row was found")
    return _build(list(grid[0]), [list(row) for row in grid[1:]])


def parse_xlsx(raw: bytes) -> ParsedCSV:
    """Parse the first sheet of an .xlsx workbook into headers and row dicts."""
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is empty")
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is not a valid Excel workbook"
        ) from exc
    try:
        sheet = workbook.active
        if sheet is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The workbook has no sheets")
        rows_iter = sheet.iter_rows(values_only=True)
        try:
            header_row = next(rows_iter)
        except StopIteration:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "No header row was found"
            ) from None
        grid = [list(row) for row in rows_iter]
    finally:
        workbook.close()
    return _build(list(header_row), grid)


def parse_upload(raw: bytes, filename: str = "") -> ParsedCSV:
    """Dispatch to the CSV or XLSX parser based on the file's actual content."""
    if raw[:4] == _XLSX_MAGIC or filename.lower().endswith(".xlsx"):
        return parse_xlsx(raw)
    return parse_csv(raw)
