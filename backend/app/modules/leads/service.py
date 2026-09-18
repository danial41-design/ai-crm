from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase

from app.core.context import ActorContext, RecordScope
from app.models import (
    Activity,
    AuditLog,
    Company,
    Contact,
    Lead,
    LeadAutopilotState,
    Message,
    Organization,
    OrganizationMembership,
    Pipeline,
    PipelineStage,
    PipelineTransition,
)
from app.modules.engine import schedule as touch_schedule
from app.modules.entities.custom_fields import validate_custom_data
from app.modules.entities.service import serialize
from app.modules.leads.schemas import (
    LeadAIControl,
    LeadClientCreate,
    LeadCreate,
    LeadMove,
    LeadUpdate,
)
from app.modules.outbox.service import emit
from app.shared.audit import add_audit
from app.shared.time import as_utc, utcnow


def lead_event_payload(lead: Lead) -> dict[str, object]:
    """The tenant-safe shape automation conditions and actions read."""
    return {
        "entity_type": "lead",
        "id": str(lead.id),
        "title": lead.title,
        "status": lead.status,
        "source": lead.source,
        "pipeline_id": str(lead.pipeline_id),
        "stage_id": str(lead.stage_id),
        "estimated_value": float(lead.estimated_value) if lead.estimated_value else None,
        "currency": lead.currency,
        "notes": lead.notes,
        "responsible_membership_id": (
            str(lead.responsible_membership_id) if lead.responsible_membership_id else None
        ),
        "custom_data": lead.custom_data or {},
        "ai_paused": lead.ai_paused,
        "version": lead.version,
    }


async def _tenant_exists(
    session: AsyncSession,
    model: type[DeclarativeBase],
    actor: ActorContext,
    entity_id: UUID | None,
    *,
    active_membership: bool = False,
) -> None:
    if entity_id is None:
        return
    predicates = [
        model.id == entity_id,  # type: ignore[attr-defined]
        model.organization_id == actor.tenant.organization_id,  # type: ignore[attr-defined]
    ]
    if active_membership:
        predicates.append(model.status == "ACTIVE")  # type: ignore[attr-defined]
    found = (
        await session.execute(select(model.id).where(*predicates))  # type: ignore[attr-defined]
    ).scalar_one_or_none()
    if not found:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid {model.__name__.lower()} reference"
        )


#: What one board request may load. The pipeline board shows every client at once
#: -- an imported book of contacts is exactly the case this exists for -- so the
#: cap has to clear a real client list, not a demo one. It is still a cap: past
#: this the answer is a filtered query, not a heavier page.
MAX_LEADS_PER_QUERY = 2000

#: What a tool answering in a chat message reads. A model summarising leads does
#: not become more useful past this, and every row costs context.
AI_LEAD_QUERY_LIMIT = 200


async def list_leads(
    session: AsyncSession,
    actor: ActorContext,
    query: str | None = None,
    limit: int = MAX_LEADS_PER_QUERY,
) -> list[Lead]:
    actor.require("leads.read")
    stmt = select(Lead).where(Lead.organization_id == actor.tenant.organization_id)
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Lead.responsible_membership_id == actor.membership_id)
    if query:
        stmt = stmt.where(
            or_(
                Lead.title.ilike(f"%{query}%"),
                Lead.source.ilike(f"%{query}%"),
                Lead.notes.ilike(f"%{query}%"),
            )
        )
    capped = max(1, min(int(limit), MAX_LEADS_PER_QUERY))
    leads = list(
        (await session.execute(stmt.order_by(Lead.created_at.desc()).limit(capped))).scalars()
    )
    if not leads:
        return []
    states = {
        state.lead_id: state
        for state in (
            await session.execute(
                select(LeadAutopilotState).where(
                    LeadAutopilotState.lead_id.in_([lead.id for lead in leads])
                )
            )
        ).scalars()
    }
    stages = {
        stage.id: stage
        for stage in (
            await session.execute(
                select(PipelineStage).where(PipelineStage.id.in_([lead.stage_id for lead in leads]))
            )
        ).scalars()
    }
    for lead in leads:
        state = states.get(lead.id)
        # Deliberately ephemeral projection fields: the high-churn schedule remains
        # in LeadAutopilotState, while the board can still render the next touch.
        lead.next_touch_at = state.next_attempt_at if state else None  # type: ignore[attr-defined]
        lead.first_touch_pending = bool(state and state.first_touch_at is None)  # type: ignore[attr-defined]
        lead.touch_status = state.touch_status if state else None  # type: ignore[attr-defined]
        lead.last_touch_at = state.last_touch_at if state else None  # type: ignore[attr-defined]
        lead.last_incoming_at = state.last_incoming_at if state else None  # type: ignore[attr-defined]
        # The ignore belongs on the assignment, not on the closing paren: mypy
        # attributes the error to the first line of the statement.
        lead.touch_reason = (  # type: ignore[attr-defined]
            touch_schedule.describe_state(state, lead, stages[lead.stage_id])["schedule_reason"]
            if state and lead.stage_id in stages
            else None
        )
    return leads


