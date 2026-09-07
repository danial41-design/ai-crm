"""Deterministic CSV/XLSX import: file -> plan -> preview -> apply.

The read-only preview builds a plan and stores it whole on a :class:`PendingAction`;
apply replays exactly that
plan inside one transaction bound to the previewed payload, so a cancelled, expired
or failed import leaves zero CRM objects behind.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.context import ActorContext
from app.models import (
    AuditLog,
    Company,
    Contact,
    CustomField,
    Lead,
    Organization,
    Pipeline,
    PipelineStage,
    RiskLevel,
)
from app.modules.csv_import.parsing import ParsedCSV, parse_upload
from app.modules.csv_import.planner import build_import_plan
from app.modules.csv_import.schemas import ImportPlan, ImportPreviewRequest
from app.modules.engine import schedule as touch_schedule
from app.modules.entities.service import serialize
from app.modules.hitl.preview import PreviewPlan
from app.modules.hitl.service import (
    claim_pending_action,
    create_pending_action,
    fail_pending_action,
    finish_pending_action,
    get_pending_action,
)
from app.modules.leads.schemas import ClientContactCreate, LeadCreate
from app.modules.leads.service import create_lead_in_transaction
from app.modules.onboarding.schemas import BlueprintField
from app.modules.organizations.schemas import read_autopilot_settings
from app.modules.outbox.service import emit
from app.modules.pipelines.service import default_fsm_transitions
from app.modules.pipelines.stage_config import SETTINGS_KEY
from app.shared.audit import add_audit

TOOL_KEY = "apply_contacts_import"


@dataclass(slots=True)
class NormalizedRow:
    number: int
    contact: dict[str, Any]
    lead_title: str
    lead_notes: str | None
    lead_source: str | None
    lead_estimated_value: str | None
    lead_currency: str | None
    custom_data: dict[str, Any]
    company_name: str | None
    company_data: dict[str, Any]
    stage_name: str
    identity: tuple[str, str, str]  # (phone, email, whatsapp), each "" when absent


@dataclass(slots=True)
class NormalizationResult:
    rows: list[NormalizedRow] = field(default_factory=list)
    invalid: list[dict[str, Any]] = field(default_factory=list)
    duplicates_in_file: int = 0


def _clean(value: str) -> str:
    return str(value or "").strip()


def _looks_like_phone(value: str) -> bool:
    """True when a value is a dialable number rather than a handle or a link.

    The same rule WhatsApp delivery applies (:func:`chat_id_for_phone`), so a
    value that passes here is one the autopilot could actually reach.
    """
    return 8 <= len(re.sub(r"\D+", "", value)) <= 15


#: Matches ClientContactCreate's own field limits, enforced here so an oversized
#: cell is truncated once at normalization instead of failing validation at apply.
_CONTACT_FIELD_LIMITS = {
    "first_name": 120,
    "last_name": 120,
    "phone": 50,
    "email": 320,
    "whatsapp": 50,
    "telegram": 120,
    "instagram": 120,
}


def _coerce_amount(raw: str) -> str | None:
    cleaned = raw.replace(" ", "").replace(" ", "").replace(",", ".")
    cleaned = "".join(char for char in cleaned if char.isdigit() or char in ".-")
    if not cleaned:
        return None
    try:
        return str(Decimal(cleaned))
    except InvalidOperation:
        return None


def _coerce_custom_value(field: BlueprintField, raw: str) -> Any | None:
    """Coerce one raw cell to the type its declared CustomField expects.

    ``validate_custom_data`` (run when the lead is created) rejects a value whose
    Python type does not match ``field_type`` -- a bare string would fail a
    "number" or "boolean" field. Returning ``None`` here means "drop this value",
    not "store null": one unparsable cell must not fail the whole row's import.
    """
    if field.field_type == "text":
        return raw
    if field.field_type == "number":
        cleaned = _coerce_amount(raw)
        return float(cleaned) if cleaned is not None else None
    if field.field_type == "boolean":
        lowered = raw.strip().casefold()
        if lowered in {"да", "yes", "true", "1", "истина"}:
            return True
        if lowered in {"нет", "no", "false", "0", "ложь"}:
            return False
        return None
    if field.field_type in {"date", "datetime"}:
        try:
            (date.fromisoformat if field.field_type == "date" else datetime.fromisoformat)(raw)
        except ValueError:
            return None
        return raw
    options = field.config.options
    if field.field_type == "select":
        return raw if raw in options else None
    if field.field_type == "multi_select":
        values = [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
        kept = [value for value in values if value in options]
        return kept or None
    return None


def _resolve_stage_name(rule: dict[str, Any], row: dict[str, str]) -> str:
    column = str(rule.get("column") or "")
    if not column:
        return str(rule["default_stage_name"])
    raw = _clean(row.get(column, "")).casefold()
    for mapping in rule.get("value_map") or []:
        if str(mapping.get("value", "")).strip().casefold() == raw:
            return str(mapping.get("stage_name", ""))
    return str(rule["default_stage_name"])


def _normalize(parsed: ParsedCSV, plan: ImportPlan) -> NormalizationResult:
    """Apply the plan's column mapping deterministically, row by row.

    This is pure Python, not another AI call: the plan is a rule, and a rule
    applies the same way to every row.
    """
    header_targets = {
        column.header: column.maps_to for column in plan.columns if column.header in parsed.headers
    }
    custom_fields_by_key = {field.key: field for field in plan.custom_fields}
    rule = plan.stage_rule.model_dump(mode="json")
    result = NormalizationResult()
    seen_identities: set[tuple[str, str]] = set()  # (dedupe field name, value)

    for index, row in enumerate(parsed.rows, start=1):
        contact: dict[str, Any] = {}
        lead_title = ""
        lead_notes = lead_source = lead_estimated_value = lead_currency = None
        custom_data: dict[str, Any] = {}
        company_name: str | None = None
        company_data: dict[str, Any] = {}

        for header, target in header_targets.items():
            raw = _clean(row.get(header, ""))
            if not raw or target == "skip":
                continue
            if target.startswith("contact."):
                contact[target.removeprefix("contact.")] = raw
            elif target == "lead.title":
                lead_title = raw
            elif target == "lead.notes":
                lead_notes = raw
            elif target == "lead.source":
                lead_source = raw
            elif target == "lead.estimated_value":
                lead_estimated_value = _coerce_amount(raw)
            elif target == "lead.currency":
                candidate = raw.upper()[:3]
                lead_currency = candidate if len(candidate) == 3 else None
            elif target == "company.name":
                company_name = raw
            elif target.startswith("company."):
                company_data[target.removeprefix("company.")] = raw
            elif target.startswith("custom:"):
                key = target.removeprefix("custom:")
                custom_field = custom_fields_by_key.get(key)
                if custom_field is not None:
                    coerced = _coerce_custom_value(custom_field, raw)
                    if coerced is not None:
                        custom_data[key] = coerced

        # A WhatsApp number and a phone number are the same digits: a sheet with
        # one column of numbers describes both, whichever of the two the planner
        # mapped it to. Filling the other in keeps the contact reachable and
        # searchable by phone instead of half-empty on a mapping judgement call.
        # Only when the value really is a number -- a WhatsApp column may hold a
        # link or a handle, which is not a phone number.
        whatsapp, phone = contact.get("whatsapp", ""), contact.get("phone", "")
        if whatsapp and not phone and _looks_like_phone(whatsapp):
            contact["phone"] = whatsapp
        elif phone and not whatsapp and _looks_like_phone(phone):
            contact["whatsapp"] = phone

        if not contact.get("first_name"):
            contact["first_name"] = lead_title or company_name or ""
        if not lead_title:
            # The company comes first: where a sheet names both an organisation
            # and a person, the deal is with the organisation and the person is
            # who to talk to. Titling the card by the contact instead hides the
            # one thing that identifies the client, and the contact's own name is
            # already shown beside it.
            lead_title = company_name or contact.get("first_name") or ""

        profile_labels = {
            "okved": "Основной ОКЭД",
            "founded_at": "Дата основания",
            "legal_address": "Юридический адрес",
        }
        profile_notes = [
            f"{profile_labels[key]}: {value}"
            for key, value in company_data.items()
            if key in profile_labels and value
        ]
        if profile_notes:
            lead_notes = "\n".join(part for part in [lead_notes, *profile_notes] if part)

        # A column mapping is a plan, not a promise about cell length: one oversized
        # cell must not fail an otherwise-good row's insert at apply time.
        for key, limit in _CONTACT_FIELD_LIMITS.items():
            if key in contact:
                contact[key] = contact[key][:limit]
        lead_notes = lead_notes[:4000] if lead_notes else lead_notes

        identity = (contact.get("phone", ""), contact.get("email", ""), contact.get("whatsapp", ""))
        if not contact["first_name"] or not any(identity):
            # Naming which half is missing is the difference between a fixable
            # report and a bare count: "no name" points at the column mapping,
            # "no contact" points at a channel column that was never mapped.
            result.invalid.append(
                {
                    "row": index,
                    "reason": (
                        "Нет имени и контакта (телефон/email/WhatsApp)"
                        if not contact["first_name"] and not any(identity)
                        else "Нет имени клиента"
                        if not contact["first_name"]
                        else "Нет телефона, email или WhatsApp"
                    ),
                }
            )
            continue

        dedupe_field = plan.dedupe_key if plan.dedupe_key != "none" else None
        dedupe_value = contact.get(dedupe_field, "") if dedupe_field else ""
        if dedupe_field and dedupe_value:
            identity_key = (dedupe_field, dedupe_value.casefold())
            if identity_key in seen_identities:
                result.duplicates_in_file += 1
                continue
            seen_identities.add(identity_key)

        result.rows.append(
            NormalizedRow(
                number=index,
                contact=contact,
                lead_title=lead_title[:200],
                lead_notes=lead_notes,
                lead_source=lead_source,
                lead_estimated_value=lead_estimated_value,
                lead_currency=lead_currency,
                custom_data=custom_data,
                company_name=company_name,
                company_data=company_data,
                stage_name=_resolve_stage_name(rule, row),
                identity=identity,
            )
        )
    return result


async def _existing_contact_matches(
    session: AsyncSession, actor: ActorContext, rows: list[NormalizedRow]
) -> set[tuple[str, str, str]]:
    """Identities from ``rows`` that already exist as a contact in this tenant."""
    phones = [row.identity[0] for row in rows if row.identity[0]]
    emails = [row.identity[1] for row in rows if row.identity[1]]
    whats = [row.identity[2] for row in rows if row.identity[2]]
    if not (phones or emails or whats):
        return set()
    clauses = []
    if phones:
        clauses.append(Contact.phone.in_(phones))
    if emails:
        clauses.append(Contact.email.in_(emails))
    if whats:
        clauses.append(Contact.whatsapp.in_(whats))
    existing = (
        await session.execute(
            select(Contact.phone, Contact.email, Contact.whatsapp).where(
                Contact.organization_id == actor.organization_id, or_(*clauses)
            )
        )
    ).all()
    matched: set[tuple[str, str, str]] = set()
    known_phones = {value for value, _, _ in existing if value}
    known_emails = {value for _, value, _ in existing if value}
    known_whats = {value for _, _, value in existing if value}
    for row in rows:
        phone, email, whatsapp = row.identity
        if (phone and phone in known_phones) or (email and email in known_emails) or (
            whatsapp and whatsapp in known_whats
        ):
            matched.add(row.identity)
    return matched


async def _load_pipeline_with_stages(
    session: AsyncSession, actor: ActorContext, pipeline_id: UUID
) -> Pipeline | None:
    stmt = (
        select(Pipeline)
        .where(Pipeline.id == pipeline_id, Pipeline.organization_id == actor.organization_id)
        .options(selectinload(Pipeline.stages))
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def _load_default_import_pipeline(
    session: AsyncSession, actor: ActorContext
) -> Pipeline | None:
    """Use the workspace's existing funnel instead of creating one per upload."""
    stmt = (
        select(Pipeline)
        .where(Pipeline.organization_id == actor.organization_id, Pipeline.entity_type == "lead")
        .options(selectinload(Pipeline.stages))
        .order_by(Pipeline.created_at, Pipeline.id)
        .limit(1)
    )
    pipeline = (await session.execute(stmt)).scalar_one_or_none()
    return pipeline if pipeline is not None and pipeline.stages else None


