from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LeadCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    pipeline_id: UUID
    stage_id: UUID
    contact_id: UUID | None = None
    company_id: UUID | None = None
    responsible_membership_id: UUID | None = None
    source: str | None = None
    status: str = "OPEN"
    estimated_value: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    notes: str | None = Field(default=None, max_length=4000)
    custom_data: dict[str, Any] = Field(default_factory=dict)


class ClientContactCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=320)
    whatsapp: str | None = Field(default=None, max_length=50)
    telegram: str | None = Field(default=None, max_length=120)
    instagram: str | None = Field(default=None, max_length=120)
    birth_date: date | None = None
    gender: str | None = Field(default=None, max_length=16)
    #: The organization this client belongs to, when the client is one. Validated
    #: against the tenant before use, like every other reference on this path.
    company_id: UUID | None = None


class LeadClientCreate(BaseModel):
    lead: LeadCreate
    contact: ClientContactCreate
    first_touch_mode: Literal["queue", "now"] = "queue"


class FirstTouchPreview(BaseModel):
    scheduled_for: datetime


class LeadUpdate(BaseModel):
    title: str | None = None
    #: Lets a card created without contact details be linked to one later; without it a
    #: client added by name alone could never be made reachable.
    contact_id: UUID | None = None
    responsible_membership_id: UUID | None = None
    source: str | None = None
    status: str | None = None
    estimated_value: Decimal | None = None
    currency: str | None = None
    notes: str | None = Field(default=None, max_length=4000)
    custom_data: dict[str, Any] | None = None
    expected_version: int


class LeadMove(BaseModel):
    target_pipeline_id: UUID
    target_stage_id: UUID
    reason: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = None


class LeadAIControl(BaseModel):
    paused: bool
    reason: str = Field(min_length=3, max_length=1000)
    expected_version: int


class LeadTouchSchedule(BaseModel):
    scheduled_for: datetime


class LeadAttentionControl(BaseModel):
    clear: bool = True


class LeadTouchOut(BaseModel):
    schedule_reason: str | None = None
    waiting_for_reply: bool = False
    next_after_send_days: float | None = None
    reminders_sent: int = 0
    reminder_limit: int = 0
    followup_plan: dict[str, Any] = Field(default_factory=dict)
    first_touch_pending: bool
    first_touch_at: datetime | None
    scheduled_for: datetime | None
    next_attempt_at: datetime | None
    touch_status: str
    schedule_source: str
    touch_sequence_step: int
    retry_count: int
    last_touch_at: datetime | None
    last_touch_error: str | None
    attention_required: bool
    attention_reason: str | None
    overdue_days: int


class LeadTouchEventOut(BaseModel):
    id: UUID
    event_type: str
    scheduled_for: datetime | None
    next_attempt_at: datetime | None
    reason: str | None
    created_at: datetime


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    pipeline_id: UUID
    stage_id: UUID
    contact_id: UUID | None
    company_id: UUID | None
    responsible_membership_id: UUID | None
    source: str | None
    status: str
    estimated_value: Decimal | None
    currency: str | None
    notes: str | None
    custom_data: dict[str, Any]
    ai_paused: bool
    next_touch_at: datetime | None = None
    first_touch_pending: bool = False
    touch_status: str | None = None
    touch_reason: str | None = None
    #: Last outbound and last inbound message. Both already sit in the autopilot
    #: state row the list query loads, so the client list can show a real "last
    #: contact" column without a second round trip.
    last_touch_at: datetime | None = None
    last_incoming_at: datetime | None = None
    created_at: datetime
    #: Drives the board's "no movement for N" pill, so a stalled card is visible.
    updated_at: datetime
    version: int


class MoveResult(BaseModel):
    lead: LeadOut
    old_pipeline_id: UUID
    old_stage_id: UUID
    audit_id: UUID
