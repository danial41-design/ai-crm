import json
import re
from typing import Any

import httpx
import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)


class AIProviderUnavailable(RuntimeError):
    pass


#: Gemini's response_schema is an OpenAPI subset and rejects the whole request with a
#: 400 when it meets a keyword it does not know, including the `additionalProperties`
#: that OpenAI strict mode requires. Both vendors are given the same schema, so the
#: unsupported keywords are dropped on the way out rather than removed from the callers.
GEMINI_UNSUPPORTED = frozenset({"additionalProperties", "$schema", "definitions", "$defs"})


def gemini_schema(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            key: gemini_schema(value)
            for key, value in node.items()
            if key not in GEMINI_UNSUPPORTED
        }
    if isinstance(node, list):
        return [gemini_schema(item) for item in node]
    return node


async def _call_gemini(
    *,
    instructions: str,
    user_input: str,
    schema: dict[str, Any],
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    api_key = settings.gemini_api_key
    model_name = settings.ai_model if "gemini" in settings.ai_model.lower() else "gemini-1.5-flash"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    payload = {
        "system_instruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": user_input}]}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "response_schema": gemini_schema(schema),
            **({"maxOutputTokens": max_output_tokens} if max_output_tokens else {}),
        },
    }

    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(url, json=payload)

    if response.status_code >= 400:
        raise AIProviderUnavailable(
            f"Google Gemini API returned {response.status_code}: {response.text}"
        )

    body = response.json()
    try:
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        if isinstance(parsed, dict) and all(isinstance(k, str) for k in parsed):
            return parsed
        raise AIProviderUnavailable("Gemini returned a non-object JSON response")
    except Exception as err:
        raise AIProviderUnavailable(f"Failed to parse Gemini response: {err}") from err


def _has_open_object(node: Any) -> bool:
    """True when ``node`` contains a JSON-schema object with unconstrained keys.

    A plain ``dict[str, Any]`` field (tool arguments, a free-form ``config``/
    ``settings`` blob) compiles to ``additionalProperties: true`` -- a shape
    OpenAI's structured-outputs *strict* mode categorically refuses: strict mode
    requires every object in the schema to declare a fixed, fully-required
    property set. Requesting strict on such a schema does not degrade the
    response, it 400s the whole call before generation even starts.
    """
    if isinstance(node, dict):
        if node.get("type") == "object" and node.get("additionalProperties") is True:
            return True
        return any(_has_open_object(value) for value in node.values())
    if isinstance(node, list):
        return any(_has_open_object(item) for item in node)
    return False


#: Refinement keywords OpenAI's strict structured-output subset does not accept:
#: leaving one in fails the whole call with a 400. Each maps to how it is restated
#: in prose, because silently dropping a constraint is not free -- the model stops
#: seeing the rule, emits a value the caller's own pydantic model then rejects,
#: and the plan is discarded just as completely as if the call had 400'd. Moving
#: the rule into `description` keeps it in front of the model.
STRICT_UNSUPPORTED: dict[str, str] = {
    "pattern": "must match the regular expression {value}",
    "minLength": "at least {value} characters",
    "maxLength": "at most {value} characters",
    "minimum": "minimum value {value}",
    "maximum": "maximum value {value}",
    "exclusiveMinimum": "greater than {value}",
    "exclusiveMaximum": "less than {value}",
    "multipleOf": "a multiple of {value}",
    "minItems": "at least {value} items",
    "maxItems": "at most {value} items",
    "uniqueItems": "all items distinct",
    # Carry no rule the model must follow, so they are dropped without a note.
    "default": "",
    "examples": "",
    "format": "",
}


def _constraint_note(node: dict[str, Any]) -> str:
    """Restate a node's dropped constraints as one sentence, or "" if none."""
    parts = [
        template.format(value=node[key])
        for key, template in STRICT_UNSUPPORTED.items()
        if template and key in node
    ]
    return f"Constraints: {'; '.join(parts)}." if parts else ""


def strict_schema(node: Any) -> Any:
    """Return ``node`` rewritten to what strict mode actually accepts.

    Strict mode does not merely prefer a closed schema, it requires one: every
    object must set ``additionalProperties: false`` and list *every* declared
    property in ``required``, and the schema may only use a restricted keyword
    subset. Pydantic satisfies none of that for a model with optional or
    constrained fields, so an otherwise strict-compatible schema still 400s.
    Normalising here keeps the callers' models written for the CRM's own
    semantics rather than for one vendor's serialization rules.
    """
    if isinstance(node, dict):
        rewritten = {
            key: strict_schema(value)
            for key, value in node.items()
            if key not in STRICT_UNSUPPORTED
        }
        note = _constraint_note(node)
        if note:
            existing = str(rewritten.get("description") or "").strip()
            rewritten["description"] = f"{existing} {note}".strip()
        # A tuple field (pydantic emits `prefixItems`) has no strict-mode
        # equivalent -- positional array schemas are not in the supported subset,
        # and leaving one in makes the whole schema invalid rather than just that
        # field. A homogeneous array carries the same values; the caller's model
        # re-checks the arity on parse.
        prefix = rewritten.pop("prefixItems", None)
        if isinstance(prefix, list) and prefix and "items" not in rewritten:
            rewritten["items"] = prefix[0]
        if rewritten.get("type") == "object" and "properties" in rewritten:
            rewritten["additionalProperties"] = False
            rewritten["required"] = list(rewritten["properties"])
        return rewritten
    if isinstance(node, list):
        return [strict_schema(item) for item in node]
    return node


