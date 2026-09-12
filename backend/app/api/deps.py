from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.context import ActorContext, TenantContext
from app.core.database import get_session
from app.core.security import decode_token
from app.models import MembershipStatus, OrganizationMembership, Role, User
from app.modules.access.catalog import SECTION_ROUTERS
from app.shared.actor import actor_from_membership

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
    return actor_from_membership(membership)


ActorDep = Annotated[ActorContext, Depends(get_actor)]


def section_guard(*keys: str) -> Callable[[ActorContext], None]:
    """A dependency that closes a whole router to members without the section.

    Applied where the routers are registered rather than on each endpoint, so a
    route added later to a guarded module is covered the day it is written. The
    permission checks inside the endpoints stay exactly as they were: this asks
    the separate question of whether the member's roles open this part of the
    workspace at all, which is what makes hiding an entry in the rail more than
    cosmetic.
    """

    def guard(actor: ActorDep) -> None:
        actor.require_section(*keys)

    return guard


def guarded_sections(prefix: str) -> list[Any]:
    """`dependencies=` for a router, empty when its prefix maps to no section."""
    keys = SECTION_ROUTERS.get(prefix)
    return [Depends(section_guard(*keys))] if keys else []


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
