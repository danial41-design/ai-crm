"""Server-owned HITL policy constants.

Neither the LLM nor the frontend can relax anything defined here; risk classes and
expiry windows are resolved from the tool registry on every planning pass.
"""

from datetime import timedelta

from app.core.config import settings
from app.models import RiskLevel

#: Hard ceiling for a single BULK tool call. Larger selections must be chunked by the caller.
BULK_MAX_ENTITIES = 500

#: How many affected entities are echoed back to the user in a bulk preview.
BULK_SAMPLE_SIZE = 10

#: Entity payload keys that are never echoed into a preview.
SECRET_ARGUMENT_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "credentials",
        "credential",
        "private_key",
        "webhook_secret",
    }
)


def ttl_for(risk: RiskLevel) -> timedelta:
    """Destructive and bulk actions get a deliberately shorter confirmation window."""
    seconds = settings.hitl_ttl_seconds
    if risk in {RiskLevel.DESTRUCTIVE, RiskLevel.BULK}:
        seconds = max(60, seconds // 3)
    return timedelta(seconds=seconds)


def redact(arguments: dict[str, object]) -> dict[str, object]:
    return {
        key: ("***" if key.lower() in SECRET_ARGUMENT_KEYS else value)
        for key, value in arguments.items()
    }
