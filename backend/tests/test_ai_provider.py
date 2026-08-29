"""The OpenAI call must never request strict mode on a schema OpenAI itself would
reject for it. A ``dict[str, Any]`` field (arbitrary tool arguments, a free-form
config blob) compiles to ``additionalProperties: true``, a shape strict mode
refuses outright -- requesting strict there 400s the whole call before the model
ever runs, which is exactly the failure this module now avoids.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.modules.ai_agent import provider
from app.modules.ai_agent.plan import PlanDraft
from app.modules.engine.schemas import TurnResult
from app.modules.onboarding.schemas import CRMBlueprint


def test_a_plain_dict_field_is_flagged_as_an_open_object() -> None:
    assert provider._has_open_object({"type": "object", "additionalProperties": True}) is True


def test_a_closed_object_is_not_flagged() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"a": {"type": "string"}},
        "required": ["a"],
    }
    assert provider._has_open_object(schema) is False


def test_an_open_object_nested_anywhere_in_defs_is_found() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "$defs": {"Inner": {"type": "object", "additionalProperties": True}},
    }
    assert provider._has_open_object(schema) is True


def test_plan_draft_is_not_strict_compatible() -> None:
    """This is the exact schema the AI Operator's planner sends -- its per-tool
    ``arguments`` field is genuinely unbounded (50+ tools, each its own shape),
    so this schema can never be made strict without a different design."""
    assert provider._has_open_object(PlanDraft.model_json_schema()) is True


def test_crm_blueprint_is_not_strict_compatible() -> None:
    """Onboarding's config/trigger/conditions blobs are the same shape of problem."""
    assert provider._has_open_object(CRMBlueprint.model_json_schema()) is True


def test_csv_import_plan_is_strict_compatible() -> None:
    """The import planner designs the whole funnel, so it is the call that most
    needs strict mode's guarantee. Its schema is deliberately free of open
    objects -- ``config`` is a closed FieldConfig and stage routing is a list of
    pairs rather than a value-keyed map -- so a regression that reintroduces one
    (and silently drops the call back to the deterministic three-stage fallback)
    fails here rather than in production."""
    from app.modules.csv_import.schemas import ImportPlan

    assert provider._has_open_object(ImportPlan.model_json_schema()) is False


def test_strict_schema_closes_objects_and_requires_every_property() -> None:
    """Strict mode rejects a schema that omits either rule, so the sanitizer must
    apply both to every nested object -- not just the top level."""
    sanitized = provider.strict_schema(
        {
            "type": "object",
            "properties": {
                "a": {"type": "string"},
                "nested": {
                    "type": "object",
                    "properties": {"b": {"type": "string"}},
                    "required": [],
                },
            },
            "required": ["a"],
        }
    )
    assert sanitized["additionalProperties"] is False
    assert sorted(sanitized["required"]) == ["a", "nested"]
    assert sanitized["properties"]["nested"]["additionalProperties"] is False
    assert sanitized["properties"]["nested"]["required"] == ["b"]


def test_strict_schema_restates_dropped_constraints_in_the_description() -> None:
    """Strict mode 400s on these keywords, but silently dropping them is not free:
    the model stops seeing the rule and emits a value the caller's own model then
    rejects -- losing the response just as completely. The rule has to survive as
    prose."""
    sanitized = provider.strict_schema(
        {
            "type": "object",
            "properties": {
                "key": {"type": "string", "pattern": "^a+$", "maxLength": 5, "default": ""},
                "hours": {"type": "integer", "minimum": 1, "description": "Delay."},
            },
        }
    )
    key = sanitized["properties"]["key"]
    assert "pattern" not in key and "maxLength" not in key and "default" not in key
    assert "^a+$" in key["description"] and "5 characters" in key["description"]

    hours = sanitized["properties"]["hours"]
    assert "minimum" not in hours
    # An existing description is kept, not replaced.
    assert hours["description"].startswith("Delay.")
    assert "minimum value 1" in hours["description"]


