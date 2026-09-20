from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import Base, Integration, Organization
from app.modules.integrations.service import _hash_token, authenticate_webhook
from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    write_autopilot_settings,
    write_workspace_profile,
)
from app.modules.platform_admin.router import (
    KasatorStateUpdate,
    delete_organization,
    update_kasator,
)


def make_organization(name: str, profile: str) -> Organization:
    settings = write_workspace_profile({}, profile)  # type: ignore[arg-type]
    settings = write_autopilot_settings(settings, AutopilotOrgSettings(ai_enabled=True))
    return Organization(
        name=name,
        country="KZ",
        city="Almaty",
        timezone="Asia/Almaty",
        currency="KZT",
        business_type="test",
        settings=settings,
    )


def actor_for(organization_id):
    return ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=organization_id,
        permissions=frozenset({"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=RecordScope.ALL,
    )


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_alfa_workspace_cannot_enable_kasator(session):
    organization = make_organization("Alfa only", "ALFA")
    session.add(organization)
    await session.commit()

    with pytest.raises(HTTPException) as raised:
        await update_kasator(
            organization.id,
            KasatorStateUpdate(enabled=True),
            actor_for(uuid4()),
            session,
        )

    assert raised.value.status_code == 409


@pytest.mark.asyncio
async def test_alfa_workspace_rejects_old_iflow_webhook(session):
    organization = make_organization("Alfa only", "ALFA")
    session.add(organization)
    await session.flush()
    token = "secret"
    integration = Integration(
        organization_id=organization.id,
        provider="waha",
        status="CONNECTED",
        config={"webhook_token_hash": _hash_token(token)},
    )
    session.add(integration)
    await session.commit()

    with pytest.raises(HTTPException) as raised:
        await authenticate_webhook(session, integration.id, token)

    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_platform_admin_can_delete_another_organization(session):
    admin_organization = make_organization("Admin", "IFLOW")
    target = make_organization("Delete me", "ALFA")
    session.add_all([admin_organization, target])
    await session.commit()
    target_id = target.id

    await delete_organization(target_id, actor_for(admin_organization.id), session)

    assert await session.get(Organization, target_id) is None
