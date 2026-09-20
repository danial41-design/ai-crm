from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import ExternalImportRecord
from app.modules.education.schemas import EducationResourceCreate, EducationResourceUpdate
from app.shared.actor import branch_clause
from app.shared.audit import add_audit

PROVIDER = "alfacrm"


def _source(row: ExternalImportRecord) -> dict[str, Any]:
    payload = row.data if isinstance(row.data, dict) else {}
    source = payload.get("source")
    base = dict(source) if isinstance(source, dict) else {}
    local = payload.get("_local")
    if isinstance(local, dict):
        overrides = local.get("overrides")
        if isinstance(overrides, dict):
            if local.get("replace"):
                base = dict(overrides)
            else:
                base.update(overrides)
    return base


def _is_deleted(row: ExternalImportRecord) -> bool:
    payload = row.data if isinstance(row.data, dict) else {}
    local = payload.get("_local")
    return bool(isinstance(local, dict) and local.get("deleted"))


def _text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("value") or value.get("phone") or value.get("name") or "")
    if isinstance(value, list):
        return next((_text(item) for item in value if _text(item)), "")
    return str(value or "").strip()


def _name(source: dict[str, Any], fallback: str = "") -> str:
    return _text(
        source.get("name")
        or source.get("fio")
        or source.get("full_name")
        or source.get("title")
        or fallback
    )


def _phone(source: dict[str, Any]) -> str:
    return _text(source.get("phone") or source.get("phones") or source.get("mobile"))


