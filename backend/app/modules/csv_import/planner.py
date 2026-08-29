"""Turn parsed CSV headers and a data sample into an :class:`ImportPlan`.

The AI path reads the full header list, a generous data sample and the owner's own
description of their business, then proposes column mapping, deduplication, a stage
routing rule and -- when no suitable pipeline exists -- a complete funnel with real
:class:`StageConfig` settings (goal, strategy, required facts, scenarios), the exact
same contract the stage editor writes. Nothing here mutates the CRM: this module
only produces the plan a human still has to confirm through the HITL preview.

A stronger, non-default model is used deliberately: this single call stands in for
what would otherwise be a business analyst reading a client list by hand, and it
runs once per import rather than once per row.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

import structlog
from pydantic import ValidationError

from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.csv_import.schemas import ColumnMap, ImportPlan, StageDraft, StageRule
from app.modules.pipelines.stage_config import (
    StageConfig,
    TransitionRules,
    consistency_rules,
    language_rule,
    vocabulary,
)

#: A deliberately stronger model than the tenant-wide default: this call reasons
#: over an entire business description and a real data sample, once per import.
PLANNER_MODEL = "gpt-4o"

#: Rows shown to the model. Enough to see real variation in the data without
#: paying to echo the whole file back through the response schema.
SAMPLE_SIZE = 30

logger = structlog.get_logger(__name__)


def _instructions() -> str:
    vocab = vocabulary()
    triggers = ", ".join(item["value"] for item in vocab["triggers"])
    return (
        "You are a CRM data-migration analyst. You are given the column headers and a "
        "sample of rows from one business owner's client spreadsheet, plus their own "
        "description of the business. Produce a structured import plan.\n\n"
        + language_rule()
        + " That covers pipeline_name and notes here too, and when the owner gave "
        "no description, follow the language of the spreadsheet's own column "
        "headers and data: a Russian-speaking clinic must not be handed an "
        "English pipeline. 'maps_to' targets stay exactly as specified here.\n\n"
        "Column mapping: map every header to exactly one target using the allowed "
        "'maps_to' values (contact.first_name, contact.last_name, contact.phone, "
        "contact.email, contact.whatsapp, contact.telegram, contact.instagram, "
        "lead.title, lead.notes, lead.source, lead.estimated_value, lead.currency, "
        "company.name, custom:<key>, or skip). A built-in target always wins over an "
        "invented one: a column naming an organisation -- a company, clinic, salon, "
        "shop, studio -- is company.name, a person's name is contact.first_name, a "
        "number is contact.phone or contact.whatsapp. Reach for 'custom:<key>' only "
        "for a column no built-in target covers, and only when you also declare that "
        "exact key in custom_fields. Putting a company name in a custom field hides "
        "the client's identity from every card that shows it. Never map two columns "
        "to the same lead.title or the same custom key. At least one column must map "
        "to contact.phone, contact.email or contact.whatsapp -- without one the "
        "client can never be contacted and the whole file is rejected. If no column "
        "maps to contact.first_name, pick the closest name-like column rather than "
        "skipping every column. Every custom_fields entry must have entity_type 'lead': one "
        "lead is always created per row, but a contact may already exist from an "
        "earlier import, so per-row data belongs on the opportunity, not the person.\n\n"
        "Pipeline: if 'pipeline_id' was supplied by the caller, you MUST set "
        "pipeline_mode to 'existing' and leave stages empty -- the target is fixed. "
        "Otherwise choose 'new' whenever no existing pipeline plausibly fits this "
        "business, and design a complete funnel that mirrors how this specific "
        "business actually sells -- normally 4 to 7 stages, named in the owner's own "
        "language, walking a client from first contact to a closed deal. Always "
        "include one stage of type WON and one of type LOST; the remaining stages are "
        "type OPEN with probabilities that increase along the funnel. A generic "
        "three-stage 'new / in progress / done' funnel is not acceptable unless the "
        "owner explicitly described their process that way. Each stage needs a real "
        "'ai' block (goal, strategy_steps, required_fields, scenarios, transition, "
        "touch) whose goal and strategy are specific to that stage -- two stages must "
        "not share the same goal text -- using "
        "only this vocabulary -- scopes: organization/contact/lead; scenario actions: "
        "reply/send_template/reply_stop/stop/silent/defer/dont_rush/progressive/"
        "handoff; built-in triggers: " + triggers + " (custom triggers are also "
        "allowed). Do not invent business-specific concepts the owner did not "
        "describe (no assumed verticals, no assumed products).\n\n"
        + consistency_rules()
        + "\nNever make a required_field out of a fact the spreadsheet already "
        "provides -- those arrive through the column mapping, not by asking.\n\n"
        "Stage routing: propose a stage_rule. If one column cleanly predicts which "
        "stage a client belongs in (e.g. an existing status or category column), set "
        "'column' to its header and fill 'value_map' with one {value, stage_name} "
        "pair per observed value of that column. Otherwise leave 'column' empty, "
        "leave 'value_map' as an empty list, and only set "
        "default_stage_name -- every row goes there. default_stage_name and every "
        "value_map target must be a real stage name from your own stages list (or "
        "the existing pipeline's real stage names when pipeline_mode is 'existing').\n\n"
        "Deduplication: pick 'phone', 'email' or 'whatsapp' as dedupe_key when that "
        "column is present and looks like a stable identifier, else 'none'.\n\n"
        "Be conservative: when a column's purpose is unclear, skip it and say why in "
        "notes rather than guessing at a lead or custom field mapping."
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
    elif pipeline_id is None:
        lines.append("\nNo target pipeline was specified by the caller.")
    if business_context.strip():
        lines.append(f"\nBusiness owner's own description:\n{business_context.strip()}")
    return "\n".join(lines)


#: How many individually-broken pieces may be repaired before the plan is judged
#: unusable as a whole. A funnel needing more than this is not a slip.
MAX_REPAIRS = 8


def _neutralised_ai(stage: dict[str, Any]) -> dict[str, Any]:
    """A valid ``ai`` block for a stage whose own one cannot be repaired.

    The stage itself, its name and its place in the funnel are still the model's
    work and worth keeping; only its agent behaviour is dropped. A stage left
    silent is visibly inert in the editor, where the owner can fix it -- a stage
    silently deleted is not.
    """
    goal = str((stage.get("ai") or {}).get("goal") or "").strip()
    if stage.get("type") in {"WON", "LOST"} or not goal:
        return StageConfig.disabled().model_dump(mode="json")
    return StageConfig(goal=goal, transition=TransitionRules(on_complete="next")).model_dump(
        mode="json"
    )


def _repair(raw: dict[str, Any], invalid: ValidationError) -> str | None:
    """Fix one rejected element in ``raw`` in place.

    Returns what the owner should check, ``""`` when the repair reached the
    configuration that stage was supposed to have anyway, or ``None`` when
    nothing here can be repaired.

    Validation is all-or-nothing, but the plan is not: a single malformed
    scenario in one stage says nothing about the other five stages, the column
    mapping, or the 600 clients waiting behind them. Pydantic reports exactly
    which element it blamed, so the smallest thing that can be dropped is
    dropped -- one scenario, one required field -- and only if the failure is
    about the stage as a whole does its agent configuration go.
    """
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

        # What the owner sees is that a piece was dropped; what the rule that let
        # the model author it wrong needs is the rejection itself. Logging it is
        # the only record -- the offending element is about to be deleted.
        logger.warning(
            "csv_import_plan_repaired",
            stage=name,
            location=".".join(str(part) for part in location),
            error_type=error["type"],
            reason=error["msg"],
            discarded=str(error.get("input"))[:500],
        )

        # `('ai', 'scenarios', 0, ...)` blames one list element: drop just it.
        if len(inside_ai) >= 3 and isinstance(inside_ai[2], int):
            container = (stage.get("ai") or {}).get(inside_ai[1])
            if isinstance(container, list) and 0 <= inside_ai[2] < len(container):
                del container[inside_ai[2]]
                return f"«{name}»: убран один элемент «{inside_ai[1]}»"

        stage["ai"] = _neutralised_ai(stage)
        # A closing stage is *supposed* to be silent: there is nothing left to
        # pursue once a deal is won or lost. Falling back to that is the intended
        # configuration, not lost work, so it is not something to send the owner
        # to the editor over -- the log above still records what the model got
        # wrong.
        if stage.get("type") in {"WON", "LOST"}:
            return ""
        return f"«{name}»: настройки ИИ сброшены"
    return None


#: Mapping targets that make a row importable at all: without one of these the
#: client cannot be identified, deduplicated or ever contacted.
IDENTITY_TARGETS = ("contact.phone", "contact.email", "contact.whatsapp")

#: Headers that name the client's own organisation rather than an attribute of it.
#: Shared with the deterministic fallback's hints so both paths agree on what a
#: company column looks like.
_ORGANISATION_HEADER = re.compile(
    r"компани|организац|клиник|фирм|салон|студи|магазин|company|firm|clinic|salon"
    r"|studio|shop|practice|org\b",
    re.I,
)


def _repair_company_mapping(plan: ImportPlan) -> str | None:
    """Promote an organisation column the model filed away as a custom field.

    The column naming the client's business is what a card is titled by and how
    the owner recognises the client. Left in a custom field it is invisible
    everywhere that matters, and every card falls back to the contact person's
    name -- so a plan that has no company or title column, while plainly holding
    one, is corrected rather than shipped.
    """
    if any(column.maps_to in {"company.name", "lead.title"} for column in plan.columns):
        return None
    for column in plan.columns:
        if column.maps_to in IDENTITY_TARGETS or column.maps_to == "contact.first_name":
            continue
        if not _ORGANISATION_HEADER.search(column.header):
            continue
        was, column.maps_to = column.maps_to, "company.name"
        logger.warning("csv_import_company_remapped", header=column.header, was=was)
        return f"колонка «{column.header}» размечена как название компании"
    return None


def _looks_like_phone(value: str) -> bool:
    return 8 <= len(re.sub(r"\D+", "", value)) <= 15


def _repair_identity_mapping(plan: ImportPlan, rows: list[dict[str, str]]) -> str | None:
    """Map a contact channel when the plan plausibly left every row unusable.

    Every row needs a phone, email or WhatsApp; a plan that maps none rejects the
    whole file, however good the rest of it is. The data itself settles the
    question the model got wrong -- a column of phone numbers is a phone column
    whatever the planner decided to call it -- so it is remapped here rather than
    handed back as an empty import.
    """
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
        was, column.maps_to = column.maps_to, target
        logger.warning(
            "csv_import_identity_remapped",
            header=column.header,
            was=was,
            now=target,
        )
        return f"колонка «{column.header}» размечена как {target} — иначе импорт был бы пустым"
    return None


def _salvage(raw: dict[str, Any]) -> tuple[ImportPlan, list[str]]:
    """Validate ``raw``, repairing individually-broken pieces. Raises if unusable."""
    given_up: list[str] = []
    # Counted separately from `given_up`: a repair the owner needs no warning
    # about still consumed a round, and a plan that keeps needing them must not
    # loop past the budget just because none of them were worth reporting.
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
    """Return ``(plan, provider, warning)``. Falls back to header heuristics on failure."""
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
        # Several of this plan's rules are cross-field ones no JSON Schema can
        # carry (a template only for send_template, a target_stage that must name
        # one of the model's own stages), so a plan can be schema-valid and still
        # be rejected on parse. Discarding a whole funnel over one such slip --
        # and falling back to three generic stages -- is the worse answer: show
        # the model what failed and let it correct that field.
        plan: ImportPlan | None = None
        given_up: list[str] = []
        correction = ""
        for attempt in range(2):
            raw = await structured_response(
                instructions=_instructions(),
                user_input=base_input if attempt == 0 else f"{base_input}\n\n{correction}",
                name="csv_import_plan",
                schema=ImportPlan.model_json_schema(),
                model=PLANNER_MODEL,
            )
            try:
                plan = ImportPlan.model_validate(raw)
                break
            except ValidationError as invalid:
                if attempt == 0:
                    correction = (
                        "Your previous plan was rejected. Fix exactly these problems "
                        "and return the corrected plan, keeping everything else "
                        f"unchanged:\n{invalid}"
                    )
                    continue
                # The model had its correction round and is still wrong about one
                # detail. Its funnel, column mapping and routing are not therefore
                # wrong too, so keep them and give up only the broken pieces.
                plan, given_up = _salvage(raw)
        if plan is None:  # pragma: no cover - the loop either binds plan or raises.
            raise ValueError("the model returned no usable plan")
        if pipeline_id is not None and plan.pipeline_mode != "existing":
            raise ValueError("the model ignored the fixed target pipeline")
        notes = list(given_up)
        notes += [
            note
            for note in (_repair_identity_mapping(plan, rows), _repair_company_mapping(plan))
            if note
        ]
        warning = (
            "План принят, но кое-что пришлось поправить — проверьте: "
            f"{'; '.join(notes)}."
            if notes
            else None
        )
        return plan, "openai", warning
    except AIProviderUnavailable as exc:
        # The owner sees only that a generic funnel appeared; whether the key is
        # missing, the model 400'd or the schema was refused is visible here only.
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


#: Header keyword -> mapping target, tried in this order. Deliberately covers both
#: Russian and English exports, since that is what this CRM's tenants actually use.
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

#: The generic three-stage funnel used only when nothing else is available: no AI
#: provider configured, no target pipeline chosen, and no existing pipelines at all.
_FALLBACK_STAGES = ("Новые", "В работе", "Успешно")


def _fallback_stage_config(name: str, *, terminal: bool) -> StageConfig:
    if terminal:
        return StageConfig(
            ai_enabled=False, questions_enabled=False, goal="", transition={"on_complete": "stay"}
        )
    return StageConfig(
        goal=f"Связаться с клиентом и продвинуть его к этапу «{_FALLBACK_STAGES[-1]}»",
        transition={"on_complete": "next", "require_all_fields": False},
    )


def deterministic_plan(
    *,
    headers: list[str],
    pipeline_id: UUID | None,
    existing_pipeline: dict[str, Any] | None,
) -> ImportPlan:
    """Header-keyword mapping only. Used when no AI provider is configured or its
    output could not be trusted -- correctness over cleverness."""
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
            probability=100 if name == _FALLBACK_STAGES[-1] else (0 if index == 0 else 40),
            type="WON" if name == _FALLBACK_STAGES[-1] else "OPEN",
            ai=_fallback_stage_config(name, terminal=name == _FALLBACK_STAGES[-1]),
        )
        for index, name in enumerate(_FALLBACK_STAGES)
    ]
    return ImportPlan(
        pipeline_mode="new",
        pipeline_name="Импортированные клиенты",
        stages=stages,
        columns=columns,
        dedupe_key=dedupe_key,
        stage_rule=StageRule(default_stage_name=_FALLBACK_STAGES[0]),
        notes="No AI provider was available: a generic three-stage funnel was proposed.",
    )
