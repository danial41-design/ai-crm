from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: The channels a teacher can be reached on. Kept as a closed set so the list is
#: renderable and filterable rather than free text that drifts per operator.
ContactKind = Literal["mobile", "whatsapp", "work", "email", "telegram"]

TeacherStatus = Literal["ACTIVE", "INACTIVE", "ARCHIVED"]

SortField = Literal["full_name", "birth_date", "created_at", "hired_at", "status"]


class TeacherContactPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: ContactKind = "mobile"
    value: str = Field(min_length=1, max_length=320)
    note: str | None = Field(default=None, max_length=160)


class TeacherCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str = Field(min_length=1, max_length=240)
    birth_date: date | None = None
    gender: str | None = Field(default=None, max_length=16)
    qualification: str | None = Field(default=None, max_length=240)
    avatar_url: str | None = Field(default=None, max_length=1000)
    hired_at: date | None = None
    note: str | None = Field(default=None, max_length=4000)
    responsible_membership_id: UUID | None = None
    status: TeacherStatus = "ACTIVE"
    color: str | None = Field(default=None, max_length=9)
    branch_ids: list[str] = Field(default_factory=list, max_length=50)
    contacts: list[TeacherContactPayload] = Field(default_factory=list, max_length=20)

    @field_validator("color")
    @classmethod
    def valid_hex(cls, value: str | None) -> str | None:
        """Stored as hex because that is what a calendar can paint with.

        Rejected rather than silently dropped: a colour that does not render is a
        teacher whose lessons are indistinguishable, which is the one job it has.
        """
        if value is None or value == "":
            return None
        text = value.strip()
        if not text.startswith("#") or len(text) not in {4, 7, 9}:
            raise ValueError("color must be a hex value like #7C3AED")
        if any(character not in "0123456789abcdefABCDEF" for character in text[1:]):
            raise ValueError("color must be a hex value like #7C3AED")
        return text.upper()

    @field_validator("branch_ids")
    @classmethod
    def unique_branches(cls, value: list[str]) -> list[str]:
        seen: list[str] = []
        for item in value:
            trimmed = str(item).strip()
            if trimmed and trimmed not in seen:
                seen.append(trimmed)
        return seen


class TeacherUpdate(BaseModel):
    """Every field optional; only what is sent is written.

    ``contacts`` is replace-whole rather than a patch: the editor hands back the
    list it is showing, and merging two orderings of an unkeyed list is guesswork.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=240)
    birth_date: date | None = None
    gender: str | None = Field(default=None, max_length=16)
    qualification: str | None = Field(default=None, max_length=240)
    avatar_url: str | None = Field(default=None, max_length=1000)
    hired_at: date | None = None
    note: str | None = Field(default=None, max_length=4000)
    responsible_membership_id: UUID | None = None
    status: TeacherStatus | None = None
    color: str | None = Field(default=None, max_length=9)
    branch_ids: list[str] | None = Field(default=None, max_length=50)
    contacts: list[TeacherContactPayload] | None = Field(default=None, max_length=20)

    _valid_hex = field_validator("color")(TeacherCreate.valid_hex.__func__)  # type: ignore[attr-defined]