async def get_lead(
    session: AsyncSession,
    actor: ActorContext,
    lead_id: UUID,
    permission: str = "leads.read",
    *,
    for_update: bool = False,
) -> Lead:
    actor.require(permission)
    stmt = select(Lead).where(
        Lead.id == lead_id, Lead.organization_id == actor.tenant.organization_id
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Lead.responsible_membership_id == actor.membership_id)
    if for_update:
        stmt = stmt.with_for_update()
    lead = (await session.execute(stmt)).scalar_one_or_none()
    if not lead:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lead not found")
    return lead


async def _validate_stage(
    session: AsyncSession, actor: ActorContext, pipeline_id: UUID, stage_id: UUID
) -> PipelineStage:
    pipeline = (
        await session.execute(
            select(Pipeline).where(
                Pipeline.id == pipeline_id,
                Pipeline.organization_id == actor.organization_id,
                Pipeline.entity_type == "lead",
            )
        )
    ).scalar_one_or_none()
    stage = (
        await session.execute(
            select(PipelineStage).where(
                PipelineStage.id == stage_id,
                PipelineStage.organization_id == actor.organization_id,
                PipelineStage.pipeline_id == pipeline_id,
            )
        )
    ).scalar_one_or_none()
    if not pipeline or not stage:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid pipeline or stage")
    return stage


async def create_lead_in_transaction(
    session: AsyncSession, actor: ActorContext, data: LeadCreate, source: str = "USER"
) -> Lead:
    """Validate and stage a lead, audit row and outbox event without committing.

    Integration flows use this to keep contact, lead and inbound message creation in
    one transaction. HTTP and tool callers use :func:`create_lead`, which commits it.
    """
    actor.require("leads.create")
    await _validate_stage(session, actor, data.pipeline_id, data.stage_id)
    await _tenant_exists(session, Contact, actor, data.contact_id)
    await _tenant_exists(session, Company, actor, data.company_id)
    payload = data.model_dump()
    responsible_id = payload.get("responsible_membership_id")
    if actor.record_scope == RecordScope.ASSIGNED and responsible_id is None:
        responsible_id = actor.membership_id
        payload["responsible_membership_id"] = responsible_id
    if actor.record_scope == RecordScope.ASSIGNED and responsible_id != actor.membership_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Record assignment is outside scope")
    await _tenant_exists(
        session, OrganizationMembership, actor, responsible_id, active_membership=True
    )
    await validate_custom_data(session, actor.tenant, "lead", payload["custom_data"])
    lead = Lead(organization_id=actor.tenant.organization_id, **payload)
    session.add(lead)
    await session.flush()
    add_audit(
        session,
        actor,
        action="lead.create",
        entity_type="lead",
        entity_id=lead.id,
        old_values=None,
        new_values={
            **data.model_dump(mode="json"),
            "responsible_membership_id": str(responsible_id) if responsible_id else None,
        },
        reason="Created lead",
        source=source,
    )
    emit(
        session,
        actor,
        event_type="lead.created",
        aggregate_type="lead",
        aggregate_id=lead.id,
        payload=lead_event_payload(lead),
        source=source,
    )
    return lead


