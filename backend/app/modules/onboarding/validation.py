"""Blueprint validation.

Step 3 of the onboarding flow in docs/ai-architecture.md: before anything is previewed
or applied, the blueprint is checked for duplicate names, field key/type coherence,
automation capabilities and integration prerequisites.

Blocking issues stop the flow — a blueprint that cannot be applied is never turned into
a confirmable PendingAction. Non-blocking issues become preview warnings the user sees
before deciding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Automation, CustomField, Pipeline
from app.modules.onboarding.schemas import CRMBlueprint
from app.modules.pipelines.stage_config import unknown_target_stages

#: Automation triggers the backend can actually raise today.
SUPPORTED_TRIGGERS = frozenset(
    {
        "lead.created",
        "lead.updated",
        "lead.moved",
        "deal.created",
        "deal.updated",
        "deal.moved",
        "contact.created",
        "message.received",
        "task.overdue",
    }
)

#: Automation actions the backend can execute with no external provider.
#
# "ai_reply_whatsapp" is deliberately absent: a stage's own `ai` block (StageConfig)
# is now what drives an autonomous reply, and an automation using this action on the
# same stage would answer the client a second time alongside it.
SUPPORTED_ACTIONS = frozenset(
    {
        "create_task",
        "create_event",
        "assign_responsible",
        "update_lead_status",
        "add_note",
        "notify_user",
        "move_lead",
        "ai_advance_lead",
    }
)

#: Actions that need a messaging integration before they can run.
INTEGRATION_ACTIONS = frozenset(
    {"send_email", "send_sms", "send_message", "send_whatsapp", "send_telegram"}
)

#: Field types whose config must enumerate the allowed options.
OPTION_FIELD_TYPES = frozenset({"select", "multi_select"})


@dataclass(frozen=True, slots=True)
class BlueprintIssue:
    code: str
    message: str
    path: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "path": self.path}


@dataclass(slots=True)
class BlueprintValidation:
    errors: list[BlueprintIssue] = field(default_factory=list)
    warnings: list[BlueprintIssue] = field(default_factory=list)
    #: Automation names that must be created inactive because an integration is missing.
    inactive_automations: set[str] = field(default_factory=set)

    @property
    def blocking(self) -> bool:
        return bool(self.errors)

    def as_dict(self) -> dict[str, Any]:
        return {
            "errors": [issue.as_dict() for issue in self.errors],
            "warnings": [issue.as_dict() for issue in self.warnings],
        }


async def validate_blueprint(
    session: AsyncSession, actor: ActorContext, blueprint: CRMBlueprint
) -> BlueprintValidation:
    result = BlueprintValidation()
    _validate_internal_duplicates(blueprint, result)
    _validate_stages(blueprint, result)
    _validate_fields(blueprint, result)
    _validate_automations(blueprint, result)
    await _validate_against_existing_configuration(session, actor, blueprint, result)
    return result


def _validate_internal_duplicates(blueprint: CRMBlueprint, result: BlueprintValidation) -> None:
    stage_names = [stage.name.strip().casefold() for stage in blueprint.stages]
    for name in _duplicates(stage_names):
        result.errors.append(
            BlueprintIssue(
                "DUPLICATE_STAGE_NAME",
                f"Stage name '{name}' appears more than once in the blueprint",
                "stages",
            )
        )
    field_keys = [f"{item.entity_type}.{item.key}" for item in blueprint.custom_fields]
    for key in _duplicates(field_keys):
        result.errors.append(
            BlueprintIssue(
                "DUPLICATE_FIELD_KEY",
                f"Custom field '{key}' appears more than once in the blueprint",
                "custom_fields",
            )
        )
    automation_names = [item.name.strip().casefold() for item in blueprint.automations]
    for name in _duplicates(automation_names):
        result.warnings.append(
            BlueprintIssue(
                "DUPLICATE_AUTOMATION_NAME",
                f"Automation name '{name}' appears more than once",
                "automations",
            )
        )


def _validate_stages(blueprint: CRMBlueprint, result: BlueprintValidation) -> None:
    types = {stage.type for stage in blueprint.stages}
    if "WON" not in types:
        result.warnings.append(
            BlueprintIssue(
                "NO_WON_STAGE",
                "The pipeline has no WON stage, so conversion cannot be measured",
                "stages",
            )
        )
    if "LOST" not in types:
        result.warnings.append(
            BlueprintIssue(
                "NO_LOST_STAGE",
                "The pipeline has no LOST stage, so rejected leads cannot be closed",
                "stages",
            )
        )
    open_probabilities = [stage.probability for stage in blueprint.stages if stage.type == "OPEN"]
    if open_probabilities != sorted(open_probabilities):
        result.warnings.append(
            BlueprintIssue(
                "NON_MONOTONIC_PROBABILITY",
                "Open stage probabilities do not increase along the pipeline",
                "stages",
            )
        )
    stage_names = {stage.name for stage in blueprint.stages}
    for stage in blueprint.stages:
        missing = unknown_target_stages(stage.ai, stage_names)
        if missing:
            result.errors.append(
                BlueprintIssue(
                    "UNKNOWN_STAGE_TARGET",
                    f"Stage '{stage.name}' routes to a stage not in this blueprint: "
                    f"{', '.join(missing)}",
                    f"stages.{stage.name}.ai",
                )
            )


def _validate_fields(blueprint: CRMBlueprint, result: BlueprintValidation) -> None:
    for item in blueprint.custom_fields:
        if item.field_type in OPTION_FIELD_TYPES:
            if not item.config.options:
                result.errors.append(
                    BlueprintIssue(
                        "MISSING_FIELD_OPTIONS",
                        f"Field '{item.key}' is a {item.field_type} but defines no options",
                        f"custom_fields.{item.key}",
                    )
                )
        elif item.config.options:
            result.warnings.append(
                BlueprintIssue(
                    "UNUSED_FIELD_OPTIONS",
                    f"Field '{item.key}' is a {item.field_type}; its options will be ignored",
                    f"custom_fields.{item.key}",
                )
            )


def _validate_automations(blueprint: CRMBlueprint, result: BlueprintValidation) -> None:
    for automation in blueprint.automations:
        trigger_event = str(automation.trigger.get("event", ""))
        if trigger_event not in SUPPORTED_TRIGGERS:
            result.errors.append(
                BlueprintIssue(
                    "UNSUPPORTED_TRIGGER",
                    f"Automation '{automation.name}' uses unknown trigger '{trigger_event}'",
                    f"automations.{automation.name}",
                )
            )
        for action in automation.actions:
            action_type = str(action.get("type", ""))
            if action_type in INTEGRATION_ACTIONS:
                result.inactive_automations.add(automation.name)
                result.warnings.append(
                    BlueprintIssue(
                        "INTEGRATION_UNAVAILABLE",
                        f"Automation '{automation.name}' needs a '{action_type}' integration; "
                        "it will be created inactive until one is configured",
                        f"automations.{automation.name}",
                    )
                )
            elif action_type not in SUPPORTED_ACTIONS:
                result.errors.append(
                    BlueprintIssue(
                        "UNSUPPORTED_ACTION",
                        f"Automation '{automation.name}' uses unknown action '{action_type}'",
                        f"automations.{automation.name}",
                    )
                )


async def _validate_against_existing_configuration(
    session: AsyncSession,
    actor: ActorContext,
    blueprint: CRMBlueprint,
    result: BlueprintValidation,
) -> None:
    """Collisions with configuration the organization already has."""
    existing_pipeline = (
        await session.execute(
            select(Pipeline.id).where(
                Pipeline.organization_id == actor.organization_id,
                Pipeline.name == blueprint.pipeline_name,
                Pipeline.entity_type == "lead",
            )
        )
    ).scalar_one_or_none()
    if existing_pipeline is not None:
        result.errors.append(
            BlueprintIssue(
                "PIPELINE_EXISTS",
                f"A lead pipeline named '{blueprint.pipeline_name}' already exists",
                "pipeline_name",
            )
        )

    if blueprint.custom_fields:
        rows = await session.execute(
            select(CustomField.entity_type, CustomField.key).where(
                CustomField.organization_id == actor.organization_id
            )
        )
        taken = {(entity_type, key) for entity_type, key in rows}
        for item in blueprint.custom_fields:
            if (item.entity_type, item.key) in taken:
                result.errors.append(
                    BlueprintIssue(
                        "FIELD_EXISTS",
                        f"Custom field '{item.key}' already exists for {item.entity_type}",
                        f"custom_fields.{item.key}",
                    )
                )

    if blueprint.automations:
        rows = await session.execute(
            select(Automation.name).where(Automation.organization_id == actor.organization_id)
        )
        taken_names = {str(name).strip().casefold() for name in rows.scalars()}
        for automation in blueprint.automations:
            if automation.name.strip().casefold() in taken_names:
                result.warnings.append(
                    BlueprintIssue(
                        "AUTOMATION_EXISTS",
                        f"An automation named '{automation.name}' already exists",
                        f"automations.{automation.name}",
                    )
                )


def _duplicates(values: list[str]) -> list[str]:
    seen: set[str] = set()
    duplicated: list[str] = []
    for value in values:
        if value in seen and value not in duplicated:
            duplicated.append(value)
        seen.add(value)
    return duplicated
