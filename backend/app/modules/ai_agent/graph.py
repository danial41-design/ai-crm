"""LangGraph orchestration for AI commands.

The graph is infrastructure, not authority: every node routes mutations through the
tool registry and the HITL layer, so replacing the framework cannot change what the
agent is allowed to do. Node order mirrors the state machine in docs/ai-architecture.md:

    RECEIVED -> PLANNED -> {CLARIFICATION_REQUIRED | CONFIRMATION_REQUIRED
                            | COMPLETED | FAILED}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import AIExecution, AIToolExecution, ExecutionState, ToolExecutionState
from app.modules.ai_agent import composer, executions, planner
from app.modules.ai_agent.clarification import create_pending_task, resolve_pending_task
from app.modules.ai_agent.conversations import list_messages, render_history
from app.modules.ai_agent.executor import invoke_tool
from app.modules.ai_agent.plan import FailurePolicy, Plan
from app.modules.ai_agent.provider import AIProviderUnavailable


@dataclass
class RunContext:
    """Server-owned handles. Never part of the graph state, never visible to the model."""

    session: AsyncSession
    actor: ActorContext
    execution: AIExecution
    tool_rows: list[AIToolExecution] = field(default_factory=list)
    pending_task: Any = None


class OrchestratorState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str
    history: str = ""
    clarification_context: dict[str, Any] | None = None
    plan: Plan | None = None
    clarification: dict[str, Any] | None = None
    step_summaries: list[dict[str, Any]] = Field(default_factory=list)
    execution_state: ExecutionState = ExecutionState.RECEIVED
    pending_action_id: str | None = None
    confirmation_description: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    response: str = ""


def _run(config: RunnableConfig) -> RunContext:
    context = (config.get("configurable") or {})["run"]
    assert isinstance(context, RunContext)
    return context


async def receive_node(state: OrchestratorState, config: RunnableConfig) -> dict[str, Any]:
    """Load bounded, tenant-scoped context for the planner."""
    run = _run(config)
    messages = await list_messages(
        run.session, run.actor, run.execution.conversation_id
    )
    clarification_context = None
    if run.pending_task is not None:
        clarification_context = {
            "original_request": run.pending_task.original_request,
            "question": run.pending_task.question,
            "missing_fields": list(run.pending_task.missing_fields or []),
            "known_fields": dict(run.pending_task.known_fields or {}),
            "detected_intent": run.pending_task.detected_intent,
        }
    return {
        "history": render_history(messages),
        "clarification_context": clarification_context,
        "execution_state": ExecutionState.RECEIVED,
    }


async def plan_node(state: OrchestratorState, config: RunnableConfig) -> dict[str, Any]:
    run = _run(config)
    try:
        draft = await planner.plan_command(
            run.actor, state.message, state.history, state.clarification_context
        )
    except AIProviderUnavailable as exc:
        return {
            "execution_state": ExecutionState.FAILED,
            "error_code": "AI_PROVIDER_UNAVAILABLE",
            "error_message": str(exc),
        }
    try:
        plan, clarification = planner.gate_plan(run.actor, draft)
    except HTTPException as exc:
        return {
            "execution_state": ExecutionState.FAILED,
            "error_code": _error_code(exc),
            "error_message": _error_message(exc),
        }
    if clarification is not None:
        return {
            "clarification": {**clarification, "intent": draft.intent},
            "execution_state": ExecutionState.CLARIFICATION_REQUIRED,
        }
    assert plan is not None
    executions.record_plan(run.execution, plan)
    return {"plan": plan, "execution_state": ExecutionState.PLANNED}


async def clarify_node(state: OrchestratorState, config: RunnableConfig) -> dict[str, Any]:
    """Persist the open question so the next message resumes the same intent."""
    run = _run(config)
    clarification = state.clarification or {}
    known_fields = (state.clarification_context or {}).get("known_fields", {})
    original_request = (state.clarification_context or {}).get(
        "original_request", state.message
    )
    task = create_pending_task(
        run.session,
        run.actor,
        run.execution.conversation_id,
        original_request=original_request,
        question=str(clarification.get("question", "")),
        missing_fields=list(clarification.get("missing_fields", [])),
        known_fields=known_fields,
        detected_intent=clarification.get("intent"),
    )
    await run.session.flush()
    run.execution.pending_task_id = task.id
    intent = clarification.get("intent")
    run.execution.detected_intent = str(intent)[:120] if intent else None
    return {"execution_state": ExecutionState.CLARIFICATION_REQUIRED}


async def execute_node(state: OrchestratorState, config: RunnableConfig) -> dict[str, Any]:
    """Run plan steps through the registry. Stops at the first confirmation or abort."""
    run = _run(config)
    plan = state.plan
    assert plan is not None
    run.execution.state = ExecutionState.EXECUTING

    outcome = ExecutionState.COMPLETED
    pending_action_id: str | None = None
    confirmation_description: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    halted_at: int | None = None

    for index, step in enumerate(plan.steps):
        row = executions.start_tool_execution(run.session, run.actor, run.execution, step)
        run.tool_rows.append(row)
        try:
            result = await invoke_tool(
                run.session,
                run.actor,
                step.tool,
                dict(step.arguments),
                conversation_id=run.execution.conversation_id,
            )
        except HTTPException as exc:
            executions.fail_tool_execution(row, _error_code(exc), _error_message(exc))
            if step.failure_policy == FailurePolicy.ABORT:
                outcome = ExecutionState.FAILED
                error_code, error_message = row.error_code, row.error_message
                halted_at = index + 1
                break
            continue
        except Exception as exc:  # noqa: BLE001 - recorded, then surfaced truthfully
            executions.fail_tool_execution(row, "INTERNAL_ERROR", str(exc))
            outcome = ExecutionState.FAILED
            error_code, error_message = row.error_code, row.error_message
            halted_at = index + 1
            break

        executions.finish_tool_execution(row, result)
        if result.get("status") == "confirmation_required":
            outcome = ExecutionState.CONFIRMATION_REQUIRED
            pending_action_id = str(result.get("pending_action_id"))
            preview = result.get("preview") or {}
            confirmation_description = str(preview.get("action") or step.tool)
            halted_at = index + 1
            break

    if halted_at is not None:
        reason = (
            "awaiting confirmation of an earlier step"
            if outcome == ExecutionState.CONFIRMATION_REQUIRED
            else "a previous step failed"
        )
        for step in plan.steps[halted_at:]:
            run.tool_rows.append(
                executions.skip_tool_execution(
                    run.session, run.actor, run.execution, step, reason
                )
            )

    # A step marked CONTINUE lets the plan keep going, but it never lets the run be
    # reported as a success: any failure downgrades the outcome.
    if outcome == ExecutionState.COMPLETED and any(
        row.state == ToolExecutionState.FAILED for row in run.tool_rows
    ):
        outcome = ExecutionState.FAILED
        failed = next(row for row in run.tool_rows if row.state == ToolExecutionState.FAILED)
        error_code, error_message = failed.error_code, failed.error_message

    return {
        "execution_state": outcome,
        "pending_action_id": pending_action_id,
        "confirmation_description": confirmation_description,
        "error_code": error_code,
        "error_message": error_message,
        "step_summaries": composer.summarize_steps(run.tool_rows),
    }


async def compose_node(state: OrchestratorState, config: RunnableConfig) -> dict[str, Any]:
    """Write the reply from recorded evidence only, then close the execution."""
    run = _run(config)
    summaries = state.step_summaries or composer.summarize_steps(run.tool_rows)
    response = await composer.compose(
        state.execution_state,
        summaries,
        clarification_question=(state.clarification or {}).get("question"),
        confirmation_description=state.confirmation_description,
        error_message=state.error_message,
    )
    if state.execution_state != ExecutionState.CLARIFICATION_REQUIRED and run.pending_task:
        resolve_pending_task(run.pending_task)
    if state.pending_action_id:
        from uuid import UUID

        run.execution.pending_action_id = UUID(state.pending_action_id)
    executions.finalize_execution(
        run.execution,
        state.execution_state,
        response,
        state.error_code,
        state.error_message,
    )
    return {"response": response, "step_summaries": summaries}


def _route_after_plan(state: OrchestratorState) -> str:
    if state.execution_state == ExecutionState.FAILED:
        return "compose"
    if state.execution_state == ExecutionState.CLARIFICATION_REQUIRED:
        return "clarify"
    return "execute"


def _error_code(exc: HTTPException) -> str:
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        return str(exc.detail["code"])
    return {
        403: "PERMISSION_DENIED",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        503: "INTEGRATION_UNAVAILABLE",
    }.get(exc.status_code, "TOOL_ERROR")


def _error_message(exc: HTTPException) -> str:
    if isinstance(exc.detail, dict):
        return str(exc.detail.get("message") or exc.detail)
    return str(exc.detail)


def build_graph() -> Any:
    graph = StateGraph(OrchestratorState)
    graph.add_node("receive", receive_node)
    graph.add_node("plan", plan_node)
    graph.add_node("clarify", clarify_node)
    graph.add_node("execute", execute_node)
    graph.add_node("compose", compose_node)
    graph.add_edge(START, "receive")
    graph.add_edge("receive", "plan")
    graph.add_conditional_edges(
        "plan",
        _route_after_plan,
        {"clarify": "clarify", "execute": "execute", "compose": "compose"},
    )
    graph.add_edge("clarify", "compose")
    graph.add_edge("execute", "compose")
    graph.add_edge("compose", END)
    return graph.compile()


COMMAND_GRAPH = build_graph()
