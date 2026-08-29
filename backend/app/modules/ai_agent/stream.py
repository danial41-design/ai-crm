"""SSE event mapping for an execution.

Events are derived from persisted state, so a reconnect replays exactly what happened
rather than a plausible reconstruction. Sequence numbers are monotonic within an
execution and exactly one terminal event (`completed` or `error`) is emitted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.models import AIExecution, AIToolExecution, ExecutionState, ToolExecutionState
from app.shared.time import as_utc


@dataclass(frozen=True, slots=True)
class ExecutionEvent:
    sequence: int
    name: str
    payload: dict[str, Any]


def _stamp(value: datetime | None) -> str | None:
    return as_utc(value).isoformat() if value else None


def _event(
    sequence: int, name: str, execution: AIExecution, timestamp: datetime | None, **payload: Any
) -> ExecutionEvent:
    return ExecutionEvent(
        sequence=sequence,
        name=name,
        payload={
            "execution_id": str(execution.id),
            "sequence": sequence,
            "timestamp": _stamp(timestamp) or _stamp(execution.created_at),
            **payload,
        },
    )


def execution_events(
    execution: AIExecution, steps: list[AIToolExecution]
) -> list[ExecutionEvent]:
    sequence = 0
    events: list[ExecutionEvent] = []

    sequence += 1
    events.append(
        _event(
            sequence,
            "thinking",
            execution,
            execution.created_at,
            state=ExecutionState.RECEIVED.value,
            message="Запрос принят",
        )
    )

    for step in steps:
        sequence += 1
        events.append(
            _event(
                sequence,
                "tool_started",
                execution,
                step.started_at,
                step_id=step.step_id,
                tool_key=step.tool_key,
                tool_version=step.tool_version,
                risk_level=step.risk_level.value,
            )
        )
        sequence += 1
        if step.state == ToolExecutionState.CONFIRMATION_REQUIRED:
            events.append(
                _event(
                    sequence,
                    "confirmation_required",
                    execution,
                    step.finished_at,
                    step_id=step.step_id,
                    tool_key=step.tool_key,
                    pending_action_id=(
                        str(step.pending_action_id) if step.pending_action_id else None
                    ),
                    preview=(step.result or {}).get("preview"),
                    expires_at=(step.result or {}).get("expires_at"),
                )
            )
        elif step.state == ToolExecutionState.FAILED:
            events.append(
                _event(
                    sequence,
                    "error",
                    execution,
                    step.finished_at,
                    step_id=step.step_id,
                    tool_key=step.tool_key,
                    code=step.error_code,
                    message=step.error_message,
                    terminal=False,
                )
            )
        else:
            events.append(
                _event(
                    sequence,
                    "tool_completed",
                    execution,
                    step.finished_at,
                    step_id=step.step_id,
                    tool_key=step.tool_key,
                    state=step.state.value,
                    affected_count=step.affected_count,
                    warnings=(step.result or {}).get("warnings", []),
                )
            )

    sequence += 1
    if execution.state == ExecutionState.FAILED:
        events.append(
            _event(
                sequence,
                "error",
                execution,
                execution.finished_at,
                state=execution.state.value,
                code=execution.error_code or "EXECUTION_FAILED",
                message=execution.error_message or execution.response,
                terminal=True,
            )
        )
    else:
        events.append(
            _event(
                sequence,
                "completed",
                execution,
                execution.finished_at,
                state=execution.state.value,
                response=execution.response,
                pending_action_id=(
                    str(execution.pending_action_id) if execution.pending_action_id else None
                ),
            )
        )
    return events
