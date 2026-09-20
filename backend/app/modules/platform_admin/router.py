from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PlatformAdminDep, SessionDep
from app.core.config import settings
from app.models import AuditLog, Integration, Organization
from app.modules.integrations.models import AlfaCRMImportJob
from app.modules.integrations.service import WAHA_PROVIDER, resolve_secret, tenant_session_name
from app.modules.integrations.waha import WahaConfig, logout_session
from app.modules.organizations.schemas import (
    WorkspaceProfileUpdate,
    read_autopilot_settings,
    read_workspace_profile,
    write_autopilot_settings,
    write_workspace_profile,
)

router = APIRouter(prefix="/platform-admin", tags=["platform-admin"])


class KasatorStateUpdate(BaseModel):
    enabled: bool


def _organization_row(
    organization: Organization,
    integrations: list[Integration],
    latest_job: AlfaCRMImportJob | None,
) -> dict[str, Any]:
    autopilot = read_autopilot_settings(organization.settings)
    runtime = dict((organization.settings or {}).get("autopilot_state") or {})
    profile = read_workspace_profile(organization.settings)
    return {
        "id": str(organization.id),
        "name": organization.name,
        "city": organization.city,
        "business_type": organization.business_type,
        "workspace_profile": profile,
        "kasator_enabled": profile != "ALFA" and autopilot.ai_enabled,
        "capacity": runtime.get("capacity"),
        "integrations": [
            {"provider": row.provider, "status": row.status, "last_error": row.last_error}
            for row in integrations
            if not (profile == "ALFA" and row.provider == WAHA_PROVIDER)
        ],
        "import": None
        if latest_job is None
        else {
            "status": latest_job.status,
            "progress_percent": round(
                100 * latest_job.progress_current / latest_job.progress_total
            ) if latest_job.progress_total else 0,
            "current_section": latest_job.current_section,
            "errors": latest_job.errors[-3:],
        },
    }


@router.get("/overview")
async def overview(_: PlatformAdminDep, session: SessionDep) -> dict[str, Any]:
    organizations = list(
        (
            await session.execute(select(Organization).order_by(Organization.created_at.desc()))
        ).scalars()
    )
    integration_rows = list((await session.execute(select(Integration))).scalars())
    jobs = list(
        (
            await session.execute(
                select(AlfaCRMImportJob).order_by(AlfaCRMImportJob.created_at.desc())
            )
        ).scalars()
    )
    by_org_integrations: dict[UUID, list[Integration]] = {}
    for row in integration_rows:
        by_org_integrations.setdefault(row.organization_id, []).append(row)
    latest_by_org: dict[UUID, AlfaCRMImportJob] = {}
    for job in jobs:
        latest_by_org.setdefault(job.organization_id, job)
    return {
        "organizations": [
            _organization_row(org, by_org_integrations.get(org.id, []), latest_by_org.get(org.id))
            for org in organizations
        ]
    }


@router.get("/organizations/{organization_id}/events")
async def organization_events(
    organization_id: UUID, _: PlatformAdminDep, session: SessionDep
) -> list[dict[str, Any]]:
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    rows = list(
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.organization_id == organization_id)
                .order_by(AuditLog.timestamp.desc())
                .limit(100)
            )
        ).scalars()
    )
    return [
        {
            "id": str(row.id),
            "timestamp": row.timestamp.isoformat(),
            "action": row.action,
            "source": row.source,
            "reason": row.reason,
        }
        for row in rows
    ]


@router.put("/organizations/{organization_id}/kasator")
async def update_kasator(
    organization_id: UUID,
    data: KasatorStateUpdate,
    actor: PlatformAdminDep,
    session: SessionDep,
) -> dict[str, bool]:
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    if data.enabled and read_workspace_profile(organization.settings) == "ALFA":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Касатор недоступен для организации только с AlfaCRM",
        )
    before = read_autopilot_settings(organization.settings)
    organization.settings = write_autopilot_settings(
        organization.settings, before.model_copy(update={"ai_enabled": data.enabled})
    )
    # This deliberately names the target organization instead of reusing the
    # tenant audit helper, whose tenant would be the operator's own account.
    session.add(
        AuditLog(
            organization_id=organization.id,
            user_id=actor.user_id,
            source="ADMIN",
            action="platform_admin.kasator_update",
            entity_type="organization",
            entity_id=organization.id,
            old_values={"ai_enabled": before.ai_enabled},
            new_values={"ai_enabled": data.enabled},
            reason="Updated by platform administrator",
        )
    )
    await session.commit()
    return {"enabled": data.enabled}


@router.put("/organizations/{organization_id}/workspace-profile")
async def update_workspace_profile(
    organization_id: UUID,
    data: WorkspaceProfileUpdate,
    actor: PlatformAdminDep,
    session: SessionDep,
) -> dict[str, str]:
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    before = read_workspace_profile(organization.settings)
    next_settings = write_workspace_profile(organization.settings, data.profile)
    if data.profile == "ALFA":
        autopilot = read_autopilot_settings(next_settings)
        next_settings = write_autopilot_settings(
            next_settings, autopilot.model_copy(update={"ai_enabled": False})
        )
        await _remove_iflow_whatsapp(session, organization.id)
    organization.settings = next_settings
    session.add(
        AuditLog(
            organization_id=organization.id,
            user_id=actor.user_id,
            source="ADMIN",
            action="platform_admin.workspace_profile_update",
            entity_type="organization",
            entity_id=organization.id,
            old_values={"workspace_profile": before},
            new_values={"workspace_profile": data.profile},
            reason="Updated by platform administrator",
        )
    )
    await session.commit()
    return {"profile": data.profile}


async def _remove_iflow_whatsapp(session: AsyncSession, organization_id: UUID) -> None:
    """Stop the tenant WAHA process and invalidate its webhook before Alfa-only mode."""
    integrations = list(
        (
            await session.execute(
                select(Integration).where(
                    Integration.organization_id == organization_id,
                    Integration.provider == WAHA_PROVIDER,
                )
            )
        ).scalars()
    )
    for integration in integrations:
        try:
            config = dict(integration.config or {})
            await logout_session(
                WahaConfig(
                    str(config.get("base_url") or settings.waha_base_url),
                    str(config.get("session") or tenant_session_name(organization_id)),
                ),
                resolve_secret(integration.credential_ref),
            )
        except Exception:
            # Deleting the DB row still invalidates the signed webhook immediately.
            pass
        await session.delete(integration)


@router.delete("/organizations/{organization_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_organization(
    organization_id: UUID,
    actor: PlatformAdminDep,
    session: SessionDep,
) -> None:
    """Permanently remove one tenant and all tenant-owned data."""
    organization = await session.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    if organization_id == actor.organization_id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Нельзя удалить организацию текущей сессии администратора",
        )
    await _remove_iflow_whatsapp(session, organization_id)
    # Audit rows deliberately use RESTRICT so ordinary tenant code can never erase
    # its history. A platform-level tenant deletion is the explicit exception.
    await session.execute(delete(AuditLog).where(AuditLog.organization_id == organization_id))
    await session.delete(organization)
    await session.commit()
