from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SummaryMetrics(BaseModel):
    """Готовые агрегаты за 14 дней. Единицы указаны в формате вывода."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    days: Literal[14]
    measurement_adherence_pct: float = Field(ge=0, le=100)
    missed_doses: int = Field(ge=0)
    morning_systolic_change: float
    evening_systolic_change: float
    alert_count: int = Field(ge=0)


class DoctorSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    bullets: tuple[str, str, str, str]


def render_summary(metrics: SummaryMetrics) -> DoctorSummary:
    """Подставляет числа из проверенных агрегатов в четыре строки."""
    return DoctorSummary(
        bullets=(
            f"Приверженность замерам — {metrics.measurement_adherence_pct}%.",
            f"Пропуски приёма лекарств — {metrics.missed_doses}.",
            f"Изменение систолического АД утром — {metrics.morning_systolic_change:+}, "
            f"вечером — {metrics.evening_systolic_change:+} мм рт. ст.",
            f"Срабатывания порогов тревоги — {metrics.alert_count}.",
        )
    )
