"""Детерминированные правила АД для синтетического прототипа."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta, timezone
from enum import StrEnum
from math import isfinite
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class PressureReading(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)

    measured_at: AwareDatetime
    systolic: float = Field(gt=0)
    diastolic: float = Field(gt=0)


class PressurePolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)

    systolic_threshold: float = Field(gt=0)
    diastolic_threshold: float = Field(gt=0)
    threshold_mode: Literal["either", "both"]
    sustained_increase: float = Field(gt=0)
    consecutive_readings: int = Field(ge=2)
    trend_window: timedelta = Field(gt=timedelta(0))


class TrendResult(StrEnum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    NOT_TRIGGERED = "NOT_TRIGGERED"
    TRIGGERED = "TRIGGERED"


@dataclass(frozen=True)
class PressureDecision:
    absolute_threshold_reached: bool
    systolic_trend: TrendResult


def evaluate_pressure(
    readings: Sequence[PressureReading],
    *,
    baseline_systolic: float | None,
    policy: PressurePolicy,
) -> PressureDecision:
    """Проверить последний замер и сравнить недавние замеры с базовым уровнем."""
    if not readings:
        raise ValueError("Для проверки нужен хотя бы один замер.")
    if baseline_systolic is not None and (
        type(baseline_systolic) not in (int, float)
        or not isfinite(baseline_systolic)
        or baseline_systolic <= 0
    ):
        raise ValueError("Базовый уровень должен быть положительным конечным числом.")

    measured_at = [reading.measured_at.astimezone(timezone.utc) for reading in readings]
    if any(left >= right for left, right in zip(measured_at, measured_at[1:])):
        raise ValueError("Время замеров должно строго возрастать.")

    latest = readings[-1]
    reached = (
        latest.systolic >= policy.systolic_threshold,
        latest.diastolic >= policy.diastolic_threshold,
    )
    threshold = any(reached) if policy.threshold_mode == "either" else all(reached)

    count = policy.consecutive_readings
    if (
        baseline_systolic is None
        or len(readings) < count
        or measured_at[-1] - measured_at[-count] > policy.trend_window
    ):
        return PressureDecision(threshold, TrendResult.INSUFFICIENT_DATA)

    sustained = all(
        reading.systolic >= baseline_systolic + policy.sustained_increase
        for reading in readings[-count:]
    )
    trend = TrendResult.TRIGGERED if sustained else TrendResult.NOT_TRIGGERED
    return PressureDecision(threshold, trend)
