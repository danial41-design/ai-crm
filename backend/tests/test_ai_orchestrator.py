"""Phase 6 orchestrator tests.

Covers the contracts from docs/ai-architecture.md: typed registry-normalized plans,
clarification instead of guessing, HITL routing, truthful failure reporting, durable
execution records and tenant-bound conversation access.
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
    AIActivity,
    AIExecution,
    AIPendingTask,
    AIToolExecution,
    Base,
    Contact,
    ExecutionState,
    Lead,
    LeadAutopilotState,
    Organization,
    OrganizationMembership,
    PendingAction,
    PendingTaskState,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    RiskLevel,
    ToolExecutionState,
    User,
)
from app.modules.ai_agent import composer, planner
from app.modules.ai_agent.clarification import expire_pending_tasks, open_pending_task
from app.modules.ai_agent.conversations import list_messages
from app.modules.ai_agent.executions import list_tool_executions, load_execution
from app.modules.ai_agent.executor import confirm_and_execute, invoke_tool
from app.modules.ai_agent.orchestrator import run_command
from app.modules.ai_agent.plan import (
    FailurePolicy,
    PlanDraft,
    missing_required_fields,
    normalize_plan,
)
from app.modules.ai_agent.provider import AIProviderUnavailable
from app.modules.ai_agent.registry import REGISTRY
from app.modules.ai_agent.stream import execution_events
from app.modules.operator_intelligence.router import classify_request
from app.modules.pipelines.stage_config import StageConfig, write_stage_config
from app.shared.time import as_utc, utcnow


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
    """One organization, a two-stage lead pipeline with an FSM edge, and one lead."""

    async def setup(self) -> "Fixture":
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

    def move_draft(self) -> dict[str, Any]:
        return {
            "intent": "move_lead",
            "confidence": 0.95,
            "clarification": None,
            "steps": [
                {
                    "step_id": "s1",
                    "tool": "move_lead",
                    "arguments": {
                        "lead_id": str(self.lead.id),
                        "target_pipeline_id": str(self.pipeline.id),
                        "target_stage_id": str(self.won_stage.id),
                        "reason": "Клиент подписал договор",
                    },
                    "dependencies": [],
                    "atomic_group": None,
                }
            ],
        }

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


def stub_planner(monkeypatch: pytest.MonkeyPatch, draft: dict[str, Any]) -> None:
    """Replace only the model call; every server-side gate still runs."""

    async def fake(**kwargs: Any) -> dict[str, Any]:
        if kwargs.get("name") == "ai_operator_intent":
            return {"intent": "CRM_OPERATION", "confidence": 0.99}
        return draft

    monkeypatch.setattr(planner, "structured_response", fake)
    monkeypatch.setattr(composer, "structured_response", _unavailable)


async def _unavailable(**_: Any) -> dict[str, Any]:
    raise AIProviderUnavailable("no key in tests")


# --- plan normalization ----------------------------------------------------------


def test_plan_normalization_takes_risk_and_version_from_the_registry() -> None:
    draft = PlanDraft.model_validate(
        {
            "intent": "delete a lead",
            "confidence": 0.9,
            "steps": [
                {
                    "step_id": "s1",
                    "tool": "delete_lead",
                    "arguments": {"lead_id": str(uuid4()), "reason": "spam"},
                }
            ],
        }
    )
    plan = normalize_plan(draft)
    descriptor = REGISTRY["delete_lead"]
    assert plan.steps[0].risk == descriptor.risk_level == RiskLevel.DESTRUCTIVE
    assert plan.steps[0].tool_version == descriptor.version
    assert plan.steps[0].failure_policy == FailurePolicy.ABORT
    assert plan.steps[0].preconditions == sorted(descriptor.required_permissions)


def test_read_steps_do_not_abort_the_plan() -> None:
    draft = PlanDraft.model_validate(
        {
            "intent": "search",
            "confidence": 0.9,
            "steps": [{"step_id": "s1", "tool": "search_leads", "arguments": {}}],
        }
    )
    assert normalize_plan(draft).steps[0].failure_policy == FailurePolicy.CONTINUE


def test_unregistered_tool_is_refused() -> None:
    draft = PlanDraft.model_validate(
        {
            "intent": "sql",
            "confidence": 1.0,
            "steps": [{"step_id": "s1", "tool": "run_sql", "arguments": {"q": "DROP TABLE leads"}}],
        }
    )
    with pytest.raises(HTTPException) as error:
        normalize_plan(draft)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "UNREGISTERED_TOOL"


def test_dangling_dependency_is_refused() -> None:
    draft = PlanDraft.model_validate(
        {
            "intent": "search",
            "confidence": 0.9,
            "steps": [
                {
                    "step_id": "s2",
                    "tool": "search_leads",
                    "arguments": {},
                    "dependencies": ["s1"],
                }
            ],
        }
    )
    with pytest.raises(HTTPException) as error:
        normalize_plan(draft)
    assert error.value.detail["code"] == "INVALID_PLAN"


def test_missing_required_fields_are_detected_not_defaulted() -> None:
    missing = missing_required_fields(REGISTRY["move_lead"], {"lead_id": str(uuid4())})
    assert "target_stage_id" in missing
    assert "target_pipeline_id" in missing


def test_invalid_model_placeholder_ids_become_clarification() -> None:
    draft = PlanDraft.model_validate(
        {
            "intent": "move_lead",
            "confidence": 0.95,
            "steps": [
                {
                    "step_id": "bad",
                    "tool": "move_lead",
                    "arguments": {
                        "lead_id": "silikat_stroy_lead_uuid",
                        "target_pipeline_id": "next_pipeline_id",
                        "target_stage_id": "next_stage_id",
                        "reason": "Поменять очередь касаний",
                    },
                }
            ],
        }
    )
    plan, clarification = planner.gate_plan(
        actor_for(uuid4(), uuid4(), uuid4()),
        draft,
    )
    assert plan is None
    assert clarification is not None
    assert "изменения пока не применялись" in clarification["question"].lower()


@pytest.mark.asyncio
async def test_imperative_touch_request_cannot_route_as_read_only_schedule() -> None:
    async def wrong_schedule_classifier(**_: Any) -> dict[str, Any]:
        return {"intent": "AUTOPILOT_SCHEDULE", "confidence": 0.8}

    route = await classify_request(
        "хочу коснуться силикат строй первым",
        "",
        wrong_schedule_classifier,
    )
    assert route.intent == "CRM_OPERATION"


@pytest.mark.asyncio
async def test_product_navigation_cannot_be_misplanned_as_a_service_creation() -> None:
    draft = await planner.plan_command(
        actor_for(uuid4(), uuid4(), uuid4()),
        "где вообще добавлять базу знаний",
    )
    assert [step.tool for step in draft.steps] == ["answer_crm_question"]
    assert draft.intent == "product_navigation"


# --- clarification ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_missing_target_stage_asks_instead_of_guessing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(
            monkeypatch,
            {
                "intent": "move_lead",
                "confidence": 0.95,
                "clarification": None,
                "steps": [
                    {
                        "step_id": "s1",
                        "tool": "move_lead",
                        "arguments": {"lead_id": str(fixture.lead.id)},
                        "dependencies": [],
                        "atomic_group": None,
                    }
                ],
            },
        )
        result = await run_command(fixture.session, fixture.actor, "переведи лида дальше")
        assert result["status"] == "clarification_required"
        assert "move_lead.target_stage_id" in result["missing_fields"]
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
        assert await fixture.session.scalar(select(func.count()).select_from(PendingAction)) == 0
        task_count = await fixture.session.scalar(select(func.count()).select_from(AIPendingTask))
        assert task_count == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_model_clarification_is_persisted_and_resumable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(
            monkeypatch,
            {
                "intent": "move_lead",
                "confidence": 0.9,
                "clarification": {
                    "question": "В какой этап перевести лида?",
                    "missing_fields": ["target_stage_id"],
                },
                "steps": [],
            },
        )
        first = await run_command(fixture.session, fixture.actor, "переведи лида")
        assert first["status"] == "clarification_required"
        assert first["response"] == "В какой этап перевести лида?"
        conversation_id = UUID(first["conversation_id"])
        task = await open_pending_task(fixture.session, fixture.actor, conversation_id)
        assert task is not None and task.state == PendingTaskState.OPEN

        stub_planner(monkeypatch, fixture.move_draft())
        second = await run_command(fixture.session, fixture.actor, "в этап Won", conversation_id)
        assert second["status"] == "confirmation_required"
        await fixture.session.refresh(task)
        assert task.state == PendingTaskState.RESOLVED
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_low_confidence_never_mutates(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        draft = fixture.move_draft()
        draft["confidence"] = 0.2
        stub_planner(monkeypatch, draft)
        result = await run_command(fixture.session, fixture.actor, "может переведи лида?")
        assert result["status"] == "clarification_required"
        assert await fixture.session.scalar(select(func.count()).select_from(PendingAction)) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_expired_clarification_is_not_resumed(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(
            monkeypatch,
            {
                "intent": "move_lead",
                "confidence": 0.9,
                "clarification": {"question": "Какой этап?", "missing_fields": []},
                "steps": [],
            },
        )
        first = await run_command(fixture.session, fixture.actor, "переведи лида")
        conversation_id = UUID(first["conversation_id"])
        task = await fixture.session.scalar(select(AIPendingTask))
        assert task is not None
        task.expires_at = utcnow() - timedelta(seconds=1)
        await fixture.session.commit()

        assert await expire_pending_tasks(fixture.session) == 1
        assert await open_pending_task(fixture.session, fixture.actor, conversation_id) is None
    finally:
        await fixture.close()


# --- execution and HITL routing --------------------------------------------------


@pytest.mark.asyncio
async def test_prioritize_touch_by_phone_waits_for_confirmation() -> None:
    fixture = await Fixture().setup()
    try:
        contact = Contact(
            organization_id=fixture.actor.organization_id,
            first_name="СТЕФАНОВИЧ ВЛАДИСЛАВ",
            phone="77078143593",
            whatsapp="77078143593",
            custom_data={},
        )
        fixture.session.add(contact)
        await fixture.session.flush()
        fixture.lead.contact_id = contact.id
        fixture.new_stage.settings = write_stage_config(
            fixture.new_stage.settings,
            StageConfig(goal="Заинтересовать клиента"),
        )
        await fixture.session.commit()

        planned = await invoke_tool(
            fixture.session,
            fixture.actor,
            "prioritize_lead_touch",
            {"query": "77078143593"},
        )
        assert planned["status"] == "confirmation_required"
        assert "First lead" in planned["preview"]["action"]
        state_count = await fixture.session.scalar(
            select(func.count()).select_from(LeadAutopilotState)
        )
        assert state_count == 0

        await confirm_and_execute(
            fixture.session,
            fixture.actor,
            UUID(planned["pending_action_id"]),
            planned["expected_version"],
        )
        state = await fixture.session.scalar(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == fixture.lead.id)
        )
        assert state is not None
        assert state.schedule_source == "MANUAL_NOW"
        assert state.next_attempt_at is not None
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_swap_touch_slots_is_atomic_and_waits_for_confirmation() -> None:
    fixture = await Fixture().setup()
    try:
        first_contact = Contact(
            organization_id=fixture.actor.organization_id,
            first_name="GLOBAL TAS",
            phone="77057005183",
            custom_data={},
        )
        second_contact = Contact(
            organization_id=fixture.actor.organization_id,
            first_name="СИЛИКАТ СТРОЙ",
            phone="77058510022",
            custom_data={},
        )
        fixture.session.add_all([first_contact, second_contact])
        await fixture.session.flush()
        fixture.lead.title = 'ТОО "GLOBAL TAS"'
        fixture.lead.contact_id = first_contact.id
        second_lead = Lead(
            organization_id=fixture.actor.organization_id,
            pipeline_id=fixture.pipeline.id,
            stage_id=fixture.new_stage.id,
            contact_id=second_contact.id,
            title='ТОО "СИЛИКАТ СТРОЙ"',
            custom_data={},
        )
        fixture.session.add(second_lead)
        await fixture.session.flush()
        early, late = utcnow() + timedelta(minutes=8), utcnow() + timedelta(minutes=32)
        first_state = LeadAutopilotState(
            organization_id=fixture.actor.organization_id,
            lead_id=fixture.lead.id,
            stage_id=fixture.new_stage.id,
            scheduled_for=early,
            next_attempt_at=early,
            touch_status="PLANNED",
            schedule_source="QUEUE_REBUILD",
        )
        second_state = LeadAutopilotState(
            organization_id=fixture.actor.organization_id,
            lead_id=second_lead.id,
            stage_id=fixture.new_stage.id,
            scheduled_for=late,
            next_attempt_at=late,
            touch_status="PLANNED",
            schedule_source="QUEUE_REBUILD",
        )
        fixture.session.add_all([first_state, second_state])
        await fixture.session.commit()

        planned = await invoke_tool(
            fixture.session,
            fixture.actor,
            "swap_lead_touch_slots",
            {
                "first_query": "GLOBAL TAS",
                "second_query": 'ТОО "СИЛИКАТ СТРОЙ"},',
            },
        )
        assert planned["status"] == "confirmation_required"
        assert planned["affected_count"] == 2
        assert first_state.next_attempt_at == early
        assert second_state.next_attempt_at == late

        await confirm_and_execute(
            fixture.session,
            fixture.actor,
            UUID(planned["pending_action_id"]),
            planned["expected_version"],
        )
        await fixture.session.refresh(first_state)
        await fixture.session.refresh(second_state)
        assert as_utc(first_state.next_attempt_at) == as_utc(late)
        assert as_utc(second_state.next_attempt_at) == as_utc(early)
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_write_plan_stops_at_confirmation_and_records_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        assert result["status"] == "confirmation_required"
        assert result["pending_action_id"]
        assert "подтвержд" in result["response"].lower()

        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id

        execution = await load_execution(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        assert execution.state == ExecutionState.CONFIRMATION_REQUIRED
        assert execution.plan["steps"][0]["risk"] == RiskLevel.WRITE.value
        steps = await list_tool_executions(fixture.session, fixture.actor, execution.id)
        assert [step.state for step in steps] == [ToolExecutionState.CONFIRMATION_REQUIRED]
        assert steps[0].pending_action_id is not None
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_read_plan_completes_and_reports_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(
            monkeypatch,
            {
                "intent": "search_leads",
                "confidence": 0.9,
                "clarification": None,
                "steps": [
                    {
                        "step_id": "s1",
                        "tool": "search_leads",
                        "arguments": {},
                        "dependencies": [],
                        "atomic_group": None,
                    }
                ],
            },
        )
        result = await run_command(fixture.session, fixture.actor, "покажи лиды")
        assert result["status"] == "completed"
        assert result["steps"][0]["state"] == ToolExecutionState.SUCCEEDED.value
        assert await fixture.session.scalar(select(func.count()).select_from(PendingAction)) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_failed_step_is_reported_as_failure_not_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        draft = fixture.move_draft()
        draft["steps"][0]["tool"] = "get_lead"
        draft["steps"][0]["arguments"] = {"lead_id": str(uuid4())}
        stub_planner(monkeypatch, draft)
        result = await run_command(fixture.session, fixture.actor, "покажи лида")
        # A READ step is CONTINUE, but a failure still downgrades the run's outcome.
        assert result["status"] == "failed"
        assert "готово" not in result["response"].lower()
        assert result["error"]["code"] == "NOT_FOUND"

        execution = await load_execution(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        assert execution.state == ExecutionState.FAILED
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_steps_after_an_abort_are_recorded_as_not_executed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(
            monkeypatch,
            {
                "intent": "move then read",
                "confidence": 0.9,
                "clarification": None,
                "steps": [
                    {
                        "step_id": "s1",
                        "tool": "move_lead",
                        "arguments": {
                            "lead_id": str(fixture.lead.id),
                            "target_pipeline_id": str(fixture.pipeline.id),
                            "target_stage_id": str(fixture.won_stage.id),
                            "reason": "закрываем",
                        },
                        "dependencies": [],
                        "atomic_group": None,
                    },
                    {
                        "step_id": "s2",
                        "tool": "search_leads",
                        "arguments": {},
                        "dependencies": ["s1"],
                        "atomic_group": None,
                    },
                ],
            },
        )
        result = await run_command(fixture.session, fixture.actor, "переведи и покажи")
        assert result["status"] == "confirmation_required", result.get("error")
        steps = await list_tool_executions(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        assert [step.state for step in steps] == [
            ToolExecutionState.CONFIRMATION_REQUIRED,
            ToolExecutionState.SKIPPED,
        ]
        assert steps[1].error_code == "NOT_EXECUTED"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_planner_only_sees_tools_the_actor_may_run() -> None:
    read_only = actor_for(uuid4(), uuid4(), uuid4(), permissions={"ai.use", "leads.read"})
    keys = {descriptor.key for descriptor in planner.visible_tools(read_only)}
    assert "search_leads" in keys
    assert "delete_lead" not in keys
    assert "move_lead" not in keys


@pytest.mark.asyncio
async def test_plan_step_beyond_actor_permission_is_denied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        demoted = actor_for(
            fixture.actor.organization_id,
            fixture.actor.user_id,
            fixture.actor.membership_id,
            permissions={"ai.use", "leads.read"},
        )
        result = await run_command(fixture.session, demoted, "переведи лида в Won")
        assert result["status"] == "failed"
        assert result["error"]["code"] == "PERMISSION_DENIED"
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == fixture.new_stage.id
        assert await fixture.session.scalar(select(func.count()).select_from(PendingAction)) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_provider_outage_fails_without_touching_crm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        monkeypatch.setattr(planner, "structured_response", _unavailable)
        monkeypatch.setattr(composer, "structured_response", _unavailable)
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        assert result["status"] == "failed"
        assert result["error"]["code"] == "AI_PROVIDER_UNAVAILABLE"
        assert await fixture.session.scalar(select(func.count()).select_from(PendingAction)) == 0
    finally:
        await fixture.close()


# --- durable records -------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_records_conversation_execution_and_activity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        conversation_id = UUID(result["conversation_id"])

        messages = await list_messages(fixture.session, fixture.actor, conversation_id)
        assert [message.role for message in messages] == ["user", "assistant"]
        assert messages[1].content == result["response"]

        assert await fixture.session.scalar(select(func.count()).select_from(AIExecution)) == 1
        assert await fixture.session.scalar(select(func.count()).select_from(AIToolExecution)) == 1
        activity = await fixture.session.scalar(select(AIActivity))
        assert activity is not None
        assert activity.conversation_id == conversation_id
        assert activity.tool_calls[0]["tool_key"] == "move_lead"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_execution_records_the_framework_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        execution = await load_execution(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        assert execution.framework == "langgraph"
        assert execution.model
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_another_tenant_cannot_read_the_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        foreign = actor_for(uuid4(), fixture.actor.user_id, fixture.actor.membership_id)
        with pytest.raises(HTTPException) as error:
            await load_execution(fixture.session, foreign, UUID(result["execution_id"]))
        assert error.value.status_code == 404
        with pytest.raises(HTTPException):
            await list_messages(fixture.session, foreign, UUID(result["conversation_id"]))
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_stored_tool_arguments_are_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(
            monkeypatch,
            {
                "intent": "invite",
                "confidence": 0.95,
                "clarification": None,
                "steps": [
                    {
                        "step_id": "s1",
                        "tool": "create_employee",
                        "arguments": {
                            "email": "new@acme-crm.example",
                            "full_name": "New Person",
                            "role_key": "MANAGER",
                        },
                        "dependencies": [],
                        "atomic_group": None,
                    }
                ],
            },
        )
        result = await run_command(fixture.session, fixture.actor, "пригласи сотрудника")
        assert result["status"] == "confirmation_required", result.get("error")
        steps = await list_tool_executions(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        assert "password" not in steps[0].arguments
        assert steps[0].arguments["email"] == "new@acme-crm.example"
        action = await fixture.session.scalar(select(PendingAction))
        assert action is not None
        assert "password" not in str(action.preview)
    finally:
        await fixture.close()


# --- SSE mapping -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_events_are_monotonic_with_exactly_one_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        execution = await load_execution(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        steps = await list_tool_executions(fixture.session, fixture.actor, execution.id)
        events = execution_events(execution, steps)

        sequences = [event.sequence for event in events]
        assert sequences == sorted(sequences) == list(range(1, len(events) + 1))
        terminal = [
            event
            for event in events
            if event.name == "completed" or event.payload.get("terminal") is True
        ]
        assert len(terminal) == 1
        assert {"confirmation_required", "tool_started", "thinking"} <= {
            event.name for event in events
        }
        assert all(
            {"execution_id", "sequence", "timestamp"} <= set(event.payload) for event in events
        )
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_failed_execution_emits_a_terminal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        monkeypatch.setattr(planner, "structured_response", _unavailable)
        monkeypatch.setattr(composer, "structured_response", _unavailable)
        result = await run_command(fixture.session, fixture.actor, "переведи лида в Won")
        execution = await load_execution(
            fixture.session, fixture.actor, UUID(result["execution_id"])
        )
        events = execution_events(execution, [])
        assert events[-1].name == "error"
        assert events[-1].payload["terminal"] is True
        assert not any(event.name == "completed" for event in events)
    finally:
        await fixture.close()


# --- composer truthfulness -------------------------------------------------------


def test_composer_never_claims_success_for_a_failed_step() -> None:
    steps = [
        {
            "step_id": "s1",
            "action": "move_lead",
            "state": ToolExecutionState.FAILED.value,
            "affected_count": 0,
            "warnings": [],
            "error_code": "CONFLICT",
            "error_message": "FSM_TRANSITION_DENIED",
        }
    ]
    text = composer.deterministic_text(ExecutionState.FAILED, steps)
    assert "FSM_TRANSITION_DENIED" in text
    assert "Готово" not in text


def test_composer_states_nothing_changed_before_confirmation() -> None:
    text = composer.deterministic_text(
        ExecutionState.CONFIRMATION_REQUIRED, [], confirmation_description="move_lead"
    )
    assert "не изменено" in text.lower()


@pytest.mark.asyncio
async def test_crash_mid_run_still_leaves_an_auditable_failed_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())

        def explode(*_: Any, **__: Any) -> None:
            raise RuntimeError("planner exploded")

        monkeypatch.setattr(planner, "gate_plan", explode)
        # The rollback inside run_command expires this shared session, so read the
        # expected value before the call rather than through an expired instance.
        expected_stage_id = fixture.new_stage.id
        with pytest.raises(RuntimeError):
            await run_command(fixture.session, fixture.actor, "переведи лида в Won")

        execution = await fixture.session.scalar(select(AIExecution))
        assert execution is not None
        assert execution.state == ExecutionState.FAILED
        assert execution.error_code == "INTERNAL_ERROR"
        await fixture.session.refresh(fixture.lead)
        assert fixture.lead.stage_id == expected_stage_id
    finally:
        await fixture.close()


# --- HTTP surface ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_command_and_stream_endpoints_are_wired(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end through FastAPI: plan, confirm-gate, then replay the SSE events."""
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import get_actor
    from app.core.database import get_session
    from app.main import app

    fixture = await Fixture().setup()
    try:
        stub_planner(monkeypatch, fixture.move_draft())
        app.dependency_overrides[get_session] = lambda: fixture.session
        app.dependency_overrides[get_actor] = lambda: fixture.actor
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                "/api/v1/ai/commands", json={"message": "переведи лида в Won"}
            )
            assert created.status_code == 200
            body = created.json()
            assert body["status"] == "confirmation_required"
            assert body["results"][0]["result"]["expected_version"] >= 1

            execution_id = body["execution_id"]
            detail = await client.get(f"/api/v1/ai/executions/{execution_id}")
            assert detail.status_code == 200
            assert detail.json()["state"] == ExecutionState.CONFIRMATION_REQUIRED.value

            stream = await client.get(f"/api/v1/ai/stream/{execution_id}")
            assert stream.status_code == 200
            assert "text/event-stream" in stream.headers["content-type"]
            assert "event: confirmation_required" in stream.text
            first_pass = stream.text.count("event: ")

            resumed = await client.get(
                f"/api/v1/ai/stream/{execution_id}", headers={"Last-Event-ID": "2"}
            )
            assert resumed.text.count("event: ") < first_pass
            assert "event: thinking" not in resumed.text

            messages = await client.get(
                f"/api/v1/ai/conversations/{body['conversation_id']}/messages"
            )
            assert [row["role"] for row in messages.json()] == ["user", "assistant"]
    finally:
        app.dependency_overrides.clear()
        await fixture.close()
