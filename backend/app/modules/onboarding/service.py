"""AI onboarding: description -> blueprint -> validation -> preview -> confirm -> apply.

The preview is strictly read-only. The apply runs in one transaction bound to the exact
blueprint hash that was previewed, so a cancelled, expired or failed onboarding leaves
zero CRM objects behind.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import (
    AuditLog,
    Automation,
    CustomField,
    Organization,
    PendingAction,
    PendingState,
    Pipeline,
    PipelineStage,
    RiskLevel,
)
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.hitl.preview import PreviewPlan
from app.modules.hitl.service import (
    claim_pending_action,
    create_pending_action,
    fail_pending_action,
    finish_pending_action,
    get_pending_action,
)
from app.modules.onboarding.schemas import CRMBlueprint
from app.modules.onboarding.validation import BlueprintValidation, validate_blueprint
from app.modules.pipelines.service import default_fsm_transitions
from app.modules.pipelines.stage_config import (
    SETTINGS_KEY,
    consistency_rules,
    language_rule,
    vocabulary,
)

TOOL_KEY = "apply_onboarding_blueprint"


def blueprint_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def required_permissions(blueprint: CRMBlueprint) -> list[str]:
    """Applying a blueprint needs every permission its contents imply.

    Without this, an actor holding only `pipelines.create` could create automations or
    change organization configuration through onboarding.
    """
    permissions = ["pipelines.create"]
    if blueprint.custom_fields:
        permissions.append("custom_fields.create")
    if blueprint.automations:
        permissions.append("automations.create")
    if blueprint.organization is not None and not blueprint.organization.is_empty:
        permissions.append("organization.update")
    return permissions


def _fallback_stage_ai(name: str, *, terminal: bool) -> dict[str, Any]:
    """A minimal, valid StageConfig -- used only when no AI provider is configured,
    so a fallback blueprint still leaves every stage silent rather than half-set."""
    if terminal:
        return {
            "ai_enabled": False,
            "questions_enabled": False,
            "goal": "",
            "transition": {"on_complete": "stay"},
        }
    return {
        "goal": f"Продвинуть клиента к следующему этапу после «{name}»",
        "transition": {"on_complete": "next", "require_all_fields": False},
    }


def fallback_blueprint() -> CRMBlueprint:
    return CRMBlueprint.model_validate(
        {
            "pipeline_name": "Продажи",
            "stages": [
                {
                    "name": "Новый лид",
                    "probability": 10,
                    "type": "OPEN",
                    "ai": _fallback_stage_ai("Новый лид", terminal=False),
                },
                {
                    "name": "Связались",
                    "probability": 25,
                    "type": "OPEN",
                    "ai": _fallback_stage_ai("Связались", terminal=False),
                },
                {
                    "name": "Встреча",
                    "probability": 45,
                    "type": "OPEN",
                    "ai": _fallback_stage_ai("Встреча", terminal=False),
                },
                {
                    "name": "КП отправлено",
                    "probability": 65,
                    "type": "OPEN",
                    "ai": _fallback_stage_ai("КП отправлено", terminal=False),
                },
                {
                    "name": "Переговоры",
                    "probability": 80,
                    "type": "OPEN",
                    "ai": _fallback_stage_ai("Переговоры", terminal=False),
                },
                {
                    "name": "Сделка",
                    "probability": 100,
                    "type": "WON",
                    "ai": _fallback_stage_ai("Сделка", terminal=True),
                },
                {
                    "name": "Отказ",
                    "probability": 0,
                    "type": "LOST",
                    "ai": _fallback_stage_ai("Отказ", terminal=True),
                },
            ],
            "custom_fields": [
                {"key": "budget", "name": "Бюджет", "entity_type": "lead", "field_type": "number"},
                {
                    "key": "service_type",
                    "name": "Тип услуги",
                    "entity_type": "lead",
                    "field_type": "text",
                },
            ],
            "automations": [
                {
                    "name": "Задача по новому лиду",
                    "trigger": {"event": "lead.created"},
                    "actions": [{"type": "create_task", "title": "Связаться с клиентом"}],
                }
            ],
        }
    )


def _stage_ai_instructions() -> str:
    vocab = vocabulary()
    triggers = ", ".join(item["value"] for item in vocab["triggers"])
    return (
        "Every stage needs a real 'ai' block: this is what actually drives the "
        "autonomous sales agent for that stage, not just a label. Fields: goal "
        "(what the agent is trying to learn or achieve here), strategy_steps (how, "
        "in order), required_fields (facts to learn before the stage is done -- "
        "scope organization/contact/lead), scenarios (reaction to a recognised "
        "event; action one of reply/send_template/reply_stop/stop/silent/defer/"
        "dont_rush/progressive/handoff; built-in triggers: " + triggers + ", "
        "custom triggers are also allowed), transition (on_complete next/stay/"
        "manual) and touch (proactive follow-up after silence). Do not invent "
        "business-specific concepts the description did not mention.\n\n"
        + language_rule()
        + " That covers pipeline_name and custom field names here too.\n\n"
        + consistency_rules()
    )


async def generate_blueprint(description: str) -> tuple[CRMBlueprint, str, str | None]:
    """Ask the model for a blueprint, falling back to a safe deterministic one."""
    try:
        raw = await structured_response(
            instructions=(
                "Design a universal CRM blueprint from the business description. "
                "Do not assume integrations. Return safe generic stages, metadata "
                "fields and backend automation definitions.\n\n" + _stage_ai_instructions()
            ),
            user_input=description,
            name="crm_blueprint",
            schema=CRMBlueprint.model_json_schema(),
        )
        return CRMBlueprint.model_validate(raw), "openai", None
    except AIProviderUnavailable as exc:
        return fallback_blueprint(), "deterministic_fallback", str(exc)


async def create_preview(
    session: AsyncSession, actor: ActorContext, description: str
) -> dict[str, Any]:
    """Render a read-only preview. Nothing in this function writes CRM state."""
    actor.require("pipelines.read")
    blueprint, provider, warning = await generate_blueprint(description)
    for permission in required_permissions(blueprint):
        actor.require(permission)

    validation = await validate_blueprint(session, actor, blueprint)
    payload = blueprint.model_dump(mode="json")
    digest = blueprint_hash(payload)
    counts = _counts(blueprint)
    summary = _summary(blueprint, digest, counts, validation)
    response: dict[str, Any] = {
        "blueprint": payload,
        "provider": provider,
        "warning": warning,
        "blueprint_hash": digest,
        "counts": counts,
        "validation": validation.as_dict(),
        "preview": summary,
    }
    if validation.blocking:
        # A blueprint that cannot be applied never becomes a confirmable action.
        response["status"] = "invalid"
        response["pending_action_id"] = None
        return response

    warnings = ([warning] if warning else []) + [issue.message for issue in validation.warnings]
    pending = await _open_preview_for(session, actor, digest)
    if pending is None:
        pending = await create_pending_action(
            session,
            actor,
            TOOL_KEY,
            {"blueprint": payload},
            RiskLevel.BULK,
            "Apply AI onboarding blueprint",
            plan=PreviewPlan(
                summary=summary,
                affected_count=sum(counts.values()),
                warnings=warnings,
                criteria={"blueprint_hash": digest},
            ),
        )
    response.update(
        {
            "status": "confirmation_required",
            "pending_action_id": str(pending.id),
            "expected_version": pending.version,
            "expires_at": pending.expires_at.isoformat(),
        }
    )
    return response


async def _open_preview_for(
    session: AsyncSession, actor: ActorContext, digest: str
) -> PendingAction | None:
    """Reuse the actor's open confirmation for this exact blueprint, if one is waiting.

    Deliberately narrower than HITL idempotency-key replay protection: cancelling or
    letting a preview lapse must not lock the user out of previewing it again.
    """
    rows = await session.execute(
        select(PendingAction).where(
            PendingAction.organization_id == actor.organization_id,
            PendingAction.actor_membership_id == actor.membership_id,
            PendingAction.tool_key == TOOL_KEY,
            PendingAction.state == PendingState.PENDING,
        )
    )
    for action in rows.scalars():
        if (action.criteria or {}).get("blueprint_hash") == digest:
            return action
    return None


async def apply_preview(
    session: AsyncSession,
    actor: ActorContext,
    action_id: UUID,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """Apply a confirmed blueprint in one transaction, bound to its previewed hash."""
    action = await get_pending_action(session, actor, action_id)
    if action.tool_key != TOOL_KEY:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not an onboarding action")
    payload = action.command["arguments"]["blueprint"]
    blueprint = CRMBlueprint.model_validate(payload)

    # Revalidated before the claim so a denial or drift leaves the action untouched
    # and confirmable again once the conflict is resolved.
    for permission in required_permissions(blueprint):
        actor.require(permission)
    expected_hash = (action.criteria or {}).get("blueprint_hash")
    if expected_hash and expected_hash != blueprint_hash(payload):
        raise HTTPException(status.HTTP_409_CONFLICT, "Blueprint changed since the preview")
    validation = await validate_blueprint(session, actor, blueprint)
    if validation.blocking:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "BLUEPRINT_INVALID",
                "message": "The organization changed since the preview; request a new one",
                "errors": [issue.as_dict() for issue in validation.errors],
            },
        )

    claimed = await claim_pending_action(session, actor, action_id, expected_version)
    # Held separately: the rollback below expires the instance, and reading an expired
    # attribute outside the greenlet context raises instead of loading.
    claimed_id = claimed.id
    try:
        created = await _apply_blueprint(session, actor, blueprint, validation)
    except Exception as exc:
        await session.rollback()
        await fail_pending_action(session, claimed_id, str(exc))
        raise
    result = {
        "status": "success",
        "pipeline_id": created["pipeline_id"],
        "created": created["counts"],
        "warnings": [issue.message for issue in validation.warnings],
    }
    await finish_pending_action(session, actor, claimed, result)
    return result


async def _apply_blueprint(
    session: AsyncSession,
    actor: ActorContext,
    blueprint: CRMBlueprint,
    validation: BlueprintValidation,
) -> dict[str, Any]:
    """Everything here shares one transaction: it all lands, or none of it does."""
    if blueprint.organization is not None and not blueprint.organization.is_empty:
        organization = await session.get(Organization, actor.organization_id)
        if organization is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
        if blueprint.organization.timezone:
            organization.timezone = blueprint.organization.timezone
        if blueprint.organization.currency:
            organization.currency = blueprint.organization.currency
        if blueprint.organization.business_type:
            organization.business_type = blueprint.organization.business_type
        if blueprint.organization.settings:
            organization.settings = {
                **(organization.settings or {}),
                **blueprint.organization.settings,
            }

    pipeline = Pipeline(
        organization_id=actor.organization_id,
        name=blueprint.pipeline_name,
        entity_type="lead",
        settings={},
    )
    session.add(pipeline)
    await session.flush()

    stages = [
        PipelineStage(
            organization_id=actor.organization_id,
            pipeline_id=pipeline.id,
            name=stage.name,
            position=position,
            probability=stage.probability,
            type=stage.type,
            settings={SETTINGS_KEY: stage.ai.to_settings()},
        )
        for position, stage in enumerate(blueprint.stages)
    ]
    session.add_all(stages)
    await session.flush()

    transitions = default_fsm_transitions(actor, pipeline.id, stages)
    session.add_all(transitions)

    for item in blueprint.custom_fields:
        session.add(
            CustomField(organization_id=actor.organization_id, **item.model_dump(), active=True)
        )
    for automation in blueprint.automations:
        session.add(
            Automation(
                organization_id=actor.organization_id,
                created_by_membership_id=actor.membership_id,
                **automation.model_dump(),
                # An automation whose action needs a missing integration is stored but
                # not activated: it must never look runnable when it cannot run.
                status=(
                    "DRAFT" if automation.name in validation.inactive_automations else "ACTIVE"
                ),
            )
        )

    counts = {**_counts(blueprint), "transitions": len(transitions)}
    session.add(
        AuditLog(
            organization_id=actor.organization_id,
            user_id=actor.user_id,
            source="AI",
            action="onboarding.apply",
            entity_type="pipeline",
            entity_id=pipeline.id,
            old_values=None,
            new_values={"blueprint": blueprint.model_dump(mode="json"), "created": counts},
            reason="Confirmed AI onboarding blueprint",
        )
    )
    await session.flush()
    return {"pipeline_id": str(pipeline.id), "counts": counts}



def _counts(blueprint: CRMBlueprint) -> dict[str, int]:
    return {
        "pipelines": 1,
        "stages": len(blueprint.stages),
        "custom_fields": len(blueprint.custom_fields),
        "automations": len(blueprint.automations),
    }


def _summary(
    blueprint: CRMBlueprint,
    digest: str,
    counts: dict[str, int],
    validation: BlueprintValidation,
) -> dict[str, Any]:
    """The safe preview body stored on the PendingAction and shown to the user."""
    return {
        "action": TOOL_KEY,
        "operation": "bulk",
        "blueprint_hash": digest,
        "counts": counts,
        "pipeline_name": blueprint.pipeline_name,
        "stages": [
            {
                "name": stage.name,
                "type": stage.type,
                "probability": stage.probability,
                "goal": stage.ai.goal,
                "ai_enabled": stage.ai.ai_enabled,
            }
            for stage in blueprint.stages
        ],
        "custom_fields": [
            {"key": item.key, "name": item.name, "entity_type": item.entity_type}
            for item in blueprint.custom_fields
        ],
        "automations": [
            {
                "name": automation.name,
                "trigger": automation.trigger.get("event"),
                "activated": automation.name not in validation.inactive_automations,
            }
            for automation in blueprint.automations
        ],
        "organization": (
            blueprint.organization.model_dump(mode="json", exclude_none=True)
            if blueprint.organization is not None
            else None
        ),
    }
