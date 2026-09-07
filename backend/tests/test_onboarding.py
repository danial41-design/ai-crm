"""Phase 7 AI onboarding tests.

Covers the flow in docs/ai-architecture.md: blueprint generation, validation of
duplicates/field types/automation capabilities/integration prerequisites, a read-only
preview, hash-bound confirmation and an atomic apply that leaves zero objects behind
when it is cancelled, expired or fails.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.context import ActorContext, RecordScope
from app.models import (
    AuditLog,
    Automation,
    Base,
    CustomField,
    Lead,
    Organization,
    OrganizationMembership,
    PendingAction,
    PendingState,
    Pipeline,
    PipelineStage,
    PipelineTransition,
    User,
)
from app.modules.hitl.service import cancel_pending_action
from app.modules.leads.schemas import LeadCreate, LeadMove
from app.modules.leads.service import create_lead, move_lead
from app.modules.onboarding import service as onboarding_service
from app.modules.onboarding.schemas import CRMBlueprint
from app.modules.onboarding.service import (
    apply_preview,
    create_preview,
    fallback_blueprint,
    required_permissions,
)
from app.modules.onboarding.validation import validate_blueprint
from app.modules.pipelines.stage_config import read_stage_config
from app.shared.time import utcnow

DESCRIPTION = "Веб-студия на аутсорсе, лиды приходят с сайта и из Instagram, средний чек 500000"


async def make_session() -> tuple[AsyncSession, AsyncEngine]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


class Fixture:
    """A freshly registered organization with no CRM configuration yet."""

    async def setup(self) -> "Fixture":
        self.session, self.engine = await make_session()
        organization = Organization(
            name="Acme",
            country="KZ",
            city="Almaty",
            timezone="Asia/Almaty",
            currency="KZT",
            business_type="agency",
            settings={},
        )
        user = User(email="owner@acme-crm.example", full_name="Owner", password_hash="x")
        self.session.add_all([organization, user])
        await self.session.flush()
        membership = OrganizationMembership(organization_id=organization.id, user_id=user.id)
        self.session.add(membership)
        await self.session.commit()
        self.organization = organization
        self.user_id = user.id
        self.membership_id = membership.id
        self.actor = self.actor_with()
        return self

    def actor_with(self, permissions: set[str] | None = None) -> ActorContext:
        return ActorContext(
            user_id=self.user_id,
            membership_id=self.membership_id,
            organization_id=self.organization.id,
            permissions=frozenset(permissions or {"*"}),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )

    async def counts(self) -> dict[str, int]:
        return {
            "pipelines": await _count(self.session, Pipeline),
            "stages": await _count(self.session, PipelineStage),
            "transitions": await _count(self.session, PipelineTransition),
            "custom_fields": await _count(self.session, CustomField),
            "automations": await _count(self.session, Automation),
        }

    async def close(self) -> None:
        await self.session.close()
        await self.engine.dispose()


async def _count(session: AsyncSession, model: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


def stub_blueprint(monkeypatch: pytest.MonkeyPatch, blueprint: dict[str, Any]) -> None:
    """Pin the blueprint the preview is built from.

    `generate_blueprint` used to ask a model and was stubbed at its own
    `structured_response`. It returns a fixed funnel now, so the seam moved out
    one level — these tests are about validation, preview and apply, and they
    still need to choose what is being validated, previewed and applied.
    """

    async def fake(_description: str) -> tuple[CRMBlueprint, str, str | None]:
        return CRMBlueprint.model_validate(blueprint), "stubbed", None

    monkeypatch.setattr(onboarding_service, "generate_blueprint", fake)


def stage_payload(name: str, probability: int, type_: str = "OPEN") -> dict[str, Any]:
    """One blueprint stage, with the minimal valid StageConfig every stage now needs."""
    terminal = type_ != "OPEN"
    return {
        "name": name,
        "probability": probability,
        "type": type_,
        "ai": {
            "ai_enabled": not terminal,
            "questions_enabled": not terminal,
            "goal": "" if terminal else f"Продвинуть клиента после «{name}»",
            "transition": {"on_complete": "stay" if terminal else "next"},
            # A closed stage stops writing first as well as replying. `TouchPolicy`
            # is enabled by default, and a stage that still starts conversations
            # needs a goal — so a terminal stage with neither is invalid.
            **({"touch": {"enabled": False, "max_touches": 0}} if terminal else {}),
        },
    }


def blueprint_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "pipeline_name": "Продажи",
        "stages": [
            stage_payload("Новый", 10),
            stage_payload("Встреча", 50),
            stage_payload("Сделка", 100, "WON"),
            stage_payload("Отказ", 0, "LOST"),
        ],
        "custom_fields": [
            {"key": "budget", "name": "Бюджет", "entity_type": "lead", "field_type": "number"}
        ],
        "automations": [
            {
                "name": "Задача по лиду",
                "trigger": {"event": "lead.created"},
                "actions": [{"type": "create_task", "title": "Позвонить"}],
            }
        ],
    }
    payload.update(overrides)
    return payload


# --- blueprint and permissions ---------------------------------------------------


def test_fallback_blueprint_is_valid_and_actionable() -> None:
    blueprint = fallback_blueprint()
    assert len(blueprint.stages) >= 2
    assert blueprint.stages[-2].type == "WON"
    assert blueprint.automations[0].actions


def test_required_permissions_follow_blueprint_contents() -> None:
    minimal = CRMBlueprint.model_validate(
        blueprint_payload(custom_fields=[], automations=[])
    )
    assert required_permissions(minimal) == ["pipelines.create"]

    full = CRMBlueprint.model_validate(
        blueprint_payload(organization={"currency": "USD"})
    )
    assert set(required_permissions(full)) == {
        "pipelines.create",
        "custom_fields.create",
        "automations.create",
        "organization.update",
    }


@pytest.mark.asyncio
async def test_preview_denied_without_the_permissions_the_blueprint_implies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        limited = fixture.actor_with({"pipelines.read", "pipelines.create"})
        with pytest.raises(HTTPException) as error:
            await create_preview(fixture.session, limited, DESCRIPTION)
        assert error.value.status_code == 403
        assert await _count(fixture.session, PendingAction) == 0
    finally:
        await fixture.close()


# --- validation ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_stage_names_block_the_blueprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(
            monkeypatch,
            blueprint_payload(
                stages=[
                    stage_payload("Новый", 10),
                    stage_payload("Новый", 50),
                    stage_payload("Сделка", 100, "WON"),
                ]
            ),
        )
        result = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert result["status"] == "invalid"
        assert result["pending_action_id"] is None
        codes = {issue["code"] for issue in result["validation"]["errors"]}
        assert "DUPLICATE_STAGE_NAME" in codes
        assert await _count(fixture.session, PendingAction) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_existing_pipeline_name_blocks_the_blueprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        fixture.session.add(
            Pipeline(
                organization_id=fixture.organization.id,
                name="Продажи",
                entity_type="lead",
                settings={},
            )
        )
        await fixture.session.commit()
        stub_blueprint(monkeypatch, blueprint_payload())
        result = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert result["status"] == "invalid"
        assert {issue["code"] for issue in result["validation"]["errors"]} == {"PIPELINE_EXISTS"}
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_existing_custom_field_key_blocks_the_blueprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        fixture.session.add(
            CustomField(
                organization_id=fixture.organization.id,
                entity_type="lead",
                key="budget",
                name="Бюджет",
                field_type="number",
                config={},
            )
        )
        await fixture.session.commit()
        stub_blueprint(monkeypatch, blueprint_payload())
        result = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert result["status"] == "invalid"
        assert {issue["code"] for issue in result["validation"]["errors"]} == {"FIELD_EXISTS"}
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_select_field_without_options_is_blocked() -> None:
    fixture = await Fixture().setup()
    try:
        blueprint = CRMBlueprint.model_validate(
            blueprint_payload(
                custom_fields=[
                    {
                        "key": "channel",
                        "name": "Канал",
                        "entity_type": "lead",
                        "field_type": "select",
                        "config": {},
                    }
                ]
            )
        )
        validation = await validate_blueprint(fixture.session, fixture.actor, blueprint)
        assert validation.blocking
        assert {issue.code for issue in validation.errors} == {"MISSING_FIELD_OPTIONS"}
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_unknown_automation_action_and_trigger_are_blocked() -> None:
    fixture = await Fixture().setup()
    try:
        blueprint = CRMBlueprint.model_validate(
            blueprint_payload(
                automations=[
                    {
                        "name": "Странная",
                        "trigger": {"event": "moon.rises"},
                        "actions": [{"type": "delete_everything"}],
                    }
                ]
            )
        )
        validation = await validate_blueprint(fixture.session, fixture.actor, blueprint)
        assert {issue.code for issue in validation.errors} == {
            "UNSUPPORTED_TRIGGER",
            "UNSUPPORTED_ACTION",
        }
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_integration_action_warns_and_creates_the_automation_inactive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(
            monkeypatch,
            blueprint_payload(
                automations=[
                    {
                        "name": "Письмо клиенту",
                        "trigger": {"event": "lead.created"},
                        "actions": [{"type": "send_email", "template": "welcome"}],
                    }
                ]
            ),
        )
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert preview["status"] == "confirmation_required"
        codes = {issue["code"] for issue in preview["validation"]["warnings"]}
        assert "INTEGRATION_UNAVAILABLE" in codes
        assert preview["preview"]["automations"][0]["activated"] is False

        await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        automation = await fixture.session.scalar(select(Automation))
        assert automation is not None and automation.status == "DRAFT"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_missing_terminal_stages_warn_without_blocking() -> None:
    fixture = await Fixture().setup()
    try:
        blueprint = CRMBlueprint.model_validate(
            blueprint_payload(
                stages=[
                    stage_payload("Новый", 10),
                    stage_payload("Встреча", 50),
                ]
            )
        )
        validation = await validate_blueprint(fixture.session, fixture.actor, blueprint)
        assert not validation.blocking
        assert {issue.code for issue in validation.warnings} == {"NO_WON_STAGE", "NO_LOST_STAGE"}
    finally:
        await fixture.close()


# --- preview contract ------------------------------------------------------------


@pytest.mark.asyncio
async def test_preview_creates_no_crm_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        before = await fixture.counts()
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert preview["status"] == "confirmation_required"
        assert await fixture.counts() == before
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_onboarding_needs_no_ai_provider_at_all() -> None:
    """The funnel is fixed, so a preview cannot fail on a missing API key.

    This used to be "the provider is down, fall back". There is no provider in
    this path any more — `generate_blueprint` always returns the same five B2B
    stages so a model cannot reshape the funnel underneath the operator. Nothing
    is stubbed here.
    """
    fixture = await Fixture().setup()
    try:
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert preview["provider"] == "deterministic_b2b_standard"
        assert preview["status"] == "confirmation_required"
        assert preview["blueprint"]["pipeline_name"] == fallback_blueprint().pipeline_name
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_the_business_description_reaches_the_autopilot_context() -> None:
    """The description no longer shapes the stages, but it is not discarded:
    it is the business context the agent writes from."""
    fixture = await Fixture().setup()
    try:
        preview = await create_preview(fixture.session, fixture.actor, "Стоматология в Астане")
        settings = preview["blueprint"]["organization"]["settings"]
        assert settings["autopilot"]["business_context"] == "Стоматология в Астане"

        # An empty description leaves no context behind rather than an empty one.
        blank = await create_preview(fixture.session, fixture.actor, "   ")
        assert (blank["blueprint"].get("organization") or {}).get("settings", {}) == {}
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_identical_blueprint_reuses_the_same_pending_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        first = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        second = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert first["blueprint_hash"] == second["blueprint_hash"]
        assert first["pending_action_id"] == second["pending_action_id"]
        assert await _count(fixture.session, PendingAction) == 1
    finally:
        await fixture.close()


# --- apply -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_apply_creates_the_whole_configuration_in_one_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert result["status"] == "success"
        counts = await fixture.counts()
        assert counts["pipelines"] == 1
        assert counts["stages"] == 4
        assert counts["custom_fields"] == 1
        assert counts["automations"] == 1
        assert counts["transitions"] == result["created"]["transitions"] > 0
        audit = await fixture.session.scalar(
            select(AuditLog).where(AuditLog.action == "onboarding.apply")
        )
        assert audit is not None and audit.source == "AI"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_apply_writes_each_stages_ai_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole point of a blueprint stage carrying an 'ai' block is that applying
    it leaves the stage actually configured -- not just named -- for the autopilot."""
    fixture = await Fixture().setup()
    try:
        stub_blueprint(
            monkeypatch,
            blueprint_payload(
                stages=[
                    {
                        **stage_payload("Новый", 10),
                        "ai": {
                            "goal": "Узнать бюджет и сроки",
                            "required_fields": [
                                {
                                    "key": "budget",
                                    "scope": "lead",
                                    "question": "Какой у вас бюджет?",
                                }
                            ],
                            "transition": {"on_complete": "next"},
                        },
                    },
                    stage_payload("Сделка", 100, "WON"),
                ]
            ),
        )
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        stage = await fixture.session.scalar(
            select(PipelineStage).where(PipelineStage.name == "Новый")
        )
        assert stage is not None
        config = read_stage_config(stage.settings)
        assert config.ai_enabled is True
        assert config.goal == "Узнать бюджет и сроки"
        assert [item.key for item in config.required_fields] == ["budget"]
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_a_stage_routing_to_an_unknown_stage_blocks_the_blueprint() -> None:
    blueprint = CRMBlueprint.model_validate(
        blueprint_payload(
            stages=[
                {
                    **stage_payload("Новый", 10),
                    "ai": {
                        "goal": "Продать",
                        "scenarios": [
                            {
                                "trigger": "high_interest",
                                "action": "reply",
                                "target_stage": "Не существует",
                            }
                        ],
                    },
                },
                stage_payload("Сделка", 100, "WON"),
            ]
        )
    )
    fixture = await Fixture().setup()
    try:
        validation = await validate_blueprint(fixture.session, fixture.actor, blueprint)
        assert validation.blocking
        assert {issue.code for issue in validation.errors} == {"UNKNOWN_STAGE_TARGET"}
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_applied_pipeline_supports_moving_a_lead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blueprint pipeline with no FSM edges would deny every move; it must be usable."""
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        pipeline = await fixture.session.scalar(select(Pipeline))
        assert pipeline is not None
        stages = list(
            (
                await fixture.session.execute(
                    select(PipelineStage)
                    .where(PipelineStage.pipeline_id == pipeline.id)
                    .order_by(PipelineStage.position)
                )
            ).scalars()
        )
        first, second, won = stages[0], stages[1], stages[2]

        lead = await create_lead(
            fixture.session,
            fixture.actor,
            LeadCreate.model_validate(
                {
                    "title": "Первый лид",
                    "pipeline_id": str(pipeline.id),
                    "stage_id": str(first.id),
                }
            ),
        )
        moved, _, _, _ = await move_lead(
            fixture.session,
            fixture.actor,
            lead.id,
            LeadMove.model_validate(
                {
                    "target_pipeline_id": str(pipeline.id),
                    "target_stage_id": str(second.id),
                    "reason": "Назначили встречу",
                }
            ),
        )
        assert moved.stage_id == second.id

        # Closing from an open stage is allowed; skipping ahead two open stages is not.
        closed, _, _, _ = await move_lead(
            fixture.session,
            fixture.actor,
            lead.id,
            LeadMove.model_validate(
                {
                    "target_pipeline_id": str(pipeline.id),
                    "target_stage_id": str(won.id),
                    "reason": "Подписали",
                }
            ),
        )
        assert closed.stage_id == won.id
        with pytest.raises(HTTPException) as denied:
            await move_lead(
                fixture.session,
                fixture.actor,
                lead.id,
                LeadMove.model_validate(
                    {
                        "target_pipeline_id": str(pipeline.id),
                        "target_stage_id": str(first.id),
                        "reason": "Переоткрыть",
                    }
                ),
            )
        assert denied.value.status_code == 409
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_organization_configuration_is_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(
            monkeypatch,
            blueprint_payload(
                organization={"currency": "USD", "settings": {"working_hours": "9-18"}}
            ),
        )
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        await fixture.session.refresh(fixture.organization)
        assert fixture.organization.currency == "USD"
        assert fixture.organization.settings["working_hours"] == "9-18"
        assert fixture.organization.timezone == "Asia/Almaty"
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_apply_failure_rolls_back_every_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)

        def explode(*_: Any, **__: Any) -> None:
            raise RuntimeError("transition builder failed")

        monkeypatch.setattr(onboarding_service, "default_fsm_transitions", explode)
        with pytest.raises(RuntimeError):
            await apply_preview(
                fixture.session,
                fixture.actor,
                UUID(preview["pending_action_id"]),
                preview["expected_version"],
            )
        assert await fixture.counts() == {
            "pipelines": 0,
            "stages": 0,
            "transitions": 0,
            "custom_fields": 0,
            "automations": 0,
        }
        action = await fixture.session.scalar(select(PendingAction))
        assert action is not None and action.state == PendingState.FAILED
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_cancelled_onboarding_creates_zero_objects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        await cancel_pending_action(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        with pytest.raises(HTTPException) as error:
            await apply_preview(
                fixture.session, fixture.actor, UUID(preview["pending_action_id"])
            )
        assert error.value.status_code == 409
        assert (await fixture.counts())["pipelines"] == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_expired_onboarding_creates_zero_objects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        action = await fixture.session.get(PendingAction, UUID(preview["pending_action_id"]))
        assert action is not None
        action.expires_at = utcnow() - timedelta(seconds=1)
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await apply_preview(fixture.session, fixture.actor, action.id)
        assert error.value.status_code == 409
        assert (await fixture.counts())["pipelines"] == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_tampered_blueprint_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        action = await fixture.session.get(PendingAction, UUID(preview["pending_action_id"]))
        assert action is not None
        tampered = dict(action.command["arguments"]["blueprint"])
        tampered["pipeline_name"] = "Подменённая воронка"
        action.command = {"arguments": {"blueprint": tampered}}
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await apply_preview(fixture.session, fixture.actor, action.id)
        assert error.value.status_code == 409
        assert (await fixture.counts())["pipelines"] == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_configuration_drift_between_preview_and_apply_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)

        # A colleague creates the same pipeline while the confirmation is open.
        fixture.session.add(
            Pipeline(
                organization_id=fixture.organization.id,
                name="Продажи",
                entity_type="lead",
                settings={},
            )
        )
        await fixture.session.commit()

        with pytest.raises(HTTPException) as error:
            await apply_preview(
                fixture.session,
                fixture.actor,
                UUID(preview["pending_action_id"]),
                preview["expected_version"],
            )
        assert error.value.status_code == 409
        assert error.value.detail["code"] == "BLUEPRINT_INVALID"
        action = await fixture.session.get(PendingAction, UUID(preview["pending_action_id"]))
        assert action is not None and action.state == PendingState.PENDING
        assert (await fixture.counts())["stages"] == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_apply_denied_when_permission_was_revoked_after_the_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        demoted = fixture.actor_with({"pipelines.read", "pipelines.create"})
        with pytest.raises(HTTPException) as error:
            await apply_preview(
                fixture.session,
                demoted,
                UUID(preview["pending_action_id"]),
                preview["expected_version"],
            )
        assert error.value.status_code == 403
        action = await fixture.session.get(PendingAction, UUID(preview["pending_action_id"]))
        assert action is not None and action.state == PendingState.PENDING
        assert (await fixture.counts())["pipelines"] == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_another_tenant_cannot_apply_the_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        foreign = ActorContext(
            user_id=fixture.actor.user_id,
            membership_id=fixture.actor.membership_id,
            organization_id=uuid4(),
            permissions=frozenset({"*"}),
            role_keys=frozenset({"OWNER"}),
            record_scope=RecordScope.ALL,
        )
        with pytest.raises(HTTPException) as error:
            await apply_preview(
                fixture.session, foreign, UUID(preview["pending_action_id"])
            )
        assert error.value.status_code == 404
        assert (await fixture.counts())["pipelines"] == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_apply_cannot_run_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        action_id = UUID(preview["pending_action_id"])
        await apply_preview(
            fixture.session, fixture.actor, action_id, preview["expected_version"]
        )
        after_first = await fixture.counts()

        with pytest.raises(HTTPException) as replay:
            await apply_preview(fixture.session, fixture.actor, action_id)
        assert replay.value.status_code == 409
        assert await fixture.counts() == after_first
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_no_lead_is_created_by_onboarding(monkeypatch: pytest.MonkeyPatch) -> None:
    """Onboarding configures the CRM; it never fabricates business records."""
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        preview = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(preview["pending_action_id"]),
            preview["expected_version"],
        )
        assert await _count(fixture.session, Lead) == 0
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_cancelled_preview_can_be_requested_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling must not lock the user out of previewing the same blueprint again."""
    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        first = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        await cancel_pending_action(
            fixture.session,
            fixture.actor,
            UUID(first["pending_action_id"]),
            first["expected_version"],
        )

        second = await create_preview(fixture.session, fixture.actor, DESCRIPTION)
        assert second["status"] == "confirmation_required"
        assert second["pending_action_id"] != first["pending_action_id"]
        assert second["blueprint_hash"] == first["blueprint_hash"]

        result = await apply_preview(
            fixture.session,
            fixture.actor,
            UUID(second["pending_action_id"]),
            second["expected_version"],
        )
        assert result["status"] == "success"
        assert (await fixture.counts())["pipelines"] == 1
    finally:
        await fixture.close()


