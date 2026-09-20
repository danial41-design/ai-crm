from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

#: Only channels the CRM can actually deliver on are accepted.
CHANNELS = ("whatsapp", "instagram")

DIRECTION_IN = "IN"
DIRECTION_OUT = "OUT"


class MessageSend(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_id: UUID
    body: str = Field(min_length=1, max_length=4000)
    channel: str = Field(default="whatsapp", pattern=r"^(whatsapp|instagram)$")


class WahaWebhookEvent(BaseModel):
    """Untrusted provider payload.

    ``extra="ignore"`` because WAHA sends a large, version-dependent envelope; only
    the fields below are ever read, so new provider fields cannot reach the CRM.
    """

    model_config = ConfigDict(extra="ignore")

    event: str = ""
    session: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
