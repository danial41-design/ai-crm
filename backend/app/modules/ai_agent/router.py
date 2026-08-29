import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import ActorDep, SessionDep
from app.modules.ai_agent.conversations import list_conversations, list_messages
from app.modules.ai_agent.executions import list_tool_executions, load_execution
from app.modules.ai_agent.executor import confirm_and_execute, describe_tool, invoke_tool
from app.modules.ai_agent.orchestrator import run_command
from app.modules.ai_agent.registry import REGISTRY
from app.modules.ai_agent.stream import execution_events
from app.modules.hitl.service import cancel_pending_action

router = APIRouter(prefix="/ai", tags=["ai"])


class ToolInvoke(BaseModel):
    """Common tool envelope. Actor, tenant and execution ids are added by the server."""

    model_config = ConfigDict(extra="forbid")
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=120)
    expected_version: int | None = Field(default=None, ge=1)
    conversation_id: UUID | None = None


class AICommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=2, max_length=10000)
    conversation_id: UUID | None = None


@router.post("/commands")
async def command(
    payload: AICommandRequest, actor: ActorDep, session: SessionDep, request: Request
) -> dict[str, Any]:
    """Run one orchestrator pass: plan, clarify or execute, then compose a truthful reply."""
    return await run_command(
        session,
        actor,
        payload.message,
        payload.conversation_id,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/conversations")
async def conversations(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    actor.require("ai.use")
    return [
        {
            "id": str(row.id),
            "status": row.status,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }
        for row in await list_conversations(session, actor)
    ]


@router.get("/conversations/{conversation_id}/messages")
async def conversation_messages(
    conversation_id: UUID, actor: ActorDep, session: SessionDep
) -> list[dict[str, Any]]:
    actor.require("ai.use")
    return [
        {
            "id": str(row.id),
            "role": row.role,
            "content": row.content,
            "execution_id": str(row.execution_id) if row.execution_id else None,
            "created_at": row.created_at.isoformat(),
        }
        for row in await list_messages(session, actor, conversation_id, limit=200)
    ]


@router.get("/executions/{execution_id}")
async def execution(execution_id: UUID, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    actor.require("ai.use")
    record = await load_execution(session, actor, execution_id)
    steps = await list_tool_executions(session, actor, execution_id)
    return {
        "id": str(record.id),
        "conversation_id": str(record.conversation_id),
        "state": record.state.value,
        "intent": record.detected_intent,
        "confidence": record.confidence,
        "plan": record.plan,
        "response": record.response,
        "error": (
            {"code": record.error_code, "message": record.error_message}
            if record.error_code
            else None
        ),
        "model": record.model,
        "framework": record.framework,
        "steps": [
            {
                "sequence": step.sequence,
                "step_id": step.step_id,
                "tool_key": step.tool_key,
                "tool_version": step.tool_version,
                "risk_level": step.risk_level.value,
                "state": step.state.value,
                "affected_count": step.affected_count,
                "result": step.result,
                "error_code": step.error_code,
                "duration_ms": step.duration_ms,
            }
            for step in steps
        ],
    }


@router.get("/tools")
async def tools(actor: ActorDep) -> list[dict[str, Any]]:
    actor.require("ai.use")
    return [
        describe_tool(tool)
        for tool in REGISTRY.values()
        if "*" in actor.permissions or tool.permission in actor.permissions
    ]


@router.post("/tools/{tool_key}/invoke")
async def invoke(
    tool_key: str, payload: ToolInvoke, actor: ActorDep, session: SessionDep
) -> dict[str, Any]:
    actor.require("ai.use")
    return await invoke_tool(
        session,
        actor,
        tool_key,
        payload.arguments.copy(),
        idempotency_key=payload.idempotency_key,
        expected_version=payload.expected_version,
        conversation_id=payload.conversation_id,
    )


class ConfirmRequest(BaseModel):
    expected_version: int | None = None


@router.post("/pending-actions/{action_id}/confirm")
async def confirm(
    action_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    payload: ConfirmRequest | None = None,
) -> dict[str, Any]:
    """Convenience alias for the canonical /pending-actions/{id}/decision endpoint."""
    actor.require("ai.use")
    expected_version = payload.expected_version if payload else None
    return await confirm_and_execute(session, actor, action_id, expected_version)


@router.post("/pending-actions/{action_id}/cancel")
async def cancel(
    action_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    payload: ConfirmRequest | None = None,
) -> dict[str, Any]:
    actor.require("ai.use")
    expected_version = payload.expected_version if payload else None
    action = await cancel_pending_action(session, actor, action_id, expected_version)
    return {"status": "cancelled", "pending_action_id": str(action.id)}


@router.get("/stream/{execution_id}")
async def stream(
    execution_id: UUID,
    actor: ActorDep,
    session: SessionDep,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """Replay the recorded events of one execution with monotonic sequence numbers.

    Passing `Last-Event-ID` resumes after that sequence, so a reconnect does not
    duplicate state on the client.
    """
    actor.require("ai.use")
    record = await load_execution(session, actor, execution_id)
    steps = await list_tool_executions(session, actor, execution_id)
    try:
        resume_after = int(last_event_id) if last_event_id else 0
    except ValueError:
        resume_after = 0
    events = [event for event in execution_events(record, steps) if event.sequence > resume_after]

    async def publish() -> AsyncIterator[str]:
        for event in events:
            payload = json.dumps(event.payload, ensure_ascii=False)
            yield f"id: {event.sequence}\nevent: {event.name}\ndata: {payload}\n\n"

    return StreamingResponse(publish(), media_type="text/event-stream")
