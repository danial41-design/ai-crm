"""Read-only preview of the message the live autopilot would produce.

The conversation state selects the same production path: a new or waiting thread uses
the planned-touch writer, while a fresh inbound message uses the classifier, stage
scenario resolver, knowledge retrieval, and reply writer from the reactive engine.
This module performs no send, stage transition, fact write, or scheduling action.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Contact, Lead, LeadAutopilotState, Message, Organization, PipelineStage
from app.modules.engine import facts
from app.modules.engine import llm as llm_module
from app.modules.engine import touch as touch_module
from app.modules.engine.guardrails import preferred_addressee
from app.modules.engine.history import recent_history
from app.modules.engine.prospect import (
    ProspectContext,
    primary_business_activity,
    sender_was_introduced,
)
from app.modules.engine.turn import resolve_turn_reply
from app.modules.knowledge import retrieval
from app.modules.knowledge.schemas import DraftAttachment, DraftOut, DraftRequest, DraftUsage
from app.modules.messages.service import _visible_contact
from app.modules.organizations.schemas import read_autopilot_settings
from app.modules.outreach.conversation import AWAITING, NEW, REPLY
from app.modules.pipelines.stage_config import read_stage_config


async def build_draft(session: AsyncSession, actor: ActorContext, data: DraftRequest) -> DraftOut:
    """Preview the same decision and wording path used by the live autopilot."""
    actor.require("ai.use")
    actor.require("messages.read")
    actor.require("knowledge.read")

    contact = await _visible_contact(session, actor, data.contact_id)
    lead = await _lead(session, actor, data, contact.id)
    if lead is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "У контакта нет активной карточки клиента — предпросмотр автопилота невозможен",
        )
    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is None or stage.organization_id != actor.organization_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Этап клиента не найден")
    organization = (
        await session.execute(select(Organization).where(Organization.id == actor.organization_id))
    ).scalar_one()
    history = await recent_history(session, actor.organization_id, contact.id)
    conversation_state = (
        NEW if not history else REPLY if history[-1].direction == "IN" else AWAITING
    )
    config = read_stage_config(stage.settings)
    org_settings = read_autopilot_settings(organization.settings)
    known = await facts.load(
        session,
        actor.organization_id,
        contact_id=contact.id,
        lead_id=lead.id,
    )

    if conversation_state == REPLY:
        return await _preview_reactive_turn(
            session=session,
            actor=actor,
            data=data,
            contact=contact,
            lead=lead,
            organization=organization,
            config=config,
            known=known,
            incoming=history[-1],
        )
    return await _preview_planned_touch(
        session=session,
        actor=actor,
        data=data,
        contact=contact,
        lead=lead,
        organization=organization,
        config=config,
        known=known,
        history=history,
        conversation_state=conversation_state,
        sender_name=org_settings.sender_name,
        business_context=org_settings.business_context,
    )


def _attachment(item: Any, reason: str | None = None) -> DraftAttachment:
    return DraftAttachment(
        id=item.asset_id if hasattr(item, "asset_id") else item.id,
        title=item.title,
        file_name=item.file_name,
        media_type=item.media_type,
        kind=item.kind,
        byte_size=item.byte_size,
        reason=reason or getattr(item, "send_conditions", None) or "Выбран автопилотом",
    )


async def _preview_planned_touch(
    *,
    session: AsyncSession,
    actor: ActorContext,
    data: DraftRequest,
    contact: Contact,
    lead: Lead,
    organization: Organization,
    config: Any,
    known: dict[tuple[str, str], Any],
    history: list[Message],
    conversation_state: str,
    sender_name: str,
    business_context: str,
) -> DraftOut:
    is_first_contact = conversation_state == NEW
    state = (
        await session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one_or_none()
    touch_number = 0 if is_first_contact else ((state.touches_sent or 0) + 1 if state else 1)
    reply = await touch_module._draft(
        config=config,
        known_facts=known,
        history=history,
        contact_name=preferred_addressee(contact),
        lead_title=lead.title,
        business_activity=touch_module._primary_business_activity(lead.notes),
        touch_number=touch_number,
        max_touches=config.touch.max_touches,
        is_first_contact=is_first_contact,
        business_context=business_context,
        sender_name=sender_name,
        timezone_name=organization.timezone,
        manager_instruction=data.instruction or "",
    )
    if not reply:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Модель не смогла подготовить сообщение автопилота",
        )

    attachments: list[DraftAttachment] = []
    if is_first_contact:
        material = await touch_module._first_contact_attachment(
            session, actor.organization_id, contact.id
        )
        if material is not None:
            attachments.append(_attachment(material, "Материал для первого касания"))

    instructions = touch_module._instructions(
        config,
        touch_number,
        config.touch.max_touches,
        is_first_contact=is_first_contact,
        business_context=business_context,
        sender_name=sender_name,
    )
    user_input = touch_module._user_input(
        known_facts=known,
        history=history,
        contact_name=preferred_addressee(contact),
        lead_title=lead.title,
        business_activity=touch_module._primary_business_activity(lead.notes),
        timezone_name=organization.timezone,
        manager_instruction=data.instruction or "",
    )
    waiting_for_reply = conversation_state == AWAITING and not data.follow_up
    return DraftOut(
        conversation_state=conversation_state,
        message=reply,
        attachments=attachments,
        reason=(
            "Предпросмотр автоматического первого касания"
            if is_first_contact
            else "Предпросмотр следующего планового касания"
        ),
        should_send=not waiting_for_reply,
        warning=(
            "Клиент ещё не ответил. Текст совпадает с плановым касанием; отправляйте "
            "его сейчас только если хотите опередить расписание."
            if waiting_for_reply
            else None
        ),
        usage=DraftUsage(
            messages_used=len(history),
            summary_used=False,
            fragments_used=0,
            attachments_offered=len(attachments),
            prompt_chars=len(instructions) + len(user_input),
        ),
    )


async def _preview_reactive_turn(
    *,
    session: AsyncSession,
    actor: ActorContext,
    data: DraftRequest,
    contact: Contact,
    lead: Lead,
    organization: Organization,
    config: Any,
    known: dict[tuple[str, str], Any],
    incoming: Message,
) -> DraftOut:
    history = await recent_history(
        session,
        actor.organization_id,
        contact.id,
        exclude=incoming.id,
    )
    fragments = await retrieval.search(
        session,
        actor.organization_id,
        incoming.body,
        contact_id=contact.id,
        limit=retrieval.MAX_FRAGMENTS,
    )
    knowledge_context = json.dumps(
        [
            {"title": item.title, "content": item.content[: retrieval.MAX_FRAGMENT_CHARS]}
            for item in fragments[: retrieval.MAX_FRAGMENTS]
        ],
        ensure_ascii=False,
    )
    material = next(
        (item for item in fragments if item.sendable and not item.already_sent),
        None,
    )
    org_settings = read_autopilot_settings(organization.settings)
    result = await llm_module.generate_turn(
        config=config,
        known_facts=known,
        history=history,
        incoming_text=incoming.body,
        contact_name=preferred_addressee(contact),
        business_context=org_settings.business_context,
        sender_name=org_settings.sender_name,
        prospect=ProspectContext(
            company_name=lead.title,
            business_activity=primary_business_activity(lead.notes),
            lead_source=lead.source or "",
        ),
        sender_previously_introduced=sender_was_introduced(history, org_settings.sender_name),
        timezone_name=organization.timezone,
        pending_question=None,
        available_material=material.title if material else None,
        knowledge_context=knowledge_context,
        manager_instruction=data.instruction or "",
    )
    if result is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Модель не смогла подготовить ответ автопилота",
        )

    resolved = await resolve_turn_reply(
        session,
        actor.organization_id,
        contact,
        config,
        result,
        material_title=material.title if material else None,
        forced_reply=llm_module.direct_reply(
            incoming.body,
            ProspectContext(
                company_name=lead.title,
                business_activity=primary_business_activity(lead.notes),
                lead_source=lead.source or "",
            ),
            sender_name=org_settings.sender_name,
        ),
    )
    trigger = resolved.trigger
    stop_conversation = resolved.stop_conversation
    message = resolved.reply_text or ""
    attach_material = resolved.attach_material

    attachments = (
        [_attachment(material)] if material is not None and attach_material and message else []
    )
    instructions = llm_module.build_instructions(
        config,
        llm_module.allowed_triggers(config),
        org_settings.business_context,
        None,
        material.title if material else None,
        knowledge_context,
        org_settings.sender_name,
        sender_was_introduced(history, org_settings.sender_name),
    )
    user_input = llm_module._user_input(
        known_facts=known,
        history=history,
        incoming_text=incoming.body,
        contact_name=preferred_addressee(contact),
        prospect=ProspectContext(
            company_name=lead.title,
            business_activity=primary_business_activity(lead.notes),
            lead_source=lead.source or "",
        ),
        timezone_name=organization.timezone,
        manager_instruction=data.instruction or "",
    )
    warning = None
    if not message:
        warning = (
            "По этому сообщению автопилот не стал бы отвечать и остановил бы диалог."
            if stop_conversation
            else "Сценарий текущего этапа требует не отвечать."
        )
    return DraftOut(
        conversation_state=REPLY,
        message=message,
        attachments=attachments,
        reason=f"Предпросмотр автоответчика; событие: {trigger}",
        should_send=bool(message),
        warning=warning,
        usage=DraftUsage(
            messages_used=len(history) + 1,
            summary_used=False,
            fragments_used=len(fragments),
            attachments_offered=1 if material else 0,
            prompt_chars=len(instructions) + len(user_input),
        ),
    )


async def _lead(
    session: AsyncSession, actor: ActorContext, data: DraftRequest, contact_id: UUID
) -> Lead | None:
    stmt = select(Lead).where(Lead.organization_id == actor.organization_id)
    stmt = (
        stmt.where(Lead.id == data.lead_id)
        if data.lead_id
        else stmt.where(Lead.contact_id == contact_id).order_by(Lead.created_at.desc())
    )
    return (await session.execute(stmt.limit(1))).scalar_one_or_none()
