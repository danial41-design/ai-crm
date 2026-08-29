from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Deal, Lead, Task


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