async def get_lead_workspace(
    session: AsyncSession, actor: ActorContext, lead_id: UUID
) -> dict[str, object]:
    """Return the operator drawer projection without exposing another tenant's rows."""
    lead = await get_lead(session, actor, lead_id)
    contact = None
    if lead.contact_id:
        contact = (
            await session.execute(
                select(Contact).where(
                    Contact.id == lead.contact_id,
                    Contact.organization_id == actor.organization_id,
                )
            )
        ).scalar_one_or_none()
    message_filters = [Message.lead_id == lead.id]
    if lead.contact_id:
        message_filters.append(Message.contact_id == lead.contact_id)
    messages = list(
        (
            await session.execute(
                select(Message)
                .where(
                    Message.organization_id == actor.organization_id,
                    or_(*message_filters),
                )
                .order_by(Message.occurred_at.desc())
                .limit(100)
            )
        ).scalars()
    )
    messages.reverse()
    activities = list(
        (
            await session.execute(
                select(Activity)
                .where(
                    Activity.organization_id == actor.organization_id,
                    Activity.entity_type == "lead",
                    Activity.entity_id == lead.id,
                )
                .order_by(Activity.occurred_at.desc())
                .limit(100)
            )
        ).scalars()
    )
    audit = list(
        (
            await session.execute(
                select(AuditLog)
                .where(
                    AuditLog.organization_id == actor.organization_id,
                    AuditLog.entity_type == "lead",
                    AuditLog.entity_id == lead.id,
                )
                .order_by(AuditLog.timestamp.desc())
                .limit(100)
            )
        ).scalars()
    )
    touch = await _touch_projection(session, lead)
    return {
        "lead": serialize(lead),
        "contact": serialize(contact) if contact else None,
        "messages": [serialize(message) for message in messages],
        "activities": [serialize(activity) for activity in activities],
        "audit": [serialize(row) for row in audit],
        "touch": touch,
    }


async def _touch_projection(session: AsyncSession, lead: Lead) -> dict[str, object]:
    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is None:
        return {"touch_status": "UNAVAILABLE"}
    state = await touch_schedule.ensure_state(session, lead, stage)
    now = utcnow()
    overdue = (
        max(0, (as_utc(now) - as_utc(state.next_attempt_at)).days) if state.next_attempt_at else 0
    )
    return {
        "first_touch_pending": state.first_touch_at is None,
        "first_touch_at": state.first_touch_at,
        "scheduled_for": state.scheduled_for,
        "next_attempt_at": state.next_attempt_at,
        "touch_status": state.touch_status,
        "schedule_source": state.schedule_source,
        "followup_plan": state.followup_plan or {},
        "touch_sequence_step": state.touch_sequence_step,
        "retry_count": state.retry_count,
        "last_touch_at": state.last_touch_at,
        "last_touch_error": state.last_touch_error,
        "attention_required": state.attention_required,
        "attention_reason": state.attention_reason,
        "overdue_days": overdue,
        **touch_schedule.describe_state(state, lead, stage),
    }


async def get_lead_touch_plan(
    session: AsyncSession, actor: ActorContext, lead_id: UUID
) -> dict[str, object]:
    lead = await get_lead(session, actor, lead_id)
    projection = await _touch_projection(session, lead)
    await session.commit()
    return projection


async def list_lead_touch_events(
    session: AsyncSession, actor: ActorContext, lead_id: UUID
) -> list[object]:
    lead = await get_lead(session, actor, lead_id)
    events = await touch_schedule.touch_timeline(session, actor.organization_id, lead.id)
    return [
        {
            "id": item.id,
            "event_type": item.event_type,
            "scheduled_for": item.scheduled_for,
            "next_attempt_at": item.next_attempt_at,
            "reason": item.reason,
            "created_at": item.created_at,
        }
        for item in events
    ]


async def set_lead_touch_schedule(
    session: AsyncSession, actor: ActorContext, lead_id: UUID, when: datetime
) -> dict[str, object]:
    lead = await get_lead(session, actor, lead_id, "leads.update", for_update=True)
    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead stage no longer exists")
    await touch_schedule.schedule_manual(session, lead, stage, when)  # type: ignore[arg-type]
    await session.commit()
    return await _touch_projection(session, lead)


