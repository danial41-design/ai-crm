from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.pipelines.stage_config import StageConfig


class BlueprintOrganization(BaseModel):
    """Optional organization-level configuration the blueprint may adjust."""

    model_config = ConfigDict(extra="forbid")

    timezone: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    business_type: str | None = Field(default=None, max_length=120)
    settings: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not any(
            [self.timezone, self.currency, self.business_type, self.settings]
        )


class BlueprintStage(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    probability: int = Field(ge=0, le=100)
    type: str = Field(pattern="^(OPEN|WON|LOST)$")
    #: The same contract the stage editor writes (goal, strategy, required facts,
    #: scenarios, transition, touch policy) -- a blueprint that only named stages
    #: would still leave every one of them silent until someone configured it by
    #: hand, which defeats the point of describing the business up front.
    ai: StageConfig


class FieldConfig(BaseModel):
    """Per-field settings the CRM actually reads.

    Deliberately closed rather than a free-form ``dict[str, Any]``: an open object
    compiles to ``additionalProperties: true``, which OpenAI's structured-output
    json_schema format rejects outright -- the whole blueprint call 400s before
    generation starts, and the caller silently degrades to its fallback. ``options``
    is the only key anything downstream has ever read.
    """

    model_config = ConfigDict(extra="forbid")

    #: Allowed values for a ``select`` / ``multi_select`` field; ignored otherwise.
    options: list[str] = Field(default_factory=list, max_length=100)


class BlueprintField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern="^[a-z][a-z0-9_]{1,62}$")
    name: str
    entity_type: str = Field(pattern="^(contact|company|lead|deal)$")
    field_type: str = Field(pattern="^(text|number|boolean|date|datetime|select|multi_select)$")
    required: bool = False
    config: FieldConfig = Field(default_factory=FieldConfig)


class BlueprintAutomation(BaseModel):
    name: str
    trigger: dict[str, Any]
    conditions: dict[str, Any] = Field(default_factory=dict)
    delay: dict[str, Any] = Field(default_factory=dict)
    actions: list[dict[str, Any]] = Field(min_length=1)


class CRMBlueprint(BaseModel):
    organization: BlueprintOrganization | None = None
    pipeline_name: str
    stages: list[BlueprintStage] = Field(min_length=2, max_length=30)
    custom_fields: list[BlueprintField] = Field(default_factory=list, max_length=30)
    automations: list[BlueprintAutomation] = Field(default_factory=list, max_length=20)


class PreviewRequest(BaseModel):
    description: str = Field(min_length=20, max_length=10000)
