"""Regression coverage for persisted rehearsal transcripts and technical errors."""

from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.context import ActorContext, RecordScope
from app.models import Base, Organization, VoiceTestCall
from app.modules.calls.router import (
    add_test_session_event,
    finish_test_session,
    get_test_session,
    list_test_sessions,
)
from app.modules.calls.schemas import FinishTestCallIn
from app.modules.calls.schemas import TestCallEventIn as CallEventIn


@pytest.fixture
async def journal():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        organization = Organization(
            name="Journal test", country="KZ", city="Astana", business_type="IT",
            timezone="Asia/Almaty", currency="KZT",
        )
        session.add(organization)
        await session.flush()
        call = VoiceTestCall(
            organization_id=organization.id, model="test-model",
            pipeline_name="Sales", stage_name="New", prompt="Test instructions",
        )
        session.add(call)
        await session.commit()
        actor = ActorContext(
            user_id=uuid4(), membership_id=uuid4(), organization_id=organization.id,
            permissions=frozenset({"leads.read"}), role_keys=frozenset(),
            record_scope=RecordScope.ALL,
        )
        yield session, actor, call
    await engine.dispose()


@pytest.mark.parametrize("text", ["", "   ", "\t\n", "\u00a0"])
def test_journal_rejects_blank_events(text):
    with pytest.raises(ValidationError):
        CallEventIn(kind="lead_transcript", text=text)


@pytest.mark.parametrize("kind", ["lead_transcript", "manager_transcript", "technical_error"])
def test_journal_preserves_event_kind_and_normalizes_text(kind):
    event = CallEventIn(kind=kind, text="  First\n  second\tthird  ")
    assert event.kind == kind
    assert event.text == "First second third"


def test_journal_rejects_unknown_event_kind_and_oversized_text():
    with pytest.raises(ValidationError):
        CallEventIn(kind="unknown", text="message")
    with pytest.raises(ValidationError):
        CallEventIn(kind="lead_transcript", text="x" * 6001)


async def test_journal_persists_both_speakers_errors_and_failure_status(journal):
    session, actor, call = journal
    expected = {
        "lead_transcript": "When can we meet?",
        "manager_transcript": "Tomorrow at three.",
        "technical_error": "Audio connection closed",
    }
    for kind, text in expected.items():
        await add_test_session_event(call.id, CallEventIn(kind=kind, text=text), actor, session)
    finished = await finish_test_session(
        call.id,
        FinishTestCallIn(status="FAILED", failure_reason="Audio connection closed"),
        actor, session,
    )
    assert finished.status == "FAILED"
    assert finished.ended_at is not None
    assert finished.event_count == 3
    # Expire cached objects so reads must load persisted database values.
    call_id = call.id
    session.expunge_all()
    detail = await get_test_session(call_id, actor, session)
    assert {event.kind: event.text for event in detail.events} == expected
    assert all(event.created_at is not None for event in detail.events)
    assert detail.failure_reason == "Audio connection closed"
    assert detail.prompt == "Test instructions"
    listing = await list_test_sessions(actor, session)
    assert len(listing) == 1
    assert listing[0].id == call_id and listing[0].event_count == 3


async def test_journal_hides_calls_from_other_organizations(journal):
    session, actor, call = journal
    foreign_actor = replace(actor, organization_id=uuid4())
    assert await list_test_sessions(foreign_actor, session) == []
    with pytest.raises(HTTPException) as error:
        await get_test_session(call.id, foreign_actor, session)
    assert error.value.status_code == 404
    with pytest.raises(HTTPException) as error:
        await add_test_session_event(
            call.id, CallEventIn(kind="technical_error", text="foreign event"),
            foreign_actor, session,
        )
    assert error.value.status_code == 404
    assert (await get_test_session(call.id, actor, session)).event_count == 0


async def test_journal_requires_permission(journal):
    session, actor, call = journal
    denied_actor = replace(actor, permissions=frozenset())
    with pytest.raises(HTTPException) as error:
        await get_test_session(call.id, denied_actor, session)
    assert error.value.status_code == 403
