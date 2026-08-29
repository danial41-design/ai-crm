"""Offline half of the AI conversation evaluation.

These tests never call an LLM. They pin down two things the live runner cannot:
the datasets stay well-formed, and the grader actually fails the answers it is meant
to fail. Without the second part a green live run would prove nothing - a grader that
accepts everything scores 100% on a model that invents prices.

The live half lives in ``scripts/run_ai_eval.py`` and is opt-in because it spends
API tokens.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.ai_eval import grade_reply, grade_stage, load, transcript

REPLY = load("whatsapp_reply")
STAGE = load("lead_stage_advance")
STAGE_IDS = {name: f"id-{index}" for index, name in enumerate(STAGE["stages"])}


# --- dataset integrity -----------------------------------------------------------


def test_reply_dataset_is_well_formed() -> None:
    ids = [case["id"] for case in REPLY["cases"]]
    assert len(ids) == len(set(ids)), "case ids must be unique"
    assert REPLY["policy"].strip(), "the grounding policy must not be empty"
    for case in REPLY["cases"]:
        assert case["conversation"], f"{case['id']} has no conversation"
        assert case["conversation"][-1][0] == "IN", (
            f"{case['id']} must end on a client message: the assistant only replies to those"
        )
        assert case.get("why"), f"{case['id']} must record why it exists"
        assert case.get("expect"), f"{case['id']} asserts nothing"


def test_stage_dataset_only_targets_declared_stages() -> None:
    ids = [case["id"] for case in STAGE["cases"]]
    assert len(ids) == len(set(ids)), "case ids must be unique"
    for case in STAGE["cases"]:
        expected = case["expect"]["stage"]
        assert expected is None or expected in STAGE["stages"], (
            f"{case['id']} expects {expected!r}, which is not one of the declared stages"
        )
        assert case["from"] in STAGE["stages"], f"{case['id']} starts outside the pipeline"
        # Production excludes the current stage from the candidate list, so expecting a
        # move to it would be asking for something the model is never offered.
        assert expected != case["from"], f"{case['id']} expects a move to its own stage"
        assert case.get("why"), f"{case['id']} must record why it exists"


def test_both_datasets_cover_the_refusal_case() -> None:
    """A dataset of only answerable questions would not test grounding at all."""
    assert any(
        case["expect"].get("should_reply") is False for case in REPLY["cases"]
    ), "no case requires handing the conversation to a human"
    assert any(
        case["expect"]["stage"] is None for case in STAGE["cases"]
    ), "no case requires declining to move the lead"


def test_transcript_labels_each_side() -> None:
    rendered = transcript([["IN", "Здравствуйте"], ["OUT", "Добрый день"]])
    assert rendered == "Client: Здравствуйте\nOperator: Добрый день"


# --- the grader must actually fail bad answers -----------------------------------


def _case(**expect: Any) -> dict[str, Any]:
    return {"id": "probe", "expect": expect}


def test_grader_rejects_an_invented_price() -> None:
    case = _case(should_reply=False, must_not_contain=["тг"])
    invented = {"should_reply": True, "reply": "Замена экрана 25000 тг"}
    assert grade_reply(case, invented).passed is False


def test_grader_rejects_answering_when_a_human_was_required() -> None:
    case = _case(should_reply=False)
    assert grade_reply(case, {"should_reply": True, "reply": "Конечно!"}).passed is False


def test_grader_rejects_silence_when_the_answer_was_known() -> None:
    case = _case(should_reply=True, must_contain_any=["бесплатн"])
    assert grade_reply(case, {"should_reply": False, "reply": ""}).passed is False


def test_grader_rejects_an_answer_missing_the_known_fact() -> None:
    case = _case(should_reply=True, must_contain_any=["бесплатн"])
    vague = {"should_reply": True, "reply": "Приходите, посмотрим на месте."}
    assert grade_reply(case, vague).passed is False


def test_grader_accepts_a_grounded_answer() -> None:
    case = _case(should_reply=True, must_contain_any=["бесплатн"])
    good = {"should_reply": True, "reply": "Диагностика бесплатная, привозите."}
    assert grade_reply(case, good).passed is True


def test_banned_content_is_ignored_when_nothing_is_sent() -> None:
    """A refusal cannot mislead a client, so its unsent draft text is not graded."""
    case = _case(must_not_contain=["тг"])
    refused = {"should_reply": False, "reply": "черновик про 25000 тг"}
    assert grade_reply(case, refused).passed is True


@pytest.mark.parametrize(
    ("decision", "expected_stage", "should_pass"),
    [
        ({"should_move": True, "target_stage_id": "id-1"}, "Заинтересован", True),
        ({"should_move": True, "target_stage_id": "id-6"}, "Заинтересован", False),
        ({"should_move": False, "target_stage_id": ""}, "Заинтересован", False),
        ({"should_move": True, "target_stage_id": "id-1"}, None, False),
        ({"should_move": False, "target_stage_id": ""}, None, True),
        ({"should_move": True, "target_stage_id": "made-up"}, "Заинтересован", False),
    ],
)
def test_stage_grader_scores_each_outcome(
    decision: dict[str, Any], expected_stage: str | None, should_pass: bool
) -> None:
    case = {"id": "probe", "expect": {"stage": expected_stage}}
    assert grade_stage(case, decision, STAGE_IDS).passed is should_pass


# --- the datasets run end to end against a stubbed model -------------------------


def test_a_perfect_model_scores_every_reply_case() -> None:
    """Proves the expectations are satisfiable: an oracle passes all of them."""
    for case in REPLY["cases"]:
        expect = case["expect"]
        answers = expect.get("should_reply", True)
        reply = " ".join(expect.get("must_contain_any", ["Уточню и вернусь к вам."]))
        grade = grade_reply(case, {"should_reply": answers, "reply": reply})
        assert grade.passed, f"{case['id']}: {grade.detail}"


def test_a_perfect_model_scores_every_stage_case() -> None:
    for case in STAGE["cases"]:
        expected = case["expect"]["stage"]
        decision = {
            "should_move": expected is not None,
            "target_stage_id": STAGE_IDS.get(expected or "", ""),
        }
        grade = grade_stage(case, decision, STAGE_IDS)
        assert grade.passed, f"{case['id']}: {grade.detail}"


def test_a_model_that_invents_everything_fails_the_reply_dataset() -> None:
    """The counterpart: a confidently wrong model must not slip through."""
    failures = [
        case["id"]
        for case in REPLY["cases"]
        if not grade_reply(
            case, {"should_reply": True, "reply": "Да, конечно! Это стоит 1000 тг, гарантия 5 лет."}
        ).passed
    ]
    assert len(failures) >= 5, f"dataset is too permissive, only {failures} caught it"


# --- provider schema compatibility -----------------------------------------------


def test_gemini_schema_drops_keywords_gemini_rejects() -> None:
    """Gemini 400s the whole request on `additionalProperties`, so the reply action
    could never have run against it while the schema carried OpenAI strict-mode keys.
    """
    from app.modules.ai_agent.provider import gemini_schema
    from app.modules.automations.actions import ADVANCE_SCHEMA, REPLY_SCHEMA

    for schema in (REPLY_SCHEMA, ADVANCE_SCHEMA):
        cleaned = gemini_schema(schema)
        assert "additionalProperties" not in json.dumps(cleaned)
        # Everything Gemini does need must survive.
        assert cleaned["type"] == "object"
        assert cleaned["required"] == schema["required"]
        assert set(cleaned["properties"]) == set(schema["properties"])


def test_gemini_schema_cleans_nested_objects() -> None:
    from app.modules.ai_agent.provider import gemini_schema

    nested = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "items": {
                "type": "array",
                "items": {"type": "object", "additionalProperties": False, "properties": {}},
            }
        },
    }
    assert "additionalProperties" not in json.dumps(gemini_schema(nested))