async def prioritize_lead_touch(
    session: AsyncSession, actor: ActorContext, lead_id: UUID
) -> dict[str, object]:
    lead = await get_lead(session, actor, lead_id, "leads.update", for_update=True)
    stage = await session.get(PipelineStage, lead.stage_id)
    organization = await session.get(Organization, actor.organization_id)
    if stage is None or organization is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead schedule is unavailable")
    try:
        await touch_schedule.prioritize_touch(session, lead, stage, organization)
    except ValueError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    await session.commit()
    # The durable queue is already saved. Ask the worker to process the first
    # slot now, but never lose it if Redis is temporarily unavailable.
    try:
        from app.worker import run_autopilot_touch_now

        run_autopilot_touch_now.delay(str(actor.organization_id), str(lead.id))
    except Exception:  # noqa: BLE001
        pass
    return await _touch_projection(session, lead)


def _normalized_phone(value: str | None) -> str:
    return "".join(character for character in (value or "") if character.isdigit())


def _clean_lead_query(value: str) -> str:
    """Remove JSON punctuation a model may accidentally append to an entity label."""
    cleaned = value.strip()
    while cleaned and cleaned[-1] in ",;}]":
        cleaned = cleaned[:-1].rstrip()
    return cleaned


async def resolve_lead_for_touch_query(
    session: AsyncSession, actor: ActorContext, query: str
) -> Lead:
    """Resolve a human lead reference inside the actor's tenant and record scope."""
    actor.require("leads.update")
    needle = _clean_lead_query(query)
    if len(needle) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Уточните название лида")
    digits = _normalized_phone(needle)
    stmt = (
        select(Lead, Contact)
        .outerjoin(Contact, Contact.id == Lead.contact_id)
        .where(Lead.organization_id == actor.organization_id)
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Lead.responsible_membership_id == actor.membership_id)
    if digits:
        stmt = stmt.where(
            or_(Contact.phone.ilike(f"%{digits}%"), Contact.whatsapp.ilike(f"%{digits}%"))
        )
    else:
        stmt = stmt.where(
            or_(
                Lead.title.ilike(f"%{needle}%"),
                Contact.first_name.ilike(f"%{needle}%"),
                Contact.last_name.ilike(f"%{needle}%"),
                Contact.email.ilike(f"%{needle}%"),
            )
        )
    rows = list((await session.execute(stmt.limit(20))).all())
    if digits:
        exact = [
            row
            for row in rows
            if digits in {_normalized_phone(row[1].phone), _normalized_phone(row[1].whatsapp)}
        ]
        if exact:
            rows = exact
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Лид с таким контактом не найден")
    unique = {row[0].id: row[0] for row in rows}
    if len(unique) != 1:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Найдено несколько лидов. Уточните полный номер телефона или email.",
        )
    return next(iter(unique.values()))


async def prioritize_lead_touch_by_query(
    session: AsyncSession, actor: ActorContext, query: str
) -> dict[str, object]:
    lead = await resolve_lead_for_touch_query(session, actor, query)
    return await prioritize_lead_touch(session, actor, lead.id)


async def swap_lead_touch_slots_by_query(
    session: AsyncSession,
    actor: ActorContext,
    first_query: str,
    second_query: str,
) -> dict[str, object]:
    """Atomically exchange two leads' durable queue timestamps."""
    first = await resolve_lead_for_touch_query(session, actor, first_query)
    second = await resolve_lead_for_touch_query(session, actor, second_query)
    if first.id == second.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Для обмена нужны два разных лида")
    states = {
        state.lead_id: state
        for state in (
            await session.execute(
                select(LeadAutopilotState)
                .where(
                    LeadAutopilotState.organization_id == actor.organization_id,
                    LeadAutopilotState.lead_id.in_((first.id, second.id)),
                )
                .with_for_update()
            )
        ).scalars()
    }
    if first.id not in states or second.id not in states:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "У одного из лидов нет активного плана касаний",
        )
    first_state, second_state = states[first.id], states[second.id]
    if first_state.next_attempt_at is None or second_state.next_attempt_at is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "У одного из лидов не назначено следующее касание",
        )
    first_before = first_state.next_attempt_at
    second_before = second_state.next_attempt_at
    first_state.scheduled_for, second_state.scheduled_for = (
        second_state.scheduled_for,
        first_state.scheduled_for,
    )
    first_state.next_attempt_at, second_state.next_attempt_at = second_before, first_before
    touch_schedule.record_event(
        session,
        first_state,
        "queue_slot_swapped",
        reason=f"Пользователь обменял слот с лидом «{second.title}»",
    )
    touch_schedule.record_event(
        session,
        second_state,
        "queue_slot_swapped",
        reason=f"Пользователь обменял слот с лидом «{first.title}»",
    )
    await session.commit()
    return {
        "first": {
            "lead_id": str(first.id),
            "title": first.title,
            "next_attempt_at": first_state.next_attempt_at,
        },
        "second": {
            "lead_id": str(second.id),
            "title": second.title,
            "next_attempt_at": second_state.next_attempt_at,
        },
    }


