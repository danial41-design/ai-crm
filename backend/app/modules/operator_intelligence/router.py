"""Semantic request router for the conversational AI Operator."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.modules.ai_agent.provider import structured_response


@dataclass(frozen=True, slots=True)
class OperatorRoute:
    intent: str
    confidence: float


ROUTER_INSTRUCTIONS = """You are the intent classifier for a Russian CRM assistant.
Classify meaning, not keywords. Use the conversation history to resolve short follow-ups
such as «самые ближайшие», «а почему?» or «сделай сейчас».

Intents:
- AUTOPILOT_SCHEDULE: read-only questions about when/which lead will be contacted next,
  nearest touches or the current queue.
- AUTOPILOT_DIAGNOSIS: why the bot is not writing, delivery/integration/provider errors.
- MESSAGE_EXPLANATION: why a particular message was generated or sent that way.
- CRM_OPERATION: create/update/delete/move/send or another requested CRM mutation.
- CRM_DATA: search, list, analytics or factual data from the CRM.
- GENERAL_CONVERSATION: explanation, advice, product/help question without a CRM action.

Requests such as «хочу коснуться X первым», «поставь X первым», «вместо X поставь Y»,
«поменяй время/очередь» are CRM_OPERATION, not AUTOPILOT_SCHEDULE, because the user asks
to change CRM state. A message can mention schedule words and still be an operation.
Do not invent entities or ids. Return only the structured classification."""

_MUTATION_GUARD = re.compile(
    r"\b(?:поставь|поменяй|перенеси|сдвинь|назначь|каснись|"
    r"хочу\s+(?:сейчас\s+)?(?:коснуться|каснуться))\b",
    re.IGNORECASE,
)


async def classify_request(
    message: str,
    history: str,
    responder: Callable[..., Awaitable[dict[str, Any]]] = structured_response,
) -> OperatorRoute:
    raw = await responder(
        instructions=ROUTER_INSTRUCTIONS,
        user_input=(
            f"CONVERSATION HISTORY:\n{history[-6000:] or '(empty)'}\n\nCURRENT MESSAGE:\n{message}"
        ),
        name="ai_operator_intent",
        schema={
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": [
                        "AUTOPILOT_SCHEDULE",
                        "AUTOPILOT_DIAGNOSIS",
                        "MESSAGE_EXPLANATION",
                        "CRM_OPERATION",
                        "CRM_DATA",
                        "GENERAL_CONVERSATION",
                    ],
                },
                "confidence": {"type": "number"},
            },
            "required": ["intent", "confidence"],
            "additionalProperties": False,
        },
    )
    intent = str(raw["intent"])
    confidence = max(0.0, min(1.0, float(raw["confidence"])))
    # This guard is authorization-safe routing, not an answer template: an imperative
    # queue change must never fall through to the read-only diagnostic responder.
    if intent == "AUTOPILOT_SCHEDULE" and _MUTATION_GUARD.search(message):
        return OperatorRoute(intent="CRM_OPERATION", confidence=max(confidence, 0.9))
    return OperatorRoute(intent=intent, confidence=confidence)
