"""Синтетический контракт МИС и выбор порядка пунктов врачебной сводки."""

from collections.abc import Callable
from typing import Literal

from pydantic import Field

from .api_contracts import SyntheticRequest
from .doctor_summary import DoctorSummary, SummaryMetrics, render_summary


SummaryFocus = Literal["measurement_adherence", "medication_adherence", "pressure_trend", "threshold_alerts"]

_FOCUS_POSITION = {
    "measurement_adherence": 0,
    "medication_adherence": 1,
    "pressure_trend": 2,
    "threshold_alerts": 3,
}


class SyntheticMisExtract(SyntheticRequest):
    chart_reference: str | None = Field(default=None, repr=False, max_length=128)
    raw_excerpt: str | None = Field(default=None, repr=False, max_length=10000)
    recent_care_plan_change: bool = False
    clinician_focus: SummaryFocus | None = None


def summary_with_mis_context(
    metrics: SummaryMetrics,
    extract: SyntheticMisExtract,
    *,
    generate: Callable[[SummaryMetrics], DoctorSummary] = render_summary,
) -> DoctorSummary:
    """Сначала проверить обычную сводку, затем применить структурированный акцент."""
    summary = generate(metrics)
    focus = extract.clinician_focus
    if focus is None and extract.recent_care_plan_change:
        focus = "medication_adherence"
    if focus is None:
        return summary
    position = _FOCUS_POSITION[focus]
    bullets = summary.bullets
    return DoctorSummary(bullets=(bullets[position], *bullets[:position], *bullets[position + 1:]))
