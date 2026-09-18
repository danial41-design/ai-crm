"""Deterministically map spreadsheet headers into an :class:`ImportPlan`."""

from __future__ import annotations

import re
from hashlib import sha1
from typing import Any
from uuid import UUID

from app.modules.csv_import.schemas import ColumnMap, ImportPlan, StageDraft, StageRule
from app.modules.pipelines.defaults import DEFAULT_STAGES, default_stage_config
from app.modules.pipelines.stage_config import StageConfig

_FALLBACK_STAGES = DEFAULT_STAGES


def _fallback_stage_config(name: str, stage_type: str) -> StageConfig:
    return default_stage_config(name, stage_type)


_ORGANISATION_HEADER = re.compile(
    r"компани|организац|клиник|фирм|салон|студи|магазин|company|firm|clinic|salon"
    r"|studio|shop|practice|org\b",
    re.I,
)


async def build_import_plan(
    *,
    headers: list[str],
    rows: list[dict[str, str]],
    pipeline_id: UUID | None,
    existing_pipeline: dict[str, Any] | None,
    business_context: str,
) -> tuple[ImportPlan, str, str | None]:
    """Build a fixed import plan without contacting an AI provider.

    Known headings are mapped by meaning, independently of their position. Sample
    values are used only for high-confidence email/phone detection; unknown useful
    columns become text custom fields so data is preserved without an AI guess.
    ``business_context`` remains in the signature for API compatibility.
    """
    del business_context
    return (
        deterministic_plan(
            headers=headers,
            pipeline_id=pipeline_id,
            existing_pipeline=existing_pipeline,
            rows=rows,
        ),
        "deterministic",
        None,
    )


_HEADER_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^название$|^наименовани[ея]$|legal.?name|business.?name", re.I), "company.name"),
    (
        re.compile(
            r"^руководител[ья]$|директор|контактн(?:ое|ый)\s+лиц[оа]|contact.?person|"
            r"full.?name|\bфио\b",
            re.I,
        ),
        "contact.first_name",
    ),
    (
        re.compile(
            r"^основн(?:ой|ого)\s+окэд$|\bокэд\b|вид\s+деятельности|"
            r"сфера\s+деятельности|business.?activity",
            re.I,
        ),
        "company.okved",
    ),
    (re.compile(r"^дата\s+основания$|основан", re.I), "company.founded_at"),
    (
        re.compile(r"^юридическ(?:ий|ого)\s+адрес$|юр(?:идический)?\s*адрес", re.I),
        "company.legal_address",
    ),
    (re.compile(r"имя|name|как\s*зовут", re.I), "contact.first_name"),
    (re.compile(r"фамили|surname|last.?name", re.I), "contact.last_name"),
    (re.compile(r"ватсап|whats.?app|\bwa\b", re.I), "contact.whatsapp"),
    (
        re.compile(
            r"телефон|telephone|phone|мобил|сотов|номер\s+(?:телефона|для\s+связи)|"
            r"контактн(?:ый)?\s+номер",
            re.I,
        ),
        "contact.phone",
    ),
    (re.compile(r"e.?-?mail|почта|мейл", re.I), "contact.email"),
    (re.compile(r"telegram|телеграм|тг(?:\b|$)", re.I), "contact.telegram"),
    (re.compile(r"instagram|инста", re.I), "contact.instagram"),
    (_ORGANISATION_HEADER, "company.name"),
    (re.compile(r"источник|source|канал", re.I), "lead.source"),
    (re.compile(r"бюджет|сумма|стоимост|budget|amount|price", re.I), "lead.estimated_value"),
    (re.compile(r"коммент|примечан|заметк|note", re.I), "lead.notes"),
)

_SKIP_HEADER = re.compile(
    r"^(?:статус|status|этап|stage|№|#|п/п|id|идентификатор)$",
    re.I,
)
_EMAIL_VALUE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_IDENTIFIER_HEADER = re.compile(
    r"(?:^|\b)(?:бин|иин|id|идентификатор|артикул|код|account|сч[её]т)(?:\b|$)",
    re.I,
)


def _values_for(header: str, rows: list[dict[str, str]]) -> list[str]:
    return [
        str(row.get(header, "")).strip()
        for row in rows[:50]
        if str(row.get(header, "")).strip()
    ]