async def _call_openai(
    *,
    instructions: str,
    user_input: str,
    name: str,
    schema: dict[str, Any],
    max_output_tokens: int | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    # Strict mode is requested whenever the schema can actually satisfy it: it is
    # a real guarantee (the API itself enforces the shape), so it is not given up
    # for schemas that do not need to -- only a genuinely open-ended field (a
    # plan's per-tool arguments, a free-form config blob) forces it off.
    strict = not _has_open_object(schema)
    if strict:
        schema = strict_schema(schema)
    payload: dict[str, Any] = {
        # Its own setting: `ai_model` names a Gemini model, which OpenAI rejects outright.
        "model": model or settings.openai_model,
        "instructions": instructions,
        "input": user_input,
        "text": {
            "format": {"type": "json_schema", "name": name, "schema": schema, "strict": strict}
        },
    }
    if max_output_tokens:
        # A cap the model is told about, not a truncation applied afterwards: a reply
        # cut off mid-sentence would still be sent to a client.
        payload["max_output_tokens"] = max_output_tokens
    async with httpx.AsyncClient(timeout=settings.openai_timeout_seconds) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses",
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
    if response.status_code >= 400:
        # The body carries the only actionable part (which schema node the API
        # rejected, or which model does not support this format). Without it a
        # 400 is indistinguishable from any other, and the caller silently
        # degrades to its fallback with no way to tell why.
        raise AIProviderUnavailable(
            f"OpenAI Responses API returned {response.status_code}: {response.text[:800]}"
        )
    body = response.json()
    for output in body.get("output", []):
        for content in output.get("content", []):
            if content.get("type") == "output_text":
                parsed: object = json.loads(content["text"])
                if isinstance(parsed, dict) and all(isinstance(key, str) for key in parsed):
                    return parsed
                raise AIProviderUnavailable("The model returned a non-object response")
    raise AIProviderUnavailable("The model did not return structured output")


async def _call_openrouter(
    *,
    instructions: str,
    user_input: str,
    schema: dict[str, Any],
    max_output_tokens: int | None,
    model: str | None,
) -> dict[str, Any]:
    api_key = settings.openrouter_api_key or settings.openai_api_key
    model_name = model or settings.openrouter_model

    url = "https://openrouter.ai/api/v1/chat/completions"
    schema_str = json.dumps(schema, ensure_ascii=False)
    system_prompt = (
        f"{instructions}\n\n"
        f"CRITICAL: You must output ONLY a valid JSON object strictly matching this schema:\n"
        f"{schema_str}\n"
        f"Do not include markdown formatting or backticks around the JSON."
    )

    payload: dict[str, Any] = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": max(max_output_tokens * 3, 2500) if max_output_tokens else 2500,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:3000",
        "X-Title": "Universal AI CRM",
    }

    async with httpx.AsyncClient(timeout=settings.openai_timeout_seconds) as client:
        response = await client.post(url, headers=headers, json=payload)

    if response.status_code >= 400:
        raise AIProviderUnavailable(
            f"OpenRouter API returned {response.status_code}: {response.text[:800]}"
        )

    body = response.json()
    try:
        raw_content = body["choices"][0]["message"].get("content") or ""
        content = raw_content.strip()
        # Some OpenRouter-hosted models emit a reasoning preamble even when asked not
        # to; the JSON object is always what is left after stripping it and any
        # markdown fence around it.
        content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
        if "```json" in content:
            content = content.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in content:
            content = content.split("```", 1)[1].split("```", 1)[0].strip()

        start_idx = content.find("{")
        end_idx = content.rfind("}")
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            content = content[start_idx : end_idx + 1]

        parsed = json.loads(content)
        if isinstance(parsed, dict) and all(isinstance(k, str) for k in parsed):
            return parsed
        raise AIProviderUnavailable("OpenRouter returned a non-object response")
    except AIProviderUnavailable:
        raise
    except Exception as err:
        raise AIProviderUnavailable(f"Failed to parse OpenRouter response: {err}") from err


