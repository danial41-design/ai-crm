"""Phase 4 HITL protocol tests.

Covers the required matrix from docs/hitl.md: confirmation gating per risk class,
double confirmation, replay, expiry, wrong actor/tenant, stale versions, bulk drift
and cancellation leaving CRM state untouched.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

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

from app.core.context import ActorContext, RecordScope
from app.models import (
    AuditLog,
    Automation,
    Base,
    CustomField,
    Lead,
    Organization,
    OrganizationMembership,
    PendingAction,
    PendingState,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    RiskLevel,
    User,
)
from app.modules.ai_agent.executor import confirm_and_execute, invoke_tool
from app.modules.ai_agent.provider import AIProviderUnavailable
from app.modules.ai_agent.registry import REGISTRY, ConfirmationPolicy
from app.modules.hitl.service import (
    cancel_pending_action,
    expire_stale_actions,
    get_pending_action,
    list_pending_actions,
)
from app.modules.onboarding import service as onboarding_service
from app.modules.onboarding.service import apply_preview, create_preview
from app.shared.time import utcnow


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


def actor_for(
    organization_id: UUID, user_id: UUID, membership_id: UUID, permissions: set[str] | None = None
) -> ActorContext:
    return ActorContext(
        user_id=user_id,
        membership_id=membership_id,
        organization_id=organization_id,
        permissions=frozenset(permissions or {"*"}),
        role_keys=frozenset({"OWNER"}),
        record_scope=RecordScope.ALL,
    )


class Fixture:
    """One organization with a two-stage pipeline, one FSM transition and one lead."""

    def __init__(self) -> None:
        self.session: AsyncSession
        self.engine: AsyncEngine
        self.actor: ActorContext
        self.lead: Lead
        self.pipeline: Pipeline
        self.new_stage: PipelineStage
        self.won_stage: PipelineStage

    async def setup(self, *, with_transition: bool = True) -> "Fixture":
        self.session, self.engine = await make_session()
        organization = Organization(
            name="Acme",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="test",
        )
        user = User(email="owner@acme.test", full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()
        self.actor = actor_for(organization.id, user.id, membership.id)

        self.pipeline = Pipeline(
            organization_id=organization.id, name="Sales", entity_type="lead", settings={}
        )
        self.session.add(self.pipeline)
        await self.session.flush()
        self.new_stage = PipelineStage(
            organization_id=organization.id,
            pipeline_id=self.pipeline.id,
            name="New",
            position=0,
            probability=10,
            type="OPEN",
            settings={},
        )
        self.won_stage = PipelineStage(
            organization_id=organization.id,
            pipeline_id=self.pipeline.id,
            name="Won",
            position=1,
            probability=100,
            type="WON",
            settings={},
        )
        self.session.add_all([self.new_stage, self.won_stage])
        await self.session.flush()
        if with_transition:
            self.session.add(
                PipelineTransition(
                    organization_id=organization.id,
                    pipeline_id=self.pipeline.id,
                    source_stage_id=self.new_stage.id,
                    target_stage_id=self.won_stage.id,
                    enabled=True,
                )
            )
        self.lead = Lead(
            organization_id=organization.id,
            pipeline_id=self.pipeline.id,
            stage_id=self.new_stage.id,
            title="First lead",
            custom_data={},
        )
        self.session.add(self.lead)
        await self.session.commit()
        return self

    def move_arguments(self) -> dict[str, Any]:
        return {
            "lead_id": str(self.lead.id),
            "target_pipeline_id": str(self.pipeline.id),
            "target_stage_id": str(self.won_stage.id),
            "reason": "Client signed",
        }

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


# --- registry-level policy -------------------------------------------------------


def test_reads_do_not_require_confirmation() -> None:
    reads = [tool for tool in REGISTRY.values() if tool.risk == RiskLevel.READ]
    assert reads
    assert all(tool.confirmation == ConfirmationPolicy.NEVER for tool in reads)


def test_write_destructive_and_bulk_tools_require_confirmation() -> None:
    guarded = [
        tool
        for tool in REGISTRY.values()
        if tool.risk in {RiskLevel.WRITE, RiskLevel.DESTRUCTIVE, RiskLevel.BULK}
    ]
    assert guarded
    assert all(tool.confirmation != ConfirmationPolicy.NEVER for tool in guarded)


def test_move_lead_is_policy_bound() -> None:
    assert REGISTRY["move_lead"].confirmation == ConfirmationPolicy.POLICY_BOUND


# --- confirmation gating ---------------------------------------------------------


@pytest.mark.asyncio
async def test_write_tool_creates_pending_action_without_mutating() -> None:
    fixture = await (Fixture()).setup()
    try:
        result = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        assert result["status"] == "confirmation_required"
        assert result["preview"]["to"]["stage_name"] == "Won"
        assert result["preview"]["from"]["stage_name"] == "New"
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
        assert fixture.lead.version == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_unknown_secret_argument_is_rejected_before_preview() -> None:
    fixture = await (Fixture()).setup()
    try:
        with pytest.raises(HTTPException) as error:
            await invoke_tool(
                fixture.session,
                fixture.actor,
                "create_employee",
                {
                    "email": "new@gmail.com",
                    "full_name": "New Employee",
                    "role_key": "MANAGER",
                    "password": "s3",
                },
            )
        assert error.value.status_code == 422
        assert error.value.detail["code"] == "VALIDATION_ERROR"
        assert await fixture.session.scalar(select(func.count()).select_from(PendingAction)) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_destructive_tool_gets_a_shorter_expiry_than_a_write() -> None:
    fixture = await (Fixture()).setup()
    try:
        write = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        destructive = await invoke_tool(
            fixture.session, fixture.actor, "delete_lead", {"lead_id": str(fixture.lead.id)}
        )
        assert destructive["expires_at"] < write["expires_at"]
        assert "Deletion is irreversible" in destructive["warnings"]
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_read_tool_creates_no_pending_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        result = await invoke_tool(fixture.session, fixture.actor, "search_leads", {})
        assert result["status"] == "success"
        count = await fixture.session.scalar(select(func.count()).select_from(PendingAction))
        assert count == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_confirmation_executes_the_previewed_move() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        result = await confirm_and_execute(
            fixture.session,
            fixture.actor,
            UUID(pending["pending_action_id"]),
            pending["expected_version"],
        )
        assert result["status"] == "success"
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.won_stage.id
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None and action.state == PendingState.SUCCEEDED
        assert action.result is not None and action.completed_at is not None
    finally:
        await fixture.close()


# --- replay, double click, expiry ------------------------------------------------


@pytest.mark.asyncio
async def test_second_confirmation_is_rejected_and_does_not_re_execute() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        action_id = UUID(pending["pending_action_id"])
        await confirm_and_execute(
            fixture.session, fixture.actor, action_id, pending["expected_version"]
        )
        await fixture.session.refresh(fixture.lead)
        version_after_first = fixture.lead.version

        with pytest.raises(HTTPException) as replay:
            await confirm_and_execute(fixture.session, fixture.actor, action_id)
        assert replay.value.status_code == 409
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.version == version_after_first
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_resolved_action_can_be_read_back_without_re_execution() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        action_id = UUID(pending["pending_action_id"])
        await confirm_and_execute(
            fixture.session, fixture.actor, action_id, pending["expected_version"]
        )
        await fixture.session.refresh(fixture.lead)
        version_after_first = fixture.lead.version

        action = await get_pending_action(fixture.session, fixture.actor, action_id)
        assert action.state == PendingState.SUCCEEDED
        assert action.result is not None
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.version == version_after_first
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_stale_expected_version_is_rejected() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(
                fixture.session,
                fixture.actor,
                UUID(pending["pending_action_id"]),
                pending["expected_version"] + 5,
            )
        assert error.value.status_code == 409
        assert "version mismatch" in str(error.value.detail)
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_expired_action_cannot_be_confirmed() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None
        action.expires_at = utcnow() - timedelta(seconds=1)
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(fixture.session, fixture.actor, action.id)
        assert error.value.status_code == 409
        await fixture.session.refresh(action)
        assert action.state == PendingState.EXPIRED
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_expiry_sweeper_resolves_abandoned_confirmations() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None
        action.expires_at = utcnow() - timedelta(seconds=1)
        await fixture.session.commit()

        assert await expire_stale_actions(fixture.session) == 1
        await fixture.session.refresh(action)
        assert action.state == PendingState.EXPIRED
    finally:
        await fixture.close()


# --- actor and tenant binding ----------------------------------------------------


@pytest.mark.asyncio
async def test_another_user_in_the_same_tenant_cannot_confirm() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        other_user = User(email="other@acme.test", full_name="Other", password_hash="x")
        fixture.session.add(other_user)
        await fixture.session.flush()
        other_membership = OrganizationMembership(
            organization_id=fixture.actor.organization_id, user_id=other_user.id
        )
        fixture.session.add(other_membership)
        await fixture.session.commit()
        intruder = actor_for(fixture.actor.organization_id, other_user.id, other_membership.id)

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(fixture.session, intruder, UUID(pending["pending_action_id"]))
        assert error.value.status_code == 404
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_another_tenant_cannot_see_or_confirm_the_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        foreign = actor_for(uuid4(), fixture.actor.user_id, fixture.actor.membership_id)

        with pytest.raises(HTTPException) as read_error:
            await get_pending_action(fixture.session, foreign, UUID(pending["pending_action_id"]))
        assert read_error.value.status_code == 404
        with pytest.raises(HTTPException) as confirm_error:
            await confirm_and_execute(fixture.session, foreign, UUID(pending["pending_action_id"]))
        assert confirm_error.value.status_code == 404
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_permission_revoked_after_the_preview_blocks_execution() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        demoted = actor_for(
            fixture.actor.organization_id,
            fixture.actor.user_id,
            fixture.actor.membership_id,
            permissions={"ai.use", "leads.read"},
        )
        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(
                fixture.session,
                demoted,
                UUID(pending["pending_action_id"]),
                pending["expected_version"],
            )
        assert error.value.status_code == 403
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id

        # The refused confirmation must not strand the action mid-flight.
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None and action.state == PendingState.PENDING
        confirmed = await confirm_and_execute(
            fixture.session,
            fixture.actor,
            UUID(pending["pending_action_id"]),
            pending["expected_version"],
        )
        assert confirmed["status"] == "success"
    finally:
        await fixture.close()


# --- drift and tampering ---------------------------------------------------------


@pytest.mark.asyncio
async def test_stale_entity_version_invalidates_the_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        fixture.lead.title = "Renamed by a colleague"
        fixture.lead.version += 1
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(
                fixture.session,
                fixture.actor,
                UUID(pending["pending_action_id"]),
                pending["expected_version"],
            )
        assert error.value.status_code == 409
        assert error.value.detail["code"] == "PENDING_ACTION_INVALIDATED"
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None and action.state == PendingState.INVALIDATED
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_tampered_command_payload_invalidates_the_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None
        arguments = dict(action.command["arguments"])
        arguments["target_stage_id"] = str(fixture.new_stage.id)
        action.command = {"arguments": arguments}
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(fixture.session, fixture.actor, action.id)
        assert error.value.status_code == 409
        await fixture.session.refresh(action)
        assert action.state == PendingState.INVALIDATED
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_deleted_target_invalidates_the_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        await fixture.session.delete(fixture.lead)
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(
                fixture.session, fixture.actor, UUID(pending["pending_action_id"])
            )
        assert "no longer exists" in str(error.value.detail)
    finally:
        await fixture.close()


# --- bulk safeguards -------------------------------------------------------------


@pytest.mark.asyncio
async def test_bulk_preview_freezes_the_selection_and_reports_rejects() -> None:
    fixture = await (Fixture()).setup(with_transition=False)
    try:
        second = Lead(
            organization_id=fixture.actor.organization_id,
            pipeline_id=fixture.pipeline.id,
            stage_id=fixture.new_stage.id,
            title="Second lead",
            custom_data={},
        )
        fixture.session.add(second)
        await fixture.session.commit()

        pending = await invoke_tool(
            fixture.session,
            fixture.actor,
            "bulk_move_leads",
            {
                "lead_ids": [str(fixture.lead.id), str(second.id)],
                "target_pipeline_id": str(fixture.pipeline.id),
                "target_stage_id": str(fixture.won_stage.id),
                "reason": "Quarter close",
            },
        )
        assert pending["affected_count"] == 2
        assert pending["preview"]["expected_success_count"] == 0
        assert len(pending["preview"]["expected_rejects"]) == 2
        action = await fixture.session.get(PendingAction, UUID(pending["pending_action_id"]))
        assert action is not None and action.selection_fingerprint
        assert action.criteria == {
            "lead_ids": [str(fixture.lead.id), str(second.id)],
        }
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_bulk_selection_drift_invalidates_the_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        second = Lead(
            organization_id=fixture.actor.organization_id,
            pipeline_id=fixture.pipeline.id,
            stage_id=fixture.new_stage.id,
            title="Second lead",
            custom_data={},
        )
        fixture.session.add(second)
        await fixture.session.commit()

        pending = await invoke_tool(
            fixture.session,
            fixture.actor,
            "bulk_move_leads",
            {
                "lead_ids": [str(fixture.lead.id), str(second.id)],
                "target_pipeline_id": str(fixture.pipeline.id),
                "target_stage_id": str(fixture.won_stage.id),
                "reason": "Quarter close",
            },
        )
        await fixture.session.delete(second)
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(
                fixture.session,
                fixture.actor,
                UUID(pending["pending_action_id"]),
                pending["expected_version"],
            )
        assert error.value.status_code == 409
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_bulk_selection_beyond_the_tenant_limit_is_refused() -> None:
    fixture = await (Fixture()).setup()
    try:
        with pytest.raises(HTTPException) as error:
            await invoke_tool(
                fixture.session,
                fixture.actor,
                "bulk_move_leads",
                {
                    "lead_ids": [str(uuid4()) for _ in range(501)],
                    "target_pipeline_id": str(fixture.pipeline.id),
                    "target_stage_id": str(fixture.won_stage.id),
                },
            )
        assert error.value.status_code == 422
    finally:
        await fixture.close()


# --- cancellation and idempotency ------------------------------------------------


@pytest.mark.asyncio
async def test_cancellation_leaves_crm_state_untouched_and_blocks_confirmation() -> None:
    fixture = await (Fixture()).setup()
    try:
        pending = await invoke_tool(
            fixture.session, fixture.actor, "move_lead", fixture.move_arguments()
        )
        action_id = UUID(pending["pending_action_id"])
        cancelled = await cancel_pending_action(
            fixture.session, fixture.actor, action_id, pending["expected_version"]
        )
        assert cancelled.state == PendingState.CANCELLED

        with pytest.raises(HTTPException) as error:
            await confirm_and_execute(fixture.session, fixture.actor, action_id)
        assert error.value.status_code == 409
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
        audit = await fixture.session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "pending_action.cancel")
        )
        assert audit == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_repeated_invoke_with_one_idempotency_key_reuses_the_pending_action() -> None:
    fixture = await (Fixture()).setup()
    try:
        first = await invoke_tool(
            fixture.session,
            fixture.actor,
            "move_lead",
            fixture.move_arguments(),
            idempotency_key="cmdk-1",
        )
        second = await invoke_tool(
            fixture.session,
            fixture.actor,
            "move_lead",
            fixture.move_arguments(),
            idempotency_key="cmdk-1",
        )
        assert first["pending_action_id"] == second["pending_action_id"]
        count = await fixture.session.scalar(select(func.count()).select_from(PendingAction))
        assert count == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_reusing_an_idempotency_key_after_execution_is_refused() -> None:
    fixture = await (Fixture()).setup()
    try:
        first = await invoke_tool(
            fixture.session,
            fixture.actor,
            "move_lead",
            fixture.move_arguments(),
            idempotency_key="cmdk-2",
        )
        await confirm_and_execute(
            fixture.session,
            fixture.actor,
            UUID(first["pending_action_id"]),
            first["expected_version"],
        )
        with pytest.raises(HTTPException) as error:
            await invoke_tool(
                fixture.session,
                fixture.actor,
                "move_lead",
                fixture.move_arguments(),
                idempotency_key="cmdk-2",
            )
        assert error.value.status_code == 409
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_listing_only_returns_the_actors_own_open_confirmations() -> None:
    fixture = await (Fixture()).setup()
    try:
        await invoke_tool(fixture.session, fixture.actor, "move_lead", fixture.move_arguments())
        mine = await list_pending_actions(fixture.session, fixture.actor)
        assert len(mine) == 1

        other_user = User(email="peer@acme.test", full_name="Peer", password_hash="x")
        fixture.session.add(other_user)
        await fixture.session.flush()
        other_membership = OrganizationMembership(
            organization_id=fixture.actor.organization_id, user_id=other_user.id
        )
        fixture.session.add(other_membership)
        await fixture.session.commit()
        peer = actor_for(fixture.actor.organization_id, other_user.id, other_membership.id)
        assert await list_pending_actions(fixture.session, peer) == []
    finally:
        await fixture.close()


# --- AI onboarding blueprint (BULK, confirmation always) --------------------------


async def _onboarding_preview(fixture: Fixture, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    async def unavailable(**_: Any) -> dict[str, Any]:
        raise AIProviderUnavailable("no key in tests")

    monkeypatch.setattr(onboarding_service, "structured_response", unavailable)
    return await create_preview(fixture.session, fixture.actor, "Аутсорсинговая веб-студия")


async def _crm_object_counts(fixture: Fixture) -> tuple[int, int, int]:
    pipelines = await fixture.session.scalar(select(func.count()).select_from(Pipeline))
    fields = await fixture.session.scalar(select(func.count()).select_from(CustomField))
    automations = await fixture.session.scalar(select(func.count()).select_from(Automation))
    return int(pipelines or 0), int(fields or 0), int(automations or 0)


@pytest.mark.asyncio
async def test_onboarding_preview_creates_no_crm_objects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await (Fixture()).setup()
    try:
        before = await _crm_object_counts(fixture)
        preview = await _onboarding_preview(fixture, monkeypatch)
        assert preview["provider"] == "deterministic_fallback"
        assert await _crm_object_counts(fixture) == before
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_onboarding_apply_is_atomic_and_cannot_be_replayed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await (Fixture()).setup()
    try:
        preview = await _onboarding_preview(fixture, monkeypatch)
        pipelines_before, _, _ = await _crm_object_counts(fixture)
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["status"] == "success"
        pipelines_after, fields_after, automations_after = await _crm_object_counts(fixture)
        assert pipelines_after == pipelines_before + 1
        assert fields_after == len(preview["blueprint"]["custom_fields"])
        assert automations_after == len(preview["blueprint"]["automations"])

        with pytest.raises(HTTPException) as replay:
            await apply_preview(fixture.session, fixture.actor, UUID(preview["pending_action_id"]))
        assert replay.value.status_code == 409
        assert await _crm_object_counts(fixture) == (
            pipelines_after,
            fields_after,
            automations_after,
        )
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_cancelled_onboarding_creates_zero_crm_objects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await (Fixture()).setup()
    try:
        preview = await _onboarding_preview(fixture, monkeypatch)
        before = await _crm_object_counts(fixture)
        await cancel_pending_action(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        with pytest.raises(HTTPException) as error:
            await apply_preview(fixture.session, fixture.actor, UUID(preview["pending_action_id"]))
        assert error.value.status_code == 409
        assert await _crm_object_counts(fixture) == before
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_expired_onboarding_creates_zero_crm_objects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await (Fixture()).setup()
    try:
        preview = await _onboarding_preview(fixture, monkeypatch)
        before = await _crm_object_counts(fixture)
        action = await fixture.session.get(PendingAction, UUID(preview["pending_action_id"]))
        assert action is not None
        action.expires_at = utcnow() - timedelta(seconds=1)
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await apply_preview(fixture.session, fixture.actor, action.id)
        assert error.value.status_code == 409
        assert await _crm_object_counts(fixture) == before
    finally:
        await fixture.close()