async def enqueue_lead_touch(
    session: AsyncSession, actor: ActorContext, lead_id: UUID
) -> dict[str, object]:
    lead = await get_lead(session, actor, lead_id, "leads.update", for_update=True)
    stage = await session.get(PipelineStage, lead.stage_id)
    organization = await session.get(Organization, actor.organization_id)
    if stage is None or organization is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead schedule is unavailable")
    try:
        await touch_schedule.enqueue_touch(session, lead, stage, organization)
    except ValueError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    await session.commit()
    return await _touch_projection(session, lead)


async def clear_lead_attention(
    session: AsyncSession, actor: ActorContext, lead_id: UUID
) -> dict[str, object]:
    lead = await get_lead(session, actor, lead_id, "leads.update", for_update=True)
    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead stage no longer exists")
    await touch_schedule.clear_attention(session, lead, stage)
    await session.commit()
    return await _touch_projection(session, lead)


async def create_lead(
    session: AsyncSession, actor: ActorContext, data: LeadCreate, source: str = "USER"
) -> Lead:
    lead = await create_lead_in_transaction(session, actor, data, source)
    await session.commit()
    await session.refresh(lead)
    return lead


async def create_client(
    session: AsyncSession, actor: ActorContext, data: LeadClientCreate, source: str = "USER"
) -> Lead:
    """Create the contact and board card in one database transaction."""
    actor.require("contacts.create")
    if data.lead.contact_id is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "contact_id is not accepted when creating a client",
        )
    # A client filed under an organization must be filed under one of *this*
    # organization's, or the reference would leak a row across tenants.
    await _tenant_exists(session, Company, actor, data.contact.company_id)
    # `contacts` is unique on (organization, phone). Without this check the insert
    # below raises an IntegrityError that surfaces as a 500 and a stack trace; the
    # operator's actual situation — "this person is already in the base" — is worth
    # saying plainly, and the id lets the client open the existing card.
    if data.contact.phone:
        duplicate = (
            await session.execute(
                select(Contact.id).where(
                    Contact.organization_id == actor.organization_id,
                    Contact.phone == data.contact.phone,
                )
            )
        ).scalar_one_or_none()
        if duplicate:
            # A duplicate number is useful only when the operator can find the
            # existing card.  Resolve the lead inside the same tenant here;
            # returning an id from another organization would be a data leak.
            existing_lead = (
                await session.execute(
                    select(Lead.id, Lead.title)
                    .where(
                        Lead.organization_id == actor.organization_id,
                        Lead.contact_id == duplicate,
                    )
                    .order_by(Lead.created_at.desc())
                    .limit(1)
                )
            ).one_or_none()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "message": "Клиент с таким телефоном уже есть",
                    "contact_id": str(duplicate),
                    "lead_id": str(existing_lead.id) if existing_lead else None,
                    "lead_title": existing_lead.title if existing_lead else None,
                },
            )
    contact = Contact(
        organization_id=actor.organization_id,
        **data.contact.model_dump(),
        responsible_membership_id=(
            actor.membership_id if actor.record_scope == RecordScope.ASSIGNED else None
        ),
        custom_data={},
    )
    session.add(contact)
    await session.flush()
    add_audit(
        session,
        actor,
        action="contact.create",
        entity_type="contact",
        entity_id=contact.id,
        old_values=None,
        new_values=data.contact.model_dump(mode="json"),
        reason="Created with client card",
        source=source,
    )
    emit(
        session,
        actor,
        event_type="contact.created",
        aggregate_type="contact",
        aggregate_id=contact.id,
        payload={
            "entity_type": "contact",
            "id": str(contact.id),
            "first_name": contact.first_name,
            "phone": contact.phone,
            "email": contact.email,
        },
        source=source,
    )
    lead = await create_lead_in_transaction(
        session,
        actor,
        data.lead.model_copy(update={"contact_id": contact.id}),
        source,
    )
    organization = await session.get(Organization, actor.organization_id)
    stage = await session.get(PipelineStage, lead.stage_id)
    if organization is not None and stage is not None:
        state = await touch_schedule.schedule_new_first_touch(
            session,
            lead,
            stage,
            organization,
            mode=data.first_touch_mode,
        )
        lead.next_touch_at = state.next_attempt_at  # type: ignore[attr-defined]
        lead.first_touch_pending = state.first_touch_at is None  # type: ignore[attr-defined]
        lead.touch_status = state.touch_status  # type: ignore[attr-defined]
        lead.touch_reason = touch_schedule.describe_state(state, lead, stage)["schedule_reason"]  # type: ignore[attr-defined]
    await session.commit()
    await session.refresh(lead)
    if data.first_touch_mode == "now":
        # Do not make client creation fail if Redis is temporarily unavailable;
        # the durable due state above remains the fallback for the regular worker.
        try:
            from app.worker import run_autopilot_touch_now

            run_autopilot_touch_now.delay(str(actor.organization_id), str(lead.id))
        except Exception:  # noqa: BLE001 - queue fallback is already persisted
            pass
    return lead


