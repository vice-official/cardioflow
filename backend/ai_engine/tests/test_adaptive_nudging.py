from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from cardioflow.adaptive_nudging import ReminderObservation, ReminderPreference, recommend_preference


ZONE = ZoneInfo("Europe/Moscow")
FALLBACK = ReminderPreference(hour=19, tone="neutral")


def choice(history, *, minimum=2):
    return recommend_preference(
        history, zone=ZONE, allowed_hours={18, 19, 20}, min_observations=minimum, fallback=FALLBACK,
    )


def observation(hour, tone, followed, *, day=1):
    return ReminderObservation(
        datetime(2026, 11, day, hour, tzinfo=timezone.utc), tone, followed,
    )


def test_time_and_tone_use_personal_history_and_local_time():
    history = [
        observation(15, "brief", True), observation(15, "brief", True, day=2),
        observation(16, "neutral", True), observation(16, "neutral", False, day=2),
        observation(8, "brief", True), observation(8, "brief", True, day=2),
        observation(8, "brief", True, day=3),
    ]
    assert choice(history) == ReminderPreference(hour=18, tone="brief")


def test_minimum_and_ties_preserve_configured_fallback():
    small = [observation(15, "brief", True)]
    assert choice(small) == FALLBACK
    tied = [
        observation(15, "brief", True), observation(15, "brief", False, day=2),
        observation(16, "neutral", True), observation(16, "neutral", False, day=2),
    ]
    assert choice(tied) == FALLBACK


def test_fallback_and_measurements_require_valid_time():
    with pytest.raises(ValueError, match="окно"):
        recommend_preference(
            [], zone=ZONE, allowed_hours={18}, min_observations=2, fallback=FALLBACK,
        )
    with pytest.raises(ValueError, match="часовой пояс"):
        choice([ReminderObservation(datetime(2026, 11, 30, 18), "brief", True)])


@pytest.mark.parametrize("entry", [observation(15, "unknown", True), observation(15, "brief", 1)])
def test_invalid_observation_is_rejected(entry):
    with pytest.raises(ValueError, match="История"):
        choice([entry])
