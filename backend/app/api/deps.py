from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.context import ActorContext, TenantContext
from app.core.database import get_session
from app.core.permissions import resolve_record_scope
from app.core.security import decode_token
from app.models import MembershipStatus, OrganizationMembership, Role, User

oauth2 = OAuth2PasswordBearer(tokenUrl=f"{settings.api_prefix}/auth/login")
SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_actor(session: SessionDep, token: Annotated[str, Depends(oauth2)]) -> ActorContext:
    payload = decode_token(token)
    user_id = UUID(payload["sub"])
    membership_id = UUID(payload["membership_id"])
    stmt = (
        select(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            User.is_active.is_(True),
        )
        .options(selectinload(OrganizationMembership.roles).selectinload(Role.permissions))
    )
    membership = (await session.execute(stmt)).scalar_one_or_none()
    if not membership:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Inactive organization membership")
    permissions = frozenset(p.key for role in membership.roles for p in role.permissions)
    role_keys = frozenset(role.key for role in membership.roles)
    return ActorContext(
        user_id=user_id,
        membership_id=membership.id,
        organization_id=membership.organization_id,
        permissions=permissions,
        role_keys=role_keys,
        record_scope=resolve_record_scope(role_keys),
    )


ActorDep = Annotated[ActorContext, Depends(get_actor)]


async def get_platform_admin(actor: ActorDep, session: SessionDep) -> ActorContext:
    """Authorize the IFlow operator console, never a tenant role alone.

    Tenant OWNER/ADMIN roles manage one organization. The platform console can
    inspect every organization, so it is guarded by an explicit deployment
    allow-list rather than by a role a customer could assign to themselves.
    """
    user = await session.get(User, actor.user_id)
    allowed = settings.platform_admin_email_set
    if user is None or not allowed or user.email.lower() not in allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator access required")
    return actor


PlatformAdminDep = Annotated[ActorContext, Depends(get_platform_admin)]


def get_tenant(actor: ActorDep) -> TenantContext:
    return actor.tenant


TenantDep = Annotated[TenantContext, Depends(get_tenant)]
