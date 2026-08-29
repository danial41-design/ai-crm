"""Running one scheduled automation execution.

Order matters and mirrors the worker contract in the spec: claim the ledger entry
(exactly once), resolve the tenant, revalidate the principal's live permissions, and
only then act. Actions run through domain services, so each commits on its own; a
failure part-way is reported honestly rather than silently retried into duplicates.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Automation, AutomationExecution, AutomationExecutionState
from app.modules.automations.actions import ActionError, run_action
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.shared import idempotency
from app.shared.time import utcnow

JOB_NAME = "automations.execute"


async def run_execution(session: AsyncSession, execution_id: UUID) -> dict[str, Any]:
    execution = await session.get(AutomationExecution, execution_id)
    if execution is None:
        return {"status": "missing", "execution_id": str(execution_id)}
    if execution.state != AutomationExecutionState.SCHEDULED:
        return {"status": "skipped", "reason": execution.state.value}

    claim = await idempotency.claim(
        session, execution.organization_id, execution.idempotency_key, JOB_NAME
    )
    if not claim.acquired or claim.entry is None:
        return {"status": "skipped", "reason": claim.reason or "duplicate"}
    ledger_id = claim.entry.id

    automation = await session.get(Automation, execution.automation_id)
    if automation is None or automation.status != "ACTIVE":
        await _finish(
            session,
            execution,
            AutomationExecutionState.SKIPPED,
            error=("AUTOMATION_INACTIVE", "The automation is no longer active"),
        )
        await idempotency.succeed(session, claim.entry, {"status": "skipped"})
        return {"status": "skipped", "reason": "AUTOMATION_INACTIVE"}

    try:
        actor = await resolve_principal(
            session, execution.organization_id, execution.principal_membership_id
        )
    except PrincipalUnavailable as exc:
        # It can never run again as configured, so stop it rather than fail forever.
        automation.status = "PAUSED"
        await _finish(
            session,
            execution,
            AutomationExecutionState.FAILED,
            error=("PRINCIPAL_UNAVAILABLE", str(exc)),
        )
        await idempotency.fail(session, ledger_id, str(exc))
        return {"status": "failed", "reason": "PRINCIPAL_UNAVAILABLE"}

    execution.state = AutomationExecutionState.RUNNING
    execution.started_at = utcnow()
    execution.attempts += 1
    await session.commit()

    automation_id = automation.id
    results, failure = await _run_actions(session, actor, automation, execution)
    # An action may have rolled back on its way out, which expires everything the
    # session holds; re-read before writing the outcome.
    execution = await _reload(session, execution_id)
    automation = await session.get(Automation, automation_id) or automation
    execution.action_results = results
    if failure is None:
        automation.last_triggered_at = utcnow()
        await _finish(session, execution, AutomationExecutionState.SUCCEEDED)
        await idempotency.succeed(
            session, claim.entry, {"status": "succeeded", "actions": len(results)}
        )
        return {"status": "succeeded", "actions": results}

    await _finish(session, execution, AutomationExecutionState.FAILED, error=failure)
    await idempotency.fail(session, ledger_id, failure[1])
    return {"status": "failed", "reason": failure[0], "actions": results}


async def _reload(session: AsyncSession, execution_id: UUID) -> AutomationExecution:
    row = (
        await session.execute(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return row


async def _run_actions(
    session: AsyncSession,
    actor: ActorContext,
    automation: Automation,
    execution: AutomationExecution,
) -> tuple[list[dict[str, Any]], tuple[str, str] | None]:
    """Stop at the first failure and mark the rest as not executed."""
    results: list[dict[str, Any]] = []
    actions = list(automation.actions or [])
    for index, action in enumerate(actions):
        action_type = str(action.get("type", ""))
        try:
            outcome = await run_action(session, actor, action, execution.event_payload)
        except ActionError as exc:
            results.append(
                {
                    "index": index,
                    "type": action_type,
                    "status": "FAILED",
                    "error_code": exc.code,
                    "error_message": exc.message,
                }
            )
            results.extend(
                {"index": later, "type": str(actions[later].get("type", "")), "status": "SKIPPED"}
                for later in range(index + 1, len(actions))
            )
            return results, (exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - recorded, then reported truthfully
            await session.rollback()
            results.append(
                {
                    "index": index,
                    "type": action_type,
                    "status": "FAILED",
                    "error_code": "INTERNAL_ERROR",
                    "error_message": str(exc),
                }
            )
            return results, ("INTERNAL_ERROR", str(exc))
        results.append(
            {"index": index, "type": action_type, "status": "SUCCEEDED", "result": outcome}
        )
    return results, None


async def _finish(
    session: AsyncSession,
    execution: AutomationExecution,
    state: AutomationExecutionState,
    error: tuple[str, str] | None = None,
) -> None:
    execution.state = state
    execution.finished_at = utcnow()
    if error is not None:
        execution.error_code, message = error[0], error[1]
        execution.error_message = message[:2000]
    await session.commit()


async def list_executions(
    session: AsyncSession, actor: ActorContext, automation_id: UUID | None = None, limit: int = 50
) -> list[AutomationExecution]:
    actor.require("automations.read")
    stmt = select(AutomationExecution).where(
        AutomationExecution.organization_id == actor.organization_id
    )
    if automation_id is not None:
        stmt = stmt.where(AutomationExecution.automation_id == automation_id)
    rows = await session.execute(
        stmt.order_by(AutomationExecution.created_at.desc()).limit(limit)
    )
    return list(rows.scalars())
