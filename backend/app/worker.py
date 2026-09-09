"""Celery worker.

Redis backs both the broker and the beat schedule. Every task here is a thin adapter:
it opens a session and delegates to an application service that owns tenant resolution,
permission revalidation and idempotency. No task mutates the database directly.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from celery import Celery
from celery.schedules import crontab
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

celery_app = Celery("crm", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    task_acks_late=True,
    # At-least-once delivery is expected; the execution ledger makes it exactly-once.
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "outbox-relay": {
            "task": "outbox.relay",
            "schedule": float(settings.outbox_relay_seconds),
        },
        "automations-run-due": {
            "task": "automations.run_due",
            "schedule": float(settings.automation_poll_seconds),
        },
        "autopilot-relay": {
            "task": "autopilot.relay",
            "schedule": float(settings.autopilot_poll_seconds),
        },
        "autopilot-touches": {
            "task": "autopilot.touches",
            "schedule": float(settings.autopilot_touch_poll_seconds),
        },
        "hitl-expire": {"task": "hitl.expire_pending_actions", "schedule": crontab(minute="*/5")},
        "ai-expire-clarifications": {
            "task": "ai.expire_pending_tasks",
            "schedule": crontab(minute="*/10"),
        },
    },
)

T = TypeVar("T")


def _run(operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Open a session for one task invocation and close it afterwards.

    The engine is disposed at the end of every task. ``asyncio.run`` builds and tears
    down a fresh event loop per call, while the engine and its connection pool are
    module-level and outlive it -- so a pooled connection opened under one task's loop
    gets handed to the next task running on a different one, and asyncpg fails with
    "attached to a different loop". ``pool_pre_ping`` does not save it: the ping itself
    is what raises, and a RuntimeError is not the DBAPI error the retry looks for.

    Disposing costs one connection handshake per task, which is the right trade against
    a failure mode that hits whenever the pool happens to have a warm connection.
    """
    from app.core.database import SessionLocal, engine

    async def main() -> T:
        try:
            async with SessionLocal() as session:
                return await operation(session)
        finally:
            # Inside the coroutine, so the close runs on the loop that opened it.
            await engine.dispose()

    return asyncio.run(main())


@celery_app.task(  # type: ignore[untyped-decorator]
    name="outbox.relay",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def relay_outbox(limit: int = 100) -> dict[str, int]:
    """Dispatch committed domain events to the automation engine."""
    from app.modules.outbox.relay import relay_batch

    return _run(lambda session: relay_batch(session, limit))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="automations.run_due",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def run_due_automations(limit: int = 100) -> dict[str, Any]:
    """Run automation executions whose delay has elapsed."""
    from app.modules.outbox.relay import run_due_executions

    return _run(lambda session: run_due_executions(session, limit))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="automations.execute",
    bind=True,
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def execute_automation(self: Any, execution_id: str) -> dict[str, Any]:
    """Run one execution by id; the service reloads tenant and principal first."""
    from uuid import UUID

    from app.modules.automations.service import run_execution

    return _run(lambda session: run_execution(session, UUID(execution_id)))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="autopilot.relay",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def relay_autopilot(limit: int = 100) -> dict[str, int]:
    """Turn recent inbound WhatsApp messages into at most one autopilot reply each."""
    from app.modules.engine.relay import relay_batch

    return _run(lambda session: relay_batch(session, limit))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="autopilot.touches",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def run_autopilot_touches(limit: int = 200) -> dict[str, int]:
    """Send proactive follow-ups for stalled leads whose stage configures one."""
    from app.modules.engine.touch import scan_due

    return _run(lambda session: scan_due(session, limit))


@celery_app.task(
    name="autopilot.touch_now",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=3,
)
def run_autopilot_touch_now(organization_id: str, lead_id: str) -> dict[str, str]:
    """Dispatch one owner-requested first contact without waiting for the poll."""
    from uuid import UUID

    from app.modules.engine.touch import run_touch

    outcome = _run(lambda session: run_touch(session, UUID(organization_id), UUID(lead_id)))
    return {"status": outcome.status, "reason": outcome.reason or ""}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="integrations.alfacrm_import",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def run_alfacrm_import_task(job_id: str, api_key: str) -> dict[str, Any]:
    """Run a durable AlfaCRM transfer outside the browser request lifecycle."""
    from uuid import UUID

    from app.modules.integrations.alfacrm import run_alfacrm_import_job

    return _run(lambda session: run_alfacrm_import_job(session, UUID(job_id), api_key))


@celery_app.task(name="hitl.expire_pending_actions")  # type: ignore[untyped-decorator]
def expire_pending_actions() -> dict[str, int]:
    """Sweep confirmations whose window closed without a decision."""
    from app.modules.hitl.service import expire_stale_actions

    return {"expired": _run(expire_stale_actions)}


@celery_app.task(name="ai.expire_pending_tasks")  # type: ignore[untyped-decorator]
def expire_clarification_tasks() -> dict[str, int]:
    """Sweep clarification questions the user never answered."""
    from app.modules.ai_agent.clarification import expire_pending_tasks

    return {"expired": _run(expire_pending_tasks)}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="knowledge.process_asset",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=3,
)
def process_knowledge_asset(asset_id: str) -> dict[str, Any]:
    """Extract text from one uploaded material and rebuild its search index.

    Out of band because parsing a large PDF or transcribing a recording takes far longer
    than an HTTP request should live. The service records a terminal status on every
    path, so a material never sits in PROCESSING with nothing left to advance it.
    """
    from uuid import UUID

    from app.modules.knowledge.service import process_asset

    return _run(lambda session: process_asset(session, UUID(asset_id)))