def _identifier(source: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = source.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


async def _relation_maps(
    session: AsyncSession,
    actor: ActorContext,
    rows: list[ExternalImportRecord],
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[tuple[str, str], str], dict[str, str]]:
    customer_ids: set[str] = set()
    user_ids: set[str] = set()
    teacher_ids: set[str] = set()
    for row in rows:
        source = _source(row)
        related_id = _identifier(source, "customer_id", "related_id", "receiver_id")
        related_class = str(source.get("class") or "Customer").casefold()
        if related_id and related_class in {"customer", "client", "lead"}:
            customer_ids.add(related_id)
        user_id = _identifier(source, "user_id", "responsible_id", "manager_id")
        if user_id:
            user_ids.add(user_id)
        teacher_id = _identifier(source, "teacher_id")
        if teacher_id:
            teacher_ids.add(teacher_id)

    clauses = []
    if customer_ids:
        clauses.append(
            (ExternalImportRecord.entity_type == "customer")
            & ExternalImportRecord.external_id.in_(customer_ids)
        )
    if user_ids:
        clauses.append(
            (ExternalImportRecord.entity_type == "user")
            & ExternalImportRecord.external_id.in_(user_ids)
        )
    if teacher_ids:
        clauses.append(
            (ExternalImportRecord.entity_type == "teacher")
            & ExternalImportRecord.external_id.in_(teacher_ids)
        )
    relation_rows: list[ExternalImportRecord] = []
    if clauses:
        from sqlalchemy import or_

        relation_rows = list(
            (
                await session.execute(
                    select(ExternalImportRecord).where(
                        ExternalImportRecord.organization_id == actor.organization_id,
                        ExternalImportRecord.provider == PROVIDER,
                        or_(*clauses),
                    )
                )
            ).scalars()
        )
    people: dict[tuple[str, str], dict[str, Any]] = {}
    employees: dict[tuple[str, str], str] = {}
    for relation in relation_rows:
        source = _source(relation)
        key = (relation.branch_external_id, relation.external_id)
        if relation.entity_type == "customer":
            people[key] = {
                "name": _name(source, f"Клиент #{relation.external_id}"),
                "phone": _phone(source),
            }
        elif relation.entity_type == "user":
            employees[key] = _name(source, f"Сотрудник #{relation.external_id}")
        else:
            employees.setdefault(key, _name(source, f"Сотрудник #{relation.external_id}"))

    branch_rows = list(
        (
            await session.execute(
                select(ExternalImportRecord).where(
                    ExternalImportRecord.organization_id == actor.organization_id,
                    ExternalImportRecord.provider == PROVIDER,
                    ExternalImportRecord.entity_type == "branch",
                    branch_clause(actor, ExternalImportRecord.branch_external_id),
                )
            )
        ).scalars()
    )
    branches = {
        row.external_id: _name(_source(row), f"Филиал #{row.external_id}")
        for row in branch_rows
    }
    return people, employees, branches


def _display_row(
    row: ExternalImportRecord,
    source: dict[str, Any],
    people: dict[tuple[str, str], dict[str, Any]],
    employees: dict[tuple[str, str], str],
    branches: dict[str, str],
) -> dict[str, Any]:
    branch = row.branch_external_id
    related_id = _identifier(source, "customer_id", "related_id", "receiver_id")
    person = people.get((branch, related_id), {})
    employee_id = _identifier(source, "user_id", "responsible_id", "manager_id", "teacher_id")
    return {
        "date": _identifier(source, "added", "date", "created_at", "time", "sent_at"),
        "name": _name(source) or str(person.get("name") or ""),
        "phone": _phone(source) or str(person.get("phone") or ""),
        "comment": _text(
            source.get("comment")
            or source.get("text")
            or source.get("message")
            or source.get("body")
            or source.get("subject")
            or source.get("result")
        ),
        "user": employees.get((branch, employee_id), employee_id),
        "branch": branches.get(branch, branch),
        "related_id": related_id,
        "user_id": employee_id,
    }


async def list_resources(
    session: AsyncSession,
    actor: ActorContext,
    entity_type: str,
    *,
    branch_id: str | None = None,
    query: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    actor.require("integrations.read")
    statement = select(ExternalImportRecord).where(
        ExternalImportRecord.organization_id == actor.organization_id,
        ExternalImportRecord.provider == PROVIDER,
        ExternalImportRecord.entity_type == entity_type,
        # The member's own branches, AND-ed with whatever branch they asked for.
        branch_clause(actor, ExternalImportRecord.branch_external_id),
    )
    if branch_id:
        statement = statement.where(ExternalImportRecord.branch_external_id == branch_id)
    rows = (
        await session.execute(
            statement.order_by(ExternalImportRecord.updated_at.desc()).limit(limit)
        )
    ).scalars()
    needle = query.strip().casefold()
    visible_rows = [row for row in rows if not _is_deleted(row)]
    people, employees, branches = await _relation_maps(session, actor, visible_rows)
    result = []
    for row in visible_rows:
        source = _source(row)
        display = _display_row(row, source, people, employees, branches)
        if needle and needle not in f"{source} {display}".casefold():
            continue
        result.append(
            {
                "id": str(row.id),
                "external_id": row.external_id,
                "branch_external_id": row.branch_external_id,
                "entity_type": row.entity_type,
                "data": source,
                "display": display,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
        )
    return result


async def _owned_record(
    session: AsyncSession,
    actor: ActorContext,
    entity_type: str,
    record_id: UUID,
) -> ExternalImportRecord:
    row = await session.scalar(
        select(ExternalImportRecord).where(
            ExternalImportRecord.id == record_id,
            ExternalImportRecord.organization_id == actor.organization_id,
            ExternalImportRecord.provider == PROVIDER,
            ExternalImportRecord.entity_type == entity_type,
            branch_clause(actor, ExternalImportRecord.branch_external_id),
        )
    )
    if row is None or _is_deleted(row):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Запись не найдена")
    return row


def _serialized(row: ExternalImportRecord) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "external_id": row.external_id,
        "branch_external_id": row.branch_external_id,
        "entity_type": row.entity_type,
        "data": _source(row),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def create_resource(
    session: AsyncSession,
    actor: ActorContext,
    entity_type: str,
    data: EducationResourceCreate,
) -> dict[str, Any]:
    actor.require("integrations.create")
    if not actor.allows_branch(data.branch_external_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Филиал недоступен")
    external_id = f"local_{uuid4().hex}"
    source = {**data.data, "id": data.data.get("id") or external_id}
    row = ExternalImportRecord(
        organization_id=actor.organization_id,
        provider=PROVIDER,
        entity_type=entity_type,
        branch_external_id=data.branch_external_id,
        external_id=external_id,
        data={"source": source, "_iflow": {}, "_local": {"created": True}},
    )
    session.add(row)
    await session.flush()
    add_audit(
        session,
        actor,
        action="alfacrm.resource_create",
        entity_type=entity_type,
        entity_id=row.id,
        old_values=None,
        new_values={"branch": data.branch_external_id, "data": source},
        reason="Добавлено пользователем в IFlowCRM",
    )
    await session.commit()
    await session.refresh(row)
    return _serialized(row)


async def update_resource(
    session: AsyncSession,
    actor: ActorContext,
    entity_type: str,
    record_id: UUID,
    data: EducationResourceUpdate,
) -> dict[str, Any]:
    actor.require("integrations.create")
    row = await _owned_record(session, actor, entity_type, record_id)
    old_source = _source(row)
    payload = dict(row.data or {})
    local = dict(payload.get("_local") or {})
    local["overrides"] = data.data
    local["replace"] = True
    local.pop("deleted", None)
    row.data = {**payload, "_local": local}
    add_audit(
        session,
        actor,
        action="alfacrm.resource_update",
        entity_type=entity_type,
        entity_id=row.id,
        old_values=old_source,
        new_values=data.data,
        reason="Изменено пользователем в IFlowCRM",
    )
    await session.commit()
    await session.refresh(row)
    return _serialized(row)


async def delete_resource(
    session: AsyncSession,
    actor: ActorContext,
    entity_type: str,
    record_id: UUID,
) -> None:
    actor.require("integrations.delete")
    row = await _owned_record(session, actor, entity_type, record_id)
    source = _source(row)
    payload = dict(row.data or {})
    local = dict(payload.get("_local") or {})
    if local.get("created"):
        await session.delete(row)
    else:
        local["deleted"] = True
        row.data = {**payload, "_local": local}
    add_audit(
        session,
        actor,
        action="alfacrm.resource_delete",
        entity_type=entity_type,
        entity_id=row.id,
        old_values=source,
        new_values=None,
        reason="Удалено пользователем в IFlowCRM",
    )
    await session.commit()


async def resource_summary(session: AsyncSession, actor: ActorContext) -> dict[str, int]:
    actor.require("integrations.read")
    rows = await session.execute(
        select(ExternalImportRecord.entity_type, func.count(ExternalImportRecord.id))
        .where(
            ExternalImportRecord.organization_id == actor.organization_id,
            ExternalImportRecord.provider == PROVIDER,
            # Counts a narrowed member can reconcile with the lists they can open.
            branch_clause(actor, ExternalImportRecord.branch_external_id),
        )
        .group_by(ExternalImportRecord.entity_type)
    )
    return {kind: int(count) for kind, count in rows}