async def get_first_touch_preview(
    session: AsyncSession, actor: ActorContext, stage_id: UUID
) -> dict[str, object]:
    """Calculate the visible queue-tail time for the add-client dialog."""
    actor.require("leads.create")
    stage = await session.get(PipelineStage, stage_id)
    if stage is None or stage.organization_id != actor.organization_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid stage")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    scheduled_for = await touch_schedule.first_touch_queue_slot(session, organization)
    return {"scheduled_for": scheduled_for}


async def update_lead(
    session: AsyncSession,
    actor: ActorContext,
    lead_id: UUID,
    data: LeadUpdate,
    source: str = "USER",
) -> Lead:
    lead = await get_lead(session, actor, lead_id, "leads.update", for_update=True)
    if lead.version != data.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead changed; refresh before updating")
    old = {k: getattr(lead, k) for k in data.model_fields_set if k != "expected_version"}
    changes = data.model_dump(exclude_unset=True, exclude={"expected_version"})
    if changes.get("title") is None and "title" in changes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Lead title cannot be null")
    if changes.get("status") is None and "status" in changes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Lead status cannot be null")
    if "responsible_membership_id" in changes:
        responsible_id = changes["responsible_membership_id"]
        if actor.record_scope == RecordScope.ASSIGNED and responsible_id != actor.membership_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Record assignment is outside scope")
        await _tenant_exists(
            session, OrganizationMembership, actor, responsible_id, active_membership=True
        )
    if "contact_id" in changes:
        await _tenant_exists(session, Contact, actor, changes["contact_id"])
    if "custom_data" in changes:
        if changes["custom_data"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "custom_data cannot be null")
        await validate_custom_data(session, actor.tenant, "lead", changes["custom_data"])
    for key, value in changes.items():
        setattr(lead, key, value)
    lead.version += 1
    add_audit(
        session,
        actor,
        action="lead.update",
        entity_type="lead",
        entity_id=lead.id,
        old_values={k: str(v) if isinstance(v, UUID) else v for k, v in old.items()},
        new_values=data.model_dump(mode="json", exclude_unset=True, exclude={"expected_version"}),
        reason="Updated lead",
        source=source,
    )
    emit(
        session,
        actor,
        event_type="lead.updated",
        aggregate_type="lead",
        aggregate_id=lead.id,
        payload={**lead_event_payload(lead), "changed_fields": sorted(changes)},
        source=source,
    )
    await session.commit()
    await session.refresh(lead)
    return lead


