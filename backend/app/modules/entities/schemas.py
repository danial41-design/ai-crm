from datetime import date, datetime
from decimal import Decimal
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class StrictPayload(BaseModel):
    """Reject unknown fields outright.

    Tenant, actor and permission fields are owned by the server; a request or a model
    that tries to supply one must fail loudly rather than have it quietly dropped.
    """

    model_config = ConfigDict(extra="forbid")


class ContactPayload(StrictPayload):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    whatsapp: str | None = Field(default=None, max_length=50)
    telegram: str | None = Field(default=None, max_length=120)
    instagram: str | None = Field(default=None, max_length=120)
    birth_date: date | None = None
    gender: str | None = Field(default=None, max_length=16)
    company_id: UUID | None = None
    responsible_membership_id: UUID | None = None
    custom_data: dict[str, Any] = Field(default_factory=dict)


class CompanyPayload(StrictPayload):
    name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    responsible_membership_id: UUID | None = None
    custom_data: dict[str, Any] = Field(default_factory=dict)


class DealPayload(StrictPayload):
    title: str = Field(min_length=1, max_length=200)
    lead_id: UUID | None = None
    contact_id: UUID | None = None
    company_id: UUID | None = None
    pipeline_id: UUID | None = None
    stage_id: UUID | None = None
    responsible_membership_id: UUID | None = None
    status: str = "OPEN"
    amount: Decimal | None = None
    currency: str | None = None
    custom_data: dict[str, Any] = Field(default_factory=dict)


class ServicePayload(StrictPayload):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    price: Decimal | None = None
    currency: str | None = None
    active: bool = True
    custom_data: dict[str, Any] = Field(default_factory=dict)


class TaskPayload(StrictPayload):
    title: str = Field(min_length=1, max_length=240)
    description: str | None = None
    status: str = "OPEN"
    priority: str = "NORMAL"
    due_at: datetime | None = None
    assignee_membership_id: UUID | None = None
    entity_type: str | None = None
    entity_id: UUID | None = None


class EventPayload(StrictPayload):
    title: str = Field(min_length=1, max_length=240)
    starts_at: datetime
    ends_at: datetime
    timezone: str
    location: str | None = None
    entity_type: str | None = None
    entity_id: UUID | None = None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class CustomFieldPayload(StrictPayload):
    entity_type: str = Field(pattern="^(contact|company|lead|deal|service|task)$")
    key: str = Field(pattern="^[a-z][a-z0-9_]{1,62}$")
    name: str = Field(min_length=1, max_length=160)
    field_type: str = Field(pattern="^(text|number|boolean|date|datetime|select|multi_select)$")
    required: bool = False
    config: dict[str, Any] = Field(default_factory=dict)
    active: bool = True

    @model_validator(mode="after")
    def validate_config(self) -> Self:
        if self.field_type in {"select", "multi_select"}:
            options = self.config.get("options")
            if (
                not isinstance(options, list)
                or not options
                or not all(isinstance(option, str) and option for option in options)
                or len(options) != len(set(options))
            ):
                raise ValueError("select fields require unique non-empty string options")
        return self


class AutomationPayload(StrictPayload):
    name: str = Field(min_length=1, max_length=200)
    status: str = "DRAFT"
    trigger: dict[str, Any]
    conditions: dict[str, Any] = Field(default_factory=dict)
    delay: dict[str, Any] = Field(default_factory=dict)
    actions: list[dict[str, Any]] = Field(min_length=1, max_length=20)


class EntityPatch(StrictPayload):
    values: dict[str, Any]
    reason: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = None
