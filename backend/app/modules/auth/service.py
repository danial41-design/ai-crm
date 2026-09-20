from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import (
    DEFAULT_ROLE_PERMISSIONS,
    PERMISSION_KEYS,
    ROLE_NAMES,
    SYSTEM_ROLE_RANKS,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.models import (
    AuditLog,
    MembershipStatus,
    Organization,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.modules.auth.schemas import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse
from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    write_autopilot_settings,
    write_workspace_profile,
)
from app.shared.time import utcnow


def _tokens(user_id: UUID, membership: OrganizationMembership) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user_id, membership.id),
        refresh_token=create_refresh_token(user_id, membership.id),
        user_id=user_id,
        membership_id=membership.id,
        organization_id=membership.organization_id,
    )


async def provision_default_roles(
    session: AsyncSession, organization: Organization
) -> dict[str, Role]:
    catalog_keys = PERMISSION_KEYS | {"*"}
    permissions = list(
        (
            await session.execute(select(Permission).where(Permission.key.in_(catalog_keys)))
        ).scalars()
    )
    permissions_by_key = {permission.key: permission for permission in permissions}
    missing = [
        Permission(key=key, description=f"Permission: {key}")
        for key in sorted(catalog_keys - permissions_by_key.keys())
    ]
    session.add_all(missing)
    await session.flush()
    permissions_by_key.update({permission.key: permission for permission in missing})

    roles = {
        key: Role(
            organization_id=organization.id,
            key=key,
            name=ROLE_NAMES[key],
            rank=SYSTEM_ROLE_RANKS.get(key, 100),
            is_system=True,
            # Empty means "not narrowed": a bootstrapped role sees every section
            # its permissions already allow.
            menu_items=[],
        )
        for key in DEFAULT_ROLE_PERMISSIONS
    }
    session.add_all(roles.values())
    await session.flush()
    session.add_all(
        RolePermission(role_id=roles[role_key].id, permission_id=permissions_by_key[key].id)
        for role_key, permission_keys in DEFAULT_ROLE_PERMISSIONS.items()
        for key in permission_keys
    )
    return roles


async def register(session: AsyncSession, data: RegisterRequest) -> TokenResponse:
    email = data.email.lower()
    if (await session.execute(select(User).where(User.email == email))).scalar_one_or_none():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(email=email, password_hash=hash_password(data.password), full_name=data.full_name)
    session.add(user)
    await session.flush()
    organization_settings = write_workspace_profile({}, data.workspace_profile)
    if data.workspace_profile == "ALFA":
        organization_settings = write_autopilot_settings(
            organization_settings,
            AutopilotOrgSettings(ai_enabled=False, delete_after_progressive=False),
        )
    organization = Organization(
        name=data.organization_name,
        country=data.country.upper(),
        city=data.city,
        timezone=data.timezone,
        currency=data.currency.upper(),
        business_type=data.business_type,
        settings=organization_settings,
    )
    session.add(organization)
    await session.flush()
    membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
    session.add(membership)
    await session.flush()
    roles = await provision_default_roles(session, organization)
    session.add(UserRole(membership_id=membership.id, role_id=roles["OWNER"].id))
    session.add(
        AuditLog(
            organization_id=organization.id,
            user_id=user.id,
            source="USER",
            action="organization.register",
            entity_type="organization",
            entity_id=organization.id,
            old_values=None,
            new_values={
                "name": organization.name,
                "owner_membership_id": str(membership.id),
                "workspace_profile": data.workspace_profile,
            },
            reason="Initial organization registration",
        )
    )
    await session.commit()
    return _tokens(user.id, membership)


async def login(session: AsyncSession, data: LoginRequest) -> TokenResponse:
    user = (
        await session.execute(select(User).where(User.email == data.email.lower()))
    ).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    membership_query = select(OrganizationMembership).where(
        OrganizationMembership.user_id == user.id,
        OrganizationMembership.status == MembershipStatus.ACTIVE,
    )
    if data.membership_id is not None:
        membership_query = membership_query.where(OrganizationMembership.id == data.membership_id)
    membership = (
        (await session.execute(membership_query.order_by(OrganizationMembership.created_at)))
        .scalars()
        .first()
    )
    if not membership:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No active organization")
    # Recorded here rather than on every request: the column exists to answer
    # "has this person ever signed in, and when", not to track activity.
    user.last_login_at = utcnow()
    await session.commit()
    return _tokens(user.id, membership)


async def refresh(session: AsyncSession, data: RefreshRequest) -> TokenResponse:
    claims = decode_refresh_token(data.refresh_token)
    user_id = UUID(claims["sub"])
    membership_id = UUID(claims["membership_id"])
    membership = (
        await session.execute(
            select(OrganizationMembership)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.id == membership_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE,
                User.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    return _tokens(membership.user_id, membership)
