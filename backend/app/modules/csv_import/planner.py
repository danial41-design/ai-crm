"""Deterministically map spreadsheet headers into an :class:`ImportPlan`."""

from __future__ import annotations

import re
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

    The supported B2B export has stable headers, therefore asking a model to guess
    their meaning is slower, costs money and makes the same file import differently
    on different days. ``rows`` and ``business_context`` remain in the signature to
    preserve the API contract; neither influences the mapping.
    """
    del rows, business_context
    return (
        deterministic_plan(
            headers=headers,
            pipeline_id=pipeline_id,
            existing_pipeline=existing_pipeline,
        ),
        "deterministic",
        None,
    )


_HEADER_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^название$|^наименовани[ея]$", re.I), "company.name"),
    (re.compile(r"^руководител[ья]$|директор|contact.?person", re.I), "contact.first_name"),
    (re.compile(r"^основн(?:ой|ого)\s+окэд$|\bокэд\b", re.I), "company.okved"),
    (re.compile(r"^дата\s+основания$|основан", re.I), "company.founded_at"),
    (re.compile(r"^юридическ(?:ий|ого)\s+адрес$|юр(?:идический)?\s*адрес", re.I), "company.legal_address"),
    (re.compile(r"имя|name|как\s*зовут", re.I), "contact.first_name"),
    (re.compile(r"фамили|surname|last.?name", re.I), "contact.last_name"),
    (re.compile(r"телефон|phone|мобил|ватсап|whats.?app", re.I), "contact.phone"),
    (re.compile(r"e.?-?mail|почта|мейл", re.I), "contact.email"),
    (re.compile(r"telegram|телеграм|тг(?:\b|$)", re.I), "contact.telegram"),
    (re.compile(r"instagram|инста", re.I), "contact.instagram"),
    (_ORGANISATION_HEADER, "company.name"),
    (re.compile(r"источник|source|канал", re.I), "lead.source"),
    (re.compile(r"бюджет|сумма|стоимост|budget|amount|price", re.I), "lead.estimated_value"),
    (re.compile(r"коммент|примечан|заметк|note", re.I), "lead.notes"),
)


def deterministic_plan(
    *,
    headers: list[str],
    pipeline_id: UUID | None,
    existing_pipeline: dict[str, Any] | None,
) -> ImportPlan:
    used: set[str] = set()
    columns: list[ColumnMap] = []
    for header in headers:
        target = "skip"
        for pattern, candidate in _HEADER_HINTS:
            if candidate not in used and pattern.search(header):
                target = candidate
                break
        if target != "skip":
            used.add(target)
        columns.append(ColumnMap(header=header, maps_to=target))

    dedupe_key = (
        "phone" if "contact.phone" in used else "email" if "contact.email" in used else "none"
    )

    if pipeline_id is not None and existing_pipeline is not None:
        stage_names = [stage["name"] for stage in existing_pipeline.get("stages", [])]
        default_stage = stage_names[0] if stage_names else ""
        return ImportPlan(
            pipeline_mode="existing",
            columns=columns,
            dedupe_key=dedupe_key,
            stage_rule=StageRule(default_stage_name=default_stage),
            notes="Колонки сопоставлены по фиксированным заголовкам таблицы.",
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
        dedupe_key=dedupe_key,
        stage_rule=StageRule(default_stage_name=_FALLBACK_STAGES[0][0]),
        notes="Standard B2B funnel applied.",
    )
