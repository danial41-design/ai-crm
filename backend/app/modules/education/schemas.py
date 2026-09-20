from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EducationResource = Literal[
    "branch",
    "location",
    "room",
    "customer-reject",
    "lead-reject",
    "bonus",
    "group",
    "cgi",
    "subject",
    "study-status",
    "lead-status",
    "lead-source",
    "pay",
    "communication",
    "customer-tariff",
    "discount",
    "log",
    "regular-lesson",
    "tariff",
    "task",
    "user",
    "teacher",
    "test-result",
    "lesson-type",
    "lesson-status",
    "pipeline",
    "pay-account",
    "pay-type",
    "pay-item",
    "pay-item-category",
    "sms-message",
    "mail-message",
    "phone-call",
    "teacher-rate",
    "teacher-working-hour",
]


class EducationResourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    branch_external_id: str = Field(min_length=1, max_length=120)
    data: dict[str, Any]


class EducationResourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data: dict[str, Any]
