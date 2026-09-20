from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.api.deps import get_actor
from app.core.config import settings
from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, PERMISSION_KEYS
from app.core.security import create_access_token, decode_token, hash_password
from app.models import (
    Base,
    Organization,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.modules.auth.schemas import LoginRequest, RefreshRequest, RegisterRequest
from app.modules.auth.service import login, refresh, register
from app.modules.organizations.schemas import read_autopilot_settings, read_workspace_profile


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return session_factory(), engine


def organization(name: str) -> Organization:
    return Organization(
        name=name,
        country="KZ",
        city="Almaty",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="test",
    )


@pytest.mark.asyncio
async def test_registration_provisions_default_rbac_catalog() -> None:
    session, engine = await make_session()
    async with session:
        response = await register(
            session,
            RegisterRequest(
                email="owner@example.com",
                password="correct-horse-battery-staple",
                full_name="CRM Owner",
                organization_name="Acme",
                country="kz",
                city="Almaty",
                timezone="Asia/Almaty",
                currency="kzt",
                business_type="services",
            ),
        )

        roles = list(
            (
                await session.execute(
                    select(Role).where(Role.organization_id == response.organization_id)
                )
            ).scalars()
        )
        assert {role.key for role in roles} == set(DEFAULT_ROLE_PERMISSIONS)
        assert (
            await session.scalar(select(func.count()).select_from(Permission))
            == len(PERMISSION_KEYS) + 1
        )
        owner_role = next(role for role in roles if role.key == "OWNER")
        owner_permissions = set(
            (
                await session.execute(
                    select(Permission.key)
                    .join(RolePermission, RolePermission.permission_id == Permission.id)
                    .where(RolePermission.role_id == owner_role.id)
                )
            ).scalars()
        )
        assert owner_permissions == {"*"}
        assert (
            await session.scalar(
                select(func.count())
                .select_from(UserRole)
                .where(UserRole.membership_id == response.membership_id)
            )
            == 1
        )
    await engine.dispose()


@pytest.mark.asyncio
async def test_registration_persists_selected_product_profile() -> None:
    session, engine = await make_session()
    async with session:
        response = await register(
            session,
            RegisterRequest(
                email="alfa-owner@example.com",
                password="correct-horse-battery-staple",
                full_name="Alfa Owner",
                organization_name="Учебный центр",
                country="kz",
                city="Шымкент",
                timezone="Asia/Almaty",
                currency="kzt",
                business_type="Подготовительные курсы к ЕНТ",
                workspace_profile="ALFA",
            ),
        )
        organization = await session.get(Organization, response.organization_id)
        assert organization is not None
        assert read_workspace_profile(organization.settings) == "ALFA"
        assert read_autopilot_settings(organization.settings).ai_enabled is False
    await engine.dispose()


@pytest.mark.asyncio
async def test_actor_tenant_is_derived_from_membership_and_forged_values_are_ignored() -> None:
    session, engine = await make_session()
    async with session:
        user_a = User(
            email="a@example.com", password_hash=hash_password("password-for-a"), full_name="A"
        )
        user_b = User(
            email="b@example.com", password_hash=hash_password("password-for-b"), full_name="B"
        )
        org_a = organization("A")
        org_b = organization("B")
        session.add_all([user_a, user_b, org_a, org_b])
        await session.flush()
        membership_a = OrganizationMembership(organization_id=org_a.id, user_id=user_a.id)
        membership_b = OrganizationMembership(organization_id=org_b.id, user_id=user_b.id)
        session.add_all([membership_a, membership_b])
        await session.commit()

        claims = dict(decode_token(create_access_token(user_a.id, membership_a.id)))
        claims["organization_id"] = str(org_b.id)
        forged_org_token = jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)
        actor = await get_actor(session, forged_org_token)
        assert actor.organization_id == org_a.id
        assert actor.tenant.organization_id == org_a.id

        forged_membership_token = create_access_token(user_a.id, membership_b.id)
        with pytest.raises(HTTPException) as error:
            await get_actor(session, forged_membership_token)
        assert error.value.status_code == 403
    await engine.dispose()


@pytest.mark.asyncio
async def test_login_rejects_membership_owned_by_another_user() -> None:
    session, engine = await make_session()
    async with session:
        password = "correct-horse-battery-staple"
        user_a = User(email="a@example.com", password_hash=hash_password(password), full_name="A")
        user_b = User(email="b@example.com", password_hash=hash_password(password), full_name="B")
        org_a = organization("A")
        org_b = organization("B")
        session.add_all([user_a, user_b, org_a, org_b])
        await session.flush()
        membership_a = OrganizationMembership(organization_id=org_a.id, user_id=user_a.id)
        membership_b = OrganizationMembership(organization_id=org_b.id, user_id=user_b.id)
        session.add_all([membership_a, membership_b])
        await session.commit()

        result = await login(
            session,
            LoginRequest(email=user_a.email, password=password, membership_id=membership_a.id),
        )
        assert result.organization_id == org_a.id
        renewed = await refresh(session, RefreshRequest(refresh_token=result.refresh_token))
        assert renewed.membership_id == membership_a.id
        assert decode_token(renewed.access_token)["sub"] == str(user_a.id)

        with pytest.raises(HTTPException) as refresh_error:
            await refresh(session, RefreshRequest(refresh_token=result.access_token))
        assert refresh_error.value.status_code == 401

        with pytest.raises(HTTPException) as error:
            await login(
                session,
                LoginRequest(email=user_a.email, password=password, membership_id=membership_b.id),
            )
        assert error.value.status_code == 403
    await engine.dispose()


def test_access_token_rejects_missing_required_claims() -> None:
    token = jwt.encode(
        {"sub": str(uuid4()), "type": "access"},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(HTTPException) as error:
        decode_token(token)
    assert error.value.status_code == 401
