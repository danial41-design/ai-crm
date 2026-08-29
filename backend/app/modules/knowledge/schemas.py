from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Tags are a controlled-ish vocabulary: these are offered in the UI, but a tenant may
#: add its own, because "гарантийный талон" is a real tag for exactly one business.
SUGGESTED_TAGS = (
    "прайс",
    "презентация",
    "каталог",
    "инструкция",
    "адрес",
    "услуги",
    "договор",
    "сертификат",
    "отзывы",
    "портфолио",
)

MAX_TAGS = 12
TAG_MAX_LENGTH = 40


def clean_tags(values: list[str] | None) -> list[str]:
    """Normalize a tag list: trimmed, lowercased, de-duplicated, order preserved."""
    seen: dict[str, None] = {}
    for value in values or []:
        tag = " ".join(str(value or "").strip().lower().split())[:TAG_MAX_LENGTH]
        if tag:
            seen.setdefault(tag, None)
    return list(seen)[:MAX_TAGS]


class KnowledgeAssetUpdate(BaseModel):
    """Editable metadata. The file itself is immutable — re-upload to replace it.

    ``extra="forbid"`` so a client cannot try to set ``status`` or ``storage_key``: both
    are server-owned, and a writable storage key would be a path-traversal primitive.
    """

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = Field(default=None, max_length=MAX_TAGS)
    sendable: bool | None = None
    auto_attach_first_contact: bool | None = None
    send_conditions: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else clean_tags(value)


class KnowledgeAssetOut(BaseModel):
    id: UUID
    title: str
    description: str | None
    kind: str
    media_type: str
    file_name: str
    byte_size: int
    status: str
    error: str | None
    tags: list[str]
    sendable: bool
    auto_attach_first_contact: bool
    send_conditions: str | None
    uploaded_by: str | None
    uploaded_at: str
    processed_at: str | None
    #: How much text came out, not the text itself: a list endpoint that returned the
    #: full extraction of every material would be megabytes.
    text_length: int
    chunk_count: int
    version: int


class KnowledgeUploadResult(BaseModel):
    """Per-file outcome of a multi-file upload.

    A batch is not all-or-nothing: one oversized video must not discard the four
    documents that uploaded cleanly alongside it.
    """

    file_name: str
    status: str
    asset: KnowledgeAssetOut | None = None
    error: str | None = None


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_id: UUID
    lead_id: UUID | None = None
    #: Optional steer from the manager ("предложи встречу на след. неделе"). Guidance for
    #: the draft, never authority: it cannot unlock a material or bypass grounding.
    instruction: str | None = Field(default=None, max_length=1000)
    #: Set when the manager explicitly wants a nudge after their own unanswered message.
    follow_up: bool = False


class DraftAttachment(BaseModel):
    id: UUID
    title: str
    file_name: str
    media_type: str
    kind: str
    byte_size: int
    reason: str


class DraftUsage(BaseModel):
    """What went into the prompt, so the cost is visible rather than guessed at."""

    messages_used: int
    summary_used: bool
    #: Knowledge fragments put in the prompt, and how many of those the AI was allowed
    #: to offer as a file. They differ whenever a material is quotable but not sendable.
    fragments_used: int
    attachments_offered: int
    prompt_chars: int


class DraftOut(BaseModel):
    #: NEW - no history at all; REPLY - the client wrote last; AWAITING - we wrote last
    #: and they have not answered.
    conversation_state: str
    message: str
    attachments: list[DraftAttachment]
    reason: str
    should_send: bool
    warning: str | None
    usage: DraftUsage


class OutreachSend(BaseModel):
    """What the manager confirmed, after any edit they made in the preview."""

    model_config = ConfigDict(extra="forbid")

    contact_id: UUID
    body: str = Field(min_length=1, max_length=4000)
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)
    #: Client-supplied so a retried request after a dropped connection collapses onto
    #: the same pending action instead of sending twice.
    idempotency_key: str | None = Field(default=None, max_length=120)


class OutreachResult(BaseModel):
    status: str
    pending_action_id: str | None = None
    expected_version: int | None = None
    preview: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    expires_at: str | None = None
