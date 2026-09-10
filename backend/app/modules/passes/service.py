from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import ExternalImportRecord
from app.modules.passes.models import PassRecord
from app.modules.passes.schemas import PassAdjustment, PassRecordPatch, PassRecordWrite
from app.shared.audit import add_audit

ALFA_KIND = {"customer-tariff": "SUBSCRIPTION", "tariff": "TARIFF"}


def _date(value: Any) -> date | None:
    raw = str(value or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _money(value: Any) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _from_alfa(kind: str, branch: str, external_id: str, source: dict[str, Any]) -> dict[str, Any]:
    customer = str(source.get("customer_name") or source.get("customer_id") or "")
    tariff = str(source.get("tariff_name") or source.get("tariff_id") or "")
    name = str(source.get("name") or source.get("title") or (f"Абонемент {tariff}" if kind == "SUBSCRIPTION" else f"Тариф #{external_id}"))
    paid_count = int(source.get("paid_count") or source.get("paid_lesson_count") or 0)
    lesson_limit = source.get("lesson_count") or source.get("lessons_count") or source.get("count")
    try:
        lesson_limit = int(lesson_limit) if lesson_limit is not None else None
    except (TypeError, ValueError):
        lesson_limit = None
    return {
        "kind": kind, "source": "ALFACRM", "external_id": external_id,
        "branch_external_id": branch or None, "name": name[:240],
        "customer_external_id": str(source.get("customer_id") or "") or None,
        "customer_name": customer[:240] or None,
        "tariff_external_id": str(source.get("tariff_id") or "") or None,
        "start_date": _date(source.get("b_date") or source.get("date_from")),
        "end_date": _date(source.get("e_date") or source.get("paid_till") or source.get("date_to")),
        "price": _money(source.get("price") or source.get("cost") or source.get("sum")),
        "lesson_limit": lesson_limit, "lessons_used": paid_count,
        "balance": _money(source.get("balance")),
        "status": "ACTIVE" if not source.get("is_deleted") else "ARCHIVED",
        "note": str(source.get("note") or "") or None, "payload": source,
    }


async def project_alfacrm_record(session: AsyncSession, organization_id: UUID, entity_type: str, branch_external_id: str, external_id: str, source: dict[str, Any]) -> bool:
    kind = ALFA_KIND.get(entity_type)
    if kind is None:
        return False
    record = await session.scalar(select(PassRecord).where(PassRecord.organization_id == organization_id, PassRecord.source == "ALFACRM", PassRecord.kind == kind, PassRecord.branch_external_id == (branch_external_id or None), PassRecord.external_id == external_id))
    values = _from_alfa(kind, branch_external_id, external_id, source)
    if record is None:
        session.add(PassRecord(organization_id=organization_id, **values))
        return True
    if record.updated_at == record.created_at:
        for key, value in values.items():
            setattr(record, key, value)
    return False


async def backfill_alfacrm_passes(session: AsyncSession, organization_id: UUID) -> int:
    rows = (await session.execute(select(ExternalImportRecord).where(ExternalImportRecord.organization_id == organization_id, ExternalImportRecord.provider == "alfacrm", ExternalImportRecord.entity_type.in_(tuple(ALFA_KIND))))).scalars()
    created = 0
    for row in rows:
        source = (row.data or {}).get("source", {})
        if isinstance(source, dict) and await project_alfacrm_record(session, organization_id, row.entity_type, row.branch_external_id, row.external_id, source):
            created += 1
    return created


def serialize(record: PassRecord) -> dict[str, Any]:
    return {"id": str(record.id), "kind": record.kind, "source": record.source, "external_id": record.external_id, "branch_external_id": record.branch_external_id, "name": record.name, "customer_external_id": record.customer_external_id, "customer_name": record.customer_name, "tariff_external_id": record.tariff_external_id, "start_date": record.start_date.isoformat() if record.start_date else None, "end_date": record.end_date.isoformat() if record.end_date else None, "price": str(record.price) if record.price is not None else None, "lesson_limit": record.lesson_limit, "lessons_used": record.lessons_used, "balance": str(record.balance) if record.balance is not None else None, "status": record.status, "note": record.note, "payload": record.payload or {}}


async def list_records(session: AsyncSession, actor: ActorContext, *, kind: str, branch_id: str | None, query: str, page: int, page_size: int) -> dict[str, Any]:
    actor.require("passes.read")
    statement: Select[Any] = select(PassRecord).where(PassRecord.organization_id == actor.organization_id, PassRecord.kind == kind)
    if branch_id:
        statement = statement.where(PassRecord.branch_external_id == branch_id)
    if query.strip():
        needle = f"%{query.strip()}%"
        statement = statement.where(or_(PassRecord.name.ilike(needle), PassRecord.customer_name.ilike(needle), PassRecord.note.ilike(needle)))
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = (await session.execute(statement.order_by(PassRecord.end_date.asc().nullslast(), PassRecord.created_at.desc()).offset((max(1, page)-1)*max(1, min(page_size, 100))).limit(max(1, min(page_size, 100))))).scalars()
    return {"items": [serialize(row) for row in rows], "total": total, "page": max(1, page), "page_size": max(1, min(page_size, 100))}


async def summary(session: AsyncSession, actor: ActorContext, branch_id: str | None) -> dict[str, int]:
    actor.require("passes.read")
    statement = select(PassRecord).where(PassRecord.organization_id == actor.organization_id, PassRecord.kind == "SUBSCRIPTION")
    if branch_id:
        statement = statement.where(PassRecord.branch_external_id == branch_id)
    rows = (await session.execute(statement)).scalars().all()
    today = date.today()
    return {"active": sum(row.status == "ACTIVE" and (row.end_date is None or row.end_date >= today) for row in rows), "expiring": sum(row.status == "ACTIVE" and row.end_date is not None and 0 <= (row.end_date - today).days <= 7 for row in rows), "expired": sum(row.end_date is not None and row.end_date < today for row in rows), "total": len(rows)}


async def create_record(session: AsyncSession, actor: ActorContext, data: PassRecordWrite) -> dict[str, Any]:
    actor.require("passes.create")
    record = PassRecord(organization_id=actor.organization_id, source="IFLOW", **data.model_dump())
    session.add(record); await session.flush()
    add_audit(session, actor, "passes.create", "pass_record", record.id, None, serialize(record), "Created pass record")
    await session.commit(); await session.refresh(record)
    return serialize(record)


async def update_record(session: AsyncSession, actor: ActorContext, record_id: UUID, data: PassRecordPatch) -> dict[str, Any]:
    actor.require("passes.update")
    record = await session.scalar(select(PassRecord).where(PassRecord.id == record_id, PassRecord.organization_id == actor.organization_id))
    if record is None: raise HTTPException(status.HTTP_404_NOT_FOUND, "Абонемент не найден")
    before = serialize(record)
    for key, value in data.model_dump(exclude_unset=True).items(): setattr(record, key, value)
    add_audit(session, actor, "passes.update", "pass_record", record.id, before, data.model_dump(mode="json", exclude_unset=True), "Updated pass record")
    await session.commit(); await session.refresh(record)
    return serialize(record)


async def adjust_record(session: AsyncSession, actor: ActorContext, record_id: UUID, data: PassAdjustment) -> dict[str, Any]:
    actor.require("passes.update")
    record = await session.scalar(select(PassRecord).where(PassRecord.id == record_id, PassRecord.organization_id == actor.organization_id, PassRecord.kind == "SUBSCRIPTION"))
    if record is None: raise HTTPException(status.HTTP_404_NOT_FOUND, "Абонемент не найден")
    before = serialize(record)
    record.lessons_used = max(0, record.lessons_used + data.lessons)
    if data.balance is not None: record.balance = data.balance
    if data.end_date is not None: record.end_date = data.end_date
    if data.note is not None: record.note = data.note
    add_audit(session, actor, "passes.adjust", "pass_record", record.id, before, data.model_dump(mode="json"), "Adjusted subscription")
    await session.commit(); await session.refresh(record)
    return serialize(record)


async def delete_record(session: AsyncSession, actor: ActorContext, record_id: UUID) -> None:
    actor.require("passes.delete")
    record = await session.scalar(select(PassRecord).where(PassRecord.id == record_id, PassRecord.organization_id == actor.organization_id))
    if record is None: raise HTTPException(status.HTTP_404_NOT_FOUND, "Абонемент не найден")
    add_audit(session, actor, "passes.delete", "pass_record", record.id, serialize(record), None, "Deleted pass record")
    await session.delete(record); await session.commit()
