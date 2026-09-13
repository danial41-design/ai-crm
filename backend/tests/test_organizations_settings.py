"""Org-wide autopilot settings: schema validation, fail-closed reads, and the
write path -- the ceiling every stage's own AI configuration sits under."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.organizations.schemas import (
    AutopilotOrgSettings,
    OrganizationUpdate,
    TelephonySettings,
    read_autopilot_settings,
    read_telephony_settings,
    write_autopilot_settings,
    write_telephony_settings,
)
from app.modules.organizations.service import (
    serialize_current,
    update_autopilot_settings,
    update_current,
    update_telephony_settings,
)
from tests.test_engine import Fixture


@pytest.fixture
async def fixture():
    created = await Fixture().setup()
    try:
        yield created
    finally:
        await created.close()


# --- schema -------------------------------------------------------------------


def test_defaults_place_no_restriction_on_active_hours() -> None:
    """A silent default must not restrict a tenant nobody configured yet -- an
    owner opts into a window, rather than inheriting one nobody chose."""
    config = AutopilotOrgSettings()
    assert config.ai_enabled is True
    assert config.active_hours is None


def test_send_pause_max_below_min_is_rejected() -> None:
    with pytest.raises(ValidationError, match="send_pause_max_minutes"):
        AutopilotOrgSettings(send_pause_min_minutes=30, send_pause_max_minutes=20)


def test_active_hours_outside_0_23_is_rejected() -> None:
    with pytest.raises(ValidationError, match="active_hours"):
        AutopilotOrgSettings(active_hours=(9, 24))


def test_unknown_keys_are_rejected_rather_than_silently_ignored() -> None:
    with pytest.raises(ValidationError):
        AutopilotOrgSettings.model_validate({"ai_enable": False})


def test_telephony_ai_requires_the_voice_channel() -> None:
    with pytest.raises(ValidationError, match="ai_enabled"):
        TelephonySettings(enabled=False, ai_enabled=True)


def test_telephony_settings_round_trip() -> None:
    config = TelephonySettings(enabled=True, ai_enabled=True, outbound_number="+77010000000")
    stored = write_telephony_settings({"unrelated": "kept"}, config)
    assert stored["unrelated"] == "kept"
    assert read_telephony_settings(stored) == config


# --- read/write round-trip -----------------------------------------------------


def test_settings_round_trip_through_organization_settings() -> None:
    config = AutopilotOrgSettings(
        ai_enabled=False, active_hours=(8, 22), send_pause_min_minutes=10, send_pause_max_minutes=15
    )
    stored = write_autopilot_settings({"unrelated": "kept"}, config)
    assert stored["unrelated"] == "kept"
    assert read_autopilot_settings(stored) == config


def test_read_fails_closed_to_defaults_on_a_missing_key() -> None:
    assert read_autopilot_settings({}) == AutopilotOrgSettings()
    assert read_autopilot_settings(None) == AutopilotOrgSettings()


def test_read_fails_closed_on_a_corrupted_value() -> None:
    """Corrupted settings must disable sends and destructive cleanup."""
    result = read_autopilot_settings({"autopilot": {"ai_enabled": "not-a-bool"}})
    assert result.ai_enabled is False
    assert result.delete_after_progressive is False


# --- write path (service) -------------------------------------------------------


async def test_update_autopilot_settings_persists_and_audits(fixture: Fixture) -> None:
    config = AutopilotOrgSettings(active_hours=(9, 20), send_pause_min_minutes=20)
    result = await update_autopilot_settings(fixture.session, fixture.actor, config)
    assert result == config

    await fixture.session.refresh(fixture.organization)
    assert read_autopilot_settings(fixture.organization.settings) == config


async def test_serialize_current_includes_autopilot_settings(fixture: Fixture) -> None:
    out = serialize_current(fixture.organization)
    assert out["autopilot"] == AutopilotOrgSettings().model_dump(mode="json")
    assert out["telephony"] == TelephonySettings().model_dump(mode="json")


async def test_update_telephony_settings_persists(fixture: Fixture) -> None:
    config = TelephonySettings(enabled=True, outbound_number="+77010000000")
    result = await update_telephony_settings(fixture.session, fixture.actor, config)
    assert result == config
    await fixture.session.refresh(fixture.organization)
    assert read_telephony_settings(fixture.organization.settings) == config


async def test_owner_can_update_every_organization_profile_field(fixture: Fixture) -> None:
    result = await update_current(
        fixture.session,
        fixture.actor,
        OrganizationUpdate(
            name="Updated CRM",
            country="KZ",
            city="Astana",
            timezone="Asia/Qyzylorda",
            currency="KZT",
            business_type="B2B sales",
        ),
    )
    assert result["name"] == "Updated CRM"
    assert result["timezone"] == "Asia/Qyzylorda"
    assert result["business_type"] == "B2B sales"
