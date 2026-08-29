"""PendingAction lifecycle: planning, atomic claim, revalidation, expiry and cancellation.

This module owns the confirmation protocol described in ``docs/hitl.md``. It never
imports the tool executor — execution is passed in by the caller — so the safety layer
stays independent of the handlers it guards.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import Update, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import PendingAction, PendingState, RiskLevel
from app.modules.ai_agent.registry import REGISTRY, ToolDescriptor
from app.modules.hitl.policies import ttl_for
from app.modules.hitl.preview import PreviewPlan, build_preview
from app.modules.hitl.revalidation import collect_drift
from app.shared.audit import add_audit
from app.shared.time import as_utc, utcnow

#: Confirmable actions that are not AI tools still need a permission to revalidate.
INTERNAL_ACTION_PERMISSIONS = {
    "apply_onboarding_blueprint": "pipelines.create",
    "apply_contacts_import": "contacts.create",
}


def required_permission(tool_key: str) -> str | None:
    descriptor = REGISTRY.get(tool_key)
    if descriptor is not None:
        return descriptor.permission
    return INTERNAL_ACTION_PERMISSIONS.get(tool_key)


async def _apply(session: AsyncSession, statement: Update) -> int:
    """Run a conditional UPDATE and return how many rows it actually claimed."""
    result = cast(CursorResult[Any], await session.execute(statement))
    return int(result.rowcount or 0)


def command_hash(tool_key: str, arguments: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"tool": tool_key, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


async def create_pending_action(
    session: AsyncSession,
    actor: ActorContext,
    tool_key: str,
    arguments: dict[str, Any],
    risk: RiskLevel,
    description: str,
    affected_count: int = 1,
    *,
    tool_version: str = "1",
    plan: PreviewPlan | None = None,
    idempotency_key: str | None = None,
    conversation_id: UUID | None = None,
) -> PendingAction:
    """Persist a confirmation request. No CRM state is touched here."""
    key = idempotency_key or uuid4().hex
    existing = await _find_by_idempotency_key(session, actor, key)
    if existing is not None:
        return existing
    action = PendingAction(
        organization_id=actor.organization_id,
        actor_user_id=actor.user_id,
        actor_membership_id=actor.membership_id,
        conversation_id=conversation_id,
        execution_id=uuid4(),
        idempotency_key=key,
        tool_key=tool_key,
        tool_version=tool_version,
        command={"arguments": arguments},
        payload_hash=command_hash(tool_key, arguments),
        description=description,
        preview=plan.summary if plan else {"action": tool_key},
        warnings=plan.warnings if plan else [],
        affected_count=plan.affected_count if plan else affected_count,
        affected_entities=plan.affected_entities if plan else [],
        criteria=plan.criteria if plan else None,
        selection_fingerprint=plan.selection_fingerprint if plan else None,
        risk_level=risk,
        expires_at=utcnow() + ttl_for(risk),
    )
    session.add(action)
    await session.commit()
    await session.refresh(action)
    return action


async def plan_pending_action(
    session: AsyncSession,
    actor: ActorContext,
    descriptor: ToolDescriptor,
    arguments: dict[str, Any],
    *,
    idempotency_key: str | None = None,
    conversation_id: UUID | None = None,
) -> PendingAction:
    """Build a safe preview for a registered tool and store it as a PendingAction."""
    plan = await build_preview(session, actor, descriptor, arguments)
    return await create_pending_action(
        session,
        actor,
        descriptor.key,
        arguments,
        descriptor.risk,
        descriptor.description,
        tool_version=descriptor.version,
        plan=plan,
        idempotency_key=idempotency_key,
        conversation_id=conversation_id,
    )


async def _find_by_idempotency_key(
    session: AsyncSession, actor: ActorContext, key: str
) -> PendingAction | None:
    action = (
        await session.execute(
            select(PendingAction).where(
                PendingAction.organization_id == actor.organization_id,
                PendingAction.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()
    if action is None:
        return None
    if action.actor_membership_id != actor.membership_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Idempotency key belongs to another actor")
    if action.state == PendingState.PENDING and as_utc(action.expires_at) > utcnow():
        return action
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        f"Idempotency key was already used by a {action.state.value} action",
    )


async def list_pending_actions(
    session: AsyncSession, actor: ActorContext, *, only_pending: bool = True
) -> list[PendingAction]:
    stmt = select(PendingAction).where(
        PendingAction.organization_id == actor.organization_id,
        PendingAction.actor_membership_id == actor.membership_id,
    )
    if only_pending:
        stmt = stmt.where(PendingAction.state == PendingState.PENDING)
    rows = await session.execute(stmt.order_by(PendingAction.created_at.desc()))
    actions = list(rows.scalars())
    expired = [action for action in actions if _expire_if_due(action)]
    if expired:
        await session.commit()
    return actions


async def get_pending_action(
    session: AsyncSession, actor: ActorContext, action_id: UUID
) -> PendingAction:
    """Read one action. A terminal action returns its stored outcome without re-executing."""
    action = await _load_for_actor(session, actor, action_id)
    if _expire_if_due(action):
        await session.commit()
    return action


async def claim_pending_action(
    session: AsyncSession,
    actor: ActorContext,
    action_id: UUID,
    expected_version: int | None = None,
) -> PendingAction:
    """Atomically move PENDING -> CONFIRMED -> EXECUTING after full revalidation.

    Exactly one caller can win this transition, so a double-click, a replay or a second
    tab all fail with 409 instead of executing the command twice.
    """
    action = await _load_for_actor(session, actor, action_id)
    if action.state != PendingState.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Pending action is already {action.state.value} and cannot be confirmed again",
        )
    if _expire_if_due(action):
        await session.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "Confirmation expired")
    if expected_version is not None and action.version != expected_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Pending action version mismatch; reload the confirmation"
        )
    # Permission is revalidated before the claim, so a demoted actor leaves the action
    # untouched and confirmable by someone who still holds the right.
    permission = required_permission(action.tool_key)
    if permission is not None:
        actor.require(permission)

    claimed_version = action.version + 1
    claimed = await _apply(
        session,
        update(PendingAction)
        .where(
            PendingAction.id == action.id,
            PendingAction.organization_id == actor.organization_id,
            PendingAction.actor_user_id == actor.user_id,
            PendingAction.actor_membership_id == actor.membership_id,
            PendingAction.state == PendingState.PENDING,
            PendingAction.version == action.version,
        )
        .values(state=PendingState.CONFIRMED, confirmed_at=utcnow(), version=claimed_version),
    )
    if claimed != 1:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Pending action was already claimed by another request"
        )
    await session.commit()
    await session.refresh(action)

    if action.payload_hash != command_hash(action.tool_key, action.command["arguments"]):
        await _invalidate(session, actor, action, ["Stored command payload was modified"])
    drift = await collect_drift(session, actor, action)
    if drift:
        await _invalidate(session, actor, action, drift)

    action.state = PendingState.EXECUTING
    await session.commit()
    return action


async def finish_pending_action(
    session: AsyncSession,
    actor: ActorContext,
    action: PendingAction,
    result: dict[str, Any],
) -> PendingAction:
    action.state = PendingState.SUCCEEDED
    action.result = result
    action.completed_at = utcnow()
    action.version += 1
    add_audit(
        session,
        actor,
        action="pending_action.execute",
        entity_type="pending_action",
        entity_id=action.id,
        old_values=None,
        new_values={"tool_key": action.tool_key, "state": action.state.value},
        reason=f"Confirmed {action.tool_key}",
        source="AI",
    )
    await session.commit()
    return action


async def fail_pending_action(session: AsyncSession, action_id: UUID, error: str) -> None:
    """Record a failed execution on a fresh session state after a rollback."""
    await _apply(
        session,
        update(PendingAction)
        .where(PendingAction.id == action_id, PendingAction.state == PendingState.EXECUTING)
        .values(
            state=PendingState.FAILED,
            error=error[:2000],
            completed_at=utcnow(),
            version=PendingAction.version + 1,
        ),
    )
    await session.commit()


async def cancel_pending_action(
    session: AsyncSession,
    actor: ActorContext,
    action_id: UUID,
    expected_version: int | None = None,
) -> PendingAction:
    action = await _load_for_actor(session, actor, action_id)
    if action.state != PendingState.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Pending action is already {action.state.value}"
        )
    if expected_version is not None and action.version != expected_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Pending action version mismatch; reload the confirmation"
        )
    cancelled = await _apply(
        session,
        update(PendingAction)
        .where(
            PendingAction.id == action.id,
            PendingAction.organization_id == actor.organization_id,
            PendingAction.actor_membership_id == actor.membership_id,
            PendingAction.state == PendingState.PENDING,
            PendingAction.version == action.version,
        )
        .values(
            state=PendingState.CANCELLED, cancelled_at=utcnow(), version=PendingAction.version + 1
        ),
    )
    if cancelled != 1:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Pending action was already resolved")
    add_audit(
        session,
        actor,
        action="pending_action.cancel",
        entity_type="pending_action",
        entity_id=action.id,
        old_values={"state": PendingState.PENDING.value},
        new_values={"state": PendingState.CANCELLED.value},
        reason=f"Cancelled {action.tool_key}",
        source="USER",
    )
    await session.commit()
    await session.refresh(action)
    return action


async def expire_stale_actions(session: AsyncSession) -> int:
    """Sweep expired confirmations. Safe to run repeatedly from the worker."""
    expired = await _apply(
        session,
        update(PendingAction)
        .where(
            PendingAction.state == PendingState.PENDING,
            PendingAction.expires_at <= utcnow(),
        )
        .values(state=PendingState.EXPIRED, version=PendingAction.version + 1),
    )
    await session.commit()
    return expired


async def _load_for_actor(
    session: AsyncSession, actor: ActorContext, action_id: UUID
) -> PendingAction:
    """A pending action is bound to one tenant, one user and one membership."""
    action = (
        await session.execute(
            select(PendingAction).where(
                PendingAction.id == action_id,
                PendingAction.organization_id == actor.organization_id,
                PendingAction.actor_user_id == actor.user_id,
                PendingAction.actor_membership_id == actor.membership_id,
            )
        )
    ).scalar_one_or_none()
    if not action:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pending action not found")
    return action


def _expire_if_due(action: PendingAction) -> bool:
    if action.state == PendingState.PENDING and as_utc(action.expires_at) <= utcnow():
        action.state = PendingState.EXPIRED
        action.version += 1
        return True
    return False


async def _invalidate(
    session: AsyncSession, actor: ActorContext, action: PendingAction, reasons: list[str]
) -> None:
    action.state = PendingState.INVALIDATED
    action.error = "; ".join(reasons)[:2000]
    action.completed_at = utcnow()
    action.version += 1
    add_audit(
        session,
        actor,
        action="pending_action.invalidate",
        entity_type="pending_action",
        entity_id=action.id,
        old_values={"state": PendingState.CONFIRMED.value},
        new_values={"state": PendingState.INVALIDATED.value, "reasons": reasons},
        reason="Revalidation failed",
        source="AI",
    )
    await session.commit()
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        {
            "code": "PENDING_ACTION_INVALIDATED",
            "message": "The confirmed action no longer matches the previewed scope",
            "reasons": reasons,
            "pending_action_id": str(action.id),
        },
    )