def claude_schema(node: Any) -> Any:
    """Sanitize schema for Anthropic Claude tools input_schema."""
    if isinstance(node, dict):
        cleaned = {
            key: claude_schema(value)
            for key, value in node.items()
            if key not in {"$schema"}
        }
        if "type" not in cleaned and "properties" in cleaned:
            cleaned["type"] = "object"
        return cleaned
    if isinstance(node, list):
        return [claude_schema(item) for item in node]
    return node


async def _call_claude(
    *,
    instructions: str,
    user_input: str,
    name: str,
    schema: dict[str, Any],
    max_output_tokens: int | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    api_key = settings.claude_api_key or settings.anthropic_api_key
    if not api_key:
        raise AIProviderUnavailable(
            "AI_PROVIDER=claude but CLAUDE_API_KEY (or ANTHROPIC_API_KEY) is not configured"
        )

    model_name = settings.claude_model or settings.anthropic_model or "claude-haiku-4-5"
    if model:
        m = model.lower()
        if any(prefix in m for prefix in ("claude", "haiku", "sonnet", "opus")):
            model_name = model

    tool_name = re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64] or "structured_output"
    sanitized_schema = claude_schema(schema)
    if isinstance(sanitized_schema, dict) and sanitized_schema.get("type") != "object":
        sanitized_schema = {"type": "object", "properties": {"result": sanitized_schema}}

    payload: dict[str, Any] = {
        "model": model_name,
        "max_tokens": max_output_tokens or 4096,
        "messages": [
            {"role": "user", "content": user_input},
        ],
        "tools": [
            {
                "name": tool_name,
                "description": f"Output schema for {name}",
                "input_schema": sanitized_schema,
            }
        ],
        "tool_choice": {"type": "tool", "name": tool_name},
    }
    if instructions:
        payload["system"] = instructions

    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }

    async with httpx.AsyncClient(timeout=settings.claude_timeout_seconds) as client:
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers=headers,
            json=payload,
        )

    if response.status_code >= 400:
        raise AIProviderUnavailable(
            f"Claude API returned {response.status_code}: {response.text[:800]}"
        )

    body = response.json()
    for block in body.get("content", []):
        if block.get("type") == "tool_use":
            tool_input = block.get("input")
            if isinstance(tool_input, dict) and all(isinstance(k, str) for k in tool_input):
                return tool_input
            if isinstance(tool_input, str):
                try:
                    parsed = json.loads(tool_input)
                    if isinstance(parsed, dict) and all(isinstance(k, str) for k in parsed):
                        return parsed
                except Exception:
                    pass

    for block in body.get("content", []):
        if block.get("type") == "text":
            text = (block.get("text") or "").strip()
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
            if "```json" in text:
                text = text.split("```json", 1)[1].split("```", 1)[0].strip()
            elif "```" in text:
                text = text.split("```", 1)[1].split("```", 1)[0].strip()
            start_idx = text.find("{")
            end_idx = text.rfind("}")
            if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                text = text[start_idx : end_idx + 1]
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and all(isinstance(k, str) for k in parsed):
                    return parsed
            except Exception:
                pass

    raise AIProviderUnavailable("Claude did not return structured output")


async def structured_response(
    *,
    instructions: str,
    user_input: str,
    name: str,
    schema: dict[str, Any],
    max_output_tokens: int | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """``model`` overrides default model for one call.

    Caller that wants a stronger reasoning model for a specific structured task can
    ask for it without changing the tenant-wide default.
    ``max_output_tokens`` caps a client-facing draft; most structured-plan callers leave it unset.
    """
    if settings.ai_log_prompts:
        logger.info(
            "ai_prompt",
            operation=name,
            provider=settings.resolved_ai_provider,
            model=model,
            instructions=instructions,
            user_input=user_input,
        )
    provider = settings.resolved_ai_provider
    if provider in {"claude", "anthropic"}:
        return await _call_claude(
            instructions=instructions,
            user_input=user_input,
            name=name,
            schema=schema,
            max_output_tokens=max_output_tokens,
            model=model,
        )
    if provider == "openrouter":
        if not (settings.openrouter_api_key or settings.openai_api_key):
            raise AIProviderUnavailable(
                "AI_PROVIDER=openrouter but OPENROUTER_API_KEY is not configured"
            )
        return await _call_openrouter(
            instructions=instructions,
            user_input=user_input,
            schema=schema,
            max_output_tokens=max_output_tokens,
            model=model,
        )
    if provider == "openai":
        if not settings.openai_api_key:
            raise AIProviderUnavailable("AI_PROVIDER=openai but OPENAI_API_KEY is not configured")
        return await _call_openai(
            instructions=instructions,
            user_input=user_input,
            name=name,
            schema=schema,
            max_output_tokens=max_output_tokens,
            model=model,
        )
    if not settings.gemini_api_key:
        raise AIProviderUnavailable("AI_PROVIDER=gemini but GEMINI_API_KEY is not configured")
    return await _call_gemini(
        instructions=instructions,
        user_input=user_input,
        schema=schema,
        max_output_tokens=max_output_tokens,
    )
