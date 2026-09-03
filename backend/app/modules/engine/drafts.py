"""The autopilot's draft queue: review and dispatch of AI-written messages that
"drafts only" mode held back instead of sending.

A draft is created by the engine (touch.py) and resolved by a human through this
module -- send it verbatim or reject it. There is no edit-then-send here: an
operator who wants different wording rejects the draft and writes their own
message the normal way, so the record of what the AI actually proposed stays
intact either way.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import (
    AutopilotDraft,
    AutopilotDraftStatus,
    Contact,
    KnowledgeAsset,
    Lead,
    PipelineStage,
)
from app.modules.engine import schedule as touch_schedule
from app.modules.messages.schemas import MessageSend
from app.modules.messages.service import send_message
from app.modules.outreach.service import send_client_message
from app.shared.time import utcnow

SOURCE = "AI_AUTOPILOT"


@dataclass(frozen=True, slots=True)
class DraftView:
    id: UUID
    lead_id: UUID
    contact_id: UUID
    contact_name: str
    contact_phone: str | None
    lead_title: str
    body: str
    kind: str
    status: str
    created_at: datetime
    attachment_title: str | None


async def create_draft(
    session: AsyncSession,
    organization_id: UUID,
    *,
    lead_id: UUID,
    contact_id: UUID,
    body: str,
    kind: str,
    attachment_asset_id: UUID | None = None,
) -> AutopilotDraft:
    draft = AutopilotDraft(
        organization_id=organization_id,
        lead_id=lead_id,
        contact_id=contact_id,
        body=body,
        kind=kind,
        status=AutopilotDraftStatus.PENDING,
        attachment_asset_id=attachment_asset_id,
    )
    session.add(draft)
    await session.flush()
    return draft


async def list_pending_drafts(session: AsyncSession, actor: ActorContext) -> list[DraftView]:
    actor.require("messages.send")
    rows = (
        await session.execute(
            select(AutopilotDraft, Contact, Lead, KnowledgeAsset)
            .join(Contact, Contact.id == AutopilotDraft.contact_id)
            .join(Lead, Lead.id == AutopilotDraft.lead_id)
            .outerjoin(KnowledgeAsset, KnowledgeAsset.id == AutopilotDraft.attachment_asset_id)
            .where(
                AutopilotDraft.organization_id == actor.organization_id,
                AutopilotDraft.status == AutopilotDraftStatus.PENDING,
            )
            .order_by(AutopilotDraft.created_at)
        )
    ).all()
    return [
        DraftView(
            id=draft.id,
            lead_id=draft.lead_id,
            contact_id=draft.contact_id,
            contact_name=" ".join(
                part for part in (contact.first_name, contact.last_name) if part
            ).strip(),
            contact_phone=contact.phone,
            lead_title=lead.title,
            body=draft.body,
            kind=draft.kind,
            status=draft.status.value,
            created_at=draft.created_at,
            attachment_title=asset.title if asset is not None else None,
        )
        for draft, contact, lead, asset in rows
    ]


async def _load_pending(
    session: AsyncSession, actor: ActorContext, draft_id: UUID
) -> AutopilotDraft:
    actor.require("messages.send")
    draft = (
        await session.execute(
            select(AutopilotDraft).where(
                AutopilotDraft.id == draft_id,
                AutopilotDraft.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found")
    if draft.status != AutopilotDraftStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Draft already {draft.status.value.lower()}")
    return draft


async def send_draft(session: AsyncSession, actor: ActorContext, draft_id: UUID) -> AutopilotDraft:
    draft = await _load_pending(session, actor, draft_id)
    contact = await session.get(Contact, draft.contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    if draft.attachment_asset_id is not None:
        # Re-validated against live rows by send_client_message itself (sendable,
        # ready, not already sent to this contact) -- the flag on the material may
        # have changed in the time this draft sat in the review queue.
        await send_client_message(
            session,
            actor,
            contact_id=contact.id,
            body=draft.body,
            attachment_ids=[draft.attachment_asset_id],
            source=SOURCE,
        )
    else:
        await send_message(
            session, actor, MessageSend(contact_id=contact.id, body=draft.body), source=SOURCE
        )
    lead = await session.get(Lead, draft.lead_id)
    if lead is not None:
        stage = await session.get(PipelineStage, lead.stage_id)
        if stage is not None:
            await touch_schedule.schedule_after_success(
                session, lead, stage, source="AI", is_initial=draft.kind == "first_contact"
            )
    draft.status = AutopilotDraftStatus.SENT
    draft.resolved_at = utcnow()
    draft.resolved_by_membership_id = actor.membership_id
    await session.commit()
    return draft


async def reject_draft(
    session: AsyncSession, actor: ActorContext, draft_id: UUID
) -> AutopilotDraft:
    draft = await _load_pending(session, actor, draft_id)
    draft.status = AutopilotDraftStatus.REJECTED
    draft.resolved_at = utcnow()
    draft.resolved_by_membership_id = actor.membership_id
    lead = await session.get(Lead, draft.lead_id)
    if lead is not None:
        stage = await session.get(PipelineStage, lead.stage_id)
        if stage is not None:
            state = await touch_schedule.ensure_state(session, lead, stage)
            state.touch_status = touch_schedule.PAUSED
            state.attention_required = True
            state.attention_reason = "Черновик AI отклонён менеджером"
            touch_schedule.record_event(
                session, state, "draft_rejected", reason=state.attention_reason
            )
    await session.commit()
    return draft
