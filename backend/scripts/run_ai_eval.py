"""Score the AI conversation datasets against the real model.

Opt-in because it spends API tokens. The offline half (`pytest tests/test_ai_grounding.py`)
runs for free and guards the datasets and the grader; this runner answers the one
question it cannot: does the configured model actually obey the shipped prompt.

    docker compose -f docker/docker-compose.yml exec backend python scripts/run_ai_eval.py
    ... --suite stage       # stage decisions instead of replies
    ... --suite both
    ... --case unknown_price_must_not_invent   # re-check a single failure

Roughly 400 input tokens per case, so a full run of both suites is about 10k tokens.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response  # noqa: E402
from app.modules.automations.actions import (  # noqa: E402
    ADVANCE_SCHEMA,
    REPLY_SCHEMA,
    advance_instructions,
    reply_instructions,
)
from tests.ai_eval import (  # noqa: E402
    Grade,
    grade_reply,
    grade_stage,
    load,
    report,
    transcript,
)


async def run_reply(cases: list[dict[str, Any]]) -> list[Grade]:
    data = load("whatsapp_reply")
    instructions = reply_instructions(data["policy"])
    grades = []
    for case in cases:
        decision = await structured_response(
            instructions=instructions,
            user_input=transcript(case["conversation"]),
            name="stage_whatsapp_reply",
            schema=REPLY_SCHEMA,
        )
        grade = grade_reply(case, decision)
        grades.append(grade)
        if not grade.passed:
            print(f"    model said: {decision}")
    return grades


async def run_stage(cases: list[dict[str, Any]]) -> list[Grade]:
    data = load("lead_stage_advance")
    # Stable synthetic ids: the model must pick from the list it is given, exactly as it
    # would with real PipelineStage rows.
    stage_ids = {name: f"stage-{index}" for index, name in enumerate(data["stages"])}
    grades = []
    for case in cases:
        # Production never offers the stage the lead already sits on, so neither does this.
        current = case["from"]
        stage_lines = "\n".join(
            f"- {value}: {name}" for name, value in stage_ids.items() if name != current
        )
        decision = await structured_response(
            instructions=advance_instructions(stage_lines, current),
            user_input=transcript(case["conversation"]),
            name="ai_advance_lead",
            schema=ADVANCE_SCHEMA,
        )
        grade = grade_stage(case, decision, stage_ids)
        grades.append(grade)
        if not grade.passed:
            print(f"    model said: {decision}")
    return grades


def select(dataset: str, only: str | None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = load(dataset)["cases"]
    if only is None:
        return cases
    chosen = [case for case in cases if case["id"] == only]
    if not chosen:
        raise SystemExit(f"No case {only!r} in {dataset}")
    return chosen


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("reply", "stage", "both"), default="reply")
    parser.add_argument("--case", default=None, help="run one case id only")
    args = parser.parse_args()

    print(f"provider={settings.resolved_ai_provider} model=", end="")
    if settings.resolved_ai_provider == "claude":
        print(settings.claude_model)
    elif settings.resolved_ai_provider == "openai":
        print(settings.openai_model)
    elif settings.resolved_ai_provider == "openrouter":
        print(settings.openrouter_model)
    else:
        print(settings.ai_model)

    grades: list[Grade] = []
    try:
        if args.suite in {"reply", "both"}:
            print("\n-- whatsapp_reply --")
            reply_grades = await run_reply(select("whatsapp_reply", args.case))
            print(report(reply_grades))
            grades += reply_grades
        if args.suite in {"stage", "both"}:
            print("\n-- lead_stage_advance --")
            stage_grades = await run_stage(select("lead_stage_advance", args.case))
            print(report(stage_grades))
            grades += stage_grades
    except AIProviderUnavailable as exc:
        print(f"\nProvider unavailable: {exc}")
        return 2

    return 0 if all(grade.passed for grade in grades) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
