"""The planning step: turn a user message into a typed, registry-checked plan.

The model sees only tool keys, descriptions and input schemas it is allowed to use,
plus bounded conversation history. It never sees tenant ids, actor context, credentials
or raw database state, and it cannot introduce a tool that is not registered.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.core.config import settings
from app.core.context import ActorContext
from app.modules.ai_agent.plan import (
    MAX_PLAN_STEPS,
    Plan,
    PlanDraft,
    missing_required_fields,
    normalize_plan,
)
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.ai_agent.registry import REGISTRY, ToolDescriptor
from app.modules.operator_intelligence.diagnostics import is_diagnostic_request
from app.modules.operator_intelligence.product_guide import navigation_answer
from app.modules.operator_intelligence.router import classify_request

INSTRUCTIONS = """You plan CRM operations for a multi-tenant AI-first CRM.

Rules you must follow:
- Use only the tool keys listed under AVAILABLE TOOLS. Never invent a tool.
- Never invent an id, email, date, stage, employee, amount or any other required value.
  If a required argument is unknown, return a clarification and zero steps.
- Never use a phone number, email, or name as an ID (lead_id, contact_id, or any other
  entity ID). If you only know a phone number, email, or name, first use the relevant
  search tool (for example search_leads or search_contacts) to retrieve the real UUID.
- Ask a clarification when the user's entity reference is ambiguous.
- For a request to contact/touch a lead first or put them first in the touch queue,
  use prioritize_lead_touch with the name, phone or email supplied by the user. This
  atomic tool resolves the tenant lead itself; do not replace it with search_contacts.
- To replace one lead with another in the queue, exchange their times, swap their
  positions or "поменять время касаний обеих", use swap_lead_touch_slots. Pass the
  two names, phones or emails exactly as the user supplied them. Never use move_lead
  or calendar events for touch-queue operations.
- When PENDING CLARIFICATION is present, preserve the original requested operation.
  The new message supplies missing data; it is not a new standalone search request.
- Prefer a single atomic tool over a sequence of writes. Never emulate a bulk operation
  with a loop of single-record writes; use the dedicated bulk tool.
- Do not include organization, tenant, actor, permission or confirmation fields in
  arguments; the server owns them.