@pytest.mark.asyncio
async def test_preview_and_apply_endpoints_are_wired(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end through FastAPI: preview is read-only, apply is confirmation-bound."""
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import get_actor
    from app.core.database import get_session
    from app.main import app

    fixture = await Fixture().setup()
    try:
        stub_blueprint(monkeypatch, blueprint_payload())
        app.dependency_overrides[get_session] = lambda: fixture.session
        app.dependency_overrides[get_actor] = lambda: fixture.actor
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            preview_response = await client.post(
                "/api/v1/onboarding/preview", json={"description": DESCRIPTION}
            )
            assert preview_response.status_code == 200
            body = preview_response.json()
            assert body["status"] == "confirmation_required"
            assert body["validation"]["errors"] == []
            assert (await fixture.counts())["pipelines"] == 0

            applied = await client.post(
                f"/api/v1/onboarding/{body['pending_action_id']}/apply",
                json={"expected_version": body["expected_version"]},
            )
            assert applied.status_code == 200
            assert applied.json()["created"]["stages"] == 4
            assert (await fixture.counts())["transitions"] > 0

            replay = await client.post(
                f"/api/v1/onboarding/{body['pending_action_id']}/apply",
                json={"expected_version": body["expected_version"]},
            )
            assert replay.status_code == 409
    finally:
        app.dependency_overrides.clear()
        await fixture.close()
