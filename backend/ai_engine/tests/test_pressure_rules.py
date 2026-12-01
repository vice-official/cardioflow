from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from cardioflow.pressure_rules import (
    PressureDecision, PressurePolicy, PressureReading, TrendResult, evaluate_pressure,
)


START = datetime(2026, 11, 30, 9, tzinfo=timezone.utc)


def policy(mode="both"):
    return PressurePolicy(
        systolic_threshold=160, diastolic_threshold=100, threshold_mode=mode,
        sustained_increase=10, consecutive_readings=2, trend_window=timedelta(hours=24),
    )


def reading(systolic, diastolic=80, *, at=START):
    return PressureReading(measured_at=at, systolic=systolic, diastolic=diastolic)


@pytest.mark.parametrize(
    ("mode", "systolic", "diastolic", "expected"),
    [
        ("both", 160, 100, True),
        ("both", 160, 99, False),
        ("both", 159, 100, False),
        ("either", 160, 99, True),
        ("either", 159, 100, True),
        ("either", 159, 99, False),
    ],
)
def test_absolute_boundary_and_mode(mode, systolic, diastolic, expected):
    decision = evaluate_pressure(
        [reading(systolic, diastolic)], baseline_systolic=None, policy=policy(mode),
    )
    assert decision == PressureDecision(expected, TrendResult.INSUFFICIENT_DATA)


def test_trend_at_exact_boundary_is_separate_from_absolute_threshold():
    decision = evaluate_pressure(
        [reading(140), reading(140, at=START + timedelta(hours=24))],
        baseline_systolic=130, policy=policy(),
    )
    assert decision == PressureDecision(False, TrendResult.TRIGGERED)


def test_single_increase_and_old_high_reading_do_not_trigger():
    decision = evaluate_pressure(
        [reading(165, 102), reading(139, at=START + timedelta(hours=1)),
         reading(142, at=START + timedelta(hours=2))],
        baseline_systolic=130, policy=policy(),
    )
    assert decision == PressureDecision(False, TrendResult.NOT_TRIGGERED)


def test_too_wide_trend_window_does_not_hide_latest_threshold():
    decision = evaluate_pressure(
        [reading(145), reading(160, 100, at=START + timedelta(hours=24, seconds=1))],
        baseline_systolic=130, policy=policy(),
    )
    assert decision == PressureDecision(True, TrendResult.INSUFFICIENT_DATA)


@pytest.mark.parametrize("baseline", [None, 130])
def test_one_reading_cannot_establish_a_sustained_trend(baseline):
    result = evaluate_pressure([reading(145)], baseline_systolic=baseline, policy=policy())
    assert result.systolic_trend == TrendResult.INSUFFICIENT_DATA


def test_same_instant_with_different_offsets_is_not_a_second_measurement():
    offset = timezone(timedelta(hours=3))
    with pytest.raises(ValueError, match="строго возрастать"):
        evaluate_pressure(
            [reading(140), reading(145, at=START.astimezone(offset))],
            baseline_systolic=130, policy=policy(),
        )


def test_readings_in_reverse_order_are_rejected():
    with pytest.raises(ValueError, match="строго возрастать"):
        evaluate_pressure(
            [reading(140, at=START + timedelta(minutes=1)), reading(145)],
            baseline_systolic=130, policy=policy(),
        )


@pytest.mark.parametrize("baseline", [float("nan"), float("inf"), 0, -1, True])
def test_invalid_baseline_is_rejected(baseline):
    with pytest.raises(ValueError, match="Базовый уровень"):
        evaluate_pressure([reading(140)], baseline_systolic=baseline, policy=policy())


def test_requires_a_reading_and_timezone():
    with pytest.raises(ValueError, match="хотя бы один"):
        evaluate_pressure([], baseline_systolic=None, policy=policy())
    with pytest.raises(ValidationError):
        reading(140, at=START.replace(tzinfo=None))
