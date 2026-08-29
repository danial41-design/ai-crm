"""Preparing and sending an AI-written client message.

Two endpoints, and the split between them is the safety property. ``/draft`` is
read-only: it produces a proposal and writes nothing to the conversation. ``/send``
takes what the manager actually approved — after any edit — and turns it into a
:class:`PendingAction`, which is the only path through which a message reaches a client.

The pending action is not confirmed here. The client confirms it through the existing
``POST /pending-actions/{id}/decision`` route, so this feature reuses the whole HITL
protocol rather than a parallel one: atomic single-use claim, permission revalidation,
drift detection against the previewed attachments, expiry, and an audit trail.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ActorDep, SessionDep
from app.modules.ai_agent.executor import invoke_tool
from app.modules.knowledge.schemas import DraftOut, DraftRequest, OutreachResult, OutreachSend
from app.modules.outreach.drafting import build_draft

router = APIRouter(prefix="/outreach", tags=["outreach"])


@router.post("/draft")
async def draft_route(
    data: DraftRequest, actor: ActorDep, session: SessionDep
) -> DraftOut:
    """Prepare a message for one client. Nothing is sent and nothing is recorded."""
    return await build_draft(session, actor, data)


@router.post("/send")
async def send_route(
    data: OutreachSend, actor: ActorDep, session: SessionDep
) -> OutreachResult:
    """Stage the approved message for confirmation.

    The body is whatever the manager settled on, not what the model produced: they may
    have rewritten it entirely, and it is their text that gets sent.
    """
    result = await invoke_tool(
        session,
        actor,
        "send_client_message",
        {
            "contact_id": str(data.contact_id),
            "body": data.body,
            "attachment_ids": [str(value) for value in data.attachment_ids],
            "reason": "Подготовлено ИИ и подтверждено менеджером",
        },
        idempotency_key=data.idempotency_key,
    )
    return OutreachResult(
        status=result["status"],
        pending_action_id=result.get("pending_action_id"),
        expected_version=result.get("expected_version"),
        preview=result.get("preview"),
        warnings=list(result.get("warnings") or []),
        expires_at=result.get("expires_at"),
    )
