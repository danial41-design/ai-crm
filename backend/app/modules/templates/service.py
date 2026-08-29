from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Template
from app.modules.entities.service import serialize
from app.shared.audit import add_audit


async def create_template(
    session: AsyncSession,
    actor: ActorContext,
    values: dict[str, Any],
    source: str = "USER",
) -> dict[str, Any]:
    actor.require("templates.create")
    template = Template(organization_id=actor.tenant.organization_id, **values)
    session.add(template)
    await session.flush()
    add_audit(
        session,
        actor,
        action="template.create",
        entity_type="template",
        entity_id=template.id,
        old_values=None,
        new_values=serialize(template),
        reason="Created template",
        source=source,
    )
    await session.commit()
    await session.refresh(template)
    return serialize(template)
