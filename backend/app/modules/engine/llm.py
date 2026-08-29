"""One structured LLM call per inbound message: classify, extract facts, draft a reply.

A single call does all three deliberately. Splitting classification from extraction
(as a stricter pipeline might) would double latency and cost on every WhatsApp
message a tenant receives; a strong model reading one clear schema does all three
reliably at once, and the safety-critical part -- which trigger fires -- is
constrained to the stage's own configured vocabulary either way.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.models import Message, SemanticFact
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.engine.history import current_time_line, format_message_line
from app.modules.engine.schemas import TurnResult
from app.modules.pipelines.stage_config import BUILTIN_TRIGGERS, StageConfig


def allowed_triggers(config: StageConfig) -> set[str]:
    return set(BUILTIN_TRIGGERS) | {rule.trigger for rule in config.scenarios}


def build_instructions(
    config: StageConfig,
    triggers: set[str],
    business_context: str,
    pending_question: str | None = None,
    available_material: str | None = None,
) -> str:
    fields = "\n".join(
        f"- {item.key} ({item.scope.value}): {item.question}"
        for item in config.required_fields
    )
    context_block = (
        f"\n\nWhat this business is and what it offers (authoritative -- this is "
        f"what you are actually selling, follow it over any generic assumption "
        f"about the industry): {business_context}"
        if business_context.strip()
        else ""
    )
    question_block = (
        f"\n\nThe stage still needs one specific piece of information the client "
        f'has not given yet: "{pending_question}". Address what the client '
        "actually wrote first -- if they asked something or seem confused, "
        "answer that for real, don't ignore it. Only after that, if their "
        "message did not already answer it, work this question in naturally as "
        "part of the same reply (you may rephrase it to fit the flow, but keep "
        "its meaning). If their message already answered it, do not ask it "
        "again."
        if pending_question
        else ""
    )
    material_block = (
        f"\n\nA file titled \"{available_material}\" matching what the client is "
        "asking about is available and will be attached to this reply automatically "
        "if you mention sending, sharing, or attaching it -- you may say you're "
        "sending it."
        if available_material
        else "\n\nNo file is available to attach to this reply. Never tell the "
        "client you are sending, attaching, or sharing a file, document, video, "
        "brochure or any other material -- if they ask for one, say something "
        "honest instead (e.g. that you'll check and get back to them, or answer "
        "in text)."
    )
    return (
        "You are a sales conversation assistant replying to one inbound WhatsApp "
        "message. You act inside one CRM pipeline stage with a fixed goal; you do "
        f"not decide strategy, you execute it.{context_block}\n\n"
        "You have no personal sender name and represent no named company in the "
        "message itself -- never write a placeholder like '[Ваше Имя]' or "
        "'[Your Name]' and never invent one, and never introduce yourself or name "
        "the business, even if a name appears in the context above. Write like a "
        "person continuing a natural conversation, not a company announcement.\n\n"
        f"Current stage goal: {config.goal}\n"
        f"Strategy for this stage: {'; '.join(config.strategy_steps) or '(none configured)'}"
        f"{question_block}{material_block}\n\n"
        "Classify the message with exactly one 'trigger' from this vocabulary: "
        f"{sorted(triggers)}. If truly nothing else fits, use 'neutral'. A trigger "
        "meaning the client refused, asked never to be contacted again, or that this "
        "is the wrong contact MUST be used whenever the message says so, even if it "
        "is impolite to notice -- the business depends on this being reliable.\n\n"
        "Extract any of these facts the message reveals, each as 'explicit' only "
        "when the client stated it directly this turn, 'inferred' when you are "
        "reading between the lines:\n"
        f"{fields or '(no facts are tracked at this stage)'}\n\n"
        "Draft a short, natural reply in the same language and register as the "
        "client's message, consistent with the stage's goal and strategy -- the way "
        "a real person types on WhatsApp, not the way a company writes an ad. "
        "1-3 short sentences, no bullet lists, no marketing adjectives, no listing "
        "every feature at once. Never use the word 'привет' or 'hi' anywhere in "
        "the message. Do not invent facts, prices or promises the conversation "
        "has not established. The reply may be discarded by the caller (e.g. a "
        "safety stop needing no reply, or a fixed template) -- draft it anyway, "
        "as if it will be sent verbatim."
    )


def _user_input(
    *,
    known_facts: dict[tuple[str, str], SemanticFact],
    history: list[Message],
    incoming_text: str,
    contact_name: str,
    timezone_name: str,
) -> str:
    lines = [
        current_time_line(timezone_name),
        f"Client name on file: {contact_name}",
        "Already known facts:",
    ]
    if known_facts:
        lines.extend(
            f"- {scope}:{key} = {row.value!r} ({row.source}, confidence {row.confidence})"
            for (scope, key), row in known_facts.items()
        )
    else:
        lines.append("(none yet)")
    lines.append(
        "\nRecent conversation, oldest first, each line timestamped -- use the "
        "timestamps and the current time above to judge how much time has "
        "actually passed, whether the client is repeating themselves, and "
        "whether a promise made earlier in this thread was ever followed up on:"
    )
    for message in history:
        lines.append(format_message_line(message, timezone_name))
    lines.append(f"\nNew incoming message from the client:\n{incoming_text}")
    return "\n".join(lines)


async def generate_turn(
    *,
    config: StageConfig,
    known_facts: dict[tuple[str, str], SemanticFact],
    history: list[Message],
    incoming_text: str,
    contact_name: str,
    business_context: str,
    timezone_name: str = "UTC",
    pending_question: str | None = None,
    available_material: str | None = None,
) -> TurnResult | None:
    """Returns ``None`` when no AI provider is configured -- the caller falls back
    to silence rather than guessing at a reply."""
    triggers = allowed_triggers(config)
    try:
        raw: dict[str, Any] = await structured_response(
            instructions=build_instructions(
                config, triggers, business_context, pending_question, available_material
            ),
            user_input=_user_input(
                known_facts=known_facts,
                history=history,
                incoming_text=incoming_text,
                contact_name=contact_name,
                timezone_name=timezone_name,
            ),
            name="autopilot_turn",
            schema=TurnResult.model_json_schema(),
        )
    except AIProviderUnavailable:
        return None
    try:
        result = TurnResult.model_validate(raw)
    except ValidationError:
        # A malformed response is treated the same as no provider: silence is
        # always safer than acting on a reply the schema could not make sense of.
        return None
    if result.trigger not in triggers:
        result = result.model_copy(update={"trigger": "neutral"})
    return result
