from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

FinanceKind = Literal[
    "PAYMENT", "ACCOUNT", "PAYMENT_TYPE", "ITEM", "ITEM_CATEGORY", "DISCOUNT", "BONUS"
]


class FinanceRecordWrite(BaseModel):
    """The shared editable shape for operations and finance directories."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: FinanceKind
    name: str = Field(min_length=1, max_length=240)
    branch_external_id: str | None = Field(default=None, max_length=120)
    occurred_on: date | None = None
    amount: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    customer_external_id: str | None = Field(default=None, max_length=120)
    customer_name: str | None = Field(default=None, max_length=240)
    status: str = Field(default="CONFIRMED", min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=4000)
    payload: dict[str, Any] = Field(default_factory=dict)


class FinanceRecordPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=240)
    branch_external_id: str | None = Field(default=None, max_length=120)
    occurred_on: date | None = None
    amount: Decimal | None = Field(default=None, max_digits=18, decimal_places=2)
    customer_external_id: str | None = Field(default=None, max_length=120)
    customer_name: str | None = Field(default=None, max_length=240)
    status: str | None = Field(default=None, min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=4000)
    payload: dict[str, Any] | None = None
