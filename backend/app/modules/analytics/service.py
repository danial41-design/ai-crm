from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import AuditLog, Deal, ExternalImportRecord, Integration, Lead, Task


async def _capabilities(session: AsyncSession, organization_id) -> dict[str, bool]:
    """Availability is based on connected tenant integrations, never UI state."""
    integrations = (
        await session.execute(
            select(Integration.provider, Integration.status).where(
                Integration.organization_id == organization_id
            )
        )
    ).all()
    connected = {provider for provider, status in integrations if status == "CONNECTED"}
    # An import with non-critical warnings remains useful operationally. Its
    # imported records are therefore enough to expose sales analytics even when
    # the integration status is ERROR rather than CONNECTED.
    has_alfacrm = "alfacrm" in connected or bool(
        await session.scalar(
            select(ExternalImportRecord.id)
            .where(
                ExternalImportRecord.organization_id == organization_id,
                ExternalImportRecord.provider == "alfacrm",
            )
            .limit(1)
        )
    )
    has_kasator = "waha" in connected
    return {
        "alfacrm": has_alfacrm,
        "kasator": has_kasator,
        "sales": has_alfacrm,
        "kasator_analytics": has_alfacrm and has_kasator,
    }


async def get_analytics(
    session: AsyncSession, actor: ActorContext, days: int = 30
) -> dict[str, Any]:
    actor.require("analytics.read")
    days = max(1, min(days, 366))
    start = datetime.now(UTC) - timedelta(days=days)
    lead_stmt = select(func.count(Lead.id), func.coalesce(func.sum(Lead.estimated_value), 0)).where(
        Lead.organization_id == actor.organization_id, Lead.created_at >= start
    )
    leads, pipeline_value = (await session.execute(lead_stmt)).one()
    deal_stmt = select(
        func.count(Deal.id),
        func.sum(case((Deal.status == "WON", 1), else_=0)),
        func.sum(case((Deal.status == "LOST", 1), else_=0)),
        func.coalesce(func.sum(case((Deal.status == "WON", Deal.amount), else_=0)), 0),
    ).where(Deal.organization_id == actor.organization_id, Deal.created_at >= start)
    deals, won, lost, revenue = (await session.execute(deal_stmt)).one()
    overdue = (
        await session.execute(
            select(func.count(Task.id)).where(
                Task.organization_id == actor.organization_id,
                Task.status != "DONE",
                Task.due_at < datetime.now(UTC),
            )
        )
    ).scalar_one()
    return {
        "period": {"days": days, "from": start.isoformat(), "to": datetime.now(UTC).isoformat()},
        "new_leads": leads,
        "pipeline_value": str(pipeline_value),
        "deals": deals,
        "won_deals": won or 0,
        "lost_deals": lost or 0,
        "revenue": str(revenue),
        "conversion": round(((won or 0) / leads * 100), 2) if leads else 0,
        "average_deal": str((revenue / won) if won else 0),
        "overdue_tasks": overdue,
        "data_freshness": datetime.now(UTC).isoformat(),
    }


async def get_analytics_capabilities(
    session: AsyncSession, actor: ActorContext
) -> dict[str, bool]:
    actor.require("analytics.read")
    return await _capabilities(session, actor.organization_id)


async def get_sales_analytics(
    session: AsyncSession, actor: ActorContext, days: int = 30
) -> dict[str, Any]:
    """Operational sales view for organizations connected to AlfaCRM."""
    actor.require("analytics.read")
    capabilities = await _capabilities(session, actor.organization_id)
    if not capabilities["sales"]:
        return {"available": False, "reason": "Подключите AlfaCRM для аналитики продаж."}
    base = await get_analytics(session, actor, days)
    source_counts = await session.execute(
        select(ExternalImportRecord.entity_type, func.count(ExternalImportRecord.id))
        .where(
            ExternalImportRecord.organization_id == actor.organization_id,
            ExternalImportRecord.provider == "alfacrm",
            ExternalImportRecord.entity_type.in_(("customer", "pay", "lesson", "group")),
        )
        .group_by(ExternalImportRecord.entity_type)
    )
    operational = {kind: int(count) for kind, count in source_counts}
    return {
        "available": True,
        "period": base["period"],
        "pipeline": base,
        "active_clients": operational.get("customer", 0),
        "payments": operational.get("pay", 0),
        "lessons": operational.get("lesson", 0),
        "groups": operational.get("group", 0),
        "data_freshness": datetime.now(UTC).isoformat(),
    }


async def get_kasator_analytics(
    session: AsyncSession, actor: ActorContext, days: int = 30
) -> dict[str, Any]:
    """Measured AI-outreach outcomes; no revenue is inferred from a message."""
    actor.require("analytics.read")
    capabilities = await _capabilities(session, actor.organization_id)
    if not capabilities["kasator_analytics"]:
        return {
            "available": False,
            "reason": "Нужны подключённые AlfaCRM и WhatsApp для аналитики касатора.",
        }
    days = max(1, min(days, 366))
    start = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.organization_id == actor.organization_id,
                AuditLog.timestamp >= start,
                AuditLog.action == "engine.touch",
            )
        )
    ).scalars()
    sent = drafted = first_contacts = reminders = 0
    for row in rows:
        values = row.new_values or {}
        outcome = values.get("outcome")
        conditions = values.get("conditions") or []
        if outcome == "sent":
            sent += 1
        elif outcome == "drafted":
            drafted += 1
        if any("Первое сообщение" in str(condition) for condition in conditions):
            first_contacts += 1
        else:
            reminders += 1
    duplicate_pauses = (
        await session.execute(
            select(func.count(AuditLog.id)).where(
                AuditLog.organization_id == actor.organization_id,
                AuditLog.timestamp >= start,
                AuditLog.action == "lead.autopilot_paused_duplicate_phone",
            )
        )
    ).scalar_one()
    return {
        "available": True,
        "period": {"days": days, "from": start.isoformat(), "to": datetime.now(UTC).isoformat()},
        "first_contacts": first_contacts,
        "reminders": reminders,
        "sent": sent,
        "drafted": drafted,
        "duplicate_pauses": int(duplicate_pauses),
        "data_freshness": datetime.now(UTC).isoformat(),
    }
