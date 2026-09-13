"""AIExecution / AIToolExecution persistence and the AIActivity projection.

Every orchestrator run is recorded here before it can affect anything, so a failed or
abandoned run is still auditable. Tool arguments are redacted before they are stored.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import ActorContext
from app.models import (
    AIActivity,
    AIExecution,
    AIToolExecution,
    ExecutionState,
    RiskLevel,
    ToolExecutionState,
)
from app.modules.ai_agent.plan import Plan, PlanStep
from app.modules.hitl.policies import redact
from app.shared.time import as_utc, utcnow

FRAMEWORK = "langgraph"

#: Execution states that end a run; exactly one of them is reached per execution.
TERMINAL_STATES = frozenset(
    {
        ExecutionState.COMPLETED,
        ExecutionState.FAILED,
        ExecutionState.CLARIFICATION_REQUIRED,
        ExecutionState.CONFIRMATION_REQUIRED,
    }
)


async def start_execution(
    session: AsyncSession,
    actor: ActorContext,
    conversation_id: UUID,
    message: str,
    request_id: str | None = None,
) -> AIExecution:
    execution = AIExecution(
        organization_id=actor.organization_id,
        conversation_id=conversation_id,
        user_id=actor.user_id,
        membership_id=actor.membership_id,
        request_id=request_id,
        user_message=message,
        state=ExecutionState.RECEIVED,
        model=settings.ai_model,
        framework=FRAMEWORK,
    )
    session.add(execution)
    await session.flush()
    return execution


def record_plan(execution: AIExecution, plan: Plan) -> None:
    execution.state = ExecutionState.PLANNED
    execution.detected_intent = plan.intent[:120]
    execution.confidence = plan.confidence
    execution.plan = plan.model_dump(mode="json")


def start_tool_execution(
    session: AsyncSession,
    actor: ActorContext,
    execution: AIExecution,
    step: PlanStep,
) -> AIToolExecution:
    execution.last_sequence += 1
    row = AIToolExecution(
        organization_id=actor.organization_id,
        execution_id=execution.id,
        sequence=execution.last_sequence,
        step_id=step.step_id,
        tool_key=step.tool,
        tool_version=step.tool_version,
        risk_level=step.risk,
        atomic_group=step.atomic_group,
        arguments=redact(step.arguments),
        state=ToolExecutionState.STARTED,
        # Defaults are applied in Python, not at flush time: the graph reads these
        # values back before the row is flushed and an implicit refresh there would
        # be database IO inside a node.
        started_at=utcnow(),
        affected_count=0,
        audit_ids=[],
    )
    session.add(row)
    return row


def finish_tool_execution(row: AIToolExecution, result: dict[str, Any]) -> None:
    """Store a summary of the tool envelope, not the raw entity payload."""
    confirmation = result.get("status") == "confirmation_required"
    row.state = (
        ToolExecutionState.CONFIRMATION_REQUIRED if confirmation else ToolExecutionState.SUCCEEDED
    )
    row.affected_count = int(result.get("affected_count") or 0)
    row.audit_ids = [str(value) for value in result.get("audit_ids") or []]
    pending_action_id = result.get("pending_action_id")
    row.pending_action_id = UUID(str(pending_action_id)) if pending_action_id else None
    row.result = {
        "status": result.get("status"),
        "affected_count": row.affected_count,
        "warnings": result.get("warnings") or [],
        "preview": result.get("preview"),
        "expected_version": result.get("expected_version"),
        "expires_at": result.get("expires_at"),
        # Diagnostic output is already a tenant-safe, human-readable summary.
        "diagnosis": (
            result.get("data")
            if row.tool_key in {"diagnose_autopilot", "answer_crm_question"}
            else None
        ),
    }
    _stamp_duration(row)


def fail_tool_execution(row: AIToolExecution, code: str, message: str) -> None:
    row.state = ToolExecutionState.FAILED
    row.error_code = code
    row.error_message = message[:2000]
    _stamp_duration(row)


def skip_tool_execution(
    session: AsyncSession, actor: ActorContext, execution: AIExecution, step: PlanStep, reason: str
) -> AIToolExecution:
    row = start_tool_execution(session, actor, execution, step)
    row.state = ToolExecutionState.SKIPPED
    row.error_code = "NOT_EXECUTED"
    row.error_message = reason
    _stamp_duration(row)
    return row


def _stamp_duration(row: AIToolExecution) -> None:
    row.finished_at = utcnow()
    row.duration_ms = max(0, int((row.finished_at - as_utc(row.started_at)).total_seconds() * 1000))


def finalize_execution(
    execution: AIExecution,
    state: ExecutionState,
    response: str,
    error_code: str | None = None,
    error_message: str | None = None,
) -> None:
    execution.state = state
    execution.response = response
    execution.error_code = error_code
    execution.error_message = error_message[:2000] if error_message else None
    execution.finished_at = utcnow()


def record_activity(
    session: AsyncSession,
    actor: ActorContext,
    execution: AIExecution,
    tool_rows: list[AIToolExecution],
) -> AIActivity:
    """User-facing activity projection, correlated with the execution record."""
    activity = AIActivity(
        organization_id=actor.organization_id,
        user_id=actor.user_id,
        conversation_id=execution.conversation_id,
        user_request=execution.user_message,
        detected_intent=execution.detected_intent,
        plan=execution.plan,
        tool_calls=[
            {
                "step_id": row.step_id,
                "tool_key": row.tool_key,
                "tool_version": row.tool_version,
                "risk_level": row.risk_level.value,
                "arguments": row.arguments,
            }
            for row in tool_rows
        ],
        tool_results=[
            {
                "step_id": row.step_id,
                "tool_key": row.tool_key,
                "state": row.state.value,
                "result": row.result,
                "error_code": row.error_code,
            }
            for row in tool_rows
        ],
        changes={
            "affected_count": sum(row.affected_count for row in tool_rows),
            "mutating_steps": [
                row.step_id for row in tool_rows if row.risk_level != RiskLevel.READ
            ],
        },
        result=execution.response,
        error=execution.error_message,
    )
    session.add(activity)
    return activity


async def load_execution(
    session: AsyncSession, actor: ActorContext, execution_id: UUID
) -> AIExecution:
    execution = (
        await session.execute(
            select(AIExecution).where(
                AIExecution.id == execution_id,
                AIExecution.organization_id == actor.organization_id,
                AIExecution.user_id == actor.user_id,
            )
        )
    ).scalar_one_or_none()
    if execution is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Execution not found")
    return execution


async def list_tool_executions(
    session: AsyncSession, actor: ActorContext, execution_id: UUID
) -> list[AIToolExecution]:
    rows = await session.execute(
        select(AIToolExecution)
        .where(
            AIToolExecution.organization_id == actor.organization_id,
            AIToolExecution.execution_id == execution_id,
        )
        .order_by(AIToolExecution.sequence)
    )
    return list(rows.scalars())
