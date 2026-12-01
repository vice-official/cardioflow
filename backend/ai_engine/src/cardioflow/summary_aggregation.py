"""Агрегаты для 14-дневной сводки из локального SQL-стенда."""

import sqlite3
from collections.abc import Callable
from datetime import date, timedelta

from .doctor_summary import SummaryMetrics


DAILY_STATS_SCHEMA = """
CREATE TABLE daily_stats (
    patient_id TEXT NOT NULL,
    day TEXT NOT NULL,
    planned_measurements INTEGER NOT NULL CHECK (planned_measurements >= 0),
    completed_measurements INTEGER NOT NULL
        CHECK (completed_measurements BETWEEN 0 AND planned_measurements),
    missed_doses INTEGER NOT NULL CHECK (missed_doses >= 0),
    morning_systolic_avg REAL,
    evening_systolic_avg REAL,
    alert_count INTEGER NOT NULL CHECK (alert_count >= 0),
    PRIMARY KEY (patient_id, day)
)
"""

_SUMMARY_QUERY_TEMPLATE = """
SELECT
    COUNT(*),
    SUM(planned_measurements),
    SUM(completed_measurements),
    SUM(missed_doses),
    AVG(CASE WHEN day < {midpoint} THEN morning_systolic_avg END),
    AVG(CASE WHEN day >= {midpoint} THEN morning_systolic_avg END),
    AVG(CASE WHEN day < {midpoint} THEN evening_systolic_avg END),
    AVG(CASE WHEN day >= {midpoint} THEN evening_systolic_avg END),
    SUM(alert_count)
FROM daily_stats
WHERE patient_id = {patient_id} AND day >= {start} AND day < {end}
"""


def summary_query(placeholder: Callable[[str], str]) -> str:
    names = ("patient_id", "start", "midpoint", "end")
    return _SUMMARY_QUERY_TEMPLATE.format(**{name: placeholder(name) for name in names}).strip()


SUMMARY_QUERY = summary_query(lambda name: f":{name}")


class SummaryDataError(ValueError):
    """Данных недостаточно для расчёта согласованной сводки."""


def summary_window(end_exclusive: date) -> tuple[date, date]:
    try:
        return end_exclusive - timedelta(days=14), end_exclusive - timedelta(days=7)
    except OverflowError:
        raise SummaryDataError("Дата окончания слишком ранняя для 14-дневного окна.") from None


def aggregate_summary(
    connection: sqlite3.Connection, patient_id: str, end_exclusive: date
) -> SummaryMetrics:
    """Рассчитывает метрики за 14 календарных дней перед end_exclusive."""
    start, midpoint = summary_window(end_exclusive)
    row = connection.execute(
        SUMMARY_QUERY,
        {
            "patient_id": patient_id,
            "start": start.isoformat(),
            "midpoint": midpoint.isoformat(),
            "end": end_exclusive.isoformat(),
        },
    ).fetchone()
    return metrics_from_aggregates(row)


def metrics_from_aggregates(row: tuple) -> SummaryMetrics:
    (
        day_count, planned, completed, missed_doses,
        morning_first, morning_last, evening_first, evening_last, alerts,
    ) = row
    if day_count != 14:
        raise SummaryDataError("Для сводки нужны дневные записи за все 14 дней.")
    if planned == 0:
        raise SummaryDataError("В периоде нет запланированных замеров.")
    if morning_first is None or morning_last is None:
        raise SummaryDataError("В каждой неделе нужен хотя бы один утренний замер.")
    if evening_first is None or evening_last is None:
        raise SummaryDataError("В каждой неделе нужен хотя бы один вечерний замер.")

    return SummaryMetrics(
        days=14,
        measurement_adherence_pct=round(100 * completed / planned, 2),
        missed_doses=missed_doses,
        morning_systolic_change=round(morning_last - morning_first, 2),
        evening_systolic_change=round(evening_last - evening_first, 2),
        alert_count=alerts,
    )