async def set_lead_ai_control(
    session: AsyncSession,
    actor: ActorContext,
    lead_id: UUID,
    data: LeadAIControl,
    source: str = "USER",
) -> Lead:
    """Pause or resume autonomous replies for one lead with optimistic locking."""
    lead = await get_lead(session, actor, lead_id, "leads.update", for_update=True)
    if lead.version != data.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead changed; refresh before updating")
    old_value = lead.ai_paused
    lead.ai_paused = data.paused
    stage = await session.get(PipelineStage, lead.stage_id)
    if stage is not None:
        await touch_schedule.set_paused(session, lead, stage, data.paused)
    lead.version += 1
    add_audit(
        session,
        actor,
        action="lead.ai_pause" if data.paused else "lead.ai_resume",
        entity_type="lead",
        entity_id=lead.id,
        old_values={"ai_paused": old_value},
        new_values={"ai_paused": data.paused},
        reason=data.reason,
        source=source,
    )
    emit(
        session,
        actor,
        event_type="lead.updated",
        aggregate_type="lead",
        aggregate_id=lead.id,
        payload={**lead_event_payload(lead), "changed_fields": ["ai_paused"]},
        source=source,
    )
    await session.commit()
    await session.refresh(lead)
    return lead


async def move_lead(
    session: AsyncSession, actor: ActorContext, lead_id: UUID, data: LeadMove, source: str = "USER"
) -> tuple[Lead, UUID, UUID, UUID]:
    lead = await get_lead(session, actor, lead_id, "leads.move", for_update=True)
    if data.expected_version is not None and lead.version != data.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lead changed; request a new preview")
    await _validate_stage(session, actor, data.target_pipeline_id, data.target_stage_id)
    transition = (
        await session.execute(
            select(PipelineTransition).where(
                PipelineTransition.organization_id == actor.tenant.organization_id,
                PipelineTransition.pipeline_id == lead.pipeline_id,
                PipelineTransition.source_stage_id == lead.stage_id,
                PipelineTransition.target_stage_id == data.target_stage_id,
                PipelineTransition.enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if transition is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "FSM_TRANSITION_DENIED")
    old_pipeline, old_stage = lead.pipeline_id, lead.stage_id
    lead.pipeline_id, lead.stage_id = data.target_pipeline_id, data.target_stage_id
    lead.version += 1
    audit = add_audit(
        session,
        actor,
        action="lead.move",
        entity_type="lead",
        entity_id=lead.id,
        old_values={"pipeline_id": str(old_pipeline), "stage_id": str(old_stage)},
        new_values={
            "pipeline_id": str(data.target_pipeline_id),
            "stage_id": str(data.target_stage_id),
        },
        reason=data.reason,
        source=source,
    )
    emit(
        session,
        actor,
        event_type="lead.moved",
        aggregate_type="lead",
        aggregate_id=lead.id,
        payload={
            **lead_event_payload(lead),
            "from_pipeline_id": str(old_pipeline),
            "from_stage_id": str(old_stage),
            "reason": data.reason,
        },
        source=source,
    )
    await session.commit()
    await session.refresh(lead)
    return lead, old_pipeline, old_stage, audit.id


async def delete_lead(
    session: AsyncSession,
    actor: ActorContext,
    lead_id: UUID,
    *,
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    lead = await get_lead(session, actor, lead_id, "leads.delete", for_update=True)
    add_audit(
        session,
        actor,
        action="lead.delete",
        entity_type="lead",
        entity_id=lead.id,
        old_values={
            column.name: str(getattr(lead, column.name)) for column in lead.__table__.columns
        },
        new_values=None,
        reason=reason,
        source=source,
    )
    await session.delete(lead)
    await session.commit()
    return {"id": str(lead_id), "deleted": True}


async def _bulk_leads(
    session: AsyncSession, actor: ActorContext, lead_ids: list[UUID], permission: str
) -> list[Lead]:
    actor.require(permission)
    stmt = select(Lead).where(
        Lead.organization_id == actor.organization_id,
        Lead.id.in_(lead_ids),
    )
    if actor.record_scope == RecordScope.ASSIGNED:
        stmt = stmt.where(Lead.responsible_membership_id == actor.membership_id)
    leads = list((await session.execute(stmt.with_for_update())).scalars())
    if len(leads) != len(set(lead_ids)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Bulk selection changed")
    return leads


async def bulk_move_leads(
    session: AsyncSession,
    actor: ActorContext,
    lead_ids: list[UUID],
    *,
    target_pipeline_id: UUID,
    target_stage_id: UUID,
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    leads = await _bulk_leads(session, actor, lead_ids, "leads.bulk_move")
    await _validate_stage(session, actor, target_pipeline_id, target_stage_id)
    source_stage_ids = {lead.stage_id for lead in leads}
    transitions = list(
        (
            await session.execute(
                select(PipelineTransition).where(
                    PipelineTransition.organization_id == actor.organization_id,
                    PipelineTransition.source_stage_id.in_(source_stage_ids),
                    PipelineTransition.target_stage_id == target_stage_id,
                    PipelineTransition.enabled.is_(True),
                )
            )
        ).scalars()
    )
    allowed_sources = {transition.source_stage_id for transition in transitions}
    denied = [lead.id for lead in leads if lead.stage_id not in allowed_sources]
    if denied:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"FSM_TRANSITION_DENIED for {len(denied)} leads"
        )
    for lead in leads:
        old = {"pipeline_id": str(lead.pipeline_id), "stage_id": str(lead.stage_id)}
        lead.pipeline_id = target_pipeline_id
        lead.stage_id = target_stage_id
        lead.version += 1
        add_audit(
            session,
            actor,
            action="lead.bulk_move",
            entity_type="lead",
            entity_id=lead.id,
            old_values=old,
            new_values={
                "pipeline_id": str(target_pipeline_id),
                "stage_id": str(target_stage_id),
            },
            reason=reason,
            source=source,
        )
    await session.commit()
    return {"affected_count": len(leads), "lead_ids": [str(lead.id) for lead in leads]}


async def bulk_update_leads(
    session: AsyncSession,
    actor: ActorContext,
    lead_ids: list[UUID],
    *,
    values: dict[str, object],
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    leads = await _bulk_leads(session, actor, lead_ids, "leads.bulk_update")
    allowed = {"responsible_membership_id", "source", "status"}
    if not values or set(values) - allowed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unsafe bulk fields")
    assignee = values.get("responsible_membership_id")
    assignee_id = UUID(str(assignee)) if assignee is not None else None
    if "responsible_membership_id" in values:
        if actor.record_scope == RecordScope.ASSIGNED and assignee_id != actor.membership_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Record assignment is outside scope")
        await _tenant_exists(
            session, OrganizationMembership, actor, assignee_id, active_membership=True
        )
    normalized = {**values, "responsible_membership_id": assignee_id} if assignee else values
    for lead in leads:
        old = {field: getattr(lead, field) for field in normalized}
        for field, value in normalized.items():
            setattr(lead, field, value)
        lead.version += 1
        add_audit(
            session,
            actor,
            action="lead.bulk_update",
            entity_type="lead",
            entity_id=lead.id,
            old_values={field: str(value) for field, value in old.items()},
            new_values={field: str(value) for field, value in normalized.items()},
            reason=reason,
            source=source,
        )
    await session.commit()
    return {"affected_count": len(leads), "lead_ids": [str(lead.id) for lead in leads]}


async def bulk_delete_leads(
    session: AsyncSession,
    actor: ActorContext,
    lead_ids: list[UUID],
    *,
    reason: str,
    source: str = "USER",
) -> dict[str, object]:
    """Delete one explicitly previewed selection in a single transaction."""
    leads = await _bulk_leads(session, actor, lead_ids, "leads.delete")
    for lead in leads:
        add_audit(
            session,
            actor,
            action="lead.bulk_delete",
            entity_type="lead",
            entity_id=lead.id,
            old_values={
                column.name: str(getattr(lead, column.name)) for column in lead.__table__.columns
            },
            new_values=None,
            reason=reason,
            source=source,
        )
        await session.delete(lead)
    await session.commit()
    return {"affected_count": len(leads), "lead_ids": [str(lead.id) for lead in leads]}
