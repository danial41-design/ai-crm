from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AlfaPersonBase(BaseModel):
    """Fields shared by AlfaCRM's two customer/index states.

    AlfaCRM stores students and leads in one source model.  They intentionally
    become two public contracts here so IFlow's Contact/Lead contract never has
    to carry Alfa-only fields or ambiguous nullable columns.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    external_id: str
    branch_id: str
    branch_name: str
    name: str
    phones: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)
    addresses: list[str] = Field(default_factory=list)
    websites: list[str] = Field(default_factory=list)
    date_of_birth: str | None = None
    gender: str | None = None
    note: str | None = None
    assigned_id: str | None = None
    assigned_name: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class AlfaCustomerOut(AlfaPersonBase):
    kind: Literal["CUSTOMER"] = "CUSTOMER"
    study_status_id: str | None = None
    study_status_name: str | None = None
    group_ids: list[str] = Field(default_factory=list)
    group_names: list[str] = Field(default_factory=list)
    teacher_ids: list[str] = Field(default_factory=list)
    teacher_names: list[str] = Field(default_factory=list)
    balance: Decimal | None = None
    paid_lesson_count: int | None = None
    last_attend_date: str | None = None
    next_lesson_date: str | None = None
    paid_till: str | None = None
    reject_id: str | None = None
    reject_name: str | None = None


class AlfaLeadOut(AlfaPersonBase):
    kind: Literal["LEAD"] = "LEAD"
    lead_status_ids: list[str] = Field(default_factory=list)
    lead_status_names: list[str] = Field(default_factory=list)
    lead_source_id: str | None = None
    lead_source_name: str | None = None
    pipeline_id: str | None = None
    pipeline_name: str | None = None
    reject_id: str | None = None
    reject_name: str | None = None