def _decode_upload(data: ImportPreviewRequest) -> bytes:
    try:
        return base64.b64decode(data.csv_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "csv_base64 is not valid base64"
        ) from exc


async def create_preview(
    session: AsyncSession, actor: ActorContext, data: ImportPreviewRequest
) -> dict[str, Any]:
    actor.require("contacts.create")
    actor.require("leads.create")

    parsed = parse_upload(_decode_upload(data), data.filename)

    existing_pipeline: Pipeline | None = None
    if data.pipeline_id is not None:
        actor.require("pipelines.read")
        existing_pipeline = await _load_pipeline_with_stages(session, actor, data.pipeline_id)
        if existing_pipeline is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Pipeline not found")
        if not existing_pipeline.stages:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "The target pipeline has no stages"
            )
    else:
        existing_pipeline = await _load_default_import_pipeline(session, actor)
    target_pipeline_id = data.pipeline_id or (existing_pipeline.id if existing_pipeline else None)

    plan, provider, warning = await build_import_plan(
        headers=parsed.headers,
        rows=parsed.rows,
        pipeline_id=target_pipeline_id,
        existing_pipeline=(
            {
                **serialize(existing_pipeline),
                "stages": [serialize(stage) for stage in existing_pipeline.stages],
            }
            if existing_pipeline
            else None
        ),
        business_context=data.business_context,
    )

    normalized = _normalize(parsed, plan)
    duplicate_identities = await _existing_contact_matches(session, actor, normalized.rows)
    fresh_rows = [row for row in normalized.rows if row.identity not in duplicate_identities]

    stage_names = (
        {stage.name for stage in existing_pipeline.stages}
        if existing_pipeline
        else {stage.name for stage in plan.stages}
    )
    unresolved_stage_rows = sum(1 for row in fresh_rows if row.stage_name not in stage_names)

    warnings: list[str] = []
    if warning:
        warnings.append(warning)
    if normalized.invalid:
        # A bare count leaves the owner with a file they can see is full and no
        # way to tell what the import disagreed with. Report the actual reasons,
        # and which columns were read, so the mapping is checkable at a glance.
        reasons = Counter(str(row["reason"]) for row in normalized.invalid)
        detail = ", ".join(f"{reason} — {count}" for reason, count in reasons.most_common())
        mapped = ", ".join(
            f"{column.header} → {column.maps_to}"
            for column in plan.columns
            if column.maps_to != "skip"
        )
        warnings.append(
            f"Пропущено строк: {len(normalized.invalid)} ({detail}). "
            f"Как разобраны колонки: {mapped or 'ни одна колонка не размечена'}"
        )
    if normalized.duplicates_in_file:
        warnings.append(f"{normalized.duplicates_in_file} rows were duplicates within the file")
    if duplicate_identities:
        warnings.append(
            f"{len(duplicate_identities)} rows match an existing contact and will be skipped"
        )
    if unresolved_stage_rows:
        warnings.append(
            f"{unresolved_stage_rows} rows did not match a proposed stage name and will use "
            "the first stage instead"
        )
    if not fresh_rows:
        warnings.append("Nothing new to import: every row was invalid or already a contact")

    arguments = {
        "pipeline_id": str(target_pipeline_id) if target_pipeline_id else None,
        "plan": plan.model_dump(mode="json"),
        "rows": [
            {
                "number": row.number,
                "contact": row.contact,
                "lead_title": row.lead_title,
                "lead_notes": row.lead_notes,
                "lead_source": row.lead_source,
                "lead_estimated_value": row.lead_estimated_value,
                "lead_currency": row.lead_currency,
                "custom_data": row.custom_data,
                "company_name": row.company_name,
                "company_data": row.company_data,
                "stage_name": row.stage_name,
            }
            for row in fresh_rows
        ],
    }
    counts = {
        "rows_total": len(parsed.rows),
        "to_import": len(fresh_rows),
        "invalid": len(normalized.invalid),
        "duplicates_in_file": normalized.duplicates_in_file,
        "duplicates_in_crm": len(duplicate_identities),
    }
    summary = {
        "action": TOOL_KEY,
        "operation": "bulk",
        "provider": provider,
        "counts": counts,
        "pipeline": (
            {"mode": "existing", "id": str(target_pipeline_id), "name": existing_pipeline.name}
            if existing_pipeline
            else {"mode": "new", "name": plan.pipeline_name}
        ),
        "stages": [
            {"name": s.name, "type": s.type, "goal": s.ai.goal}
            for s in plan.stages
        ] if not existing_pipeline else [],
        "custom_fields": [
            {"key": f.key, "name": f.name, "field_type": f.field_type} for f in plan.custom_fields
        ],
        "column_mapping": [{"header": c.header, "maps_to": c.maps_to} for c in plan.columns],
        "sample": [
            {
                "title": row.lead_title,
                "phone": row.contact.get("phone"),
                "email": row.contact.get("email"),
                "stage": row.stage_name,
            }
            for row in fresh_rows[:8]
        ],
        "notes": plan.notes,
    }

    pending = await create_pending_action(
        session,
        actor,
        TOOL_KEY,
        arguments,
        RiskLevel.BULK,
        f"Import {len(fresh_rows)} clients from {data.filename or 'a CSV file'}",
        plan=PreviewPlan(summary=summary, affected_count=len(fresh_rows), warnings=warnings),
    )
    return {
        "status": "confirmation_required",
        "pending_action_id": str(pending.id),
        "expected_version": pending.version,
        "expires_at": pending.expires_at.isoformat(),
        "provider": provider,
        "counts": counts,
        "warnings": warnings,
        "preview": summary,
    }


