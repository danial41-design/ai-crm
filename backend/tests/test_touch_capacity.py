from datetime import UTC, datetime, timedelta

from app.modules.engine.schedule import forecast_initial_queue
from app.modules.organizations.schemas import AutopilotOrgSettings

NOW = datetime(2026, 9, 9, 9, 0, tzinfo=UTC)


def test_large_queue_enters_tail_mode_using_slowest_random_pause() -> None:
    settings = AutopilotOrgSettings(
        active_hours=None,
        send_pause_min_minutes=8,
        send_pause_max_minutes=13,
    )

    forecast = forecast_initial_queue(400, timedelta(days=3), settings, "UTC", now=NOW)

    assert forecast.capacity_before_followup == 332
    assert forecast.can_finish_before_followups is False
    assert forecast.tail_mode is True


def test_smaller_queue_automatically_returns_to_stage_intervals() -> None:
    settings = AutopilotOrgSettings(
        active_hours=None,
        send_pause_min_minutes=8,
        send_pause_max_minutes=13,
    )

    forecast = forecast_initial_queue(300, timedelta(days=3), settings, "UTC", now=NOW)

    assert forecast.can_finish_before_followups is True
    assert forecast.tail_mode is False


def test_working_hours_reduce_real_capacity() -> None:
    settings = AutopilotOrgSettings(
        active_hours=(9, 20),
        send_pause_min_minutes=8,
        send_pause_max_minutes=13,
    )

    forecast = forecast_initial_queue(200, timedelta(days=3), settings, "UTC", now=NOW)

    assert forecast.capacity_before_followup == 152
    assert forecast.tail_mode is True


def test_overnight_working_window_is_counted_without_double_counting() -> None:
    settings = AutopilotOrgSettings(
        active_hours=(20, 8),
        send_pause_min_minutes=30,
        send_pause_max_minutes=30,
    )

    forecast = forecast_initial_queue(48, timedelta(days=1), settings, "UTC", now=NOW)

    assert forecast.capacity_before_followup == 24
    assert forecast.tail_mode is True


def test_zero_pause_never_enables_tail_mode() -> None:
    settings = AutopilotOrgSettings(
        active_hours=None,
        send_pause_min_minutes=0,
        send_pause_max_minutes=0,
    )

    forecast = forecast_initial_queue(50_000, timedelta(days=1), settings, "UTC", now=NOW)

    assert forecast.capacity_before_followup == 50_000
    assert forecast.can_finish_before_followups is True
