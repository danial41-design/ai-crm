from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.pipelines.stage_config import SETTINGS_KEY, parse_stage_config


def _validate_agent_settings(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """Reject an unusable agent configuration at the edge, with field-level errors.

    Only the write path validates. Reads fail closed through
    :func:`~app.modules.pipelines.stage_config.read_stage_config` instead, so a row
    written by an older or newer schema can still be listed and repaired.
    """
    block = (value or {}).get(SETTINGS_KEY)
    if block is not None:
        parse_stage_config(block)
    return value


class StageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    position: int = Field(ge=0)
    probability: int = Field(default=0, ge=0, le=100)
    type: str = "OPEN"
    settings: dict[str, Any] = Field(default_factory=dict)

    _check_settings = field_validator("settings")(_validate_agent_settings)


class PipelineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    entity_type: str = Field(default="lead", pattern="^(lead|deal)$")
    settings: dict[str, Any] = Field(default_factory=dict)
    stages: list[StageCreate] = Field(default_factory=list, max_length=50)
    use_default_stages: bool = False


class PipelineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    settings: dict[str, Any] | None = None
    reason: str = Field(min_length=3, max_length=1000)


class StageUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    position: int | None = Field(default=None, ge=0)
    probability: int | None = Field(default=None, ge=0, le=100)
    type: str | None = None
    settings: dict[str, Any] | None = None
    reason: str = Field(min_length=3, max_length=1000)

    _check_settings = field_validator("settings")(_validate_agent_settings)


class StageOut(BaseModel):
    """Read model.

    Deliberately not derived from :class:`StageCreate`: a stage whose stored
    configuration no longer validates must stay listable and repairable rather
    than making the whole pipeline unreadable.
    """

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    pipeline_id: UUID
    name: str
    position: int
    probability: int
    type: str
    settings: dict[str, Any] = Field(default_factory=dict)


class PipelineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    description: str | None
    entity_type: str
    settings: dict[str, Any]
    stages: list[StageOut] = []


class TransitionCreate(BaseModel):
    source_stage_id: UUID
    target_stage_id: UUID
    enabled: bool = True


class TransitionOut(TransitionCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    pipeline_id: UUID


class TransitionUpdate(BaseModel):
    enabled: bool
