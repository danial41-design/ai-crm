"""Contracts for deterministic CSV/XLSX client import.

``ImportPlan`` is intentionally built from pieces the rest of the codebase already
validates: stage settings are a real :class:`StageConfig`, and custom fields are the
same :class:`BlueprintField` used by onboarding -- one column-mapping
mistake cannot smuggle in a stage or field shape nothing else in the CRM understands.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.onboarding.schemas import BlueprintField
from app.modules.pipelines.stage_config import StageConfig

#: What one CSV column may become. Keep in sync with the deterministic planner and
#: normalization service; no model is allowed to invent storage destinations.
MAPS_TO_PATTERN = (
    r"^(contact\.(first_name|last_name|phone|email|whatsapp|telegram|instagram)"
    r"|lead\.(title|notes|source|estimated_value|currency)"
    r"|company\.(name|okved|founded_at|legal_address)"
    r"|custom:[a-z][a-z0-9_]{1,62}"
    r"|skip)$"
)


class InitialTouchPlan(BaseModel):
    """Owner-selected outbound window and cadence for one spreadsheet import."""

    model_config = ConfigDict(extra="forbid")

    start_hour: int = Field(default=9, ge=0, le=23)
    end_hour: int = Field(default=20, ge=1, le=23)
    interval_minutes: int = Field(default=10, ge=8, le=13)

    @model_validator(mode="after")
    def _valid_daytime_window(self) -> InitialTouchPlan:
        if self.start_hour >= self.end_hour:
            raise ValueError("end_hour must be after start_hour")
        return self


class ImportPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Base64-encoded raw file bytes -- a CSV or an .xlsx workbook. Kept binary
    #: end-to-end so a Windows-1251 CSV export is decoded correctly server-side,
    #: and an Excel file is parsed as a workbook instead of being mangled by a
    #: browser-side UTF-8 text read before it ever reaches this API.
    csv_base64: str = Field(min_length=1, max_length=14_000_000)
    filename: str = Field(default="import.csv", max_length=255)

    #: Import into this pipeline's real stages. When omitted, the first existing
    #: lead pipeline is used; only a new workspace receives the standard funnel.
    pipeline_id: UUID | None = None

    #: Kept for API compatibility. Spreadsheet import does not send this value to AI.
    business_context: str = Field(default="", max_length=4000)

    #: Chosen after the operator attaches a spreadsheet. Stored with the preview
    #: and applied atomically with the imported leads.
    initial_touch_plan: InitialTouchPlan | None = None


class ColumnMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    header: str = Field(min_length=1, max_length=200)
    maps_to: str = Field(pattern=MAPS_TO_PATTERN)


class StageDraft(BaseModel):
    """A proposed pipeline stage, config and all -- not just a name."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    probability: int = Field(ge=0, le=100)
    type: Literal["OPEN", "WON", "LOST"]
    ai: StageConfig


class StageMapping(BaseModel):
    """One ``column value -> stage name`` routing pair.

    A list of pairs rather than a ``dict``: a mapping keyed by arbitrary CSV values
    keeps the stored import plan deterministic and easy to validate.
    """

    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=200)
    stage_name: str = Field(min_length=1, max_length=160)


class StageRule(BaseModel):
    """How imported leads are routed to a stage.

    ``column`` names a CSV header whose raw value selects a stage via ``value_map``
    (matched case-insensitively); anything unmatched, and every row when ``column``
    is empty, lands on ``default_stage_name``. This is deterministic on purpose: the
    The fixed rule applies to every row the same way.
    """

    model_config = ConfigDict(extra="forbid")

    column: str = Field(default="", max_length=200)
    value_map: list[StageMapping] = Field(default_factory=list, max_length=50)
    default_stage_name: str = Field(min_length=1, max_length=160)


class ImportPlan(BaseModel):
    """A deterministic rule set used to import one CSV/XLSX file."""

    model_config = ConfigDict(extra="forbid")

    pipeline_mode: Literal["existing", "new"]
    #: Required when ``pipeline_mode`` is ``"new"``; ignored otherwise.
    pipeline_name: str = Field(default="", max_length=200)
    stages: list[StageDraft] = Field(default_factory=list, max_length=15)
    custom_fields: list[BlueprintField] = Field(default_factory=list, max_length=20)
    columns: list[ColumnMap] = Field(min_length=1, max_length=200)
    dedupe_key: Literal["phone", "email", "whatsapp", "none"]
    stage_rule: StageRule
    #: Short human-readable explanation shown in the preview, e.g. what was
    #: ambiguous or why a column was skipped.
    notes: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _check_consistency(self) -> ImportPlan:
        if self.pipeline_mode == "new":
            if not self.pipeline_name.strip():
                raise ValueError("pipeline_name is required when pipeline_mode is 'new'")
            if len(self.stages) < 2:
                raise ValueError("a new pipeline needs at least two stages")
            names = {stage.name.strip().casefold() for stage in self.stages}
            if len(names) != len(self.stages):
                raise ValueError("stage names must be unique")
        headers = [column.header for column in self.columns]
        if len(set(headers)) != len(headers):
            raise ValueError("columns must not map the same header twice")
        custom_keys = {field.key for field in self.custom_fields}
        for column in self.columns:
            if column.maps_to.startswith("custom:") and column.maps_to.removeprefix(
                "custom:"
            ) not in custom_keys:
                raise ValueError(
                    f"column '{column.header}' maps to an undeclared custom field"
                )
        non_lead = [field.key for field in self.custom_fields if field.entity_type != "lead"]
        if non_lead:
            # One lead is always created per imported row; a contact is not
            # guaranteed to stay attached to only this one, so custom data collected
            # here belongs on the opportunity, not the contact.
            raise ValueError(f"custom_fields must use entity_type 'lead': {non_lead}")
        return self
