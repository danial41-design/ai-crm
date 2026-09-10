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
from app.modules.finance.models import FinanceRecord
from app.modules.finance.schemas import FinanceRecordPatch, FinanceRecordWrite
from app.shared.actor import branch_clause
from app.shared.audit import add_audit

ALFA_KIND = {
    "pay": "PAYMENT",
    "pay-account": "ACCOUNT",
    "pay-type": "PAYMENT_TYPE",
    "pay-item": "ITEM",
    "pay-item-category": "ITEM_CATEGORY",
    "discount": "DISCOUNT",
    "bonus": "BONUS",
}


def _date(value: Any) -> date | None:
    raw = str(value or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%Y.%m.%d", "%Y-%m-%d %H:%M:%S"):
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


def _display_name(kind: str, source: dict[str, Any], external_id: str) -> str:
    if kind == "PAYMENT":
        return str(
            source.get("pay_type_name") or source.get("payer_name") or f"Платёж #{external_id}"
        )
    if kind == "BONUS":
        customer = source.get("customer_name") or source.get("customer_id") or external_id
        return f"Бонусный баланс: {customer}"
    return str(source.get("name") or source.get("title") or f"{kind.title()} #{external_id}")


def _is_expense(source: dict[str, Any]) -> bool:
    """AlfaCRM stores the sum as positive for both directions; its pay type carries the sign."""
    pay_type = str(source.get("pay_type_name") or source.get("pay_type") or "").casefold()
    return any(word in pay_type for word in ("расход", "выплат", "зарплат", "списан"))


def _from_alfa(kind: str, branch: str, external_id: str, source: dict[str, Any]) -> dict[str, Any]:
    amount = _money(source.get("income"))
    if amount is not None and kind == "PAYMENT" and _is_expense(source):
        amount = -amount
    if kind == "BONUS":
        amount = _money(source.get("balance_bonus"))
    return {
        "kind": kind,
        "source": "ALFACRM",
        "external_id": external_id,
        "branch_external_id": branch or None,
        "name": _display_name(kind, source, external_id)[:240],
        "occurred_on": _date(
            source.get("document_date") or source.get("date") or source.get("begin")
        ),
        "amount": amount,
        "customer_external_id": str(source.get("customer_id") or "") or None,
        "customer_name": str(source.get("payer_name") or source.get("customer_name") or "")[:240]
        or None,
        "status": "CONFIRMED"
        if source.get("is_confirmed", 1) in (1, True, "1", "true")
        else "DRAFT",
        "note": str(source.get("note") or "") or None,
        "payload": source,
    }


async def project_alfacrm_record(
    session: AsyncSession,
    organization_id: UUID,
    entity_type: str,
    branch_external_id: str,
    external_id: str,
    source: dict[str, Any],
) -> bool:
    """Idempotently copy an imported financial record into the IFlow finance ledger."""
    kind = ALFA_KIND.get(entity_type)
    if kind is None:
        return False
    record = await session.scalar(
        select(FinanceRecord).where(
            FinanceRecord.organization_id == organization_id,
            FinanceRecord.source == "ALFACRM",
            FinanceRecord.kind == kind,
            FinanceRecord.branch_external_id == (branch_external_id or None),
            FinanceRecord.external_id == external_id,
        )
    )
    values = _from_alfa(kind, branch_external_id, external_id, source)
    if record is None:
        session.add(FinanceRecord(organization_id=organization_id, **values))
        return True
    # Keep locally edited financial data authoritative. An import creates the
    # initial copy but never overwrites a record changed by an IFlow operator.
    if record.updated_at == record.created_at:
        for key, value in values.items():
            setattr(record, key, value)
    return False


async def backfill_alfacrm_finance(session: AsyncSession, organization_id: UUID) -> int:
    """Bring a completed AlfaCRM import into the native ledger without refetching it."""
    rows = (
        await session.execute(
            select(ExternalImportRecord).where(
                ExternalImportRecord.organization_id == organization_id,
                ExternalImportRecord.provider == "alfacrm",
                ExternalImportRecord.entity_type.in_(tuple(ALFA_KIND)),
            )
        )
    ).scalars()
    created = 0
    for row in rows:
        source = (row.data or {}).get("source", {})
        if isinstance(source, dict) and await project_alfacrm_record(
            session,
            organization_id,
            row.entity_type,
            row.branch_external_id,
            row.external_id,
            source,
        ):
            created += 1
    return created


def serialize(record: FinanceRecord) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "kind": record.kind,
        "source": record.source,
        "external_id": record.external_id,
        "branch_external_id": record.branch_external_id,
        "name": record.name,
        "occurred_on": record.occurred_on.isoformat() if record.occurred_on else None,
        "amount": str(record.amount) if record.amount is not None else None,
        "customer_external_id": record.customer_external_id,
        "customer_name": record.customer_name,
        "status": record.status,
        "note": record.note,
        "payload": record.payload or {},
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


async def list_records(
    session: AsyncSession,
    actor: ActorContext,
    *,
    kind: str,
    branch_id: str | None,
    query: str,
    date_from: date | None,
    date_to: date | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    actor.require("finance.read")
    statement: Select[Any] = select(FinanceRecord).where(
        FinanceRecord.organization_id == actor.organization_id,
        FinanceRecord.kind == kind,
        # AND-ed with the caller's own `branch_id` below, never replacing it: a
        # member narrowed to one branch asking for another gets nothing back.
        branch_clause(actor, FinanceRecord.branch_external_id),
    )
    if branch_id:
        statement = statement.where(FinanceRecord.branch_external_id == branch_id)
    if query.strip():
        needle = f"%{query.strip()}%"
        statement = statement.where(
            or_(
                FinanceRecord.name.ilike(needle),
                FinanceRecord.customer_name.ilike(needle),
                FinanceRecord.note.ilike(needle),
            )
        )
    if date_from:
        statement = statement.where(FinanceRecord.occurred_on >= date_from)
    if date_to:
        statement = statement.where(FinanceRecord.occurred_on <= date_to)
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = (
        await session.execute(
            statement.order_by(
                FinanceRecord.occurred_on.desc().nullslast(), FinanceRecord.created_at.desc()
            )
            .offset((max(1, page) - 1) * max(1, min(page_size, 100)))
            .limit(max(1, min(page_size, 100)))
        )
    ).scalars()
    return {
        "items": [serialize(row) for row in rows],
        "total": total,
        "page": max(1, page),
        "page_size": max(1, min(page_size, 100)),
    }


async def summary(
    session: AsyncSession, actor: ActorContext, branch_id: str | None
) -> dict[str, Any]:
    actor.require("finance.read")
    statement = select(FinanceRecord).where(
        FinanceRecord.organization_id == actor.organization_id, FinanceRecord.kind == "PAYMENT"
    )
    if branch_id:
        statement = statement.where(FinanceRecord.branch_external_id == branch_id)
    rows = (await session.execute(statement)).scalars().all()
    income = sum((row.amount or Decimal("0")) for row in rows if (row.amount or 0) >= 0)
    expense = -sum((row.amount or Decimal("0")) for row in rows if (row.amount or 0) < 0)
    return {
        "income": str(income),
        "expense": str(expense),
        "net": str(income - expense),
        "payments": len(rows),
    }


async def create_record(
    session: AsyncSession, actor: ActorContext, data: FinanceRecordWrite
) -> dict[str, Any]:
    actor.require("finance.create")
    record = FinanceRecord(
        organization_id=actor.organization_id, source="IFLOW", **data.model_dump()
    )
    session.add(record)
    await session.flush()
    add_audit(
        session,
        actor,
        "finance.create",
        "finance_record",
        record.id,
        None,
        serialize(record),
        "Created finance record",
    )
    await session.commit()
    await session.refresh(record)
    return serialize(record)


async def update_record(
    session: AsyncSession, actor: ActorContext, record_id: UUID, data: FinanceRecordPatch
) -> dict[str, Any]:
    actor.require("finance.update")
    record = await session.scalar(
        select(FinanceRecord).where(
            FinanceRecord.id == record_id, FinanceRecord.organization_id == actor.organization_id
        )
    )
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Финансовая запись не найдена")
    before = serialize(record)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(record, key, value)
    add_audit(
        session,
        actor,
        "finance.update",
        "finance_record",
        record.id,
        before,
        data.model_dump(mode="json", exclude_unset=True),
        "Updated finance record",
    )
    await session.commit()
    await session.refresh(record)
    return serialize(record)


async def delete_record(session: AsyncSession, actor: ActorContext, record_id: UUID) -> None:
    actor.require("finance.delete")
    record = await session.scalar(
        select(FinanceRecord).where(
            FinanceRecord.id == record_id, FinanceRecord.organization_id == actor.organization_id
        )
    )
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Финансовая запись не найдена")
    add_audit(
        session,
        actor,
        "finance.delete",
        "finance_record",
        record.id,
        serialize(record),
        None,
        "Deleted finance record",
    )
    await session.delete(record)
    await session.commit()
