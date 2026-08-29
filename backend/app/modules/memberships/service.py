from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.context import ActorContext
from app.core.security import hash_password
from app.models import MembershipStatus, OrganizationMembership, Role, User, UserRole
from app.shared.audit import add_audit


async def list_memberships(session: AsyncSession, actor: ActorContext) -> list[dict[str, object]]:
    actor.require("users.read")
    rows = (
        (
            await session.execute(
                select(OrganizationMembership)
                .where(OrganizationMembership.organization_id == actor.tenant.organization_id)
                .options(
                    selectinload(OrganizationMembership.user),
                    selectinload(OrganizationMembership.roles),
                )
            )
        )
        .scalars()
        .unique()
    )
    return [
        {
            "membership_id": str(row.id),
            "user_id": str(row.user_id),
            "email": row.user.email,
            "full_name": row.user.full_name,
            "status": row.status.value,
            "roles": [role.key for role in row.roles],
        }
        for row in rows
    ]


async def invite_membership(
    session: AsyncSession,
    actor: ActorContext,
    *,
    email: str,
    full_name: str,
    role_key: str,
    source: str = "USER",
) -> dict[str, str]:
    actor.require("users.invite")
    normalized_email = email.lower()
    normalized_role = role_key.upper()
    role = (
        await session.execute(
            select(Role).where(
                Role.organization_id == actor.tenant.organization_id,
                Role.key == normalized_role,
            )
        )
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Role not found")
    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if user is None:
        user = User(
            email=normalized_email,
            full_name=full_name,
            password_hash=hash_password(str(uuid4())),
            is_active=False,
        )
        session.add(user)
        await session.flush()
    existing = (
        await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == actor.tenant.organization_id,
                OrganizationMembership.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Employee already belongs to organization")
    membership = OrganizationMembership(
        organization_id=actor.tenant.organization_id,
        user_id=user.id,
        status=MembershipStatus.INVITED,
    )
    session.add(membership)
    await session.flush()
    session.add(UserRole(membership_id=membership.id, role_id=role.id))
    add_audit(
        session,
        actor,
        action="employee.invite",
        entity_type="membership",
        entity_id=membership.id,
        old_values=None,
        new_values={"email": normalized_email, "role": normalized_role},
        reason="Invited employee",
        source=source,
    )
    await session.commit()
    return {
        "membership_id": str(membership.id),
        "email": normalized_email,
        "status": MembershipStatus.INVITED.value,
    }


async def _get_membership(
    session: AsyncSession, actor: ActorContext, membership_id: UUID
) -> OrganizationMembership:
    membership = (
        await session.execute(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.id == membership_id,
                OrganizationMembership.organization_id == actor.tenant.organization_id,
            )
            .options(selectinload(OrganizationMembership.roles))
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return membership


async def _active_owner_count(session: AsyncSession, actor: ActorContext) -> int:
    owners = list(
        (
            await session.execute(
                select(OrganizationMembership)
                .join(UserRole, UserRole.membership_id == OrganizationMembership.id)
                .join(Role, Role.id == UserRole.role_id)
                .where(
                    OrganizationMembership.organization_id == actor.tenant.organization_id,
                    OrganizationMembership.status == MembershipStatus.ACTIVE,
                    Role.key == "OWNER",
                )
            )
        ).scalars()
    )
    return len(owners)


async def update_membership(
    session: AsyncSession,
    actor: ActorContext,
    membership_id: UUID,
    *,
    role_keys: list[str] | None,
    membership_status: str | None,
    reason: str,
    source: str = "USER",
) -> dict[str, str]:
    actor.require("users.update")
    membership = await _get_membership(session, actor, membership_id)
    normalized_roles = [key.upper() for key in role_keys or []]
    if normalized_roles:
        roles = list(
            (
                await session.execute(
                    select(Role).where(
                        Role.organization_id == actor.tenant.organization_id,
                        Role.key.in_(normalized_roles),
                    )
                )
            ).scalars()
        )
        if len(roles) != len(set(normalized_roles)):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Role not found")
        removes_owner = any(role.key == "OWNER" for role in membership.roles) and not any(
            role.key == "OWNER" for role in roles
        )
        if removes_owner and await _active_owner_count(session, actor) <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, "Cannot demote the last Owner")
        membership.roles = roles
    if membership_status is not None:
        disables_owner = membership_status != MembershipStatus.ACTIVE.value and any(
            role.key == "OWNER" for role in membership.roles
        )
        if disables_owner and await _active_owner_count(session, actor) <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, "Cannot disable the last Owner")
        membership.status = MembershipStatus(membership_status)
    add_audit(
        session,
        actor,
        action="employee.update",
        entity_type="membership",
        entity_id=membership.id,
        old_values=None,
        new_values={"roles": normalized_roles, "status": membership.status.value},
        reason=reason,
        source=source,
    )
    await session.commit()
    return {"membership_id": str(membership.id), "status": membership.status.value}


async def remove_membership(
    session: AsyncSession,
    actor: ActorContext,
    membership_id: UUID,
    *,
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    actor.require("users.remove")
    membership = await _get_membership(session, actor, membership_id)
    if any(role.key == "OWNER" for role in membership.roles) and (
        await _active_owner_count(session, actor) <= 1
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot remove the last Owner")
    add_audit(
        session,
        actor,
        action="employee.remove",
        entity_type="membership",
        entity_id=membership.id,
        old_values={
            "status": membership.status.value,
            "roles": [role.key for role in membership.roles],
        },
        new_values=None,
        reason=reason,
        source=source,
    )
    await session.delete(membership)
    await session.commit()
    return {"membership_id": str(membership_id), "deleted": True}