def _looks_like_phone(value: str) -> bool:
    digits = re.sub(r"\D+", "", value)
    return 8 <= len(digits) <= 15


def _infer_contact_target(header: str, values: list[str], used: set[str]) -> str | None:
    """Infer only high-confidence contact channels from cell values.

    Every other unknown column is preserved as text, so a weak guess cannot put
    an IIN, order number, or arbitrary numeric field into the phone slot.
    """
    if not values:
        return None
    if _IDENTIFIER_HEADER.search(header):
        return None
    required = max(1, (len(values) * 4 + 4) // 5)  # at least 80% of sampled values
    if sum(bool(_EMAIL_VALUE.fullmatch(value)) for value in values) >= required:
        return "contact.email" if "contact.email" not in used else None
    if sum(_looks_like_phone(value) for value in values) >= required:
        if "contact.phone" not in used:
            return "contact.phone"
        if "contact.whatsapp" not in used:
            return "contact.whatsapp"
    return None


def _custom_key(header: str) -> str:
    """Stable safe key while the original heading remains the visible field name."""
    return f"import_{sha1(header.encode('utf-8')).hexdigest()[:12]}"


def deterministic_plan(
    *,
    headers: list[str],
    pipeline_id: UUID | None,
    existing_pipeline: dict[str, Any] | None,
    rows: list[dict[str, str]] | None = None,
) -> ImportPlan:
    used: set[str] = set()
    columns: list[ColumnMap] = []
    custom_fields = []
    source_rows = rows or []
    skipped_unknown = 0
    for header in headers:
        target: str | None = None
        for pattern, candidate in _HEADER_HINTS:
            if candidate not in used and pattern.search(header):
                target = candidate
                break
        if target is None and not _SKIP_HEADER.fullmatch(header.strip()):
            target = _infer_contact_target(header, _values_for(header, source_rows), used)
        if (
            target is None
            and not _SKIP_HEADER.fullmatch(header.strip())
            and len(custom_fields) < 20
        ):
            # Unknown useful data must survive the import. Text is intentional:
            # identifiers and dates often contain leading zeroes or locale-specific
            # formatting which numeric/date coercion would destroy.
            key = _custom_key(header)
            custom_fields.append(
                {
                    "key": key,
                    "name": header,
                    "entity_type": "lead",
                    "field_type": "text",
                }
            )
            target = f"custom:{key}"
        if target is None and not _SKIP_HEADER.fullmatch(header.strip()):
            skipped_unknown += 1
        target = target or "skip"
        if target != "skip" and not target.startswith("custom:"):
            used.add(target)
        columns.append(ColumnMap(header=header, maps_to=target))

    dedupe_key = (
        "phone" if "contact.phone" in used else "email" if "contact.email" in used else "none"
    )
    mapping_note = (
        "Колонки распознаны независимо от порядка; нестандартные полезные "
        "колонки сохранены как дополнительные поля."
    )
    if skipped_unknown:
        mapping_note += (
            f" Не импортировано нестандартных колонок сверх лимита 20: {skipped_unknown}."
        )

    if pipeline_id is not None and existing_pipeline is not None:
        stage_names = [stage["name"] for stage in existing_pipeline.get("stages", [])]
        default_stage = stage_names[0] if stage_names else ""
        return ImportPlan(
            pipeline_mode="existing",
            columns=columns,
            custom_fields=custom_fields,
            dedupe_key=dedupe_key,
            stage_rule=StageRule(default_stage_name=default_stage),
            notes=mapping_note,
        )

    stages = [
        StageDraft(
            name=name,
            probability=prob,
            type=stype,  # type: ignore
            ai=_fallback_stage_config(name, stage_type=stype),
        )
        for name, stype, prob in _FALLBACK_STAGES
    ]
    return ImportPlan(
        pipeline_mode="new",
        pipeline_name="B2B Воронка продаж",
        stages=stages,
        columns=columns,
        custom_fields=custom_fields,
        dedupe_key=dedupe_key,
        stage_rule=StageRule(default_stage_name=_FALLBACK_STAGES[0][0]),
        notes=f"Создана стандартная B2B-воронка. {mapping_note}",
    )
