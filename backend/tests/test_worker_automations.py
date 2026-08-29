"""Phase 8 worker and automation tests.

Covers the contracts from the spec: events are written in the mutation transaction and
relayed only after commit, the worker revalidates tenant and principal permissions
before acting, and at-least-once delivery is turned into exactly-once by the ledger.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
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
    Activity,
    Automation,
    AutomationExecution,
    AutomationExecutionState,
    Base,
    Contact,
    ExecutionLedger,
    LedgerState,
    MembershipStatus,
    Message,
    Notification,
    Organization,
    OrganizationMembership,
    OutboxEvent,
    OutboxState,
    PendingAction,
    PendingState,
    Permission,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    Role,
    Task,
    User,
    UserRole,
)
from app.modules.automations.conditions import InvalidCondition, evaluate
from app.modules.automations.engine import delay_for, due_executions, schedule_for_event
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.automations.service import run_execution
from app.modules.leads.schemas import LeadCreate, LeadMove
from app.modules.leads.service import create_lead, move_lead
from app.modules.outbox import service as outbox
from app.modules.outbox.relay import relay_batch, run_due_executions
from app.shared import idempotency
from app.shared.time import as_utc, utcnow

CRM_PERMISSIONS = [
    "leads.read",
    "leads.create",
    "leads.update",
    "leads.move",
    "messages.read",
    "tasks.read",
    "tasks.create",
    "calendar.create",
    "automations.read",
    "automations.create",
]


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


class Fixture:
    """One organization with a real Owner membership, a pipeline and an FSM edge.

    The membership carries genuine Role/Permission rows because the worker resolves
    its principal from the database, not from a synthetic actor.
    """

    async def setup(self) -> "Fixture":
        self.session, self.engine = await make_session()
        organization = Organization(
            name="Acme",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="agency",
            settings={},
        )
        user = User(email="owner@acme-crm.example", full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()

        permissions = [Permission(key=key) for key in CRM_PERMISSIONS]
        self.session.add_all(permissions)
        await self.session.flush()
        # Assigned at construction: touching the collection on a flushed instance
        # would emit a lazy load.
        role = Role(
            organization_id=organization.id,
            key="OWNER",
            name="Owner",
            permissions=permissions,
        )
        self.session.add(role)
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()
        self.session.add(UserRole(membership_id=membership.id, role_id=role.id))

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
        await self.session.commit()

        self.organization = organization
        self.user = user
        self.membership = membership
        self.role = role
        self.actor = ActorContext(
            user_id=user.id,
            membership_id=membership.id,
            organization_id=organization.id,
            permissions=frozenset(CRM_PERMISSIONS),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )
        return self

    def automation(self, **overrides: Any) -> Automation:
        values: dict[str, Any] = {
            "organization_id": self.organization.id,
            "created_by_membership_id": self.membership.id,
            "name": "Задача по новому лиду",
            "status": "ACTIVE",
            "trigger": {"event": "lead.created"},
            "conditions": {},
            "delay": {},
            "actions": [{"type": "create_task", "title": "Позвонить клиенту"}],
        }
        values.update(overrides)
        row = Automation(**values)
        self.session.add(row)
        return row

    async def make_lead(self, title: str = "Первый лид") -> Any:
        return await create_lead(
            self.session,
            self.actor,
            LeadCreate.model_validate(
                {
                    "title": title,
                    "pipeline_id": str(self.pipeline.id),
                    "stage_id": str(self.new_stage.id),
                }
            ),
        )

    async def make_membership(self, email: str) -> OrganizationMembership:
        """A second real membership, so a PendingAction can be routed to someone other
        than the automation's own principal and load_actor_context can resolve it live.
        """
        user = User(email=email, full_name="Manager", password_hash="x")
        self.session.add(user)
        await self.session.flush()
        membership = OrganizationMembership(organization_id=self.organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.flush()
        self.session.add(UserRole(membership_id=membership.id, role_id=self.role.id))
        await self.session.commit()
        return membership

    async def make_conversation(self, *bodies_by_direction: tuple[str, str]) -> Contact:
        """A contact with a message history, oldest first, for the AI to read."""
        contact = Contact(
            organization_id=self.organization.id, first_name="Клиент", phone="77010000001"
        )
        self.session.add(contact)
        await self.session.flush()
        for direction, body in bodies_by_direction:
            self.session.add(
                Message(
                    organization_id=self.organization.id,
                    channel="whatsapp",
                    direction=direction,
                    contact_id=contact.id,
                    body=body,
                )
            )
        await self.session.commit()
        return contact

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


async def _count(session: AsyncSession, model: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


# --- conditions ------------------------------------------------------------------


def test_empty_conditions_always_match() -> None:
    assert evaluate({}, {"status": "OPEN"}) is True
    assert evaluate(None, {}) is True


def test_condition_operators() -> None:
    payload = {"status": "OPEN", "estimated_value": 500, "custom_data": {"budget": 1000}}
    assert evaluate({"field": "status", "op": "eq", "value": "OPEN"}, payload)
    assert not evaluate({"field": "status", "op": "eq", "value": "WON"}, payload)
    assert evaluate({"field": "estimated_value", "op": "gte", "value": 500}, payload)
    assert evaluate({"field": "custom_data.budget", "op": "gt", "value": 999}, payload)
    assert evaluate({"field": "missing", "op": "is_null"}, payload)
    assert evaluate({"field": "status", "op": "in", "value": ["OPEN", "NEW"]}, payload)


def test_condition_groups_and_negation() -> None:
    payload = {"status": "OPEN", "source": "site"}
    assert evaluate(
        {
            "all": [
                {"field": "status", "op": "eq", "value": "OPEN"},
                {"field": "source", "op": "eq", "value": "site"},
            ]
        },
        payload,
    )
    assert evaluate(
        {
            "any": [
                {"field": "source", "op": "eq", "value": "ads"},
                {"field": "status", "op": "eq", "value": "OPEN"},
            ]
        },
        payload,
    )
    assert evaluate({"not": {"field": "status", "op": "eq", "value": "WON"}}, payload)


def test_unknown_operator_is_an_error_not_a_silent_no_match() -> None:
    with pytest.raises(InvalidCondition):
        evaluate({"field": "status", "op": "regex", "value": ".*"}, {"status": "OPEN"})


def test_delay_is_bounded() -> None:
    assert delay_for(None) == timedelta(0)
    assert delay_for({"minutes": 30}) == timedelta(minutes=30)
    assert delay_for({"days": 900}) == timedelta(days=30)
    assert delay_for({"seconds": -5}) == timedelta(0)


# --- outbox ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mutations_write_events_in_the_same_transaction() -> None:
    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        event = await fixture.session.scalar(select(OutboxEvent))
        assert event is not None
        assert event.event_type == "lead.created"
        assert event.aggregate_id == lead.id
        assert event.state == OutboxState.PENDING
        assert event.actor_membership_id == fixture.membership.id
        assert event.payload["entity_type"] == "lead"
        assert event.payload["title"] == "Первый лид"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_a_rolled_back_mutation_leaves_no_event() -> None:
    """The outbox exists so an event can never describe a change that did not commit."""
    fixture = await Fixture().setup()
    try:
        outbox.emit(
            fixture.session,
            fixture.actor,
            event_type="lead.created",
            aggregate_type="lead",
            aggregate_id=uuid4(),
            payload={"entity_type": "lead"},
        )
        await fixture.session.rollback()
        assert await _count(fixture.session, OutboxEvent) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_moving_a_lead_emits_a_moved_event_with_both_stages() -> None:
    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        await move_lead(
            fixture.session,
            fixture.actor,
            lead.id,
            LeadMove.model_validate(
                {
                    "target_pipeline_id": str(fixture.pipeline.id),
                    "target_stage_id": str(fixture.won_stage.id),
                    "reason": "Подписали",
                }
            ),
        )
        moved = await fixture.session.scalar(
            select(OutboxEvent).where(OutboxEvent.event_type == "lead.moved")
        )
        assert moved is not None
        assert moved.payload["from_stage_id"] == str(fixture.new_stage.id)
        assert moved.payload["stage_id"] == str(fixture.won_stage.id)
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_relay_marks_events_dispatched_and_is_replay_safe() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()

        first = await relay_batch(fixture.session)
        assert first == {"relayed": 1, "failed": 0, "scheduled": 1}
        event = await fixture.session.scalar(select(OutboxEvent))
        assert event is not None and event.state == OutboxState.DISPATCHED

        # Re-relaying the same event must not schedule the automation twice.
        event.state = OutboxState.PENDING
        await fixture.session.commit()
        second = await relay_batch(fixture.session)
        assert second["scheduled"] == 0
        assert await _count(fixture.session, AutomationExecution) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_relay_failure_retries_with_backoff_then_parks_the_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        await fixture.make_lead()

        async def explode(*_: Any, **__: Any) -> None:
            raise RuntimeError("engine down")

        monkeypatch.setattr("app.modules.outbox.relay.schedule_for_event", explode)
        result = await relay_batch(fixture.session)
        assert result["failed"] == 1
        event = await fixture.session.scalar(select(OutboxEvent))
        assert event is not None
        assert event.state == OutboxState.PENDING
        assert event.attempts == 1
        assert as_utc(event.available_at) > utcnow()
        assert "engine down" in (event.error or "")
    finally:
        await fixture.close()


# --- automation matching ---------------------------------------------------------


@pytest.mark.asyncio
async def test_only_matching_active_automations_are_scheduled() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(name="Совпадает")
        fixture.automation(name="Другой триггер", trigger={"event": "deal.created"})
        fixture.automation(name="Черновик", status="DRAFT")
        await fixture.session.commit()
        await fixture.make_lead()

        event = await fixture.session.scalar(select(OutboxEvent))
        assert event is not None
        scheduled = await schedule_for_event(fixture.session, event)
        assert len(scheduled) == 1
        assert scheduled[0].state == AutomationExecutionState.SCHEDULED
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_conditions_that_do_not_match_are_recorded_as_skipped() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(
            conditions={"field": "estimated_value", "op": "gte", "value": 1000000}
        )
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.SKIPPED
        assert execution.error_code == "CONDITIONS_NOT_MET"
        assert await _count(fixture.session, Task) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_a_broken_condition_fails_loudly() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(conditions={"field": "status", "op": "regex", "value": ".*"})
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.FAILED
        assert execution.error_code == "INVALID_CONDITION"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_a_delayed_automation_is_not_due_yet() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(delay={"hours": 2})
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        assert await due_executions(fixture.session) == []
        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert as_utc(execution.scheduled_at) > utcnow()

        execution.scheduled_at = utcnow() - timedelta(seconds=1)
        await fixture.session.commit()
        assert len(await due_executions(fixture.session)) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_events_never_cross_tenant_boundaries() -> None:
    fixture = await Fixture().setup()
    try:
        other = Organization(
            name="Other",
            country="KZ",
            city="Astana",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="agency",
            settings={},
        )
        fixture.session.add(other)
        await fixture.session.flush()
        fixture.session.add(
            Automation(
                organization_id=other.id,
                name="Чужая автоматизация",
                status="ACTIVE",
                trigger={"event": "lead.created"},
                conditions={},
                delay={},
                actions=[{"type": "create_task", "title": "Не должно сработать"}],
            )
        )
        await fixture.session.commit()
        await fixture.make_lead()

        result = await relay_batch(fixture.session)
        assert result["scheduled"] == 0
        assert await _count(fixture.session, AutomationExecution) == 0
    finally:
        await fixture.close()


# --- execution -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_automation_creates_a_task_through_the_domain_service() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(
            actions=[
                {
                    "type": "create_task",
                    "title": "Связаться по «{{ title }}»",
                    "due_in_hours": 4,
                }
            ]
        )
        await fixture.session.commit()
        lead = await fixture.make_lead()
        await relay_batch(fixture.session)
        summary = await run_due_executions(fixture.session)

        assert summary["by_status"] == {"succeeded": 1}
        task = await fixture.session.scalar(select(Task))
        assert task is not None
        assert task.entity_type == "lead" and task.entity_id == lead.id
        assert task.due_at is not None
        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.SUCCEEDED
        assert execution.action_results[0]["status"] == "SUCCEEDED"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_note_and_notification_actions_run() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(
            actions=[
                {"type": "add_note", "text": "Лид создан автоматически"},
                {"type": "notify_user", "text": "Новый лид"},
            ]
        )
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)
        await run_due_executions(fixture.session)

        assert await _count(fixture.session, Activity) == 1
        assert await _count(fixture.session, Notification) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_a_failing_action_stops_the_rest_and_reports_honestly() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(
            actions=[
                {"type": "create_task", "title": "Первая"},
                {"type": "send_email", "template": "welcome"},
                {"type": "create_task", "title": "Третья"},
            ]
        )
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)
        await run_due_executions(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.FAILED
        assert execution.error_code == "INTEGRATION_UNAVAILABLE"
        statuses = [entry["status"] for entry in execution.action_results]
        assert statuses == ["SUCCEEDED", "FAILED", "SKIPPED"]
        # The committed first action is kept, not silently rolled back.
        assert await _count(fixture.session, Task) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_unknown_action_fails_the_execution() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(actions=[{"type": "drop_database"}])
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)
        await run_due_executions(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.error_code == "UNSUPPORTED_ACTION"
    finally:
        await fixture.close()


# --- principal revalidation ------------------------------------------------------


@pytest.mark.asyncio
async def test_worker_resolves_the_principals_live_permissions() -> None:
    fixture = await Fixture().setup()
    try:
        actor = await resolve_principal(
            fixture.session, fixture.organization.id, fixture.membership.id
        )
        assert actor.organization_id == fixture.organization.id
        assert "tasks.create" in actor.permissions
        assert actor.role_keys == frozenset({"OWNER"})
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_disabled_principal_cannot_be_resolved() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.membership.status = MembershipStatus.DISABLED
        await fixture.session.commit()
        with pytest.raises(PrincipalUnavailable):
            await resolve_principal(
                fixture.session, fixture.organization.id, fixture.membership.id
            )
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_principal_from_another_tenant_is_refused() -> None:
    fixture = await Fixture().setup()
    try:
        with pytest.raises(PrincipalUnavailable):
            await resolve_principal(fixture.session, uuid4(), fixture.membership.id)
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_disabling_the_owner_pauses_their_automation() -> None:
    """An automation that can never run again is stopped, not failed forever."""
    fixture = await Fixture().setup()
    try:
        automation = fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        fixture.membership.status = MembershipStatus.DISABLED
        await fixture.session.commit()
        await run_due_executions(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.FAILED
        assert execution.error_code == "PRINCIPAL_UNAVAILABLE"
        await fixture.session.refresh(automation)
        assert automation.status == "PAUSED"
        assert await _count(fixture.session, Task) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_revoked_permission_blocks_the_action() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        role = await fixture.session.scalar(select(Role))
        assert role is not None
        await fixture.session.refresh(role, ["permissions"])
        role.permissions = [
            permission for permission in role.permissions if permission.key != "tasks.create"
        ]
        await fixture.session.commit()
        await run_due_executions(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.FAILED
        assert execution.error_code == "PERMISSION_DENIED"
        assert await _count(fixture.session, Task) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_an_automation_paused_after_scheduling_does_not_run() -> None:
    fixture = await Fixture().setup()
    try:
        automation = fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        automation.status = "PAUSED"
        await fixture.session.commit()
        await run_due_executions(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.state == AutomationExecutionState.SKIPPED
        assert execution.error_code == "AUTOMATION_INACTIVE"
        assert await _count(fixture.session, Task) == 0
    finally:
        await fixture.close()


# --- idempotency -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_ledger_claims_a_job_once() -> None:
    fixture = await Fixture().setup()
    try:
        first = await idempotency.claim(
            fixture.session, fixture.organization.id, "job-1", "test.job"
        )
        assert first.acquired and first.entry is not None

        second = await idempotency.claim(
            fixture.session, fixture.organization.id, "job-1", "test.job"
        )
        assert not second.acquired and second.reason == "in_progress"

        await idempotency.succeed(fixture.session, first.entry, {"ok": True})
        third = await idempotency.claim(
            fixture.session, fixture.organization.id, "job-1", "test.job"
        )
        assert not third.acquired and third.reason == "duplicate"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_a_failed_job_may_be_retried() -> None:
    fixture = await Fixture().setup()
    try:
        claim = await idempotency.claim(
            fixture.session, fixture.organization.id, "job-2", "test.job"
        )
        assert claim.entry is not None
        await idempotency.fail(fixture.session, claim.entry.id, "boom")

        retry = await idempotency.claim(
            fixture.session, fixture.organization.id, "job-2", "test.job"
        )
        assert retry.acquired
        assert retry.entry is not None and retry.entry.attempts == 2
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_the_same_key_in_another_tenant_is_a_separate_job() -> None:
    fixture = await Fixture().setup()
    try:
        await idempotency.claim(fixture.session, fixture.organization.id, "shared", "test.job")
        other = await idempotency.claim(fixture.session, uuid4(), "shared", "test.job")
        assert other.acquired
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_running_an_execution_twice_acts_only_once() -> None:
    """At-least-once delivery must not produce two tasks."""
    fixture = await Fixture().setup()
    try:
        fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)
        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None

        first = await run_execution(fixture.session, execution.id)
        assert first["status"] == "succeeded"

        # A redelivered message re-runs the task body against the same execution.
        execution.state = AutomationExecutionState.SCHEDULED
        await fixture.session.commit()
        second = await run_execution(fixture.session, execution.id)
        assert second["status"] == "skipped"
        assert second["reason"] == "duplicate"
        assert await _count(fixture.session, Task) == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_successful_run_records_the_ledger_and_last_triggered() -> None:
    fixture = await Fixture().setup()
    try:
        automation = fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)
        await run_due_executions(fixture.session)

        entries = list(
            (
                await fixture.session.execute(
                    select(ExecutionLedger).where(
                        ExecutionLedger.job_name == "automations.execute"
                    )
                )
            ).scalars()
        )
        assert len(entries) == 1
        assert entries[0].state == LedgerState.SUCCEEDED
        await fixture.session.refresh(automation)
        assert automation.last_triggered_at is not None
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_end_to_end_from_mutation_to_side_effect() -> None:
    """create lead -> outbox -> relay -> schedule -> run -> task, with nothing skipped."""
    fixture = await Fixture().setup()
    try:
        fixture.automation(
            conditions={"field": "status", "op": "eq", "value": "OPEN"},
            actions=[{"type": "create_task", "title": "Обработать {{ title }}"}],
        )
        await fixture.session.commit()
        lead = await fixture.make_lead("Лид с сайта")

        assert await _count(fixture.session, Task) == 0
        await relay_batch(fixture.session)
        assert await _count(fixture.session, Task) == 0
        await run_due_executions(fixture.session)

        task = await fixture.session.scalar(select(Task))
        assert task is not None
        assert task.title == "Обработать Лид с сайта"
        assert task.entity_id == lead.id
        event = await fixture.session.scalar(select(OutboxEvent))
        assert event is not None and event.state == OutboxState.DISPATCHED
        assert event.dispatched_at is not None
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_worker_tasks_delegate_to_services() -> None:
    """The Celery layer is a thin adapter; the schedule must name real tasks."""
    from app.worker import celery_app

    registered = set(celery_app.conf.beat_schedule)
    assert {"outbox-relay", "automations-run-due"} <= registered
    for entry in celery_app.conf.beat_schedule.values():
        assert entry["task"] in {
            "outbox.relay",
            "automations.run_due",
            "hitl.expire_pending_actions",
            "ai.expire_pending_tasks",
            "autopilot.relay",
            "autopilot.touches",
        }
    assert celery_app.conf.task_acks_late is True


@pytest.mark.asyncio
async def test_execution_carries_tenant_actor_event_and_idempotency_key() -> None:
    """Every mutation job must be traceable to its tenant, principal and cause."""
    fixture = await Fixture().setup()
    try:
        fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        execution = await fixture.session.scalar(select(AutomationExecution))
        event = await fixture.session.scalar(select(OutboxEvent))
        assert execution is not None and event is not None
        assert execution.organization_id == fixture.organization.id
        assert execution.principal_membership_id == fixture.membership.id
        assert execution.outbox_event_id == event.id
        assert execution.idempotency_key == f"{execution.automation_id}:{event.id}"
        assert execution.trigger_event == "lead.created"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_missing_execution_is_reported_not_crashed() -> None:
    fixture = await Fixture().setup()
    try:
        result = await run_execution(fixture.session, uuid4())
        assert result["status"] == "missing"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_automation_created_over_the_api_records_its_principal() -> None:
    from app.modules.entities.schemas import AutomationPayload
    from app.modules.entities.service import create_entity

    fixture = await Fixture().setup()
    try:
        created = await create_entity(
            fixture.session,
            fixture.actor,
            "automations",
            AutomationPayload.model_validate(
                {
                    "name": "Через API",
                    "trigger": {"event": "lead.created"},
                    "actions": [{"type": "create_task", "title": "Позвонить"}],
                }
            ),
        )
        automation = await fixture.session.get(Automation, UUID(created["id"]))
        assert automation is not None
        assert automation.created_by_membership_id == fixture.membership.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_an_unexpected_action_crash_is_recorded_not_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A handler blowing up mid-transaction must still leave a truthful record."""
    fixture = await Fixture().setup()
    try:
        fixture.automation()
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)

        async def explode(*_: Any, **__: Any) -> None:
            raise RuntimeError("handler exploded")

        monkeypatch.setattr("app.modules.automations.service.run_action", explode)
        await run_due_executions(fixture.session)

        execution = await fixture.session.scalar(
            select(AutomationExecution).execution_options(populate_existing=True)
        )
        assert execution is not None
        assert execution.state == AutomationExecutionState.FAILED
        assert execution.error_code == "INTERNAL_ERROR"
        assert execution.action_results[0]["error_message"] == "handler exploded"
        assert await _count(fixture.session, Task) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_automation_moves_a_lead_through_the_fsm_service() -> None:
    fixture = await Fixture().setup()
    try:
        fixture.automation(
            actions=[
                {
                    "type": "move_lead",
                    "target_pipeline_id": str(fixture.pipeline.id),
                    "target_stage_id": str(fixture.won_stage.id),
                    "reason": "Qualified by stage rule",
                }
            ]
        )
        await fixture.session.commit()
        lead = await fixture.make_lead()
        await relay_batch(fixture.session)
        summary = await run_due_executions(fixture.session)

        assert summary["by_status"] == {"succeeded": 1}
        await fixture.session.refresh(lead)
        assert lead.stage_id == fixture.won_stage.id
        execution = await fixture.session.scalar(select(AutomationExecution))
        assert execution is not None
        assert execution.action_results[0]["result"]["old_stage_id"] == str(
            fixture.new_stage.id
        )
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_ai_reply_uses_the_authenticated_contact_and_domain_delivery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        contact_id = uuid4()
        captured: dict[str, Any] = {}

        async def decide(**_: Any) -> dict[str, Any]:
            return {"should_reply": True, "reply": "Здравствуйте! Какой результат вам нужен?"}

        async def deliver(
            _session: AsyncSession, _actor: ActorContext, data: Any, *, source: str
        ) -> dict[str, Any]:
            captured.update(contact_id=data.contact_id, body=data.body, source=source)
            return {"id": str(uuid4())}

        monkeypatch.setattr("app.modules.automations.actions.structured_response", decide)
        monkeypatch.setattr("app.modules.automations.actions.deliver_message", deliver)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_reply_whatsapp", "prompt": "Выясни потребность клиента."},
            {
                "contact_id": str(contact_id),
                "lead_id": str(lead.id),
                "body": "Добрый день",
            },
        )

        assert result["status"] == "sent"
        assert captured == {
            "contact_id": contact_id,
            "body": "Здравствуйте! Какой результат вам нужен?",
            "source": "AUTOMATION",
        }
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_paused_lead_never_calls_the_ai_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        lead.ai_paused = True
        await fixture.session.commit()

        async def must_not_run(**_: Any) -> dict[str, Any]:
            raise AssertionError("AI provider was called for a paused lead")

        monkeypatch.setattr("app.modules.automations.actions.structured_response", must_not_run)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_reply_whatsapp", "prompt": "Ответь клиенту."},
            {"contact_id": str(uuid4()), "lead_id": str(lead.id), "body": "Есть вопрос"},
        )

        assert result["status"] == "paused"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_ai_reply_whatsapp_yields_to_a_stage_that_already_has_the_autopilot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The legacy free-text action and the StageConfig autopilot both listen for
    message.received; whichever stage the new engine already owns must not also
    get an answer from this superseded action, or the client is answered twice."""
    from app.modules.automations.actions import run_action
    from app.modules.pipelines.stage_config import SETTINGS_KEY, StageConfig

    fixture = await Fixture().setup()
    try:
        fixture.new_stage.settings = {
            SETTINGS_KEY: StageConfig(goal="Узнать бюджет клиента").to_settings()
        }
        await fixture.session.commit()
        lead = await fixture.make_lead()

        async def must_not_run(**_: Any) -> dict[str, Any]:
            raise AssertionError("The legacy action must not call the AI provider")

        async def must_not_send(*_: Any, **__: Any) -> dict[str, Any]:
            raise AssertionError("The legacy action must not send a message")

        monkeypatch.setattr("app.modules.automations.actions.structured_response", must_not_run)
        monkeypatch.setattr("app.modules.automations.actions.deliver_message", must_not_send)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_reply_whatsapp", "prompt": "Ответь клиенту."},
            {"contact_id": str(uuid4()), "lead_id": str(lead.id), "body": "Добрый день"},
        )

        assert result["status"] == "superseded_by_stage_autopilot"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_execution_history_endpoint_is_wired() -> None:
    """End-to-end through FastAPI: a failed run is visible with its reason."""
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import get_actor
    from app.core.database import get_session
    from app.main import app

    fixture = await Fixture().setup()
    try:
        fixture.automation(actions=[{"type": "send_email", "template": "welcome"}])
        await fixture.session.commit()
        await fixture.make_lead()
        await relay_batch(fixture.session)
        await run_due_executions(fixture.session)

        app.dependency_overrides[get_session] = lambda: fixture.session
        app.dependency_overrides[get_actor] = lambda: fixture.actor
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/automations/executions")
            assert response.status_code == 200
            body = response.json()
            assert len(body) == 1
            assert body[0]["state"] == AutomationExecutionState.FAILED.value
            assert body[0]["error"]["code"] == "INTEGRATION_UNAVAILABLE"
            assert body[0]["trigger_event"] == "lead.created"
    finally:
        app.dependency_overrides.clear()
        await fixture.close()


# --- ai_advance_lead: HITL preview instead of a direct move ----------------------


@pytest.mark.asyncio
async def test_ai_advance_lead_previews_a_move_instead_of_applying_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The models decision must land as a confirmable preview, not a live move."""
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        contact = await fixture.make_conversation(
            ("IN", "Интересует ваша услуга, сколько стоит?"),
            ("OUT", "Добрый день! Отправлю КП сегодня."),
            ("IN", "Оплату отправил, реквизиты подошли."),
        )

        async def decide(**_: Any) -> dict[str, Any]:
            return {
                "should_move": True,
                "target_stage_id": str(fixture.won_stage.id),
                "confidence": 0.97,
                "reasoning": "Client confirmed payment was sent.",
            }

        monkeypatch.setattr("app.modules.automations.actions.structured_response", decide)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_advance_lead"},
            {"lead_id": str(lead.id), "contact_id": str(contact.id), "body": "Оплату отправил"},
        )

        assert result["status"] == "pending_confirmation"
        assert result["confidence"] == 0.97

        # The lead itself must not have moved yet.
        await fixture.session.refresh(lead)
        assert lead.stage_id == fixture.new_stage.id

        action = await fixture.session.get(PendingAction, UUID(result["pending_action_id"]))
        assert action is not None
        assert action.state == PendingState.PENDING
        assert action.tool_key == "move_lead"
        assert action.command["arguments"]["target_stage_id"] == str(fixture.won_stage.id)
        assert action.preview["to"]["stage_name"] == "Won"
        assert action.preview["reason"] == "Client confirmed payment was sent."
        # Created under the automations own principal: this lead has no responsible
        # manager on file, so there is nobody more specific to route it to.
        assert action.actor_membership_id == fixture.membership.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_ai_advance_lead_skips_below_the_confidence_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A low-confidence guess must not even reach a human for confirmation."""
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        contact = await fixture.make_conversation(("IN", "Может быть, посмотрим позже."))

        async def decide(**_: Any) -> dict[str, Any]:
            return {
                "should_move": True,
                "target_stage_id": str(fixture.won_stage.id),
                "confidence": 0.4,
                "reasoning": "Ambiguous interest.",
            }

        monkeypatch.setattr("app.modules.automations.actions.structured_response", decide)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_advance_lead"},
            {"lead_id": str(lead.id), "contact_id": str(contact.id), "body": "Может быть"},
        )

        assert result["status"] == "low_confidence"
        count = await fixture.session.scalar(select(func.count()).select_from(PendingAction))
        assert count == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_ai_advance_lead_rejects_a_stage_the_model_invented(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stage id outside the pipelines own list must never reach a preview."""
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        contact = await fixture.make_conversation(("IN", "Готов подписать договор."))

        async def decide(**_: Any) -> dict[str, Any]:
            return {
                "should_move": True,
                "target_stage_id": str(uuid4()),
                "confidence": 0.99,
                "reasoning": "Hallucinated stage.",
            }

        monkeypatch.setattr("app.modules.automations.actions.structured_response", decide)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_advance_lead"},
            {"lead_id": str(lead.id), "contact_id": str(contact.id), "body": "Готов подписать"},
        )

        assert result["status"] == "invalid_target"
        count = await fixture.session.scalar(select(func.count()).select_from(PendingAction))
        assert count == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_paused_lead_never_calls_the_ai_provider_for_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        lead.ai_paused = True
        await fixture.session.commit()
        contact = await fixture.make_conversation(("IN", "Здравствуйте"))

        async def must_not_run(**_: Any) -> dict[str, Any]:
            raise AssertionError("AI provider was called for a paused lead")

        monkeypatch.setattr("app.modules.automations.actions.structured_response", must_not_run)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_advance_lead"},
            {"lead_id": str(lead.id), "contact_id": str(contact.id), "body": "Здравствуйте"},
        )

        assert result["status"] == "paused"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_ai_advance_lead_routes_confirmation_to_the_leads_responsible_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The account owner decides, not whoever happened to configure the automation."""
    from app.modules.automations.actions import run_action

    fixture = await Fixture().setup()
    try:
        manager = await fixture.make_membership("manager@acme-crm.example")
        lead = await fixture.make_lead()
        lead.responsible_membership_id = manager.id
        await fixture.session.commit()
        contact = await fixture.make_conversation(("IN", "Давайте завтра в 15:00"))

        async def decide(**_: Any) -> dict[str, Any]:
            return {
                "should_move": True,
                "target_stage_id": str(fixture.won_stage.id),
                "confidence": 0.95,
                "reasoning": "Meeting scheduled.",
            }

        monkeypatch.setattr("app.modules.automations.actions.structured_response", decide)
        result = await run_action(
            fixture.session,
            fixture.actor,
            {"type": "ai_advance_lead"},
            {"lead_id": str(lead.id), "contact_id": str(contact.id), "body": "Давайте завтра"},
        )

        action = await fixture.session.get(PendingAction, UUID(result["pending_action_id"]))
        assert action is not None
        assert action.actor_membership_id == manager.id
        assert action.actor_user_id != fixture.user.id
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_confirming_the_ai_advance_preview_actually_moves_the_lead() -> None:
    """End to end: the same confirm endpoint chat-driven moves use finishes this one."""
    from app.modules.ai_agent.executor import confirm_and_execute
    from app.modules.ai_agent.registry import REGISTRY
    from app.modules.hitl.service import plan_pending_action

    fixture = await Fixture().setup()
    try:
        lead = await fixture.make_lead()
        pending = await plan_pending_action(
            fixture.session,
            fixture.actor,
            REGISTRY["move_lead"],
            {
                "lead_id": str(lead.id),
                "target_pipeline_id": str(fixture.pipeline.id),
                "target_stage_id": str(fixture.won_stage.id),
                "reason": "AI inferred this from the conversation",
                "expected_version": lead.version,
            },
        )

        result = await confirm_and_execute(
            fixture.session, fixture.actor, pending.id, pending.version
        )

        assert result["status"] == "success"
        await fixture.session.refresh(lead)
        assert lead.stage_id == fixture.won_stage.id
    finally:
        await fixture.close()
