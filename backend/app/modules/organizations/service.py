from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Organization
from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    OnboardingPreferences,
    OrganizationUpdate,
    TelephonySettings,
    WorkspaceProfile,
    read_autopilot_settings,
    read_telephony_settings,
    read_workspace_profile,
    write_autopilot_settings,
    write_telephony_settings,
    write_workspace_profile,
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
    # AlfaCRM-only tenants use the manual Alfa workflow.  Keep this invariant
    # at the API boundary too: a cached page or a direct request must not turn
    # autonomous outreach back on after the platform admin selected ALFA.
    if read_workspace_profile(organization.settings) == "ALFA":
        config = config.model_copy(update={"ai_enabled": False})
    before = read_autopilot_settings(organization.settings)
    organization.settings = write_autopilot_settings(organization.settings, config)
    timing_changed = (
        before.ai_enabled != config.ai_enabled
        or before.active_hours != config.active_hours
        or before.send_pause_min_minutes != config.send_pause_min_minutes
        or before.send_pause_max_minutes != config.send_pause_max_minutes
    )
    if config.ai_enabled and timing_changed:
        # A stale throttle from the old cadence must not hold the rebuilt queue
        # hostage after the owner narrows hours or changes the random interval.
        runtime_state = dict((organization.settings or {}).get(_STATE_KEY) or {})
        runtime_state.pop("next_send_at", None)
        organization.settings = {
            **(organization.settings or {}),
            _STATE_KEY: runtime_state,
        }
        from app.modules.engine.schedule import requeue_organization_touches

        await requeue_organization_touches(
            session,
            organization,
            reason="Общие настройки автопилота изменены; очередь пересчитана",
        )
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


async def update_telephony_settings(
    session: AsyncSession, actor: ActorContext, config: TelephonySettings
) -> TelephonySettings:
    actor.require("organization.update")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise ValueError("organization not found")
    before = read_telephony_settings(organization.settings)
    organization.settings = write_telephony_settings(organization.settings, config)
    add_audit(
        session,
        actor,
        action="organization.telephony_settings_update",
        entity_type="organization",
        entity_id=organization.id,
        old_values=before.model_dump(mode="json"),
        new_values=config.model_dump(mode="json"),
        reason="Updated telephony settings",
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
        "ai_sender_name": read_autopilot_settings(organization.settings).sender_name,
    }
    values = data.model_dump()
    sender_name = values.pop("ai_sender_name", "")
    for field, value in values.items():
        setattr(organization, field, value)
    autopilot = read_autopilot_settings(organization.settings)
    organization.settings = write_autopilot_settings(
        organization.settings, autopilot.model_copy(update={"sender_name": sender_name})
    )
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


async def update_workspace_profile(
    session: AsyncSession,
    actor: ActorContext,
    profile: WorkspaceProfile,
) -> dict[str, Any]:
    """Select the IFlow, Alfa, or combined product surface for one tenant."""
    actor.require("organization.update")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise ValueError("organization not found")
    before = read_workspace_profile(organization.settings)
    next_settings = write_workspace_profile(organization.settings, profile)
    if profile == "ALFA":
        # The Alfa-only product surface is deliberately manager-operated. Do
        # this server-side as well as hiding IFlow controls in the UI: a stale
        # Celery job must never continue an autonomous outreach after a tenant
        # switches to the manual AlfaCRM workflow.
        autopilot = read_autopilot_settings(next_settings)
        if autopilot.ai_enabled:
            next_settings = write_autopilot_settings(
                next_settings, autopilot.model_copy(update={"ai_enabled": False})
            )
    organization.settings = next_settings
    add_audit(
        session,
        actor,
        action="organization.workspace_profile_update",
        entity_type="organization",
        entity_id=organization.id,
        old_values={"workspace_profile": before},
        new_values={
            "workspace_profile": profile,
            "ai_enabled": read_autopilot_settings(next_settings).ai_enabled,
        },
        reason="Workspace product profile changed",
    )
    await session.commit()
    return serialize_current(organization)


async def update_onboarding_preferences(
    session: AsyncSession,
    actor: ActorContext,
    data: OnboardingPreferences,
) -> OnboardingPreferences:
    """Persist the setup questionnaire without mixing it into CRM records."""
    actor.require("organization.update")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise ValueError("organization not found")
    before = (organization.settings or {}).get("onboarding")
    payload = data.model_dump(mode="json")
    organization.settings = {**(organization.settings or {}), "onboarding": payload}
    add_audit(
        session,
        actor,
        action="organization.onboarding_preferences_update",
        entity_type="organization",
        entity_id=organization.id,
        old_values=before if isinstance(before, dict) else None,
        new_values=payload,
        reason="Saved profile-specific onboarding preferences",
    )
    await session.commit()
    return data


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
    autopilot = read_autopilot_settings(organization.settings)
    telephony = read_telephony_settings(organization.settings)
    return {
        "id": str(organization.id),
        "name": organization.name,
        "country": organization.country,
        "city": organization.city,
        "timezone": organization.timezone,
        "currency": organization.currency,
        "business_type": organization.business_type,
        "ai_sender_name": autopilot.sender_name,
        "autopilot": autopilot.model_dump(mode="json"),
        "telephony": telephony.model_dump(mode="json"),
        "workspace_profile": read_workspace_profile(organization.settings),
    }
