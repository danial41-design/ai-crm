"""Phase 10 security regression suite.

One file per the attack list in the implementation spec: cross-tenant access, forged
tenant identifiers at every entry point (HTTP payload, LLM tool arguments, worker
principal), token forgery, confirmation bypass and secret disclosure. These assertions
are the ones that must never silently regress, so they are kept together and are run as
an explicit CI job rather than only as part of the full suite.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.context import ActorContext, RecordScope
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    decode_token,
    hash_password,
)
from app.models import (
    AuditLog,
    Automation,
    AutomationExecution,
    AutomationExecutionState,
    Base,
    Lead,
    Organization,
    OrganizationMembership,
    PendingAction,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    Task,
    User,
)
from app.modules.ai_agent.executor import invoke_tool
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.automations.service import run_execution
from app.modules.entities.schemas import ContactPayload
from app.modules.entities.service import create_entity, serialize
from app.modules.leads.schemas import LeadCreate, LeadMove
from app.modules.leads.service import create_lead, get_lead, move_lead
from app.modules.outbox.relay import relay_batch


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


class Tenant:
    """One organization with an owner, a pipeline and a lead."""

    def __init__(self, session: AsyncSession, name: str) -> None:
        self.session = session
        self.name = name

    async def build(self) -> "Tenant":
        organization = Organization(
            name=self.name,
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="agency",
            settings={},
        )
        user = User(
            email=f"{self.name.lower()}@acme-crm.example",
            full_name=f"{self.name} Owner",
            password_hash=hash_password("correct-horse-battery"),
        )
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()

        self.pipeline = Pipeline(
            organization_id=organization.id, name="Sales", entity_type="lead", settings={}
        )
        self.session.add(self.pipeline)
        await self.session.flush()
        self.stage_a = PipelineStage(
            organization_id=organization.id,
            pipeline_id=self.pipeline.id,
            name="New",
            position=0,
            probability=10,
            type="OPEN",
            settings={},
        )
        self.stage_b = PipelineStage(
            organization_id=organization.id,
            pipeline_id=self.pipeline.id,
            name="Won",
            position=1,
            probability=100,
            type="WON",
            settings={},
        )
        self.session.add_all([self.stage_a, self.stage_b])
        await self.session.flush()
        self.session.add(
            PipelineTransition(
                organization_id=organization.id,
                pipeline_id=self.pipeline.id,
                source_stage_id=self.stage_a.id,
                target_stage_id=self.stage_b.id,
                enabled=True,
            )
        )
        self.lead = Lead(
            organization_id=organization.id,
            pipeline_id=self.pipeline.id,
            stage_id=self.stage_a.id,
            title=f"{self.name} lead",
            custom_data={},
        )
        self.session.add(self.lead)
        await self.session.commit()

        self.organization = organization
        self.user = user
        self.membership = membership
        self.actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=organization.id,
            permissions=frozenset({"*"}),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )
        return self


class TwoTenants:
    async def setup(self) -> "TwoTenants":
        self.session, self.engine = await make_session()
        self.a = await Tenant(self.session, "Alpha").build()
        self.b = await Tenant(self.session, "Beta").build()
        return self

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


# --- cross-tenant access ---------------------------------------------------------


@pytest.mark.asyncio
async def test_org_a_cannot_read_org_b_lead() -> None:
    tenants = await TwoTenants().setup()
    try:
        with pytest.raises(HTTPException) as error:
            await get_lead(tenants.session, tenants.a.actor, tenants.b.lead.id)
        assert error.value.status_code == 404
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_org_a_cannot_move_org_b_lead() -> None:
    tenants = await TwoTenants().setup()
    try:
        with pytest.raises(HTTPException) as error:
            await move_lead(
                tenants.session,
                tenants.a.actor,
                tenants.b.lead.id,
                LeadMove.model_validate(
                    {
                        "target_pipeline_id": str(tenants.a.pipeline.id),
                        "target_stage_id": str(tenants.a.stage_b.id),
                        "reason": "cross-tenant attempt",
                    }
                ),
            )
        assert error.value.status_code == 404
        await tenants.session.refresh(tenants.b.lead)
        assert tenants.b.lead.stage_id == tenants.b.stage_a.id
        assert tenants.b.lead.version == 1
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_a_lead_cannot_be_moved_into_another_tenants_pipeline() -> None:
    """The target side of a move is tenant-checked too, not just the subject."""
    tenants = await TwoTenants().setup()
    try:
        with pytest.raises(HTTPException) as error:
            await move_lead(
                tenants.session,
                tenants.a.actor,
                tenants.a.lead.id,
                LeadMove.model_validate(
                    {
                        "target_pipeline_id": str(tenants.b.pipeline.id),
                        "target_stage_id": str(tenants.b.stage_b.id),
                        "reason": "cross-tenant target",
                    }
                ),
            )
        assert error.value.status_code == 422
    finally:
        await tenants.close()


# --- forged tenant identifiers ---------------------------------------------------


@pytest.mark.asyncio
async def test_forged_organization_id_in_a_payload_is_ignored() -> None:
    """Tenant comes from the actor context; a client-supplied one must not be honoured."""
    tenants = await TwoTenants().setup()
    try:
        # The payload model forbids unknown fields, so the forgery never even parses.
        with pytest.raises(ValidationError):
            ContactPayload.model_validate(
                {
                    "first_name": "Mallory",
                    "organization_id": str(tenants.b.organization.id),
                }
            )
        created = await create_entity(
            tenants.session,
            tenants.a.actor,
            "contacts",
            ContactPayload.model_validate({"first_name": "Mallory"}),
        )
        assert created["organization_id"] == str(tenants.a.organization.id)
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_forged_tenant_in_llm_tool_arguments_is_rejected() -> None:
    """A model that tries to smuggle tenant or actor fields fails schema validation."""
    tenants = await TwoTenants().setup()
    try:
        for forged in (
            {"organization_id": str(tenants.b.organization.id)},
            {"actor_user_id": str(tenants.b.user.id)},
            {"membership_id": str(tenants.b.membership.id)},
            {"permissions": ["*"]},
        ):
            with pytest.raises(HTTPException) as error:
                await invoke_tool(
                    tenants.session, tenants.a.actor, "search_leads", dict(forged)
                )
            assert error.value.status_code == 422
            assert error.value.detail["code"] == "VALIDATION_ERROR"
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_a_read_tool_only_returns_the_actors_own_tenant() -> None:
    tenants = await TwoTenants().setup()
    try:
        result = await invoke_tool(tenants.session, tenants.a.actor, "search_leads", {})
        titles = {row["title"] for row in result["data"]}
        assert titles == {"Alpha lead"}
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_worker_refuses_a_principal_from_another_tenant() -> None:
    """A forged principal on a background job must not grant that tenant's authority."""
    tenants = await TwoTenants().setup()
    try:
        with pytest.raises(PrincipalUnavailable):
            await resolve_principal(
                tenants.session,
                tenants.a.organization.id,
                tenants.b.membership.id,
            )
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_an_automation_with_a_foreign_principal_cannot_act() -> None:
    tenants = await TwoTenants().setup()
    try:
        automation = Automation(
            organization_id=tenants.a.organization.id,
            # Forged: a membership that belongs to the other tenant.
            created_by_membership_id=tenants.b.membership.id,
            name="Cross-tenant automation",
            status="ACTIVE",
            trigger={"event": "lead.created"},
            conditions={},
            delay={},
            actions=[{"type": "create_task", "title": "Should never run"}],
        )
        tenants.session.add(automation)
        await tenants.session.commit()

        await create_lead(
            tenants.session,
            tenants.a.actor,
            LeadCreate.model_validate(
                {
                    "title": "Trigger",
                    "pipeline_id": str(tenants.a.pipeline.id),
                    "stage_id": str(tenants.a.stage_a.id),
                }
            ),
        )
        await relay_batch(tenants.session)
        execution = await tenants.session.scalar(select(AutomationExecution))
        assert execution is not None
        result = await run_execution(tenants.session, execution.id)

        assert result["status"] == "failed"
        assert result["reason"] == "PRINCIPAL_UNAVAILABLE"
        assert await tenants.session.scalar(select(func.count()).select_from(Task)) == 0
    finally:
        await tenants.close()


