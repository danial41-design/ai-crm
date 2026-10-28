from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TestCallSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str = Field(default="", max_length=2000)
    lead_name: str = Field(default="", max_length=120)

    @field_validator("scenario", "lead_name")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return " ".join(value.split())


class TestCallSessionOut(BaseModel):
    test_call_id: UUID
    client_secret: str
    expires_at: int
    model: str
    pipeline_name: str
    stage_name: str
    knowledge_fragments: int


class TestCallEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["lead_transcript", "manager_transcript", "technical_error"]
    text: str = Field(min_length=1, max_length=6000)

    @field_validator("text")
    @classmethod
    def clean_event_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("event text must not be blank")
        return cleaned


class FinishTestCallIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["COMPLETED", "FAILED"] = "COMPLETED"
    failure_reason: str = Field(default="", max_length=1000)

    @field_validator("failure_reason")
    @classmethod
    def clean_failure_reason(cls, value: str) -> str:
        return " ".join(value.split())


class TestCallEventOut(BaseModel):
    id: UUID
    kind: str
    text: str
    created_at: datetime


class TestCallLogOut(BaseModel):
    id: UUID
    status: str
    model: str
    pipeline_name: str
    stage_name: str
    lead_name: str | None
    scenario: str | None
    created_at: datetime
    ended_at: datetime | None
    failure_reason: str | None
    event_count: int = 0


class TestCallLogDetailOut(TestCallLogOut):
    prompt: str
    events: list[TestCallEventOut]
