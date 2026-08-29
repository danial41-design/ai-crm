"""Render a stage-configured template for a ``send_template`` scenario action."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Contact, Template


async def render_template(
    session: AsyncSession, organization_id: UUID, name: str | None, contact: Contact
) -> str | None:
    """Fetch an active template by name and fill in the placeholders it supports.

    Returns ``None`` when the name is missing or nothing matches, so the caller can
    fall back rather than send a broken or empty message.
    """
    if not name:
        return None
    template = (
        await session.execute(
            select(Template).where(
                Template.organization_id == organization_id,
                Template.name == name,
                Template.active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if template is None:
        return None
    full_name = " ".join(part for part in (contact.first_name, contact.last_name) if part).strip()
    return (
        template.content.replace("{{contact_first_name}}", contact.first_name)
        .replace("{{contact_full_name}}", full_name or contact.first_name)
        .strip()
        or None
    )
