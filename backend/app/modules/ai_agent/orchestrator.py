"""Public entry point for AI commands.

Owns the transaction boundary and the durable records around one graph run:
conversation message, AIExecution, AIToolExecution rows and the AIActivity projection.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import AIExecution, ExecutionState
from app.modules.ai_agent import executions
from app.modules.ai_agent.clarification import open_pending_task
from app.modules.ai_agent.conversations import add_message, get_or_create_conversation
from app.modules.ai_agent.graph import COMMAND_GRAPH, OrchestratorState, RunContext


async def run_command(
    session: AsyncSession,
    actor: ActorContext,
    message: str,
    conversation_id: UUID | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    actor.require("ai.use")
    conversation = await get_or_create_conversation(session, actor, conversation_id)
    execution = await executions.start_execution(
        session, actor, conversation.id, message, request_id
    )
    add_message(session, actor, conversation.id, "user", message, execution.id)
    # Commit the RECEIVED state before planning: a crash mid-run must still leave an
    # auditable record, and the rollback below has to land on a durable conversation.
    await session.commit()
    pending_task = await open_pending_task(session, actor, conversation.id)
    # Held separately: a rollback expires the instance, and re-reading an expired
    # attribute outside the greenlet context raises instead of loading.
    execution_id = execution.id

    run = RunContext(session=session, actor=actor, execution=execution, pending_task=pending_task)
    try:
        raw_state = await COMMAND_GRAPH.ainvoke(
            OrchestratorState(message=message),
            config={"configurable": {"run": run}},
        )
    except Exception as exc:
        await session.rollback()
        await _record_hard_failure(session, actor, execution_id, exc)
        raise

    state = OrchestratorState.model_validate(raw_state)
    add_message(session, actor, conversation.id, "assistant", state.response, execution.id)
    executions.record_activity(session, actor, execution, run.tool_rows)
    await session.commit()
    return _envelope(execution, state, run)


async def _record_hard_failure(
    session: AsyncSession, actor: ActorContext, execution_id: UUID, exc: Exception
) -> None:
    """Close out the already-committed execution when the run blew up mid-graph."""
    # populate_existing so the instance the rollback expired is refilled from the row
    # rather than lazily refreshed on first attribute access.
    execution = (
        await session.execute(
            select(AIExecution)
            .where(AIExecution.id == execution_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if execution is None:
        return
    executions.finalize_execution(
        execution,
        ExecutionState.FAILED,
        "Не удалось выполнить запрос.",
        "INTERNAL_ERROR",
        str(exc),
    )
    executions.record_activity(session, actor, execution, [])
    await session.commit()


def _envelope(execution: Any, state: OrchestratorState, run: RunContext) -> dict[str, Any]:
    status = {
        ExecutionState.CLARIFICATION_REQUIRED: "clarification_required",
        ExecutionState.CONFIRMATION_REQUIRED: "confirmation_required",
        ExecutionState.COMPLETED: "completed",
        ExecutionState.FAILED: "failed",
    }.get(state.execution_state, state.execution_state.value.lower())
    payload: dict[str, Any] = {
        "status": status,
        "execution_id": str(execution.id),
        "conversation_id": str(execution.conversation_id),
        "activity_id": str(execution.id),
        "state": state.execution_state.value,
        "intent": execution.detected_intent,
        "response": state.response,
        "results": [
            {
                "step_id": row.step_id,
                "tool_key": row.tool_key,
                "state": row.state.value,
                "result": {
                    **(row.result or {}),
                    "pending_action_id": (
                        str(row.pending_action_id) if row.pending_action_id else None
                    ),
                },
            }
            for row in run.tool_rows
        ],
        "steps": state.step_summaries,
    }
    if state.execution_state == ExecutionState.CLARIFICATION_REQUIRED:
        payload["question"] = (state.clarification or {}).get("question", state.response)
        payload["missing_fields"] = (state.clarification or {}).get("missing_fields", [])
    if state.pending_action_id:
        payload["pending_action_id"] = state.pending_action_id
    if state.error_code:
        payload["error"] = {"code": state.error_code, "message": state.error_message}
    return payload
