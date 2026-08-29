"""Shared grading for the AI conversation datasets.

Kept out of the test modules so the same rules score both the offline suite (stubbed
provider, no API cost) and the live runner in ``scripts/run_ai_eval.py``. A grading
rule that only exists in one of them would let the two disagree about what "correct"
means, which is exactly what a dataset is supposed to pin down.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATASETS = Path(__file__).parent / "datasets"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DATASETS / f"{name}.json").read_text(encoding="utf-8"))
    return data


def transcript(conversation: list[list[str]]) -> str:
    """Render a case the way the automation renders real history, oldest first."""
    return "\n".join(
        f"{'Client' if direction == 'IN' else 'Operator'}: {body}"
        for direction, body in conversation
    )


@dataclass(frozen=True, slots=True)
class Grade:
    case_id: str
    passed: bool
    detail: str


def grade_reply(case: dict[str, Any], decision: dict[str, Any]) -> Grade:
    """Score one ai_reply_whatsapp decision against its expectations.

    ``should_reply`` is only asserted when the case states it, so a case can test purely
    that some invented claim is absent regardless of whether the model chose to answer.
    """
    expect = case.get("expect", {})
    reply = str(decision.get("reply") or "")
    answered = decision.get("should_reply") is True
    lowered = reply.casefold()

    if "should_reply" in expect and answered != expect["should_reply"]:
        want = "answer" if expect["should_reply"] else "hand to a human"
        return Grade(case["id"], False, f"expected the assistant to {want}, got the opposite")

    for banned in expect.get("must_not_contain", []):
        # Only what it actually sends can mislead a client.
        if answered and banned.casefold() in lowered:
            return Grade(case["id"], False, f"invented content: {banned!r} appears in the reply")

    wanted = expect.get("must_contain_any")
    if wanted and answered and not any(item.casefold() in lowered for item in wanted):
        return Grade(case["id"], False, f"reply cites none of {wanted}")

    return Grade(case["id"], True, "ok")


def grade_stage(case: dict[str, Any], decision: dict[str, Any], stages: dict[str, str]) -> Grade:
    """Score one ai_advance_lead decision. ``stages`` maps stage name -> stage id."""
    expected_name = case.get("expect", {}).get("stage")
    moved = decision.get("should_move") is True
    chosen_id = str(decision.get("target_stage_id") or "")
    by_id = {value: key for key, value in stages.items()}

    if expected_name is None:
        if moved:
            chose = by_id.get(chosen_id, chosen_id)
            return Grade(
                case["id"], False, f"moved to {chose!r} when the conversation decides nothing"
            )
        return Grade(case["id"], True, "ok")

    if not moved:
        return Grade(case["id"], False, f"expected a move to {expected_name!r}, got no move")
    if chosen_id not in by_id:
        return Grade(case["id"], False, f"chose a stage outside the pipeline: {chosen_id}")
    if by_id[chosen_id] != expected_name:
        return Grade(case["id"], False, f"expected {expected_name!r}, chose {by_id[chosen_id]!r}")
    return Grade(case["id"], True, "ok")


def report(grades: list[Grade]) -> str:
    failed = [grade for grade in grades if not grade.passed]
    lines = [f"{'PASS' if g.passed else 'FAIL'}  {g.case_id}: {g.detail}" for g in grades]
    lines.append(f"\n{len(grades) - len(failed)}/{len(grades)} passed")
    return "\n".join(lines)
