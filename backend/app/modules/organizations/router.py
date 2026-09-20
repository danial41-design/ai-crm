from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import ActorDep, SessionDep
from app.models import Organization
from app.modules.calls.service import create_voice_preview
from app.modules.memberships.service import list_memberships
from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    OnboardingPreferences,
    OrganizationUpdate,
    TelephonySettings,
    VoiceName,
)
from app.modules.organizations.service import (
    serialize_current,
    update_autopilot_settings,
    update_current,
    update_onboarding_preferences,
    update_telephony_settings,
)

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get("/current")
async def current_organization(actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    actor.require("organization.read")
    org = (
        await session.execute(select(Organization).where(Organization.id == actor.organization_id))
    ).scalar_one()
    return serialize_current(org)


@router.get("/current/members")
async def current_members(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    """Who can own a record.

    ``responsible_membership_id`` has been on leads, contacts and companies all
    along with nothing to resolve it against, so the owner column could only ever
    render a UUID. The listing service already existed and enforces ``users.read``;
    this only gives it a route.
    """
    return await list_memberships(session, actor)


@router.put("/current/autopilot")
async def update_autopilot_settings_route(
    data: AutopilotOrgSettings, actor: ActorDep, session: SessionDep
) -> AutopilotOrgSettings:
    """The organization-wide ceiling every stage's own AI configuration sits under."""
    return await update_autopilot_settings(session, actor, data)


@router.put("/current/telephony")
async def update_telephony_settings_route(
    data: TelephonySettings, actor: ActorDep, session: SessionDep
) -> TelephonySettings:
    """Save the tenant's voice-channel policy; provider secrets are separate."""
    return await update_telephony_settings(session, actor, data)


@router.get("/current/telephony/voice-preview")
async def telephony_voice_preview(
    actor: ActorDep,
    voice: Annotated[VoiceName, Query()],
) -> Response:
    """Short server-generated sample; API credentials never reach the browser."""
    actor.require("organization.read")
    audio = await create_voice_preview(voice)
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.put("/current")
async def update_current_organization(
    data: OrganizationUpdate, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    return await update_current(session, actor, data)


@router.put("/current/onboarding")
async def update_onboarding_preferences_route(
    data: OnboardingPreferences, actor: ActorDep, session: SessionDep
) -> OnboardingPreferences:
    return await update_onboarding_preferences(session, actor, data)
