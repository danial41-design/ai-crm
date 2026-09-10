from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PassKind = Literal["SUBSCRIPTION", "TARIFF"]


class PassRecordWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: PassKind
    name: str = Field(min_length=1, max_length=240)
    branch_external_id: str | None = Field(default=None, max_length=120)
    customer_external_id: str | None = Field(default=None, max_length=120)
    customer_name: str | None = Field(default=None, max_length=240)
    tariff_external_id: str | None = Field(default=None, max_length=120)
    start_date: date | None = None
    end_date: date | None = None
    price: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    lesson_limit: int | None = Field(default=None, ge=0, le=100000)
    lessons_used: int = Field(default=0, ge=0, le=100000)
    balance: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    status: str = Field(default="ACTIVE", min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=4000)
    payload: dict[str, Any] = Field(default_factory=dict)


class PassRecordPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: PassKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=240)
    branch_external_id: str | None = Field(default=None, max_length=120)
    customer_external_id: str | None = Field(default=None, max_length=120)
    customer_name: str | None = Field(default=None, max_length=240)
    tariff_external_id: str | None = Field(default=None, max_length=120)
    start_date: date | None = None
    end_date: date | None = None
    price: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    lesson_limit: int | None = Field(default=None, ge=0, le=100000)
    lessons_used: int | None = Field(default=None, ge=0, le=100000)
    balance: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    status: str | None = Field(default=None, min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=4000)
    payload: dict[str, Any] | None = None


class PassAdjustment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lessons: int = Field(default=0, ge=-100000, le=100000)
    balance: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    end_date: date | None = None
    note: str | None = Field(default=None, max_length=4000)
