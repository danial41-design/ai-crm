from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import ActorDep, SessionDep
from app.core.config import settings
from app.models import Organization, VoiceTestCall, VoiceTestCallEvent
from app.modules.calls.schemas import (
    FinishTestCallIn,
    TestCallEventIn,
    TestCallEventOut,
    TestCallLogDetailOut,
    TestCallLogOut,
    TestCallSessionOut,
    TestCallSessionRequest,
)
from app.modules.calls.service import (
    create_test_call_session,
    load_voice_test_context,
    test_call_instructions,
)
from app.shared.audit import add_audit

router = APIRouter(prefix="/calls", tags=["calls"])


def _log_out(call: VoiceTestCall, *, event_count: int = 0) -> TestCallLogOut:
    return TestCallLogOut(
        id=call.id,
        status=call.status,
        model=call.model,
        pipeline_name=call.pipeline_name,
        stage_name=call.stage_name,
        lead_name=call.lead_name,
        scenario=call.scenario,
        created_at=call.created_at,
        ended_at=call.ended_at,
        failure_reason=call.failure_reason,
        event_count=event_count,
    )


async def _tenant_call(session: SessionDep, organization_id: UUID, call_id: UUID) -> VoiceTestCall:
    call = (
        await session.execute(
            select(VoiceTestCall).where(
                VoiceTestCall.id == call_id,
                VoiceTestCall.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Тестовый звонок не найден")
    return call


@router.post("/test-session")
async def test_session_route(
    data: TestCallSessionRequest,
    actor: ActorDep,
    session: SessionDep,
) -> TestCallSessionOut:
    actor.require("leads.read")
    actor.require("pipelines.read")
    actor.require("knowledge.read")
    organization = await session.get(Organization, actor.organization_id)
    if organization is None:
        raise ValueError("organization not found")
    context = await load_voice_test_context(session, organization, scenario=data.scenario)
    prompt = test_call_instructions(
        organization,
        scenario=data.scenario,
        lead_name=data.lead_name,
        context=context,
    )
    call = VoiceTestCall(
        organization_id=organization.id,
        started_by_membership_id=actor.membership_id,
        model=settings.openai_realtime_model,
        pipeline_name=context.pipeline_name,
        stage_name=context.stage_name,
        lead_name=data.lead_name or None,
        scenario=data.scenario or None,
        prompt=prompt,
    )
    session.add(call)
    await session.flush()
    result = await create_test_call_session(
        organization,
        test_call_id=call.id,
        context=context,
        instructions=prompt,
    )
    add_audit(
        session,
        actor,
        action="calls.test_session_started",
        entity_type="organization",
        entity_id=organization.id,
        old_values=None,
        new_values={
            "model": result.model,
            "pipeline": result.pipeline_name,
            "stage": result.stage_name,
            "knowledge_fragments": result.knowledge_fragments,
        },
        reason="Started browser voice rehearsal",
    )
    await session.commit()
    return result


@router.get("/test-sessions", response_model=list[TestCallLogOut])
async def list_test_sessions(actor: ActorDep, session: SessionDep) -> list[TestCallLogOut]:
    actor.require("leads.read")
    rows = (
        await session.execute(
            select(VoiceTestCall, func.count(VoiceTestCallEvent.id))
            .outerjoin(VoiceTestCallEvent, VoiceTestCallEvent.call_id == VoiceTestCall.id)
            .where(VoiceTestCall.organization_id == actor.organization_id)
            .group_by(VoiceTestCall.id)
            .order_by(VoiceTestCall.created_at.desc())
            .limit(50)
        )
    ).all()
    return [_log_out(call, event_count=count) for call, count in rows]


@router.get("/test-sessions/{call_id}", response_model=TestCallLogDetailOut)
async def get_test_session(
    call_id: UUID, actor: ActorDep, session: SessionDep
) -> TestCallLogDetailOut:
    actor.require("leads.read")
    call = await _tenant_call(session, actor.organization_id, call_id)
    events = (
        await session.execute(
            select(VoiceTestCallEvent)
            .where(
                VoiceTestCallEvent.call_id == call.id,
                VoiceTestCallEvent.organization_id == actor.organization_id,
            )
            .order_by(VoiceTestCallEvent.created_at, VoiceTestCallEvent.id)
        )
    ).scalars().all()
    base = _log_out(call, event_count=len(events)).model_dump()
    return TestCallLogDetailOut(
        **base,
        prompt=call.prompt,
        events=[TestCallEventOut.model_validate(event, from_attributes=True) for event in events],
    )


@router.post("/test-sessions/{call_id}/events", response_model=TestCallEventOut)
async def add_test_session_event(
    call_id: UUID,
    data: TestCallEventIn,
    actor: ActorDep,
    session: SessionDep,
) -> TestCallEventOut:
    actor.require("leads.read")
    call = await _tenant_call(session, actor.organization_id, call_id)
    event = VoiceTestCallEvent(
        organization_id=actor.organization_id,
        call_id=call.id,
        kind=data.kind,
        text=data.text,
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    return TestCallEventOut.model_validate(event, from_attributes=True)


@router.post("/test-sessions/{call_id}/finish", response_model=TestCallLogOut)
async def finish_test_session(
    call_id: UUID,
    data: FinishTestCallIn,
    actor: ActorDep,
    session: SessionDep,
) -> TestCallLogOut:
    actor.require("leads.read")
    call = await _tenant_call(session, actor.organization_id, call_id)
    if call.status == "STARTED":
        call.status = data.status
        call.ended_at = datetime.now(UTC)
        call.failure_reason = data.failure_reason or None
        await session.commit()
        await session.refresh(call)
    count = await session.scalar(
        select(func.count(VoiceTestCallEvent.id)).where(
            VoiceTestCallEvent.call_id == call.id,
            VoiceTestCallEvent.organization_id == actor.organization_id,
        )
    )
    return _log_out(call, event_count=count or 0)
