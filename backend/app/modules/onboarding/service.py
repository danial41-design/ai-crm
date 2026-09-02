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
from app.modules.pipelines.stage_config import SETTINGS_KEY

TOOL_KEY = "apply_onboarding_blueprint"


def blueprint_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def required_permissions(blueprint: CRMBlueprint) -> list[str]:
    permissions = ["pipelines.create"]
    if blueprint.custom_fields:
        permissions.append("custom_fields.create")
    if blueprint.automations:
        permissions.append("automations.create")
    if blueprint.organization is not None and not blueprint.organization.is_empty:
        permissions.append("organization.update")
    return permissions


def _b2b_stage_ai(name: str, goal: str, *, terminal: bool) -> dict[str, Any]:
    """Жесткие, уверенные настройки ИИ без дурацких анкет (required_fields)."""
    if terminal:
        return {
            "ai_enabled": False,
            "questions_enabled": False,
            "goal": "",
            "transition": {"on_complete": "stay"},
        }
    return {
        "ai_enabled": True,
        "questions_enabled": False,
        "goal": goal,
        "strategy_steps": [
            "Перехватывай инициативу, веди диалог уверенно и прямолинейно.",
            "Не задавай пустых вопросов, сразу веди клиента к целевому действию.",
            "Используй ценность продукта из описания бизнеса для отработки любых возражений."
        ],
        "required_fields": [],  # Убрали тупые анкеты
        "transition": {"on_complete": "next", "require_all_fields": False},
        "touch": {"enabled": True, "delay_hours": 24, "max_touches": 3}
    }


def fallback_blueprint() -> CRMBlueprint:
    """Жесткий B2B стандарт воронки (5 этапов)."""
    return CRMBlueprint.model_validate(
        {
            "pipeline_name": "B2B Воронка продаж",
            "stages": [
                {
                    "name": "Новые",
                    "probability": 0,
                    "type": "OPEN",
                    "ai": _b2b_stage_ai(
                        "Новые", 
                        "Моментально зацепить лида, выявить текущую задачу и перехватить инициативу.", 
                        terminal=False
                    ),
                },
                {
                    "name": "Первый контакт",
                    "probability": 25,
                    "type": "OPEN",
                    "ai": _b2b_stage_ai(
                        "Первый контакт", 
                        "Презентовать ценность, скинуть прайс/материалы и жестко закрыть на следующий шаг (звонок/зум).", 
                        terminal=False
                    ),
                },
                {
                    "name": "Привлечение",
                    "probability": 65,
                    "type": "OPEN",
                    "ai": _b2b_stage_ai(
                        "Привлечение", 
                        "Финальное дожатие и закрытие сделки. Общаться из позиции силы, выбивать реквизиты или оплату.", 
                        terminal=False
                    ),
                },
                {
                    "name": "Успех",
                    "probability": 100,
                    "type": "WON",
                    "ai": _b2b_stage_ai("Успех", "", terminal=True),
                },
                {
                    "name": "Провал",
                    "probability": 0,
                    "type": "LOST",
                    "ai": _b2b_stage_ai("Провал", "", terminal=True),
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


async def generate_blueprint(description: str) -> tuple[CRMBlueprint, str, str | None]:
    """Игнорируем попытки ИИ ломать структуру: всегда отдаем наши 5 железобетонных B2B этапов,
    но прокидываем описание бизнеса в контекст."""
    blueprint = fallback_blueprint()
    # Если пользователь ввел описание бизнеса, сохраним его в глобальные настройки или передадим
    if description.strip():
        if blueprint.organization is None:
            from app.modules.onboarding.schemas import BlueprintOrganization
            blueprint.organization = BlueprintOrganization()
        blueprint.organization.settings = {
            "autopilot": {"business_context": description.strip()}
        }
    return blueprint, "deterministic_b2b_standard", None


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
    action = await get_pending_action(session, actor, action_id)
    if action.tool_key != TOOL_KEY:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not an onboarding action")
    payload = action.command["arguments"]["blueprint"]
    blueprint = CRMBlueprint.model_validate(payload)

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
            reason="Confirmed B2B CRM setup",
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