def test_strict_schema_adds_no_description_when_nothing_was_dropped() -> None:
    sanitized = provider.strict_schema({"type": "array", "items": {"type": "string"}})
    assert sanitized == {"type": "array", "items": {"type": "string"}}


#: Everything OpenAI's strict structured-output subset accepts. Anything else in
#: a sanitized schema is rejected outright -- and, as `prefixItems` was, with a
#: message that names no path, so it is worth catching structurally here.
STRICT_SUPPORTED_KEYWORDS = frozenset(
    {
        "$defs",
        "$ref",
        "additionalProperties",
        "anyOf",
        "description",
        "enum",
        "items",
        "properties",
        "required",
        "title",
        "type",
    }
)


def _schema_keywords(node: Any) -> set[str]:
    """Collect schema keywords only -- property and $defs names are not keywords."""
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(key)
            if key in {"properties", "$defs"} and isinstance(value, dict):
                for nested in value.values():
                    found |= _schema_keywords(nested)
            else:
                found |= _schema_keywords(value)
    elif isinstance(node, list):
        for item in node:
            found |= _schema_keywords(item)
    return found


def test_real_import_plan_schema_survives_sanitizing() -> None:
    """End-to-end on the schema that actually 400s in production: after
    sanitizing, it must use nothing outside the strict-mode subset."""
    from app.modules.csv_import.schemas import ImportPlan

    sanitized = provider.strict_schema(ImportPlan.model_json_schema())
    assert _schema_keywords(sanitized) <= STRICT_SUPPORTED_KEYWORDS


def test_strict_schema_rewrites_tuple_fields_as_plain_arrays() -> None:
    """Pydantic compiles a tuple to `prefixItems`, which strict mode does not
    support -- and rejects the entire schema over, naming no path."""
    sanitized = provider.strict_schema(
        {"type": "array", "prefixItems": [{"type": "integer"}, {"type": "integer"}]}
    )
    assert sanitized == {"type": "array", "items": {"type": "integer"}}


def test_strict_schema_leaves_non_object_nodes_alone() -> None:
    """An array or scalar node must not gain object-only keywords."""
    sanitized = provider.strict_schema({"type": "array", "items": {"type": "string"}})
    assert sanitized == {"type": "array", "items": {"type": "string"}}


def test_turn_result_is_strict_compatible() -> None:
    """The autopilot's own schemas were designed without any open dict field, so
    they keep the stronger guarantee strict mode gives."""
    assert provider._has_open_object(TurnResult.model_json_schema()) is False


class _FakeResponse:
    status_code = 200

    def json(self) -> dict[str, Any]:
        return {"output": [{"content": [{"type": "output_text", "text": "{}"}]}]}


class _FakeClient:
    def __init__(self, captured: dict[str, Any]) -> None:
        self._captured = captured

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def post(
        self, url: str, *, headers: dict[str, str], json: dict[str, Any]
    ) -> _FakeResponse:
        self._captured["payload"] = json
        return _FakeResponse()


async def test_the_actual_request_turns_strict_off_for_an_open_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    captured: dict[str, Any] = {}
    monkeypatch.setattr(provider.httpx, "AsyncClient", lambda **_: _FakeClient(captured))

    await provider.structured_response(
        instructions="x",
        user_input="y",
        name="crm_command_plan",
        schema=PlanDraft.model_json_schema(),
    )

    assert captured["payload"]["text"]["format"]["strict"] is False


async def test_the_actual_request_keeps_strict_on_for_a_closed_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    captured: dict[str, Any] = {}
    monkeypatch.setattr(provider.httpx, "AsyncClient", lambda **_: _FakeClient(captured))

    await provider.structured_response(
        instructions="x",
        user_input="y",
        name="autopilot_turn",
        schema=TurnResult.model_json_schema(),
    )

    assert captured["payload"]["text"]["format"]["strict"] is True