# --- token forgery ---------------------------------------------------------------


def test_a_token_signed_with_another_secret_is_rejected() -> None:
    forged = jwt.encode(
        {
            "sub": str(uuid4()),
            "membership_id": str(uuid4()),
            "type": "access",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        "an-attacker-secret-of-sufficient-length",
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(HTTPException) as error:
        decode_token(forged)
    assert error.value.status_code == 401


def test_an_expired_token_is_rejected() -> None:
    expired = jwt.encode(
        {
            "sub": str(uuid4()),
            "membership_id": str(uuid4()),
            "type": "access",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": datetime.now(UTC) - timedelta(hours=2),
            "exp": datetime.now(UTC) - timedelta(hours=1),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(HTTPException) as error:
        decode_token(expired)
    assert error.value.status_code == 401


def test_a_token_for_a_different_audience_or_issuer_is_rejected() -> None:
    for overrides in ({"aud": "another-api"}, {"iss": "another-issuer"}):
        claims: dict[str, Any] = {
            "sub": str(uuid4()),
            "membership_id": str(uuid4()),
            "type": "access",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=30),
            **overrides,
        }
        token = jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)
        with pytest.raises(HTTPException) as error:
            decode_token(token)
        assert error.value.status_code == 401


def test_a_refresh_token_cannot_be_used_as_an_access_token() -> None:
    token = create_refresh_token(uuid4(), uuid4())
    with pytest.raises(HTTPException) as error:
        decode_token(token)
    assert error.value.status_code == 401


def test_an_access_token_cannot_be_used_as_a_refresh_token() -> None:
    with pytest.raises(HTTPException) as error:
        decode_refresh_token(create_access_token(uuid4(), uuid4()))
    assert error.value.status_code == 401


def test_an_unsigned_token_is_rejected() -> None:
    """`alg: none` must never be accepted."""
    unsigned = jwt.encode(
        {
            "sub": str(uuid4()),
            "membership_id": str(uuid4()),
            "type": "access",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        key="",
        algorithm="none",
    )
    with pytest.raises(HTTPException) as error:
        decode_token(unsigned)
    assert error.value.status_code == 401


def test_a_genuine_token_round_trips() -> None:
    user_id, membership_id = uuid4(), uuid4()
    claims = decode_token(create_access_token(user_id, membership_id))
    assert UUID(claims["sub"]) == user_id
    assert UUID(claims["membership_id"]) == membership_id


# --- confirmation bypass ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_write_tool_cannot_execute_without_confirmation() -> None:
    tenants = await TwoTenants().setup()
    try:
        result = await invoke_tool(
            tenants.session,
            tenants.a.actor,
            "move_lead",
            {
                "lead_id": str(tenants.a.lead.id),
                "target_pipeline_id": str(tenants.a.pipeline.id),
                "target_stage_id": str(tenants.a.stage_b.id),
                "reason": "direct invoke",
            },
        )
        assert result["status"] == "confirmation_required"
        await tenants.session.refresh(tenants.a.lead)
        assert tenants.a.lead.stage_id == tenants.a.stage_a.id
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_a_destructive_tool_cannot_execute_without_confirmation() -> None:
    tenants = await TwoTenants().setup()
    try:
        result = await invoke_tool(
            tenants.session,
            tenants.a.actor,
            "delete_lead",
            {"lead_id": str(tenants.a.lead.id), "reason": "direct invoke"},
        )
        assert result["status"] == "confirmation_required"
        assert await tenants.session.get(Lead, tenants.a.lead.id) is not None
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_another_tenant_cannot_confirm_a_pending_action() -> None:
    tenants = await TwoTenants().setup()
    try:
        from app.modules.ai_agent.executor import confirm_and_execute

        pending = await invoke_tool(
            tenants.session,
            tenants.a.actor,
            "move_lead",
            {
                "lead_id": str(tenants.a.lead.id),
                "target_pipeline_id": str(tenants.a.pipeline.id),
                "target_stage_id": str(tenants.a.stage_b.id),
                "reason": "confirm me",
            },
        )
        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(
                tenants.session, tenants.b.actor, UUID(pending["pending_action_id"])
            )
        assert error.value.status_code == 404
        await tenants.session.refresh(tenants.a.lead)
        assert tenants.a.lead.stage_id == tenants.a.stage_a.id
    finally:
        await tenants.close()


# --- secret disclosure -----------------------------------------------------------


@pytest.mark.asyncio
async def test_password_hashes_never_reach_serialized_output() -> None:
    tenants = await TwoTenants().setup()
    try:
        serialized = serialize(tenants.a.user)
        assert "password_hash" in serialized  # the model does carry it
        # ...but no CRM entity payload, audit record or pending action ever does.
        contact = await create_entity(
            tenants.session,
            tenants.a.actor,
            "contacts",
            ContactPayload.model_validate({"first_name": "Alice"}),
        )
        assert "password" not in str(contact).lower()
        audits = list(
            (await tenants.session.execute(select(AuditLog))).scalars()
        )
        assert audits
        assert all("password" not in str(row.new_values or {}).lower() for row in audits)
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_a_confirmation_preview_never_echoes_a_secret() -> None:
    tenants = await TwoTenants().setup()
    try:
        result = await invoke_tool(
            tenants.session,
            tenants.a.actor,
            "create_employee",
            {
                "email": "new@acme-crm.example",
                "full_name": "New Person",
                "role_key": "MANAGER",
            },
        )
        action = await tenants.session.scalar(select(PendingAction))
        assert action is not None
        assert "password" not in str(action.preview).lower()
        assert "password_hash" not in str(result).lower()
    finally:
        await tenants.close()


# --- fail-closed defaults --------------------------------------------------------


def test_permission_denied_fails_closed() -> None:
    limited = ActorContext(
        uuid4(), uuid4(), uuid4(), frozenset({"contacts.read"}), frozenset({"EMPLOYEE"}),
        RecordScope.ASSIGNED,
    )
    with pytest.raises(HTTPException) as error:
        limited.require("contacts.delete")
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_an_unregistered_tool_is_refused() -> None:
    tenants = await TwoTenants().setup()
    try:
        with pytest.raises(HTTPException) as error:
            await invoke_tool(tenants.session, tenants.a.actor, "run_sql", {"q": "DROP TABLE"})
        assert error.value.status_code == 404
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_an_assigned_scope_actor_cannot_see_other_peoples_records() -> None:
    tenants = await TwoTenants().setup()
    try:
        scoped = ActorContext(
            user_id=tenants.a.user.id,
            membership_id=tenants.a.membership.id,
            organization_id=tenants.a.organization.id,
            permissions=frozenset({"leads.read"}),
            role_keys=frozenset({"EMPLOYEE"}),
            record_scope=RecordScope.ASSIGNED,
        )
        # The tenant's lead has no responsible membership, so it is out of scope.
        with pytest.raises(HTTPException) as error:
            await get_lead(tenants.session, scoped, tenants.a.lead.id)
        assert error.value.status_code == 404
    finally:
        await tenants.close()


@pytest.mark.asyncio
async def test_an_automation_execution_stays_inside_its_own_tenant() -> None:
    """An event in one tenant must never schedule another tenant's automation."""
    tenants = await TwoTenants().setup()
    try:
        tenants.session.add(
            Automation(
                organization_id=tenants.b.organization.id,
                created_by_membership_id=tenants.b.membership.id,
                name="Beta automation",
                status="ACTIVE",
                trigger={"event": "lead.created"},
                conditions={},
                delay={},
                actions=[{"type": "create_task", "title": "Beta task"}],
            )
        )
        await tenants.session.commit()

        await create_lead(
            tenants.session,
            tenants.a.actor,
            LeadCreate.model_validate(
                {
                    "title": "Alpha trigger",
                    "pipeline_id": str(tenants.a.pipeline.id),
                    "stage_id": str(tenants.a.stage_a.id),
                }
            ),
        )
        result = await relay_batch(tenants.session)
        assert result["scheduled"] == 0
        assert (
            await tenants.session.scalar(
                select(func.count()).select_from(AutomationExecution)
            )
            == 0
        )
        assert AutomationExecutionState.SCHEDULED  # enum stays referenced for clarity
    finally:
        await tenants.close()
