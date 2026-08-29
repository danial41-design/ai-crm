"""Actor context for background work.

An automation is not a privilege of its own: it runs under the live authority of the
membership that created it. The worker re-resolves that membership on every run, so
disabling a person or revoking a role immediately constrains the automations they
configured — exactly as it would constrain their HTTP requests.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.context import ActorContext
from app.core.permissions import resolve_record_scope
from app.models import MembershipStatus, OrganizationMembership, Role, User


class PrincipalUnavailable(RuntimeError):
    """The membership a background job would act as can no longer act at all."""


async def load_actor_context(
    session: AsyncSession,
    membership_id: UUID,
    *,
    user_id: UUID | None = None,
    organization_id: UUID | None = None,
) -> ActorContext | None:
    """Resolve a membership into a live ActorContext, or None if it cannot act.

    Shared by HTTP authentication and the worker so both derive permissions the same
    way; there is no second, laxer path to authority.
    """
    stmt = (
        select(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            User.is_active.is_(True),
        )
        .options(selectinload(OrganizationMembership.roles).selectinload(Role.permissions))
    )
    if user_id is not None:
        stmt = stmt.where(OrganizationMembership.user_id == user_id)
    if organization_id is not None:
        stmt = stmt.where(OrganizationMembership.organization_id == organization_id)
    membership = (await session.execute(stmt)).scalar_one_or_none()
    if membership is None:
        return None
    role_keys = frozenset(role.key for role in membership.roles)
    return ActorContext(
        user_id=membership.user_id,
        membership_id=membership.id,
        organization_id=membership.organization_id,
        permissions=frozenset(
            permission.key for role in membership.roles for permission in role.permissions
        ),
        role_keys=role_keys,
        record_scope=resolve_record_scope(role_keys),
    )


async def resolve_principal(
    session: AsyncSession, organization_id: UUID, membership_id: UUID | None
) -> ActorContext:
    """Build the actor a background job runs as, or refuse to run."""
    if membership_id is None:
        raise PrincipalUnavailable("The automation has no owning membership")
    actor = await load_actor_context(
        session, membership_id, organization_id=organization_id
    )
    if actor is None:
        raise PrincipalUnavailable(
            "The membership this automation runs as is disabled or removed"
        )
    return actor