async def _resolve_or_create_pipeline(
    session: AsyncSession, actor: ActorContext, pipeline_id: UUID | None, plan: ImportPlan
) -> tuple[Pipeline, dict[str, PipelineStage]]:
    if pipeline_id is not None:
        pipeline = await _load_pipeline_with_stages(session, actor, pipeline_id)
        if pipeline is None or not pipeline.stages:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "The target pipeline changed or no longer exists"
            )
        return pipeline, {stage.name: stage for stage in pipeline.stages}

    pipeline = Pipeline(
        organization_id=actor.organization_id,
        name=plan.pipeline_name,
        entity_type="lead",
        settings={},
    )
    session.add(pipeline)
    await session.flush()
    stages: list[PipelineStage] = []
    for position, draft in enumerate(plan.stages):
        stage = PipelineStage(
            organization_id=actor.organization_id,
            pipeline_id=pipeline.id,
            name=draft.name,
            position=position,
            probability=draft.probability,
            type=draft.type,
            settings={SETTINGS_KEY: draft.ai.to_settings()},
        )
        session.add(stage)
        stages.append(stage)
    await session.flush()
    session.add_all(default_fsm_transitions(actor, pipeline.id, stages))
    return pipeline, {stage.name: stage for stage in stages}


async def _resolve_companies(
    session: AsyncSession, actor: ActorContext, profiles: dict[str, dict[str, Any]]
) -> tuple[dict[str, Company], int]:
    """Find-or-create by exact (casefolded) name. Returns the map and how many were new."""
    if not profiles:
        return {}, 0
    names = set(profiles)
    existing = list(
        (
            await session.execute(
                select(Company).where(
                    Company.organization_id == actor.organization_id, Company.name.in_(names)
                )
            )
        ).scalars()
    )
    by_name = {company.name.casefold(): company for company in existing}
    created = 0
    for name in names:
        if name.casefold() not in by_name:
            company = Company(
                organization_id=actor.organization_id,
                name=name,
                custom_data=profiles.get(name, {}),
            )
            session.add(company)
            by_name[name.casefold()] = company
            created += 1
        else:
            company = by_name[name.casefold()]
            company.custom_data = {**(company.custom_data or {}), **profiles.get(name, {})}
    await session.flush()
    return by_name, created


