from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Organization
from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    OrganizationUpdate,
    read_autopilot_settings,
    write_autopilot_settings,
)
from app.shared.audit import add_audit
from app.shared.time import as_utc, utcnow

#: Separate from the "autopilot" settings key: this is server-managed throttle
#: state, not something an owner edits, and keeping it apart means a settings
#: PATCH can never accidentally reset or race with it.
_STATE_KEY = "autopilot_state"


async def update_autopilot_settings(
    session: AsyncSession, actor: ActorContext, config: AutopilotOrgSettings
) -> AutopilotOrgSettings:
    actor.require("organization.update")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise ValueError("organization not found")
    before = read_autopilot_settings(organization.settings)
    organization.settings = write_autopilot_settings(organization.settings, config)
    add_audit(
        session,
        actor,
        action="organization.autopilot_settings_update",
        entity_type="organization",
        entity_id=organization.id,
        old_values=before.model_dump(mode="json"),
        new_values=config.model_dump(mode="json"),
        reason="Updated autopilot settings",
    )
    await session.commit()
    return config


async def update_current(
    session: AsyncSession, actor: ActorContext, data: OrganizationUpdate
) -> dict[str, Any]:
    """Update the organization profile without exposing internal settings."""
    actor.require("organization.update")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise ValueError("organization not found")
    before = {
        "name": organization.name,
        "country": organization.country,
        "city": organization.city,
        "timezone": organization.timezone,
        "currency": organization.currency,
        "business_type": organization.business_type,
    }
    values = data.model_dump()
    for field, value in values.items():
        setattr(organization, field, value)
    add_audit(
        session,
        actor,
        action="organization.update",
        entity_type="organization",
        entity_id=organization.id,
        old_values=before,
        new_values=values,
        reason="Updated organization profile",
    )
    await session.commit()
    return serialize_current(organization)


def in_active_hours(active_hours: tuple[int, int] | None, timezone_name: str) -> bool:
    """True when it is currently within the organization's initiative window.

    ``active_hours`` is ``None`` when the owner placed no restriction -- always
    active. This is the only time window for proactive sends. Reactive replies
    do not call this guard and work around the clock.
    """
    if active_hours is None:
        return True
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        local_hour = utcnow().astimezone(ZoneInfo(timezone_name)).hour
    except ZoneInfoNotFoundError:
        return True
    start, end = active_hours
    if start < end:
        return start <= local_hour < end
    return local_hour >= start or local_hour < end


async def claim_send_slot(session: AsyncSession, organization: Organization) -> bool:
    """Claim the next slot for one autonomous (AI-initiated) send.

    Returns ``False`` when the organization's own pause between sends has not
    elapsed yet -- the caller must not send and should try the next lead or the
    next poll instead. On a successful claim, immediately schedules the next
    slot a random duration later, so this doubles as the pacing mechanism: a
    fresh import of hundreds of contacts spreads out one send at a time instead
    of leaving as a single burst that reads as spam to WhatsApp's own heuristics.

    Not a distributed lock -- correct for the single sequential scan loop this
    deployment runs, not for multiple workers claiming concurrently.
    """
    settings = read_autopilot_settings(organization.settings)
    state = dict((organization.settings or {}).get(_STATE_KEY) or {})
    raw_next = state.get("next_send_at")
    if raw_next:
        try:
            next_allowed = as_utc(datetime.fromisoformat(str(raw_next)))
        except ValueError:
            next_allowed = None
        if next_allowed is not None and utcnow() < next_allowed:
            return False

    pause_minutes = random.uniform(settings.send_pause_min_minutes, settings.send_pause_max_minutes)
    state["next_send_at"] = (utcnow() + timedelta(minutes=pause_minutes)).isoformat()
    organization.settings = {**(organization.settings or {}), _STATE_KEY: state}
    return True


def serialize_current(organization: Organization) -> dict[str, Any]:
    return {
        "id": str(organization.id),
        "name": organization.name,
        "country": organization.country,
        "city": organization.city,
        "timezone": organization.timezone,
        "currency": organization.currency,
        "business_type": organization.business_type,
        "autopilot": read_autopilot_settings(organization.settings).model_dump(mode="json"),
    }
