"""Typed execution plans.

The model proposes a *draft*; the server normalizes it against the tool registry.
Tool version, risk class and failure policy are never taken from the LLM — they are
looked up from the registry, so a plan can only become stricter, never laxer.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.models import RiskLevel
from app.modules.ai_agent.policies import ConfirmationPolicy
from app.modules.ai_agent.registry import REGISTRY, ToolDescriptor

MAX_PLAN_STEPS = 20


class FailurePolicy(StrEnum):
    #: Stop the plan; report committed steps honestly.
    ABORT = "ABORT"
    #: Independent read step; a failure does not invalidate the rest.
    CONTINUE = "CONTINUE"


class PlanStepDraft(BaseModel):
    """The only plan shape a model is allowed to emit."""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=40)
    tool: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list, max_length=MAX_PLAN_STEPS)
    atomic_group: str | None = Field(default=None, max_length=40)


class ClarificationDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    missing_fields: list[str] = Field(default_factory=list, max_length=20)


class PlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: str = Field(max_length=120)
    confidence: float = Field(ge=0.0, le=1.0)
    clarification: ClarificationDraft | None = None
    steps: list[PlanStepDraft] = Field(default_factory=list, max_length=MAX_PLAN_STEPS)


class PlanStep(BaseModel):
    """A normalized step. Everything security-relevant comes from the registry."""

    model_config = ConfigDict(extra="forbid")

    step_id: str
    tool: str
    tool_version: str
    arguments: dict[str, Any]
    dependencies: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    risk: RiskLevel
    atomic_group: str | None = None
    failure_policy: FailurePolicy


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: str
    confidence: float
    steps: list[PlanStep]

    @property
    def mutates(self) -> bool:
        return any(step.risk != RiskLevel.READ for step in self.steps)


def missing_required_fields(descriptor: ToolDescriptor, arguments: dict[str, Any]) -> list[str]:
    """Required arguments the model did not supply.

    These are asked about, never guessed — a missing stage, date, email or amount is a
    clarification, not a default.
    """
    try:
        descriptor.input_model.model_validate(arguments)
    except Exception as exc:  # pydantic ValidationError, kept structural on purpose
        errors = getattr(exc, "errors", None)
        if errors is None:
            raise
        return sorted(
            {
                ".".join(str(part) for part in error["loc"])
                for error in errors(include_url=False)
                if error["type"] == "missing"
            }
        )
    return []


def normalize_plan(draft: PlanDraft) -> Plan:
    """Turn a model draft into a server-authoritative plan.

    Raises 422 for unregistered tools, duplicate step ids or dangling dependencies —
    a malformed plan is a planning failure, not something to repair by guessing.
    """
    steps: list[PlanStep] = []
    seen: set[str] = set()
    for draft_step in draft.steps:
        descriptor = REGISTRY.get(draft_step.tool)
        if descriptor is None or not descriptor.enabled:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                {
                    "code": "UNREGISTERED_TOOL",
                    "message": f"Tool {draft_step.tool} is not in the registry",
                },
            )
        if draft_step.step_id in seen:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                {"code": "INVALID_PLAN", "message": f"Duplicate step id {draft_step.step_id}"},
            )
        seen.add(draft_step.step_id)
        for dependency in draft_step.dependencies:
            if dependency not in seen:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    {
                        "code": "INVALID_PLAN",
                        "message": f"Step {draft_step.step_id} depends on unknown {dependency}",
                    },
                )
        steps.append(
            PlanStep(
                step_id=draft_step.step_id,
                tool=descriptor.key,
                tool_version=descriptor.version,
                arguments=draft_step.arguments,
                dependencies=list(draft_step.dependencies),
                preconditions=sorted(descriptor.required_permissions),
                risk=descriptor.risk_level,
                atomic_group=draft_step.atomic_group,
                failure_policy=(
                    FailurePolicy.CONTINUE
                    if descriptor.risk_level == RiskLevel.READ
                    else FailurePolicy.ABORT
                ),
            )
        )
    return Plan(intent=draft.intent, confidence=draft.confidence, steps=steps)


def requires_confirmation(step: PlanStep) -> bool:
    descriptor = REGISTRY[step.tool]
    return descriptor.confirmation_policy != ConfirmationPolicy.NEVER
