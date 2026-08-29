"""Revalidation performed between claiming a pending action and executing it.

Confirmation is not authorization: everything that made the preview safe has to still
hold at execution time. Any material drift invalidates the action instead of silently
applying a changed scope.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Lead, PendingAction
from app.modules.ai_agent.registry import REGISTRY
from app.modules.hitl.preview import ENTITY_TARGETS, entity_revision, fingerprint


async def collect_drift(
    session: AsyncSession, actor: ActorContext, action: PendingAction
) -> list[str]:
    """Return human-readable drift reasons; an empty list means the action may execute."""
    drift: list[str] = []
    drift.extend(_registry_drift(action))
    drift.extend(await _entity_drift(session, actor, action))
    drift.extend(await _selection_drift(session, actor, action))
    return drift


def _registry_drift(action: PendingAction) -> list[str]:
    descriptor = REGISTRY.get(action.tool_key)
    if descriptor is None:
        # Internal actions (AI onboarding) are not part of the AI tool registry.
        return [] if action.tool_key.startswith("apply_") else ["Tool is no longer registered"]
    drift: list[str] = []
    if descriptor.version != action.tool_version:
        drift.append("Tool schema version changed since the preview")
    if descriptor.risk != action.risk_level:
        drift.append("Tool risk classification changed since the preview")
    return drift


async def _entity_drift(
    session: AsyncSession, actor: ActorContext, action: PendingAction
) -> list[str]:
    drift: list[str] = []
    for recorded in action.affected_entities or []:
        target = ENTITY_TARGETS.get(str(recorded.get("type")))
        if target is None:
            continue
        model = target[0]
        entity = (
            await session.execute(
                select(model).where(
                    model.id == UUID(str(recorded["id"])),  # type: ignore[attr-defined]
                    model.organization_id == actor.organization_id,  # type: ignore[attr-defined]
                )
            )
        ).scalar_one_or_none()
        if entity is None:
            drift.append(f"{recorded['type']} {recorded['id']} no longer exists")
            continue
        if _revision_changed(recorded, entity_revision(entity)):
            drift.append(f"{recorded['type']} {recorded['id']} changed since the preview")
    return drift


def _revision_changed(recorded: dict[str, Any], current: dict[str, Any]) -> bool:
    if recorded.get("version") is not None or current.get("version") is not None:
        return recorded.get("version") != current.get("version")
    return recorded.get("updated_at") != current.get("updated_at")


async def _selection_drift(
    session: AsyncSession, actor: ActorContext, action: PendingAction
) -> list[str]:
    if not action.selection_fingerprint:
        return []
    criteria = action.criteria or {}
    lead_ids = [UUID(str(value)) for value in criteria.get("lead_ids", [])]
    if not lead_ids:
        return []
    leads = list(
        (
            await session.execute(
                select(Lead).where(
                    Lead.organization_id == actor.organization_id, Lead.id.in_(lead_ids)
                )
            )
        ).scalars()
    )
    current = [{"type": "lead", **entity_revision(lead)} for lead in leads]
    if len(current) != action.affected_count:
        return [
            "Bulk selection changed: "
            f"{action.affected_count} leads were previewed, {len(current)} are selectable now"
        ]
    if fingerprint(current) != action.selection_fingerprint:
        return ["Bulk selection fingerprint changed since the preview"]
    return []
