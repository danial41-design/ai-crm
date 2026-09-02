"""Turn parsed CSV headers and a data sample into an :class:`ImportPlan`."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import structlog
from pydantic import ValidationError

from app.core.config import settings
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.csv_import.schemas import ColumnMap, ImportPlan, StageDraft, StageRule
from app.modules.pipelines.stage_config import StageConfig, TransitionRules

SAMPLE_SIZE = 30
MAX_REPAIRS = 8

logger = structlog.get_logger(__name__)

_FALLBACK_STAGES = (
    ("Новые", "OPEN", 0),
    ("Первый контакт", "OPEN", 25),
    ("Привлечение", "OPEN", 65),
    ("Успех", "WON", 100),
    ("Провал", "LOST", 0),
)


def _b2b_stage_ai(name: str, goal: str, *, terminal: bool) -> dict[str, Any]:
    if terminal:
        return {
            "ai_enabled": False,
            "questions_enabled": False,
            "goal": "",
            "transition": {"on_complete": "stay"},
        }
    return {
        "ai_enabled": True,
        "questions_enabled": False,
        "goal": goal,
        "strategy_steps": [
            "Перехватывай инициативу, веди диалог уверенно и прямолинейно.",
            "Не задавай пустых вопросов, сразу веди клиента к целевому действию.",
            "Используй ценность продукта из описания бизнеса для отработки любых возражений.",
        ],
        "required_fields": [],
        "transition": {"on_complete": "next", "require_all_fields": False},
        "touch": {"enabled": True, "delay_hours": 24, "max_touches": 3},
    }


def _fallback_stage_config(name: str, stage_type: str) -> StageConfig:
    if stage_type in {"WON", "LOST"}:
        return StageConfig(
            ai_enabled=False, questions_enabled=False, goal="", transition={"on_complete": "stay"}
        )
    return StageConfig(
        goal=f"Квалифицировать клиента и продвинуть с этапа «{name}» дальше",
        transition={"on_complete": "next", "require_all_fields": False},
    )


def _instructions() -> str:
    return (
        "You are a CRM data analyst. Your ONLY job is to map CSV columns to CRM fields.\n\n"
        "Column mapping: map every header to exactly one target using (contact.first_name, "
        "contact.last_name, contact.phone, contact.email, contact.whatsapp, contact.telegram, "
        "contact.instagram, lead.title, lead.notes, lead.source, lead.estimated_value, "
        "lead.currency, company.name, custom:<key>, or skip). Company names MUST map to company.name. "
        "At least one column must map to contact.phone, contact.email or contact.whatsapp.\n\n"
        "Pipeline: if 'pipeline_id' is supplied, set pipeline_mode to 'existing' and leave stages empty. "
        "Otherwise, set pipeline_mode to 'new', pipeline_name to 'B2B Воронка продаж', and output dummy stages "
        "because the backend will overwrite them with the standard B2B funnel automatically.\n\n"
        "Stage routing: default_stage_name MUST be 'Новые' (or the existing default).\n\n"
        "Deduplication: pick 'phone', 'email' or 'whatsapp' as dedupe_key when present, else 'none'."
    )


def _user_input(
    *,
    headers: list[str],
    sample_rows: list[dict[str, str]],
    total_rows: int,
    pipeline_id: UUID | None,
    existing_pipeline: dict[str, Any] | None,
    business_context: str,
) -> str:
    lines = [
        f"Total data rows: {total_rows}",
        f"Column headers: {headers}",
        "Sample rows (JSON):",
    ]
    lines.extend(str(row) for row in sample_rows)
    if pipeline_id is not None and existing_pipeline is not None:
        stage_names = [stage["name"] for stage in existing_pipeline.get("stages", [])]
        lines.append(
            f"\nTarget pipeline (fixed, pipeline_mode must be 'existing'): "
            f"'{existing_pipeline.get('name')}' with stages {stage_names}."
        )
    if business_context.strip():
        lines.append(f"\nBusiness owner's description:\n{business_context.strip()}")
    return "\n".join(lines)


def _neutralised_ai(stage: dict[str, Any]) -> dict[str, Any]:
    goal = str((stage.get("ai") or {}).get("goal") or "").strip()
    if stage.get("type") in {"WON", "LOST"} or not goal:
        return StageConfig.disabled().model_dump(mode="json")
    return StageConfig(goal=goal, transition=TransitionRules(on_complete="next")).model_dump(
        mode="json"
    )


def _repair(raw: dict[str, Any], invalid: ValidationError) -> str | None:
    for error in invalid.errors():
        location = list(error["loc"])
        if len(location) < 3 or location[0] != "stages" or not isinstance(location[1], int):
            continue
        stages = raw.get("stages")
        if not isinstance(stages, list) or not 0 <= location[1] < len(stages):
            continue
        stage = stages[location[1]]
        name = str(stage.get("name") or f"#{location[1] + 1}")
        inside_ai = location[2:]
        if inside_ai[0] != "ai":
            continue

        if len(inside_ai) >= 3 and isinstance(inside_ai[2], int):
            container = (stage.get("ai") or {}).get(inside_ai[1])
            if isinstance(container, list) and 0 <= inside_ai[2] < len(container):
                del container[inside_ai[2]]
                return f"«{name}»: убран один элемент «{inside_ai[1]}»"

        stage["ai"] = _neutralised_ai(stage)
        if stage.get("type") in {"WON", "LOST"}:
            return ""
        return f"«{name}»: настройки ИИ сброшены"
    return None


IDENTITY_TARGETS = ("contact.phone", "contact.email", "contact.whatsapp")

_ORGANISATION_HEADER = re.compile(
    r"компани|организац|клиник|фирм|салон|студи|магазин|company|firm|clinic|salon"
    r"|studio|shop|practice|org\b",
    re.I,
)


def _repair_company_mapping(plan: ImportPlan) -> str | None:
    if any(column.maps_to in {"company.name", "lead.title"} for column in plan.columns):
        return None
    for column in plan.columns:
        if column.maps_to in IDENTITY_TARGETS or column.maps_to == "contact.first_name":
            continue
        if not _ORGANISATION_HEADER.search(column.header):
            continue
        column.maps_to = "company.name"
        return f"колонка «{column.header}» размечена как название компании"
    return None


def _looks_like_phone(value: str) -> bool:
    return 8 <= len(re.sub(r"\D+", "", value)) <= 15


def _repair_identity_mapping(plan: ImportPlan, rows: list[dict[str, str]]) -> str | None:
    if any(column.maps_to in IDENTITY_TARGETS for column in plan.columns):
        return None

    sample = rows[:SAMPLE_SIZE]
    for column in plan.columns:
        values = [str(row.get(column.header) or "").strip() for row in sample]
        filled = [value for value in values if value]
        if not filled:
            continue
        if all("@" in value for value in filled):
            target = "contact.email"
        elif all(_looks_like_phone(value) for value in filled):
            target = "contact.whatsapp" if "whats" in column.header.casefold() else "contact.phone"
        else:
            continue
        column.maps_to = target
        return f"колонка «{column.header}» размечена как {target} — иначе импорт был бы пустым"
    return None


def _salvage(raw: dict[str, Any]) -> tuple[ImportPlan, list[str]]:
    given_up: list[str] = []
    repairs = 0
    while True:
        try:
            return ImportPlan.model_validate(raw), given_up
        except ValidationError as invalid:
            if repairs >= MAX_REPAIRS:
                raise
            repaired = _repair(raw, invalid)
            if repaired is None:
                raise
            repairs += 1
            if repaired:
                given_up.append(repaired)


async def build_import_plan(
    *,
    headers: list[str],
    rows: list[dict[str, str]],
    pipeline_id: UUID | None,
    existing_pipeline: dict[str, Any] | None,
    business_context: str,
) -> tuple[ImportPlan, str, str | None]:
    sample = rows[:SAMPLE_SIZE]
    base_input = _user_input(
        headers=headers,
        sample_rows=sample,
        total_rows=len(rows),
        pipeline_id=pipeline_id,
        existing_pipeline=existing_pipeline,
        business_context=business_context,
    )
    try:
        plan: ImportPlan | None = None
        given_up: list[str] = []
        correction = ""
        for attempt in range(2):
            raw = await structured_response(
                instructions=_instructions(),
                user_input=base_input if attempt == 0 else f"{base_input}\n\n{correction}",
                name="csv_import_plan",
                schema=ImportPlan.model_json_schema(),
                model=settings.ai_import_model,
            )
            try:
                plan = ImportPlan.model_validate(raw)
                break
            except ValidationError as invalid:
                if attempt == 0:
                    correction = f"Fix exactly these problems:\n{invalid}"
                    continue
                plan, given_up = _salvage(raw)
                
        if plan is None:
            raise ValueError("the model returned no usable plan")
        if pipeline_id is not None and plan.pipeline_mode != "existing":
            raise ValueError("the model ignored the fixed target pipeline")

        if plan.pipeline_mode == "new":
            plan.pipeline_name = "B2B Воронка продаж"
            plan.stages = [
                StageDraft(
                    name=name,
                    probability=prob,
                    type=stype,  # type: ignore
                    ai=_fallback_stage_config(name, stage_type=stype),
                )
                for name, stype, prob in _FALLBACK_STAGES
            ]
            plan.stage_rule.default_stage_name = _FALLBACK_STAGES[0][0]

        notes = list(given_up)
        notes += [
            note
            for note in (_repair_identity_mapping(plan, rows), _repair_company_mapping(plan))
            if note
        ]
        warning = f"План принят, но кое-что пришлось поправить: {'; '.join(notes)}." if notes else None
        return plan, "openai", warning
    except AIProviderUnavailable as exc:
        logger.warning("csv_import_provider_unavailable", reason=str(exc)[:1000])
        return (
            deterministic_plan(
                headers=headers,
                pipeline_id=pipeline_id,
                existing_pipeline=existing_pipeline,
            ),
            "deterministic_fallback",
            str(exc),
        )
    except (ValidationError, ValueError) as exc:
        logger.warning("csv_import_plan_unusable", reason=str(exc)[:2000])
        return (
            deterministic_plan(
                headers=headers,
                pipeline_id=pipeline_id,
                existing_pipeline=existing_pipeline,
            ),
            "deterministic_fallback",
            f"The model's plan was invalid, so a conservative fallback was used: {exc}",
        )


_HEADER_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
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
            notes="Column mapping used header keywords only; the AI provider was unavailable.",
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
