"""Proactive follow-ups: the autopilot writing first after a stage's configured silence.

Unlike a turn, a touch has no inbound message to classify -- it exists only to nudge
a stalled conversation, so it skips fact extraction and trigger routing and asks the
model for exactly one thing: a short, on-strategy follow-up line. Everything that
makes a turn safe (a paused lead, a disabled stage, no known contact) applies here
identically; the extra checks are the touch budget and the quiet-hours window.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Contact,
    KnowledgeAsset,
    KnowledgeStatus,
    Lead,
    LeadAutopilotState,
    Message,
    Organization,
    PipelineStage,
)
from app.modules.ai_agent.provider import AIProviderUnavailable, structured_response
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.engine import activity, facts
from app.modules.engine.drafts import create_draft
from app.modules.engine.history import current_time_line, format_message_line, recent_history
from app.modules.integrations.service import require_waha
from app.modules.messages.schemas import MessageSend
from app.modules.messages.service import send_message
from app.modules.organizations.schemas import read_autopilot_settings
from app.modules.organizations.service import claim_send_slot, in_active_hours
from app.modules.outreach.service import already_delivered, send_client_message
from app.modules.pipelines.stage_config import StageConfig, read_stage_config
from app.shared import idempotency
from app.shared.time import as_utc, utcnow

SOURCE = "AI_AUTOPILOT"
JOB_NAME = "autopilot.touch"

#: The scan query prunes leads whose last activity is more recent than this -- the
#: cheapest possible delay any stage can configure -- so most of a tenant's open
#: leads never even reach the per-lead check below.
MIN_DELAY = timedelta(hours=1)
BATCH_LIMIT = 200
# Cap per organization within one batch so a tenant with a large backlog of untouched
# leads cannot fill the whole LIMIT and starve every other organization out of the
# scan -- a lead that skips lands back in the same sort position next run, so a
# starved organization would otherwise never get evaluated at all.
PER_ORG_BATCH_LIMIT = 50


@dataclass(frozen=True, slots=True)
class TouchOutcome:
    status: str  # "sent" | "drafted" | "skipped"
    reason: str = ""


class TouchDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1, max_length=800)


def _instructions(
    config: StageConfig,
    touch_number: int,
    max_touches: int,
    *,
    is_first_contact: bool,
    business_context: str,
) -> str:
    if is_first_contact:
        opening = (
            "You are a sales conversation assistant writing the very FIRST message "
            "to a brand-new lead. Nobody has contacted this person yet and they have "
            "not contacted the business either -- this is cold outreach, not a "
            "follow-up, so do not reference any prior conversation or imply one "
            "happened."
        )
    else:
        opening = (
            "You are a sales conversation assistant writing a follow-up after a "
            "client went quiet -- they have not replied in a while. This is a "
            f"proactive follow-up (touch {touch_number} of {max_touches} allowed at "
            "this stage), not a reply to anything they said."
        )
    context_block = (
        f"\n\nWhat this business is and what it offers (authoritative -- this is "
        f"what you are actually selling, follow it over any generic assumption "
        f"about the industry): {business_context}"
        if business_context.strip()
        else ""
    )
    return (
        f"{opening}{context_block}\n\n"
        "You have no personal sender name and represent no named company in the "
        "message itself -- never write a placeholder like '[Ваше Имя]' or "
        "'[Your Name]' and never invent one, and never introduce yourself or name "
        "the business, even if a name appears in the context above. Write like a "
        "person continuing a natural conversation, not a company announcement.\n\n"
        f"Stage goal: {config.goal}\n"
        f"Strategy: {'; '.join(config.strategy_steps) or '(none configured)'}\n\n"
        "Write the way a real person types a WhatsApp message, not the way a company "
        "writes an ad. Concretely: 1-3 short sentences, one idea each; no bullet "
        "lists, no multi-paragraph pitch, no marketing adjectives ('уникальный', "
        "'выгодное предложение', 'современный ремонт' and the like), no listing "
        "every feature at once -- mention at most the one or two details most "
        "likely to make this specific person reply. End with one simple, casual "
        "question, not a call-to-action line. If it reads like something you'd "
        "post as a flyer rather than type to one person, rewrite it shorter. Do "
        "not invent facts, prices or promises the conversation has not established. "
        "Never use the word 'привет' or 'hi' anywhere in the message, opening or "
        "not -- use the client's name, or a more neutral opener, instead."
    )


def _user_input(
    *,
    known_facts: dict[tuple[str, str], Any],
    history: list[Message],
    contact_name: str,
    timezone_name: str,
) -> str:
    lines = [
        current_time_line(timezone_name),
        f"Client name on file: {contact_name}",
        "Known facts:",
    ]
    if known_facts:
        lines.extend(
            f"- {scope}:{key} = {row.value!r}" for (scope, key), row in known_facts.items()
        )
    else:
        lines.append("(none yet)")
    lines.append(
        "\nRecent conversation, oldest first, each line timestamped -- use the "
        "timestamps and the current time above to judge how much time has "
        "actually passed since the last message:"
    )
    for message in history:
        lines.append(format_message_line(message, timezone_name))
    return "\n".join(lines)


async def _draft(
    *,
    config: StageConfig,
    known_facts: dict[tuple[str, str], Any],
    history: list[Message],
    contact_name: str,
    touch_number: int,
    max_touches: int,
    is_first_contact: bool,
    business_context: str,
    timezone_name: str,
) -> str | None:
    try:
        raw = await structured_response(
            instructions=_instructions(
                config,
                touch_number,
                max_touches,
                is_first_contact=is_first_contact,
                business_context=business_context,
            ),
            user_input=_user_input(
                known_facts=known_facts,
                history=history,
                contact_name=contact_name,
                timezone_name=timezone_name,
            ),
            name="autopilot_touch",
            schema=TouchDraft.model_json_schema(),
        )
    except AIProviderUnavailable:
        return None
    try:
        return TouchDraft.model_validate(raw).reply.strip() or None
    except ValidationError:
        return None


def in_quiet_hours(quiet_hours: tuple[int, int] | None, timezone_name: str) -> bool:
    if quiet_hours is None:
        return False
    try:
        local_hour = utcnow().astimezone(ZoneInfo(timezone_name)).hour
    except ZoneInfoNotFoundError:
        # A malformed tenant timezone must not block every follow-up forever;
        # treat it the same as "no quiet hours configured".
        return False
    start, end = quiet_hours
    if start < end:
        return start <= local_hour < end
    return local_hour >= start or local_hour < end


async def _last_activity(
    session: AsyncSession, organization_id: UUID, contact_id: UUID
) -> Any:
    return (
        await session.execute(
            select(func.max(Message.occurred_at)).where(
                Message.organization_id == organization_id, Message.contact_id == contact_id
            )
        )
    ).scalar_one_or_none()


async def _first_contact_attachment(
    session: AsyncSession, organization_id: UUID, contact_id: UUID
) -> KnowledgeAsset | None:
    """The one material, if any, the autopilot attaches to its own cold first message.

    Distinct from the manual draft dialog's relevance-based pick (retrieval.py): there
    is no client message yet to match against, so this is an explicit opt-in per file
    instead. Already-delivered is re-checked here for the same reason
    ``outreach.service`` re-checks it at send time -- a setting flipped between scans
    must not resurrect a file this contact already received.
    """
    candidates = list(
        (
            await session.execute(
                select(KnowledgeAsset).where(
                    KnowledgeAsset.organization_id == organization_id,
                    KnowledgeAsset.sendable.is_(True),
                    KnowledgeAsset.auto_attach_first_contact.is_(True),
                    KnowledgeAsset.status == KnowledgeStatus.READY,
                )
            )
        )
        .scalars()
        .all()
    )
    if not candidates:
        return None
    delivered = await already_delivered(session, organization_id, contact_id)
    for asset in sorted(candidates, key=lambda a: a.created_at):
        if asset.id not in delivered:
            return asset
    return None


async def run_touch(session: AsyncSession, organization_id: UUID, lead_id: UUID) -> TouchOutcome:
    lead = await session.get(Lead, lead_id)
    if lead is None or lead.organization_id != organization_id:
        return TouchOutcome("skipped", "lead not found")
    if lead.ai_paused or lead.status != "OPEN" or lead.contact_id is None:
        return TouchOutcome("skipped", "not eligible")

    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is None:
        return TouchOutcome("skipped", "stage not found")
    config = read_stage_config(stage.settings)
    if not (config.ai_enabled and config.touch.enabled):
        return TouchOutcome("skipped", "touch disabled")

    organization = await session.get(Organization, organization_id)
    if organization is None:
        return TouchOutcome("skipped", "organization not found")
    org_settings = read_autopilot_settings(organization.settings)
    if not org_settings.ai_enabled:
        return TouchOutcome("skipped", "autopilot disabled for organization")
    if not in_active_hours(org_settings.active_hours, organization.timezone):
        return TouchOutcome("skipped", "outside organization active hours")

    state = (
        await session.execute(
            select(LeadAutopilotState).where(LeadAutopilotState.lead_id == lead.id)
        )
    ).scalar_one_or_none()
    last_activity = await _last_activity(session, organization_id, lead.contact_id)
    no_progress = state is None or state.stage_id != lead.stage_id
    if no_progress and last_activity is not None:
        # Progress exists from an earlier stage, or history the state row does not
        # yet reflect; a touch nudges a conversation that stalled at *this* stage,
        # not one it inherited sight-unseen.
        return TouchOutcome("skipped", "no progress recorded for this stage")

    # First contact is defined by there being no real anchor to measure silence
    # from -- not merely by whether a state row exists. A state row with no
    # last_touch_at and no message history is not "progress", whatever created
    # it (a stage change, an interrupted earlier attempt): there is still
    # nothing to follow up on, so this is still the client's first message.
    anchor_candidates = [
        as_utc(value)
        for value in (last_activity, None if no_progress else state.last_touch_at)  # type: ignore[union-attr]
        if value is not None
    ]
    is_first_contact = not anchor_candidates

    if not is_first_contact:
        assert state is not None  # narrowed by `no_progress` and the check above
        if state.touches_sent >= config.touch.max_touches:
            return TouchOutcome("skipped", "max touches reached")
        # Silence is measured from whichever is more recent: the last message
        # either side sent, or the autopilot's own previous touch -- so an
        # unanswered touch waits a full delay before the next one, rather than
        # firing again right away.
        anchor = max(anchor_candidates)
        if utcnow() - anchor < timedelta(hours=config.touch.delay_hours):
            return TouchOutcome("skipped", "not due yet")

    if in_quiet_hours(config.touch.quiet_hours, organization.timezone):
        return TouchOutcome("skipped", "quiet hours")
    if not await claim_send_slot(session, organization):
        return TouchOutcome("skipped", "organization send pause not elapsed")
    await session.commit()

    if state is None:
        state = LeadAutopilotState(
            organization_id=organization_id,
            lead_id=lead.id,
            stage_id=lead.stage_id,
            asked_question_keys=[],
            touches_sent=0,
        )
        session.add(state)
        await session.flush()
    elif state.stage_id != lead.stage_id:
        state.stage_id = lead.stage_id
        state.asked_question_keys = []
        state.touches_sent = 0

    # The first message is cold outreach, not a reminder: it does not count
    # against the stage's reminder budget, which is what `max_touches` governs.
    touch_number = 0 if is_first_contact else state.touches_sent + 1
    idempotency_key = (
        f"initial_contact:{lead.id}" if is_first_contact else f"touch:{lead.id}:{touch_number}"
    )
    claim = await idempotency.claim(session, organization_id, idempotency_key, JOB_NAME)
    if not claim.acquired or claim.entry is None:
        return TouchOutcome("skipped", "already claimed")
    # Held separately: a rollback below expires the instance, and reading an
    # expired attribute outside the greenlet context raises instead of loading.
    claim_id = claim.entry.id
    state_id = state.id

    try:
        integration, _waha_config, _api_key = await require_waha(session, organization_id)
        membership_id = (integration.config or {}).get("connected_by_membership_id")
        actor = await resolve_principal(
            session, organization_id, UUID(str(membership_id)) if membership_id else None
        )
        contact = await session.get(Contact, lead.contact_id)
        if contact is None:
            raise RuntimeError("contact not found")
        known = await facts.load(
            session, organization_id, contact_id=lead.contact_id, lead_id=lead.id
        )
        history = await recent_history(session, organization_id, contact.id)
        instructions_text = _instructions(
            config,
            touch_number,
            config.touch.max_touches,
            is_first_contact=is_first_contact,
            business_context=org_settings.business_context,
        )
        reply = await _draft(
            config=config,
            known_facts=known,
            history=history,
            contact_name=contact.first_name,
            touch_number=touch_number,
            max_touches=config.touch.max_touches,
            is_first_contact=is_first_contact,
            business_context=org_settings.business_context,
            timezone_name=organization.timezone,
        )
        if not reply:
            raise RuntimeError("no AI provider configured")
        attachment = (
            await _first_contact_attachment(session, organization_id, contact.id)
            if is_first_contact
            else None
        )
        conditions = (
            ["Первое сообщение — лид ранее не отвечал и с ним не контактировали"]
            if is_first_contact
            else [
                f"Напоминание {touch_number} из {config.touch.max_touches} — "
                f"прошло {config.touch.delay_hours}ч с последнего касания без ответа"
            ]
        )
        if attachment is not None:
            conditions.append(f"Прикреплён файл «{attachment.title}»")
        conditions.append(
            "Режим: только черновик, ждёт подтверждения"
            if org_settings.drafts_only
            else "Режим: отправлено клиенту напрямую"
        )
        if org_settings.drafts_only:
            await create_draft(
                session,
                organization_id,
                lead_id=lead.id,
                contact_id=contact.id,
                body=reply[:4000],
                kind="first_contact" if is_first_contact else "reminder",
                attachment_asset_id=attachment.id if attachment else None,
            )
        elif attachment is not None:
            await send_client_message(
                session,
                actor,
                contact_id=contact.id,
                body=reply[:4000],
                attachment_ids=[attachment.id],
                source=SOURCE,
            )
        else:
            await send_message(
                session, actor, MessageSend(contact_id=contact.id, body=reply[:4000]), source=SOURCE
            )
    except (HTTPException, PrincipalUnavailable, RuntimeError) as exc:
        # Left FAILED, not stuck RUNNING: a transient cause (no channel connected,
        # no AI provider yet) is retried on a later poll rather than blocked forever.
        await session.rollback()
        await idempotency.fail(session, claim_id, str(exc))
        return TouchOutcome("skipped", str(exc))

    # Refetch: send_message may have expired the session's view of these rows.
    state = await session.get(LeadAutopilotState, state_id)
    if state is not None:
        # The first message establishes the anchor the *next* (real) reminder
        # counts its delay from; it is not itself one of the budgeted reminders.
        if not is_first_contact:
            state.touches_sent = touch_number
        state.last_touch_at = utcnow()
    outcome_status = "drafted" if org_settings.drafts_only else "sent"
    activity.record(
        session,
        actor,
        action="engine.touch",
        lead_id=lead.id,
        phone=contact.phone,
        stage=stage.name,
        goal=config.goal,
        strategy=list(config.strategy_steps),
        conditions=conditions,
        instructions=instructions_text,
        reply=reply,
        outcome=outcome_status,
        source=SOURCE,
    )
    await idempotency.succeed(session, claim.entry, {"status": outcome_status})
    return TouchOutcome(outcome_status)


async def scan_due(session: AsyncSession, limit: int = BATCH_LIMIT) -> dict[str, int]:
    """Find leads that may be due for a follow-up -- or a first contact -- and
    attempt one each.

    Cheap SQL prefilter narrows the candidate set; ``run_touch`` makes the exact,
    per-stage decision and is safe to call on a lead that turns out not to be due.
    The join is LEFT, not inner: a lead whose contact has never exchanged a single
    message has no row in ``last_message`` at all, and that absence is exactly
    what marks it as eligible for a first contact rather than a reminder.

    The anchor is ``coalesce(last message, the state row's own last_touch_at)``, not
    the message alone -- in drafts-only mode a "first contact" only ever produces an
    ``AutopilotDraft``, never a real ``Message``, so a message-only anchor left every
    drafted lead permanently tied for first priority forever. With a per-organization
    cap on this query (``PER_ORG_BATCH_LIMIT``) that meant the same handful of leads
    filled the whole ranked window scan after scan, and the rest of a large backlog
    was never reached at all -- not merely delayed. Folding in the state row lets a
    drafted lead's own timestamp age it out of first place, the same anchor
    ``run_touch`` already uses per-lead below.
    """
    last_message = (
        select(Message.contact_id, func.max(Message.occurred_at).label("last_at"))
        .group_by(Message.contact_id)
        .subquery()
    )
    anchor = func.coalesce(last_message.c.last_at, LeadAutopilotState.last_touch_at)
    due_order = (anchor.is_not(None), anchor)
    ranked = (
        select(
            Lead.id,
            Lead.organization_id,
            func.row_number()
            .over(partition_by=Lead.organization_id, order_by=due_order)
            .label("rn"),
        )
        .outerjoin(last_message, last_message.c.contact_id == Lead.contact_id)
        .outerjoin(LeadAutopilotState, LeadAutopilotState.lead_id == Lead.id)
        .where(
            Lead.status == "OPEN",
            Lead.ai_paused.is_(False),
            Lead.contact_id.is_not(None),
            (anchor.is_(None)) | (anchor <= utcnow() - MIN_DELAY),
        )
        .subquery()
    )
    stmt = (
        select(ranked.c.id, ranked.c.organization_id)
        .where(ranked.c.rn <= PER_ORG_BATCH_LIMIT)
        .order_by(ranked.c.rn, ranked.c.id)
        .limit(limit)
    )
    candidates = (await session.execute(stmt)).all()

    sent = 0
    drafted = 0
    skipped = 0
    failed = 0
    for lead_id, organization_id in candidates:
        try:
            outcome = await run_touch(session, organization_id, lead_id)
        except Exception:  # noqa: BLE001 - one bad lead must not stop the batch
            await session.rollback()
            failed += 1
            continue
        if outcome.status == "sent":
            sent += 1
        elif outcome.status == "drafted":
            drafted += 1
        else:
            skipped += 1
    return {"sent": sent, "drafted": drafted, "skipped": skipped, "failed": failed}
