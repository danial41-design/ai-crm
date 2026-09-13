"""Response composition.

The status of a run is decided by tool results, never by the model. The composer first
builds a deterministic, truthful summary; a model may only rephrase that summary in
natural language, and it is never shown reasoning, raw entities or hidden state. If the
rephrasing fails or is unavailable, the deterministic text is returned unchanged.
"""

from __future__ import annotations

from typing import Any

from app.models import ExecutionState, ToolExecutionState
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response

PHRASING_INSTRUCTIONS = """You write one short Russian reply for a CRM assistant.

You are given FACTS produced by executed backend tools. Rules:
- Say only what the facts state. Never add an entity, number, date or outcome.
- If any step failed or is awaiting confirmation, do not claim the work is done.
- Never mention tools, plans, prompts, ids or your own reasoning.
- Two or three sentences at most.
"""


def summarize_steps(tool_rows: list[Any]) -> list[dict[str, Any]]:
    """Evidence the response may be built from — nothing else reaches the composer."""
    return [
        {
            "step_id": row.step_id,
            "action": row.tool_key,
            "state": row.state.value,
            "affected_count": row.affected_count,
            "warnings": (row.result or {}).get("warnings", []),
            "error_code": row.error_code,
            "error_message": row.error_message,
            "diagnosis": (row.result or {}).get("diagnosis"),
        }
        for row in tool_rows
    ]


def deterministic_text(
    state: ExecutionState,
    steps: list[dict[str, Any]],
    clarification_question: str | None = None,
    confirmation_description: str | None = None,
    error_message: str | None = None,
) -> str:
    for step in steps:
        diagnosis = step.get("diagnosis")
        if isinstance(diagnosis, dict) and isinstance(diagnosis.get("answer"), str):
            return diagnosis["answer"]
    if state == ExecutionState.CLARIFICATION_REQUIRED and clarification_question:
        return clarification_question
    if state == ExecutionState.CONFIRMATION_REQUIRED:
        done = [step for step in steps if step["state"] == ToolExecutionState.SUCCEEDED.value]
        prefix = f"Выполнено шагов: {len(done)}. " if done else ""
        target = confirmation_description or "изменение"
        return f"{prefix}Требуется подтверждение: {target}. Ничего не изменено до подтверждения."
    if state == ExecutionState.FAILED:
        failed = [step for step in steps if step["state"] == ToolExecutionState.FAILED.value]
        done = [step for step in steps if step["state"] == ToolExecutionState.SUCCEEDED.value]
        head = "Не удалось выполнить запрос."
        if failed:
            first = failed[0]
            head = (
                f"Шаг «{first['action']}» не выполнен: "
                f"{first.get('error_message') or error_message or 'ошибка выполнения'}."
            )
        committed = (
            f" Успешно завершено до ошибки: {len(done)}." if done else " Изменения не применялись."
        )
        return head + committed
    if not steps:
        return "Действий не потребовалось."
    affected = sum(step["affected_count"] for step in steps)
    warnings = [warning for step in steps for warning in step["warnings"]]
    if all(step["action"].startswith(("search_", "get_")) for step in steps):
        noun = "запись" if affected == 1 else "записей"
        text = f"Найдено: {affected} {noun}. Данные и очередь не изменялись."
    else:
        text = f"Готово. Выполнено шагов: {len(steps)}, затронуто записей: {affected}."
    if warnings:
        text += " Предупреждения: " + "; ".join(dict.fromkeys(warnings)) + "."
    return text


async def compose(
    state: ExecutionState,
    steps: list[dict[str, Any]],
    clarification_question: str | None = None,
    confirmation_description: str | None = None,
    error_message: str | None = None,
) -> str:
    """Build the user-visible answer. Falls back to the deterministic text on any doubt."""
    # Diagnostics deliberately stay local and deterministic. Besides preventing
    # invented explanations, this lets the operator diagnose an OpenAI outage.
    if any(isinstance(step.get("diagnosis"), dict) for step in steps):
        return deterministic_text(
            state, steps, clarification_question, confirmation_description, error_message
        )
    baseline = deterministic_text(
        state, steps, clarification_question, confirmation_description, error_message
    )
    if state == ExecutionState.CLARIFICATION_REQUIRED:
        # The question was already written for the user; rephrasing risks losing it.
        return baseline
    try:
        raw = await structured_response(
            instructions=PHRASING_INSTRUCTIONS,
            user_input=(f"OUTCOME: {state.value}\nFACTS: {steps}\nBASELINE REPLY: {baseline}"),
            name="crm_response",
            schema={
                "type": "object",
                "properties": {"reply": {"type": "string"}},
                "required": ["reply"],
                "additionalProperties": False,
            },
        )
    except (AIProviderUnavailable, ValueError, RuntimeError):
        return baseline
    reply = str(raw.get("reply") or "").strip()
    return reply or baseline
