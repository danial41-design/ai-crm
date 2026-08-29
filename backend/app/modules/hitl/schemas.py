from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models import PendingAction, PendingState, RiskLevel


class Decision(StrEnum):
    CONFIRM = "CONFIRM"
    CANCEL = "CANCEL"


class DecisionRequest(BaseModel):
    """The only payload a client may submit for a pending action.

    It carries no replacement arguments on purpose: a confirmation can never widen,
    narrow or edit the command that was previewed.
    """

    model_config = ConfigDict(extra="forbid")

    decision: Decision
    expected_version: int


class ApplyRequest(BaseModel):
    """Optimistic-concurrency guard for the AI onboarding apply endpoint."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int | None = None


class PendingActionOut(BaseModel):
    id: UUID
    execution_id: UUID
    conversation_id: UUID | None
    tool_key: str
    tool_version: str
    description: str
    risk_level: RiskLevel
    state: PendingState
    version: int
    affected_count: int
    preview: dict[str, Any]
    warnings: list[str]
    criteria: dict[str, Any] | None
    created_at: datetime
    expires_at: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    completed_at: datetime | None
    result: dict[str, Any] | None
    error: str | None

    @classmethod
    def of(cls, action: PendingAction) -> "PendingActionOut":
        return cls(
            id=action.id,
            execution_id=action.execution_id,
            conversation_id=action.conversation_id,
            tool_key=action.tool_key,
            tool_version=action.tool_version,
            description=action.description,
            risk_level=action.risk_level,
            state=action.state,
            version=action.version,
            affected_count=action.affected_count,
            preview=action.preview,
            warnings=list(action.warnings or []),
            criteria=action.criteria,
            created_at=action.created_at,
            expires_at=action.expires_at,
            confirmed_at=action.confirmed_at,
            cancelled_at=action.cancelled_at,
            completed_at=action.completed_at,
            result=action.result,
            error=action.error,
        )