async def apply_preview(
    session: AsyncSession, actor: ActorContext, action_id: UUID, expected_version: int | None = None
) -> dict[str, Any]:
    action = await get_pending_action(session, actor, action_id)
    if action.tool_key != TOOL_KEY:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not a CSV import action")
    arguments = action.command["arguments"]
    plan = ImportPlan.model_validate(arguments["plan"])
    pipeline_id = UUID(arguments["pipeline_id"]) if arguments["pipeline_id"] else None
    rows: list[dict[str, Any]] = arguments["rows"]

    actor.require("contacts.create")
    actor.require("leads.create")

    claimed = await claim_pending_action(session, actor, action_id, expected_version)
    claimed_id = claimed.id
    try:
        result = await _apply_rows(session, actor, plan, pipeline_id, rows)
    except Exception as exc:
        await session.rollback()
        await fail_pending_action(session, claimed_id, str(exc))
        raise
    await finish_pending_action(session, actor, claimed, result)
    return result


async def _apply_rows(
    session: AsyncSession,
    actor: ActorContext,
    plan: ImportPlan,
    pipeline_id: UUID | None,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    pipeline, stages_by_name = await _resolve_or_create_pipeline(session, actor, pipeline_id, plan)
    default_stage = next(iter(stages_by_name.values()))

    for item in plan.custom_fields:
        session.add(
            CustomField(
                organization_id=actor.organization_id,
                key=item.key,
                name=item.name,
                entity_type="lead",
                field_type=item.field_type,
                required=False,
                config=item.config.model_dump(),
                active=True,
            )
        )
    if plan.custom_fields:
        await session.flush()

    company_profiles: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row.get("company_name") or "").strip()
        if name:
            company_profiles[name] = {**company_profiles.get(name, {}), **(row.get("company_data") or {})}
    companies_by_name, created_companies = await _resolve_companies(session, actor, company_profiles)

    created_leads = 0
    created_contacts = 0
    imported_entries: list[tuple[Lead, PipelineStage]] = []
    for row in rows:
        stage = stages_by_name.get(row["stage_name"], default_stage)
        company = companies_by_name.get((row.get("company_name") or "").casefold())

        contact_payload = ClientContactCreate.model_validate(
            {
                "first_name": row["contact"]["first_name"],
                "last_name": row["contact"].get("last_name"),
                "phone": row["contact"].get("phone"),
                "email": row["contact"].get("email") or None,
                "whatsapp": row["contact"].get("whatsapp"),
                "telegram": row["contact"].get("telegram"),
                "instagram": row["contact"].get("instagram"),
            }
        )
        contact = Contact(
            organization_id=actor.organization_id,
            # `company_id` is excluded rather than left to the payload: the importer
            # resolves the organisation from the sheet's own company column, and that
            # answer is the authoritative one for this row.
            **contact_payload.model_dump(exclude={"company_id"}),
            company_id=company.id if company else None,
            responsible_membership_id=None,
            custom_data={},
        )
        session.add(contact)
        await session.flush()
        created_contacts += 1
        add_audit(
            session,
            actor,
            action="contact.create",
            entity_type="contact",
            entity_id=contact.id,
            old_values=None,
            new_values=contact_payload.model_dump(mode="json"),
            reason="Created by CSV import",
            source="USER",
        )
        emit(
            session,
            actor,
            event_type="contact.created",
            aggregate_type="contact",
            aggregate_id=contact.id,
            payload={
                "entity_type": "contact",
                "id": str(contact.id),
                "first_name": contact.first_name,
                "phone": contact.phone,
                "email": contact.email,
            },
            source="USER",
        )

        estimated_value = (
            Decimal(row["lead_estimated_value"]) if row.get("lead_estimated_value") else None
        )
        lead_data = LeadCreate(
            title=row["lead_title"] or contact.first_name,
            pipeline_id=pipeline.id,
            stage_id=stage.id,
            contact_id=contact.id,
            company_id=company.id if company else None,
            source=row.get("lead_source") or "csv_import",
            estimated_value=estimated_value,
            currency=row.get("lead_currency"),
            notes=row.get("lead_notes"),
            custom_data=row.get("custom_data") or {},
        )
        lead = await create_lead_in_transaction(session, actor, lead_data, "USER")
        imported_entries.append((lead, stage))
        created_leads += 1

    organization = await session.get(Organization, actor.organization_id)
    if organization is not None and imported_entries:
        await touch_schedule.schedule_import_queue(
            session,
            imported_entries,
            settings=read_autopilot_settings(organization.settings),
            timezone_name=organization.timezone,
        )

    counts = {
        "pipelines_created": 0 if pipeline_id else 1,
        "stages_created": 0 if pipeline_id else len(plan.stages),
        "custom_fields_created": len(plan.custom_fields),
        "companies_created": created_companies,
        "contacts_created": created_contacts,
        "leads_created": created_leads,
    }
    session.add(
        AuditLog(
            organization_id=actor.organization_id,
            user_id=actor.user_id,
            source="USER",
            action="csv_import.apply",
            entity_type="pipeline",
            entity_id=pipeline.id,
            old_values=None,
            new_values={"counts": counts},
            reason="Confirmed spreadsheet import",
        )
    )
    await session.flush()
    # Deliberately no commit here: `apply_preview`'s caller commits exactly once,
    # inside `finish_pending_action`, the same way `onboarding.apply_preview` does.
    return {
        "status": "success",
        "pipeline_id": str(pipeline.id),
        "counts": counts,
    }
