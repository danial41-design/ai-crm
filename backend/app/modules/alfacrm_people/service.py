from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import ExternalImportRecord, Organization
from app.modules.alfacrm_people.schemas import AlfaCustomerOut, AlfaLeadOut
from app.modules.organizations.schemas import read_workspace_profile

PROVIDER = "alfacrm"


def _source(row: ExternalImportRecord) -> dict[str, Any]:
    data = row.data if isinstance(row.data, dict) else {}
    source = data.get("source")
    return source if isinstance(source, dict) else {}


def _text(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _id(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("id")
    return _text(value)


def _ids(value: Any) -> list[str]:
    values = value if isinstance(value, list) else ([] if value is None else [value])
    result: list[str] = []
    for item in values:
        item_id = _id(item)
        if item_id and item_id not in result:
            result.append(item_id)
    return result


def _strings(value: Any, *keys: str) -> list[str]:
    values = value if isinstance(value, list) else ([] if value is None else [value])
    result: list[str] = []
    for item in values:
        if isinstance(item, dict):
            raw = next((item.get(key) for key in keys if item.get(key)), None)
        else:
            raw = item
        text = _text(raw)
        if text and text not in result:
            result.append(text)
    return result


def _integer(value: Any) -> int | None:
    try:
        return int(value) if value is not None and str(value).strip() else None
    except (TypeError, ValueError):
        return None


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value is not None and str(value).strip() else None
    except (InvalidOperation, ValueError):
        return None


def _is_student(source: dict[str, Any]) -> bool:
    value = source.get("is_study")
    return value is True or str(value).strip() == "1"


async def _require_alfa_profile(session: AsyncSession, actor: ActorContext) -> None:
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    if read_workspace_profile(organization.settings) != "ALFA":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Отдельный контур AlfaCRM доступен только организации в режиме AlfaCRM",
        )


async def _rows(session: AsyncSession, actor: ActorContext) -> list[ExternalImportRecord]:
    rows = list(
        (
            await session.execute(
                select(ExternalImportRecord)
                .where(
                    ExternalImportRecord.organization_id == actor.organization_id,
                    ExternalImportRecord.provider == PROVIDER,
                    ExternalImportRecord.entity_type == "customer",
                )
                .order_by(
                    ExternalImportRecord.branch_external_id,
                    ExternalImportRecord.external_id,
                )
            )
        ).scalars()
    )
    return [row for row in rows if actor.allows_branch(row.branch_external_id)]


async def _dictionary(
    session: AsyncSession, actor: ActorContext
) -> dict[tuple[str, str, str], str]:
    kinds = {
        "branch",
        "teacher",
        "group",
        "study-status",
        "lead-status",
        "lead-source",
        "pipeline",
        "customer-reject",
        "lead-reject",
        "user",
    }
    records = (
        await session.execute(
            select(ExternalImportRecord).where(
                ExternalImportRecord.organization_id == actor.organization_id,
                ExternalImportRecord.provider == PROVIDER,
                ExternalImportRecord.entity_type.in_(kinds),
            )
        )
    ).scalars()
    result: dict[tuple[str, str, str], str] = {}
    for record in records:
        source = _source(record)
        name = _text(source.get("name") or source.get("fio") or source.get("title"))
        if name:
            result[(record.branch_external_id, record.entity_type, record.external_id)] = name
    return result


def _name(
    dictionary: dict[tuple[str, str, str], str], branch: str, kind: str, item_id: str | None
) -> str | None:
    if item_id is None:
        return None
    return dictionary.get((branch, kind, item_id))


def _names(
    dictionary: dict[tuple[str, str, str], str], branch: str, kind: str, ids: list[str]
) -> list[str]:
    return [dictionary.get((branch, kind, item_id), f"#{item_id}") for item_id in ids]


def _common(
    row: ExternalImportRecord,
    source: dict[str, Any],
    dictionary: dict[tuple[str, str, str], str],
) -> dict[str, Any]:
    branch = row.branch_external_id
    assigned_id = _id(source.get("assigned_id"))
    return {
        "id": str(row.id),
        "external_id": row.external_id,
        "branch_id": branch,
        "branch_name": _name(dictionary, branch, "branch", branch) or f"Филиал {branch}",
        "name": _text(source.get("name") or source.get("fio"))
        or f"Карточка AlfaCRM #{row.external_id}",
        "phones": _strings(source.get("phone"), "phone", "value"),
        "emails": _strings(source.get("email"), "email", "value"),
        "addresses": _strings(source.get("addr"), "address", "value"),
        "websites": _strings(source.get("web"), "url", "value"),
        "date_of_birth": _text(source.get("dob")),
        "gender": _text(source.get("gender")),
        "note": _text(source.get("note")),
        "assigned_id": assigned_id,
        "assigned_name": _name(dictionary, branch, "user", assigned_id),
        "created_at": _text(source.get("created_at")),
        "updated_at": _text(source.get("updated_at")),
    }


def _matches(item: BaseModel, query: str | None) -> bool:
    if not query:
        return True
    needle = query.casefold().strip()
    if not needle:
        return True
    return needle in " ".join(str(value) for value in item.model_dump().values()).casefold()


async def list_customers(
    session: AsyncSession,
    actor: ActorContext,
    *,
    branch_id: str | None = None,
    query: str | None = None,
) -> list[AlfaCustomerOut]:
    actor.require("contacts.read")
    actor.require_section("clients")
    await _require_alfa_profile(session, actor)
    dictionary = await _dictionary(session, actor)
    result: list[AlfaCustomerOut] = []
    for row in await _rows(session, actor):
        if branch_id and row.branch_external_id != branch_id:
            continue
        source = _source(row)
        if not _is_student(source):
            continue
        branch = row.branch_external_id
        group_ids = _ids(source.get("groups"))
        teacher_ids = _ids(source.get("teacher_ids"))
        study_status_id = _id(source.get("study_status_id"))
        reject_id = _id(source.get("customer_reject_id"))
        item = AlfaCustomerOut(
            **_common(row, source, dictionary),
            study_status_id=study_status_id,
            study_status_name=_name(dictionary, branch, "study-status", study_status_id),
            group_ids=group_ids,
            group_names=_names(dictionary, branch, "group", group_ids),
            teacher_ids=teacher_ids,
            teacher_names=_names(dictionary, branch, "teacher", teacher_ids),
            balance=_decimal(source.get("balance")),
            paid_lesson_count=_integer(source.get("paid_lesson_count")),
            last_attend_date=_text(source.get("last_attend_date")),
            next_lesson_date=_text(source.get("next_lesson_date")),
            paid_till=_text(source.get("paid_till")),
            reject_id=reject_id,
            reject_name=_name(dictionary, branch, "customer-reject", reject_id),
        )
        if _matches(item, query):
            result.append(item)
    return result


async def list_leads(
    session: AsyncSession,
    actor: ActorContext,
    *,
    branch_id: str | None = None,
    query: str | None = None,
) -> list[AlfaLeadOut]:
    actor.require("leads.read")
    actor.require_section("leads")
    await _require_alfa_profile(session, actor)
    dictionary = await _dictionary(session, actor)
    result: list[AlfaLeadOut] = []
    for row in await _rows(session, actor):
        if branch_id and row.branch_external_id != branch_id:
            continue
        source = _source(row)
        if _is_student(source):
            continue
        branch = row.branch_external_id
        lead_status_ids = _ids(source.get("lead_status_ids"))
        if not lead_status_ids:
            lead_status_ids = _ids(source.get("lead_status_id"))
        lead_source_id = _id(source.get("lead_source_id"))
        pipeline_id = _id(source.get("pipeline_id"))
        reject_id = _id(source.get("lead_reject_id"))
        item = AlfaLeadOut(
            **_common(row, source, dictionary),
            lead_status_ids=lead_status_ids,
            lead_status_names=_names(dictionary, branch, "lead-status", lead_status_ids),
            lead_source_id=lead_source_id,
            lead_source_name=_name(dictionary, branch, "lead-source", lead_source_id),
            pipeline_id=pipeline_id,
            pipeline_name=_name(dictionary, branch, "pipeline", pipeline_id),
            reject_id=reject_id,
            reject_name=_name(dictionary, branch, "lead-reject", reject_id),
        )
        if _matches(item, query):
            result.append(item)
    return result