- confidence reflects how certain you are about the intent, from 0 to 1.
- Return no reasoning or explanation, only the structured plan.
"""


def visible_tools(actor: ActorContext) -> list[ToolDescriptor]:
    """Tools the actor may actually run, so the planner cannot propose a forbidden one."""
    return [
        descriptor
        for descriptor in REGISTRY.values()
        if descriptor.enabled
        and ("*" in actor.permissions or descriptor.required_permissions <= set(actor.permissions))
    ]


def render_catalog(descriptors: list[ToolDescriptor]) -> str:
    lines = []
    for descriptor in descriptors:
        schema = descriptor.input_model.model_json_schema()
        required = ", ".join(schema.get("required", [])) or "-"
        optional = ", ".join(
            key for key in schema.get("properties", {}) if key not in schema.get("required", [])
        )
        lines.append(
            f"- {descriptor.key} (risk {descriptor.risk_level.value}): {descriptor.description}. "
            f"required: {required}. optional: {optional or '-'}"
        )
    return "\n".join(lines)


def build_prompt(
    message: str,
    history: str,
    clarification_context: dict[str, Any] | None,
) -> str:
    sections = []
    if history:
        sections.append(f"CONVERSATION HISTORY:\n{history}")
    if clarification_context:
        sections.append(
            "PENDING CLARIFICATION:\n"
            f"original request: {clarification_context.get('original_request')}\n"
            f"question asked: {clarification_context.get('question')}\n"
            f"still missing: {', '.join(clarification_context.get('missing_fields', [])) or '-'}\n"
            f"original intent: {clarification_context.get('detected_intent') or '-'}\n"
            "The new user message is the answer to that question."
        )
    sections.append(f"USER MESSAGE:\n{message}")
    return "\n\n".join(sections)


async def plan_command(
    actor: ActorContext,
    message: str,
    history: str = "",
    clarification_context: dict[str, Any] | None = None,
) -> PlanDraft:
    # Product-navigation questions have exact, versioned answers. Route them
    # before the semantic classifier: otherwise a word such as «добавить прайс»
    # can be mistaken for a request to create a CRM service and open a HITL action.
    if navigation_answer(message):
        return PlanDraft(
            intent="product_navigation",
            confidence=1.0,
            steps=[
                {
                    "step_id": "answer_navigation",
                    "tool": "answer_crm_question",
                    "arguments": {"question": message},
                }
            ],
        )
    if (
        clarification_context
        and clarification_context.get("detected_intent") == "touch_contact"
        and message.strip()
    ):
        return PlanDraft(
            intent="prioritize_lead_touch",
            confidence=1.0,
            steps=[
                {
                    "step_id": "prioritize_touch",
                    "tool": "prioritize_lead_touch",
                    "arguments": {"query": message.strip()},
                }
            ],
        )
    # Normal routing is semantic and uses the bounded conversation. The keyword
    # matcher exists only so diagnostics still work during an AI-provider outage.
    try:
        route = await classify_request(message, history, structured_response)
    except (AIProviderUnavailable, ValueError, RuntimeError):
        if is_diagnostic_request(message):
            return PlanDraft(
                intent="autopilot_diagnosis",
                confidence=1.0,
                steps=[
                    {
                        "step_id": "diagnose",
                        "tool": "diagnose_autopilot",
                        "arguments": {"question": message},
                    }
                ],
            )
        raise
    diagnostic_intents = {
        "AUTOPILOT_SCHEDULE": "Ближайшие касания и очередь",
        "AUTOPILOT_DIAGNOSIS": "Диагностика автопилота",
        "MESSAGE_EXPLANATION": "Объяснение сообщения и prompt",
    }
    if route.intent in diagnostic_intents and route.confidence >= 0.55:
        return PlanDraft(
            intent=route.intent.casefold(),
            confidence=route.confidence,
            steps=[
                {
                    "step_id": "diagnose",
                    "tool": "diagnose_autopilot",
                    "arguments": {"question": f"{diagnostic_intents[route.intent]}. {message}"},
                }
            ],
        )
    if route.intent == "GENERAL_CONVERSATION" and route.confidence >= 0.55:
        return PlanDraft(
            intent="general_conversation",
            confidence=route.confidence,
            steps=[
                {
                    "step_id": "answer",
                    "tool": "answer_crm_question",
                    "arguments": {
                        "question": f"История:\n{history[-5000:]}\n\nСообщение:\n{message}"
                    },
                }
            ],
        )
    descriptors = visible_tools(actor)
    raw = await structured_response(
        instructions=(
            f"{INSTRUCTIONS}\nAVAILABLE TOOLS:\n{render_catalog(descriptors)}\n"
            f"Return at most {MAX_PLAN_STEPS} steps."
        ),
        user_input=build_prompt(message, history, clarification_context),
        name="crm_command_plan",
        schema=PlanDraft.model_json_schema(),
    )
    return PlanDraft.model_validate(raw)


def gate_plan(actor: ActorContext, draft: PlanDraft) -> tuple[Plan | None, dict[str, Any] | None]:
    """Apply the deterministic guards a model cannot be trusted to apply to itself.

    Returns either a normalized plan, or a clarification describing what is missing.
    A model that answers with low confidence, with no steps, or with arguments that fail
    the registered input schema is asked to clarify rather than allowed to act.
    """
    if draft.clarification is not None:
        return None, {
            "question": draft.clarification.question,
            "missing_fields": list(draft.clarification.missing_fields),
        }
    if not draft.steps:
        return None, {
            "question": "Уточните, что именно нужно сделать в CRM.",
            "missing_fields": [],
        }
    if draft.confidence < settings.ai_min_confidence:
        return None, {
            "question": (
                "Я не уверен, что правильно понял запрос. Опишите, пожалуйста, задачу подробнее."
            ),
            "missing_fields": [],
        }

    missing: list[str] = []
    for step in draft.steps:
        descriptor = REGISTRY.get(step.tool)
        if descriptor is None:
            continue
        missing.extend(
            f"{step.tool}.{field}" for field in missing_required_fields(descriptor, step.arguments)
        )
    if missing:
        return None, {
            "question": (
                "Не хватает данных для выполнения: "
                + ", ".join(sorted(missing))
                + ". Уточните их, пожалуйста."
            ),
            "missing_fields": sorted(missing),
        }

    invalid: list[str] = []
    for step in draft.steps:
        descriptor = REGISTRY.get(step.tool)
        if descriptor is None:
            continue
        try:
            descriptor.input_model.model_validate(step.arguments)
        except ValidationError as exc:
            invalid.extend(
                f"{step.tool}.{'.'.join(str(part) for part in error['loc'])}"
                for error in exc.errors(include_url=False)
            )
    if invalid:
        return None, {
            "question": (
                "Не удалось однозначно определить объект операции. Укажите точное "
                "название, телефон или email — изменения пока не применялись."
            ),
            "missing_fields": sorted(set(invalid)),
        }

    plan = normalize_plan(draft)
    for planned in plan.steps:
        for permission in REGISTRY[planned.tool].required_permissions:
            actor.require(permission)
    return plan, None
