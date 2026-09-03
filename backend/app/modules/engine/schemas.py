"""Structured output contract for one autopilot turn."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.pipelines.stage_config import KEY_PATTERN


class ExtractedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["organization", "contact", "lead"]
    key: str = Field(pattern=KEY_PATTERN)
    value: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0.0, le=1.0)
    #: "explicit" only when the client stated it in this message; "inferred"
    #: otherwise. Required fields with ``accept_inferred=False`` ignore inferred
    #: facts entirely, so an overconfident guess can never skip a real question.
    source: Literal["explicit", "inferred"]


class TurnResult(BaseModel):
    """What the model returns for one incoming message.

    ``trigger`` is validated against the stage's own vocabulary by the caller, not
    by this schema: the allowed set changes per stage and per tenant, so a plain
    ``str`` here with server-side coercion to "neutral" on a bad value is safer
    than trusting a model-authored enum.
    """

    model_config = ConfigDict(extra="forbid")

    trigger: str = Field(pattern=KEY_PATTERN)
    facts: list[ExtractedFact] = Field(default_factory=list, max_length=10)
    #: A free-form draft reply consistent with the stage's goal and strategy. May be
    #: overridden or discarded by the caller (a pending question always wins; a
    #: safety-stop trigger discards it; a scenario rule may replace it outright).
    reply: str = Field(default="", max_length=1500)
    followup_at: str | None = Field(default=None, max_length=80)
