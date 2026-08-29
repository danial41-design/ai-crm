"""The autopilot draft queue: create, list, send verbatim, reject -- and the state
transitions that must not be possible (resolving an already-resolved draft)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.context import ActorContext, RecordScope
from app.modules.engine.drafts import create_draft, list_pending_drafts, reject_draft, send_draft
from app.modules.pipelines.stage_config import StageConfig
from tests.test_engine import Fixture, stub_send


@pytest.fixture
async def fixture():
    created = await Fixture().setup()
    try:
        yield created
    finally:
        await created.close()


async def _seed_draft(fixture: Fixture, body: str = "Здравствуйте!") -> tuple:
    pipeline, stage1, _stage2 = await fixture.add_pipeline(StageConfig.disabled())
    contact, lead = await fixture.add_lead(pipeline, stage1)
    draft = await create_draft(
        fixture.session,
        fixture.organization.id,
        lead_id=lead.id,
        contact_id=contact.id,
        body=body,
        kind="first_contact",
    )
    await fixture.session.commit()
    return contact, lead, draft


def _stranger(organization_id) -> ActorContext:
    """Permitted to send messages -- just not in this organization. Proves the
    query itself is tenant-scoped, not only gated by the permission check."""
    return ActorContext(
        user_id=uuid4(),
        membership_id=uuid4(),
        organization_id=organization_id,
        permissions=frozenset({"messages.send"}),
        role_keys=frozenset(),
        record_scope=RecordScope.ALL,
    )


async def test_list_pending_drafts_includes_contact_and_lead_context(fixture: Fixture) -> None:
    contact, lead, draft = await _seed_draft(fixture, "Добрый день!")

    listed = await list_pending_drafts(fixture.session, fixture.actor)

    assert len(listed) == 1
    view = listed[0]
    assert view.id == draft.id
    assert view.contact_id == contact.id
    assert view.lead_id == lead.id
    assert view.contact_name == contact.first_name
    assert view.body == "Добрый день!"
    assert view.status == "PENDING"


async def test_a_resolved_draft_drops_out_of_the_pending_list(fixture: Fixture) -> None:
    _contact, _lead, draft = await _seed_draft(fixture)

    await reject_draft(fixture.session, fixture.actor, draft.id)

    assert await list_pending_drafts(fixture.session, fixture.actor) == []


async def test_send_draft_delivers_the_body_verbatim_and_marks_it_sent(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    _contact, _lead, draft = await _seed_draft(fixture, "Точный текст черновика")

    resolved = await send_draft(fixture.session, fixture.actor, draft.id)

    assert resolved.status.value == "SENT"
    assert resolved.resolved_at is not None
    assert resolved.resolved_by_membership_id == fixture.actor.membership_id
    assert sent == ["Точный текст черновика"]


async def test_reject_draft_never_sends_anything(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fixture.connect_waha(monkeypatch)
    sent = stub_send(monkeypatch)
    _contact, _lead, draft = await _seed_draft(fixture)

    resolved = await reject_draft(fixture.session, fixture.actor, draft.id)

    assert resolved.status.value == "REJECTED"
    assert sent == []


async def test_resolving_an_already_resolved_draft_is_rejected(fixture: Fixture) -> None:
    _contact, _lead, draft = await _seed_draft(fixture)
    await reject_draft(fixture.session, fixture.actor, draft.id)

    with pytest.raises(HTTPException) as error:
        await reject_draft(fixture.session, fixture.actor, draft.id)
    assert error.value.status_code == 409


async def test_a_draft_from_another_organization_is_invisible(fixture: Fixture) -> None:
    _contact, _lead, draft = await _seed_draft(fixture)
    stranger = _stranger(uuid4())

    with pytest.raises(HTTPException) as error:
        await reject_draft(fixture.session, stranger, draft.id)
    assert error.value.status_code == 404
