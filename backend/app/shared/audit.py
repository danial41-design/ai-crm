from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import AuditLog


def add_audit(
    session: AsyncSession,
    actor: ActorContext,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    old_values: dict[str, Any] | None,
    new_values: dict[str, Any] | None,
    reason: str | None,
    source: str = "USER",
) -> AuditLog:
    log = AuditLog(
        organization_id=actor.organization_id,
        user_id=actor.user_id,
        source=source,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_values=old_values,
        new_values=new_values,
        reason=reason,
    )
    session.add(log)
    return log
