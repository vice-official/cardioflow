import pytest
from pydantic import ValidationError

from cardioflow.doctor_summary import DoctorSummary, SummaryMetrics, render_summary


@pytest.fixture
def synthetic_metrics():
    return {
        "days": 14,
        "measurement_adherence_pct": 87.5,
        "missed_doses": 2,
        "morning_systolic_change": 3.5,
        "evening_systolic_change": -1.5,
        "alert_count": 0,
    }


def test_renders_four_bullets_with_input_values(synthetic_metrics):
    summary = render_summary(SummaryMetrics.model_validate(synthetic_metrics))
    assert summary.bullets == (
        "Приверженность замерам — 87.5%.",
        "Пропуски приёма лекарств — 2.",
        "Изменение систолического АД утром — +3.5, вечером — -1.5 мм рт. ст.",
        "Срабатывания порогов тревоги — 0.",
    )
    assert all(len(bullet.split()) <= 15 for bullet in summary.bullets)


@pytest.mark.parametrize(
    "invalid_field",
    [
        {"days": 13},
        {"measurement_adherence_pct": 101.0},
        {"missed_doses": -1},
        {"alert_count": "0"},
        {"morning_systolic_change": float("nan")},
        {"unknown_field": 1},
    ],
)
def test_rejects_invalid_aggregates(synthetic_metrics, invalid_field):
    with pytest.raises(ValidationError):
        SummaryMetrics.model_validate(synthetic_metrics | invalid_field)


def test_rejects_incomplete_summary():
    with pytest.raises(ValidationError):
        DoctorSummary(bullets=("Один", "Два", "Три"))


def test_keeps_precision_of_supplied_aggregate(synthetic_metrics):
    metrics = SummaryMetrics.model_validate(
        synthetic_metrics | {"measurement_adherence_pct": 87.12345678}
    )
    assert "87.12345678%" in render_summary(metrics).bullets[0]
