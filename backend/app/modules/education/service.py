from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import ExternalImportRecord
from app.shared.actor import branch_clause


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
        ExternalImportRecord.provider == "alfacrm",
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
    result = []
    for row in rows:
        source = (row.data or {}).get("source", {})
        if needle and needle not in str(source).casefold():
            continue
        result.append(
            {
                "id": str(row.id),
                "external_id": row.external_id,
                "branch_external_id": row.branch_external_id,
                "entity_type": row.entity_type,
                "data": source,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
        )
    return result


async def resource_summary(session: AsyncSession, actor: ActorContext) -> dict[str, int]:
    actor.require("integrations.read")
    rows = await session.execute(
        select(ExternalImportRecord.entity_type, func.count(ExternalImportRecord.id))
        .where(
            ExternalImportRecord.organization_id == actor.organization_id,
            ExternalImportRecord.provider == "alfacrm",
            # Counts a narrowed member can reconcile with the lists they can open.
            branch_clause(actor, ExternalImportRecord.branch_external_id),
        )
        .group_by(ExternalImportRecord.entity_type)
    )
    return {kind: int(count) for kind, count in rows}
