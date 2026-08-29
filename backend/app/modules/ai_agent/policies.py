from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.core.context import ActorContext
from app.models import RiskLevel


class ConfirmationPolicy(StrEnum):
    NEVER = "NEVER"
    REQUIRED = "REQUIRED"
    POLICY_BOUND = "POLICY_BOUND"


class TenantScope(StrEnum):
    ACTOR_ORGANIZATION = "ACTOR_ORGANIZATION"


class AuditPolicy(StrEnum):
    ACTIVITY_ONLY = "ACTIVITY_ONLY"
    MUTATION_ATOMIC = "MUTATION_ATOMIC"


class IdempotencyPolicy(StrEnum):
    NONE = "NONE"
    PENDING_ACTION = "PENDING_ACTION"


class RetryPolicy(StrEnum):
    SAFE_TRANSIENT = "SAFE_TRANSIENT"
    NEVER = "NEVER"


class PolicyDescriptor(Protocol):
    @property
    def required_permissions(self) -> frozenset[str]: ...

    @property
    def risk_level(self) -> RiskLevel: ...

    @property
    def confirmation_policy(self) -> ConfirmationPolicy: ...


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    confirmation_required: bool


def evaluate_tool_policy(actor: ActorContext, descriptor: PolicyDescriptor) -> PolicyDecision:
    for permission in descriptor.required_permissions:
        actor.require(permission)
    return PolicyDecision(
        confirmation_required=descriptor.confirmation_policy != ConfirmationPolicy.NEVER
    )
