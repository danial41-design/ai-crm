"""Safe, non-mutating preview planning for HITL confirmations.

Everything in this module is read-only: a preview must never touch CRM state. The
plan it produces is stored on the PendingAction and is what the confirmation step
revalidates against, so it has to capture the exact selection and object revisions
the user was shown.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase

from app.core.context import ActorContext
from app.models import (
    Automation,
    Company,
    Contact,
    CustomField,
    Deal,
    Event,
    KnowledgeAsset,
    KnowledgeDelivery,
    KnowledgeStatus,
    Lead,
    LeadAutopilotState,
    Organization,
    OrganizationMembership,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    Service,
    Task,
)
from app.modules.ai_agent.registry import ToolDescriptor
from app.modules.hitl.policies import BULK_MAX_ENTITIES, BULK_SAMPLE_SIZE, redact
from app.shared.time import as_utc

#: Tool-name suffix -> (model, argument key holding the identifier).
ENTITY_TARGETS: dict[str, tuple[type[DeclarativeBase], str]] = {
    "contact": (Contact, "contact_id"),
    "company": (Company, "company_id"),
    "lead": (Lead, "lead_id"),
    "deal": (Deal, "deal_id"),
    "service": (Service, "service_id"),
    "task": (Task, "task_id"),
    "event": (Event, "event_id"),
    "automation": (Automation, "automation_id"),
    "custom_field": (CustomField, "custom_field_id"),
    "pipeline": (Pipeline, "pipeline_id"),
    "stage": (PipelineStage, "stage_id"),
    "employee": (OrganizationMembership, "membership_id"),
    # Not a tool target - there is no update_knowledge_asset tool - but the drift check
    # walks this map, and an attachment un-shared between preview and confirmation has
    # to invalidate the send rather than go out.
    "knowledge_asset": (KnowledgeAsset, "asset_id"),
}


@dataclass(slots=True)
class PreviewPlan:
    """The user-visible half of a PendingAction plus the revalidation anchors."""

    summary: dict[str, Any]
    affected_count: int = 1
    affected_entities: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    criteria: dict[str, Any] | None = None
    selection_fingerprint: str | None = None


def entity_revision(entity: object) -> dict[str, Any]:
    """Drift anchor for one row: numeric ``version`` when the model has one, else timestamp."""
    updated_at = getattr(entity, "updated_at", None)
    return {
        "id": str(entity.id),  # type: ignore[attr-defined]
        "version": getattr(entity, "version", None),
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


def fingerprint(entries: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        sorted(entries, key=lambda item: item["id"]), sort_keys=True, default=str
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


async def _load(
    session: AsyncSession, actor: ActorContext, model: type[DeclarativeBase], entity_id: UUID
) -> Any:
    stmt = select(model).where(
        model.id == entity_id,  # type: ignore[attr-defined]
        model.organization_id == actor.organization_id,  # type: ignore[attr-defined]
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def _stage_label(
    session: AsyncSession, actor: ActorContext, stage_id: UUID | None
) -> str | None:
    if stage_id is None:
        return None
    stage = await _load(session, actor, PipelineStage, stage_id)
    return stage.name if stage else None


async def _transition_allowed(
    session: AsyncSession,
    actor: ActorContext,
    pipeline_id: UUID | None,
    source_stage_id: UUID | None,
    target_stage_id: UUID,
) -> bool:
    if source_stage_id is None:
        return True
    stmt = select(PipelineTransition.id).where(
        PipelineTransition.organization_id == actor.organization_id,
        PipelineTransition.source_stage_id == source_stage_id,
        PipelineTransition.target_stage_id == target_stage_id,
        PipelineTransition.enabled.is_(True),
    )
    if pipeline_id is not None:
        stmt = stmt.where(PipelineTransition.pipeline_id == pipeline_id)
    return (await session.execute(stmt)).scalar_one_or_none() is not None


def _uuid(value: Any) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


async def _tenant_local_time(
    session: AsyncSession, actor: ActorContext, value: Any
) -> str | None:
    if value is None:
        return None
    organization = await session.get(Organization, actor.organization_id)
    timezone_name = organization.timezone if organization else "UTC"
    return as_utc(value).astimezone(ZoneInfo(timezone_name)).isoformat()


async def build_preview(
    session: AsyncSession,
    actor: ActorContext,
    descriptor: ToolDescriptor,
    arguments: dict[str, Any],
) -> PreviewPlan:
    key = descriptor.key
    if key in {"move_lead", "move_deal"}:
        return await _move_preview(session, actor, key, arguments)
    if key == "prioritize_lead_touch":
        return await _prioritize_touch_preview(session, actor, arguments)
    if key == "swap_lead_touch_slots":
        return await _swap_touch_slots_preview(session, actor, arguments)
    if key in {"bulk_move_leads", "bulk_update_leads", "bulk_delete_leads"}:
        return await _bulk_lead_preview(session, actor, key, arguments)
    if key == "bulk_send_messages":
        return _bulk_message_preview(arguments)
    if key == "send_message":
        return await _message_preview(session, actor, arguments)
    if key == "send_client_message":
        return await _client_message_preview(session, actor, arguments)
    if key.startswith("update_"):
        return await _update_preview(session, actor, key, arguments)
    if key.startswith("delete_"):
        return await _delete_preview(session, actor, key, arguments)
    if key.startswith("create_"):
        return PreviewPlan(
            summary={
                "action": key,
                "operation": "create",
                "target": redact(arguments),
            }
        )
    return PreviewPlan(summary={"action": key, "operation": "execute", "target": redact(arguments)})


async def _prioritize_touch_preview(
    session: AsyncSession, actor: ActorContext, arguments: dict[str, Any]
) -> PreviewPlan:
    from app.modules.leads.service import resolve_lead_for_touch_query

    lead = await resolve_lead_for_touch_query(session, actor, str(arguments["query"]))
    state = (
        await session.execute(
            select(LeadAutopilotState).where(
                LeadAutopilotState.organization_id == actor.organization_id,
                LeadAutopilotState.lead_id == lead.id,
            )
        )
    ).scalar_one_or_none()
    queued_count = len(
        list(
            (
                await session.execute(
                    select(LeadAutopilotState.id)
                    .join(Lead, Lead.id == LeadAutopilotState.lead_id)
                    .where(
                        Lead.organization_id == actor.organization_id,
                        Lead.id != lead.id,
                        Lead.status == "OPEN",
                        Lead.ai_paused.is_(False),
                        LeadAutopilotState.touch_status == "PLANNED",
                        LeadAutopilotState.schedule_source.not_in(("MANUAL", "MANUAL_NOW")),
                    )
                )
            ).scalars()
        )
    )
    return PreviewPlan(
        summary={
            "action": f"Поставить «{lead.title}» первым в очередь касаний",
            "operation": "prioritize_touch",
            "lead": {"id": str(lead.id), "title": lead.title},
            "current_next_attempt_at": await _tenant_local_time(
                session,
                actor,
                state.next_attempt_at if state else None,
            ),
            "remaining_queue_to_repace": queued_count,
        },
        affected_count=queued_count + 1,
        affected_entities=[{"type": "lead", **entity_revision(lead)}],
        warnings=[
            "После подтверждения лид станет следующим, а остальные автоматические "
            "касания будут сдвинуты с сохранением интервалов."
        ],
    )


async def _swap_touch_slots_preview(
    session: AsyncSession, actor: ActorContext, arguments: dict[str, Any]
) -> PreviewPlan:
    from app.modules.leads.service import resolve_lead_for_touch_query

    first = await resolve_lead_for_touch_query(session, actor, str(arguments["first_query"]))
    second = await resolve_lead_for_touch_query(session, actor, str(arguments["second_query"]))
    if first.id == second.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Для обмена нужны два разных лида")
    states = {
        state.lead_id: state
        for state in (
            await session.execute(
                select(LeadAutopilotState).where(
                    LeadAutopilotState.organization_id == actor.organization_id,
                    LeadAutopilotState.lead_id.in_((first.id, second.id)),
                )
            )
        ).scalars()
    }
    first_state, second_state = states.get(first.id), states.get(second.id)
    if (
        first_state is None
        or second_state is None
        or first_state.next_attempt_at is None
        or second_state.next_attempt_at is None
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "У одного из лидов нет назначенного следующего касания",
        )
    first_time = await _tenant_local_time(session, actor, first_state.next_attempt_at)
    second_time = await _tenant_local_time(session, actor, second_state.next_attempt_at)
    return PreviewPlan(
        summary={
            "action": f"Поменять местами касания «{first.title}» и «{second.title}»",
            "operation": "swap_touch_slots",
            "changes": [
                {
                    "lead": first.title,
                    "from": first_time,
                    "to": second_time,
                },
                {
                    "lead": second.title,
                    "from": second_time,
                    "to": first_time,
                },
            ],
        },
        affected_count=2,
        affected_entities=[
            {"type": "lead", **entity_revision(first)},
            {"type": "lead", **entity_revision(second)},
        ],
    )
async def _move_preview(
    session: AsyncSession, actor: ActorContext, key: str, arguments: dict[str, Any]
) -> PreviewPlan:
    model, id_key = (Lead, "lead_id") if key == "move_lead" else (Deal, "deal_id")
    entity = await _load(session, actor, model, _uuid(arguments[id_key]))
    if entity is None:
        return PreviewPlan(
            summary={"action": key, "operation": "move"},
            affected_count=0,
            warnings=[f"{model.__name__} not found in this organization"],
        )
    target_stage_id = _uuid(arguments["target_stage_id"])
    target_pipeline_id = _uuid(arguments["target_pipeline_id"])
    warnings: list[str] = []
    if not await _transition_allowed(
        session, actor, entity.pipeline_id, entity.stage_id, target_stage_id
    ):
        warnings.append("FSM_TRANSITION_DENIED: the pipeline does not allow this transition")
    return PreviewPlan(
        summary={
            "action": key,
            "operation": "move",
            "entity": {"type": model.__name__.lower(), "id": str(entity.id), "title": entity.title},
            "from": {
                "pipeline_id": str(entity.pipeline_id),
                "stage_id": str(entity.stage_id),
                "stage_name": await _stage_label(session, actor, entity.stage_id),
            },
            "to": {
                "pipeline_id": str(target_pipeline_id),
                "stage_id": str(target_stage_id),
                "stage_name": await _stage_label(session, actor, target_stage_id),
            },
            "reason": arguments.get("reason"),
        },
        affected_count=1,
        affected_entities=[{"type": model.__name__.lower(), **entity_revision(entity)}],
        warnings=warnings,
    )


async def _message_preview(
    session: AsyncSession, actor: ActorContext, arguments: dict[str, Any]
) -> PreviewPlan:
    """Show exactly who receives the message and exactly what it says.

    A message cannot be recalled, so the body is echoed verbatim rather than
    summarised: confirming is the last point at which it can be stopped.
    """
    contact = await _load(session, actor, Contact, _uuid(arguments["contact_id"]))
    if contact is None:
        return PreviewPlan(
            summary={"action": "send_message", "operation": "send"},
            affected_count=0,
            warnings=["contact not found in this organization"],
        )
    warnings: list[str] = []
    if not contact.phone:
        warnings.append("The contact has no phone number, so the message cannot be delivered")
    return PreviewPlan(
        summary={
            "action": "send_message",
            "operation": "send",
            "channel": "whatsapp",
            "to": {
                "contact_id": str(contact.id),
                "name": " ".join(
                    part for part in (contact.first_name, contact.last_name) if part
                ).strip(),
                "phone": contact.phone,
            },
            "body": str(arguments.get("body", "")),
            "reason": arguments.get("reason"),
        },
        affected_count=1,
        affected_entities=[{"type": "contact", **entity_revision(contact)}],
        warnings=warnings,
    )


async def _client_message_preview(
    session: AsyncSession, actor: ActorContext, arguments: dict[str, Any]
) -> PreviewPlan:
    """Show the message and every file that will follow it.

    Attachments are named, sized and checked here rather than described: "1 вложение"
    tells the manager nothing, and the file is the part of the send that cannot be
    walked back. Anything already disqualified — not ready, not sendable, already sent —
    becomes a warning now, so the reason is visible before confirmation rather than as a
    failure afterwards.
    """
    plan = await _message_preview(session, actor, arguments)
    if plan.affected_count == 0:
        return plan

    ids = [_uuid(value) for value in arguments.get("attachment_ids", [])]
    plan.summary["action"] = "send_client_message"
    if not ids:
        plan.summary["attachments"] = []
        return plan

    assets = {
        asset.id: asset
        for asset in (
            await session.execute(
                select(KnowledgeAsset).where(
                    KnowledgeAsset.organization_id == actor.organization_id,
                    KnowledgeAsset.id.in_(ids),
                )
            )
        ).scalars()
    }
    delivered = set(
        (
            await session.execute(
                select(KnowledgeDelivery.asset_id).where(
                    KnowledgeDelivery.organization_id == actor.organization_id,
                    KnowledgeDelivery.contact_id == _uuid(arguments["contact_id"]),
                )
            )
        ).scalars()
    )

    listing: list[dict[str, Any]] = []
    for asset_id in ids:
        asset = assets.get(asset_id)
        if asset is None:
            plan.warnings.append(f"Материал {asset_id} не найден и отправлен не будет")
            continue
        if asset.status != KnowledgeStatus.READY:
            plan.warnings.append(f"Материал «{asset.title}» ещё обрабатывается")
        if not asset.sendable:
            plan.warnings.append(f"Материал «{asset.title}» запрещён к отправке клиентам")
        if asset.id in delivered:
            plan.warnings.append(f"Материал «{asset.title}» уже отправляли этому клиенту")
        listing.append(
            {
                "id": str(asset.id),
                "title": asset.title,
                "file_name": asset.file_name,
                "media_type": asset.media_type,
                "byte_size": asset.byte_size,
            }
        )
        # Drift detection covers the attachment too: un-sharing a material between
        # preview and confirmation invalidates the pending action rather than sending it.
        plan.affected_entities.append({"type": "knowledge_asset", **entity_revision(asset)})

    plan.summary["attachments"] = listing
    return plan


async def _bulk_lead_preview(
    session: AsyncSession, actor: ActorContext, key: str, arguments: dict[str, Any]
) -> PreviewPlan:
    ids = [_uuid(value) for value in arguments.get("lead_ids", [])]
    if not ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "lead_ids must not be empty")
    if len(ids) > BULK_MAX_ENTITIES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Bulk selection exceeds the tenant limit of {BULK_MAX_ENTITIES} entities",
        )
    leads = list(
        (
            await session.execute(
                select(Lead).where(Lead.organization_id == actor.organization_id, Lead.id.in_(ids))
            )
        ).scalars()
    )
    warnings: list[str] = []
    missing = sorted({str(value) for value in ids} - {str(lead.id) for lead in leads})
    if missing:
        warnings.append(f"{len(missing)} requested leads are not visible in this organization")
    rejects: list[str] = []
    target: dict[str, Any] = {}
    if key == "bulk_move_leads":
        target_stage_id = _uuid(arguments["target_stage_id"])
        target_pipeline_id = _uuid(arguments["target_pipeline_id"])
        target = {
            "pipeline_id": str(target_pipeline_id),
            "stage_id": str(target_stage_id),
            "stage_name": await _stage_label(session, actor, target_stage_id),
        }
        for lead in leads:
            if not await _transition_allowed(
                session, actor, lead.pipeline_id, lead.stage_id, target_stage_id
            ):
                rejects.append(str(lead.id))
        if rejects:
            warnings.append(f"{len(rejects)} leads will be rejected by the pipeline FSM")
    elif key == "bulk_update_leads":
        target = {"values": redact(arguments.get("values", {}))}
    else:
        target = {"operation": "permanently delete selected leads"}
    revisions = [{"type": "lead", **entity_revision(lead)} for lead in leads]
    return PreviewPlan(
        summary={
            "action": key,
            "operation": "bulk_delete" if key == "bulk_delete_leads" else "bulk",
            "target": target,
            "count": len(leads),
            "expected_success_count": len(leads) - len(rejects),
            "expected_rejects": rejects[:BULK_SAMPLE_SIZE],
            "sample": [
                {"id": str(lead.id), "title": lead.title} for lead in leads[:BULK_SAMPLE_SIZE]
            ],
            "reason": arguments.get("reason"),
        },
        affected_count=len(leads),
        affected_entities=revisions,
        warnings=warnings,
        criteria={"lead_ids": [str(value) for value in ids]},
        selection_fingerprint=fingerprint(revisions),
    )


def _bulk_message_preview(arguments: dict[str, Any]) -> PreviewPlan:
    recipients = [str(value) for value in arguments.get("recipient_ids", [])]
    return PreviewPlan(
        summary={
            "action": "bulk_send_messages",
            "operation": "bulk",
            "channel": arguments.get("channel"),
            "template_id": arguments.get("template_id"),
            "count": len(recipients),
            "sample": recipients[:BULK_SAMPLE_SIZE],
        },
        affected_count=len(recipients),
        warnings=["Mass messaging requires a configured integration and honours opt-outs"],
        criteria={"recipient_ids": recipients},
    )


async def _update_preview(
    session: AsyncSession, actor: ActorContext, key: str, arguments: dict[str, Any]
) -> PreviewPlan:
    entity_name = key.removeprefix("update_")
    target = ENTITY_TARGETS.get(entity_name)
    changes = {
        name: value
        for name, value in arguments.items()
        if name not in {"reason", "expected_version"} and not name.endswith("_id")
    }
    if target is None or target[1] not in arguments:
        return PreviewPlan(
            summary={"action": key, "operation": "update", "changes": redact(changes)}
        )
    model, id_key = target
    entity = await _load(session, actor, model, _uuid(arguments[id_key]))
    if entity is None:
        return PreviewPlan(
            summary={"action": key, "operation": "update"},
            affected_count=0,
            warnings=[f"{entity_name} not found in this organization"],
        )
    diff = {
        name: {"before": _safe(getattr(entity, name, None)), "after": _safe(value)}
        for name, value in redact(changes).items()
    }
    return PreviewPlan(
        summary={
            "action": key,
            "operation": "update",
            "entity": {"type": entity_name, "id": str(entity.id)},
            "diff": diff,
            "reason": arguments.get("reason"),
        },
        affected_count=1,
        affected_entities=[{"type": entity_name, **entity_revision(entity)}],
    )


async def _delete_preview(
    session: AsyncSession, actor: ActorContext, key: str, arguments: dict[str, Any]
) -> PreviewPlan:
    entity_name = key.removeprefix("delete_")
    target = ENTITY_TARGETS.get(entity_name)
    if target is None or target[1] not in arguments:
        return PreviewPlan(
            summary={"action": key, "operation": "delete", "target": redact(arguments)},
            warnings=["Deletion is irreversible"],
        )
    model, id_key = target
    entity = await _load(session, actor, model, _uuid(arguments[id_key]))
    if entity is None:
        return PreviewPlan(
            summary={"action": key, "operation": "delete"},
            affected_count=0,
            warnings=[f"{entity_name} not found in this organization"],
        )
    warnings = ["Deletion is irreversible"]
    dependencies: dict[str, int] = {}
    if entity_name in {"pipeline", "stage"}:
        column = Lead.pipeline_id if entity_name == "pipeline" else Lead.stage_id
        deal_column = Deal.pipeline_id if entity_name == "pipeline" else Deal.stage_id
        dependencies = {
            "leads": len(
                list(
                    (
                        await session.execute(
                            select(Lead.id).where(
                                Lead.organization_id == actor.organization_id,
                                column == entity.id,
                            )
                        )
                    ).scalars()
                )
            ),
            "deals": len(
                list(
                    (
                        await session.execute(
                            select(Deal.id).where(
                                Deal.organization_id == actor.organization_id,
                                deal_column == entity.id,
                            )
                        )
                    ).scalars()
                )
            ),
        }
        if any(dependencies.values()):
            warnings.append("Dependent records must be migrated before deletion")
    return PreviewPlan(
        summary={
            "action": key,
            "operation": "delete",
            "entity": {
                "type": entity_name,
                "id": str(entity.id),
                "label": getattr(entity, "name", None) or getattr(entity, "title", None),
            },
            "dependencies": dependencies,
            "reason": arguments.get("reason"),
        },
        affected_count=1,
        affected_entities=[{"type": entity_name, **entity_revision(entity)}],
        warnings=warnings,
    )


def _safe(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict | list | str | int | float | bool) or value is None:
        return value
    return str(value)
