"""One autopilot turn: an inbound message in, at most one outbound reply out.

Mirrors the shape the rest of this codebase already uses for background work
(``automations.service.run_execution``): each side effect is its own domain-service
call that commits on its own, so a failure part-way is reported honestly through the
returned :class:`TurnOutcome` rather than silently retried into duplicates. The
outer relay retries the whole turn on failure -- see ``engine.relay`` -- which is
safe because every step here is itself idempotent or checked before it acts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import Contact, Lead, LeadAutopilotState, Message, Organization, PipelineStage
from app.modules.ai_agent.message_gate import is_low_value_inbound
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.engine import activity, facts
from app.modules.engine import schedule as touch_schedule
from app.modules.engine.guardrails import preferred_addressee
from app.modules.engine.history import recent_history
from app.modules.engine.llm import allowed_triggers, build_instructions, generate_turn
from app.modules.engine.prospect import (
    ProspectContext,
    direct_reply,
    primary_business_activity,
    sender_was_introduced,
)
from app.modules.engine.schemas import TurnResult
from app.modules.engine.templates import render_template
from app.modules.integrations.service import require_messaging_integration
from app.modules.knowledge.retrieval import MAX_FRAGMENT_CHARS, MAX_FRAGMENTS
from app.modules.knowledge.retrieval import search as search_materials
from app.modules.leads.schemas import LeadMove
from app.modules.leads.service import move_lead
from app.modules.messages.schemas import DIRECTION_IN, MessageSend
from app.modules.messages.service import send_message
from app.modules.organizations.schemas import read_autopilot_settings, read_workspace_profile
from app.modules.outreach.service import send_client_message
from app.modules.pipelines.stage_config import SAFETY_TRIGGERS, FactScope, read_stage_config
from app.shared.audit import add_audit
from app.shared.time import utcnow

SOURCE = "AI_AUTOPILOT"


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    status: str  # "handled" | "skipped"
    reason: str = ""
    trigger: str = ""
    reply_sent: bool = False
    stage_moved: bool = False


@dataclass(frozen=True, slots=True)
class ResolvedTurnReply:
    trigger: str
    rule: Any
    stop_conversation: bool
    reply_text: str | None
    attach_material: bool
    conditions: list[str]


async def _load_or_reset_state(
    session: AsyncSession, organization_id: UUID, lead: Lead
) -> LeadAutopilotState:
    state = (
        await session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one_or_none()
    if state is None:
        state = LeadAutopilotState(
            organization_id=organization_id,
            lead_id=lead.id,
            stage_id=lead.stage_id,
            # Set here rather than left to the columns' `default=`: those are applied
            # by the INSERT, and this session does not autoflush (see
            # app.core.database.SessionLocal), so the caller would otherwise read
            # None off a pending row on the first turn of every lead.
            asked_question_keys=[],
            touches_sent=0,
        )
        session.add(state)
    elif state.stage_id != lead.stage_id:
        # A new stage is a new conversation goal: nothing already asked here
        # carries over, and the follow-up counter starts fresh.
        state.stage_id = lead.stage_id
        state.asked_question_keys = []
        state.touches_sent = 0
    return state


async def _next_stage(
    session: AsyncSession, organization_id: UUID, current: PipelineStage, target_name: str | None
) -> PipelineStage | None:
    stmt = select(PipelineStage).where(
        PipelineStage.organization_id == organization_id,
        PipelineStage.pipeline_id == current.pipeline_id,
    )
    if target_name:
        candidates = list((await session.execute(stmt)).scalars())
        return next(
            (s for s in candidates if s.name.strip().casefold() == target_name.strip().casefold()),
            None,
        )
    candidates = sorted((await session.execute(stmt)).scalars(), key=lambda stage: stage.position)
    return next((s for s in candidates if s.position > current.position), None)


async def resolve_turn_reply(
    session: AsyncSession,
    organization_id: UUID,
    contact: Contact,
    config: Any,
    llm_result: TurnResult,
    *,
    material_title: str | None = None,
    forced_reply: str | None = None,
) -> ResolvedTurnReply:
    """Resolve a classified model result through the stage's real scenario rules.

    Both live execution and the manager preview call this function. Keeping this
    decision pure apart from template lookup prevents a preview from silently using
    different stop, template, or attachment behavior than the autopilot.
    """
    trigger = llm_result.trigger
    rule = config.scenario_for(trigger)
    stop_conversation = trigger in SAFETY_TRIGGERS or (
        rule is not None and rule.action.value in {"stop", "reply_stop", "handoff"}
    )
    conditions = [f"Классификация входящего сообщения: «{trigger}»"]
    if rule is not None and rule.event_description:
        conditions.append(f"Событие клиента: {rule.event_description}")

    reply_text: str | None = forced_reply
    attach_material = False
    if stop_conversation:
        conditions.append("Сработал защитный триггер — диалог остановлен, ИИ поставлен на паузу")
        if rule is not None and rule.action.value == "reply_stop":
            reply_text = (rule.instruction or llm_result.reply or "").strip() or None
    elif forced_reply is not None:
        conditions.append("Ответ сформирован из подтверждённых данных карточки, без ИИ")
    elif rule is not None and rule.action.value == "silent":
        conditions.append(f"Правило сценария для «{trigger}»: промолчать")
    elif rule is not None and rule.action.value == "send_template":
        conditions.append(f"Правило сценария для «{trigger}»: отправить шаблон")
        reply_text = await render_template(session, organization_id, rule.template, contact)
    elif rule is None or rule.sends_message:
        conditions.append(
            f"Правило сценария для «{trigger}»: свободный ответ ИИ"
            if rule is not None
            else f"Нет правила для «{trigger}» — свободный ответ ИИ по стратегии этапа"
        )
        reply_text = (llm_result.reply or "").strip() or None
        attach_material = True

    if material_title and attach_material:
        conditions.append(f"Найден и приложен материал «{material_title}» по запросу клиента")
    return ResolvedTurnReply(
        trigger=trigger,
        rule=rule,
        stop_conversation=stop_conversation,
        reply_text=reply_text,
        attach_material=attach_material,
        conditions=conditions,
    )


async def run_turn(
    session: AsyncSession, organization_id: UUID, lead_id: UUID, source_message_id: UUID
) -> TurnOutcome:
    lead = await session.get(Lead, lead_id)
    if lead is None or lead.organization_id != organization_id:
        return TurnOutcome("skipped", "lead not found")
    if lead.ai_paused:
        return TurnOutcome("skipped", "lead is paused")
    if lead.status != "OPEN":
        return TurnOutcome("skipped", "lead is not open")
    if lead.contact_id is None:
        return TurnOutcome("skipped", "lead has no contact to reply to")

    incoming = await session.get(Message, source_message_id)
    if incoming is None or incoming.direction != DIRECTION_IN:
        return TurnOutcome("skipped", "source message is missing or not inbound")
    low_value = is_low_value_inbound(incoming.body)

    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is None:
        return TurnOutcome("skipped", "stage not found")
    config = read_stage_config(stage.settings)
    if not config.ai_enabled:
        # Reactive replies may be off while planned touches remain on. An inbound
        # message must still cancel/restart the pending touch chain in that case.
        if config.touch.enabled:
            await touch_schedule.schedule_after_inbound(
                session, lead, stage, incoming.occurred_at or utcnow()
            )
            await session.commit()
        return TurnOutcome("skipped", "stage auto replies are disabled")

    organization = await session.get(Organization, organization_id)
    if organization is None:
        return TurnOutcome("skipped", "autopilot disabled for organization")
    if read_workspace_profile(organization.settings) == "ALFA":
        return TurnOutcome("skipped", "autopilot unavailable for AlfaCRM workspace")
    org_settings = read_autopilot_settings(organization.settings)
    if not org_settings.ai_enabled:
        # The org-wide switch is a hard kill for every autonomous action, reactive
        # replies included -- flipping it off must not leave clients mid-conversation
        # getting answers a stage's own toggle alone would still allow.
        return TurnOutcome("skipped", "autopilot disabled for organization")

    try:
        integration = await require_messaging_integration(
            session, organization_id, incoming.channel
        )
    except HTTPException:
        return TurnOutcome("skipped", f"no {incoming.channel} channel connected")
    membership_id = (integration.config or {}).get("connected_by_membership_id")
    try:
        actor: ActorContext = await resolve_principal(
            session, organization_id, UUID(str(membership_id)) if membership_id else None
        )
    except PrincipalUnavailable as exc:
        return TurnOutcome("skipped", f"principal unavailable: {exc}")

    contact = await session.get(Contact, lead.contact_id)
    if contact is None:
        return TurnOutcome("skipped", "contact not found")

    acknowledgement_rule = config.scenario_for("acknowledgement")
    has_described_events = any(rule.event_description for rule in config.scenarios)
    if low_value and acknowledgement_rule is None and not has_described_events:
        await touch_schedule.schedule_after_inbound(
            session, lead, stage, incoming.occurred_at or utcnow()
        )
        await session.commit()
        return TurnOutcome("skipped", "low-value inbound message")

    state = await touch_schedule.schedule_after_inbound(
        session, lead, stage, incoming.occurred_at or utcnow()
    )
    await session.commit()
    known = await facts.load(session, organization_id, contact_id=lead.contact_id, lead_id=lead.id)
    history = await recent_history(session, organization_id, contact.id, exclude=source_message_id)
    prospect = ProspectContext(
        company_name=lead.title,
        business_activity=primary_business_activity(lead.notes),
        lead_source=lead.source or "",
    )
    factual_reply = direct_reply(incoming.body, prospect, sender_name=org_settings.sender_name)
    sender_previously_introduced = sender_was_introduced(history, org_settings.sender_name)

    # Determined from facts known *before* this message, so the prompt can ask the
    # model to weave the question in naturally alongside answering whatever the
    # client actually wrote -- rather than the old behaviour of silently discarding
    # the model's reply and substituting the static question text outright.
    # Decided before the model runs, from the client's own words, so the prompt can
    # tell it definitively whether a file will actually go out -- otherwise the
    # model has no way to know and can promise a video "again" that never attaches,
    # since nothing here ever acted on the mere trigger classification.
    material_matches = await search_materials(
        session, organization_id, incoming.body, contact_id=contact.id, limit=MAX_FRAGMENTS
    )
    knowledge_context = json.dumps(
        [
            {"title": item.title, "content": item.content[:MAX_FRAGMENT_CHARS]}
            for item in material_matches[:MAX_FRAGMENTS]
        ],
        ensure_ascii=False,
    )
    material = next(
        (item for item in material_matches if item.sendable and not item.already_sent), None
    )
    instructions_text = build_instructions(
        config,
        allowed_triggers(config),
        org_settings.business_context,
        None,
        material.title if material else None,
        knowledge_context,
        org_settings.sender_name,
        sender_previously_introduced,
    )
    skip_llm = (
        low_value
        and not has_described_events
        and (
            acknowledgement_rule is None or acknowledgement_rule.action.value in {"silent", "stop"}
        )
    )
    llm_result = (
        TurnResult(trigger="acknowledgement")
        if skip_llm
        else await generate_turn(
            config=config,
            known_facts=known,
            history=history,
            incoming_text=incoming.body,
            contact_name=preferred_addressee(contact),
            business_context=org_settings.business_context,
            sender_name=org_settings.sender_name,
            prospect=prospect,
            sender_previously_introduced=sender_previously_introduced,
            timezone_name=organization.timezone,
            pending_question=None,
            available_material=material.title if material else None,
            knowledge_context=knowledge_context,
        )
    )
    if llm_result is None:
        state.last_touch_error = "Не удалось получить ответ ИИ; проверьте подключение модели"
        await session.commit()  # persist the state reset/creation even without a reply
        return TurnOutcome("skipped", "no AI provider configured")

    for extracted in llm_result.facts:
        await facts.upsert(
            session,
            organization_id,
            contact_id=lead.contact_id,
            lead_id=lead.id,
            fact=facts.LearnedFact(
                scope=FactScope(extracted.scope),
                key=extracted.key,
                value=extracted.value,
                confidence=extracted.confidence,
                source=extracted.source,
            ),
        )
    if llm_result.facts:
        known = await facts.load(
            session, organization_id, contact_id=lead.contact_id, lead_id=lead.id
        )

    resolved = await resolve_turn_reply(
        session,
        organization_id,
        contact,
        config,
        llm_result,
        material_title=material.title if material else None,
        forced_reply=factual_reply,
    )
    trigger = resolved.trigger
    rule = resolved.rule
    stop_conversation = resolved.stop_conversation
    reply_text = resolved.reply_text
    attach_material = resolved.attach_material
    conditions = resolved.conditions

    reply_sent = False
    if (
        reply_text
        and material is not None
        and attach_material
        and incoming.channel == "whatsapp"
    ):
        await send_client_message(
            session,
            actor,
            contact_id=contact.id,
            body=reply_text[:4000],
            attachment_ids=[material.asset_id],
            source=SOURCE,
        )
        reply_sent = True
    elif reply_text:
        await send_message(
            session,
            actor,
            MessageSend(
                contact_id=contact.id,
                body=reply_text[:4000],
                channel=incoming.channel,
            ),
            source=SOURCE,
        )
        reply_sent = True

    state = await touch_schedule.schedule_after_inbound(
        session, lead, stage, incoming.occurred_at or utcnow()
    )
    if reply_sent:
        state.first_touch_at = state.first_touch_at or utcnow()
        state.last_touch_at = utcnow()

    if stop_conversation:
        # Refetch: send_message may have expired the session's view of the lead.
        lead = await session.get(Lead, lead_id)
        if lead is not None and not lead.ai_paused:
            lead.ai_paused = True
            current_stage = await session.get(PipelineStage, lead.stage_id)
            if current_stage is not None:
                await touch_schedule.set_paused(session, lead, current_stage, True)
            add_audit(
                session,
                actor,
                action="lead.ai_pause",
                entity_type="lead",
                entity_id=lead.id,
                old_values={"ai_paused": False},
                new_values={"ai_paused": True},
                reason=f"Autopilot safety stop: {trigger}",
                source=SOURCE,
            )
            await session.commit()

    stage_moved = False
    if stop_conversation and rule is not None and rule.action.value == "handoff":
        state.attention_required = True
        state.attention_reason = "Сценарий передал разговор менеджеру"
    next_action = rule.next_action if rule else "stage_interval"
    schedule_stage = stage
    transition_error = None
    if not stop_conversation and rule is not None and rule.target_stage:
        target = await _next_stage(session, organization_id, stage, rule.target_stage)
        if target is not None and target.id != stage.id:
            try:
                await move_lead(
                    session,
                    actor,
                    lead_id,
                    LeadMove(
                        target_pipeline_id=stage.pipeline_id,
                        target_stage_id=target.id,
                        reason=f"Сценарий {trigger}: переход на {target.name}",
                    ),
                    source=SOURCE,
                )
                stage_moved = True
                schedule_stage = target
                conditions.append(f"Сценарий перевёл лида в «{target.name}»")
            except HTTPException:
                conditions.append("Переход отклонён правилами воронки; лид остался на этапе")
                transition_error = "Переход отклонён; ожидание ответа и касания сохранены"
        else:
            conditions.append("Целевой этап не найден; переход не выполнен")
            transition_error = "Целевой этап не найден; ожидание ответа и касания сохранены"
    if not stop_conversation:
        next_time = touch_schedule.validated_client_time(llm_result.followup_at)
        state = await touch_schedule.apply_scenario_plan(
            session,
            lead,
            schedule_stage,
            org_settings,
            next_action,
            at=utcnow() if reply_sent else incoming.occurred_at or utcnow(),
            client_time=next_time,
            after_wait_action=rule.after_wait_action if rule else "stage_interval",
        )
        if transition_error:
            state.followup_plan = {
                **(state.followup_plan or {}),
                "transition_error": transition_error,
            }
        conditions.append(f"Действие ИИ дальше: {next_action}")

    activity.record(
        session,
        actor,
        action="engine.turn",
        lead_id=lead_id,
        phone=contact.phone,
        stage=stage.name,
        goal=config.goal,
        strategy=[],
        conditions=conditions,
        instructions=instructions_text,
        reply=reply_text,
        outcome="handled" if reply_sent else "no reply",
        source=SOURCE,
    )
    state.last_incoming_at = incoming.occurred_at or utcnow()
    session.add(state)
    await session.commit()
    return TurnOutcome("handled", trigger=trigger, reply_sent=reply_sent, stage_moved=stage_moved)
