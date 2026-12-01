import sqlite3
from datetime import date, timedelta

import pytest

from cardioflow.doctor_summary import render_summary
from cardioflow.summary_aggregation import DAILY_STATS_SCHEMA, aggregate_summary


END = date(2026, 11, 30)


@pytest.fixture
def database():
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute(DAILY_STATS_SCHEMA)
        connection.executemany(
            "INSERT INTO daily_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "synthetic-001",
                    (END - timedelta(days=14 - i)).isoformat(),
                    2,
                    1 if i == 0 else 2,
                    int(i in (0, 13)),
                    120 if i < 7 else 124,
                    130 if i < 7 else 128,
                    int(i == 13),
                )
                for i in range(14)
            ],
        )
        yield connection
    finally:
        connection.close()


def test_sql_to_summary_with_date_boundaries_and_patient_filter(database):
    database.executemany(
        "INSERT INTO daily_stats VALUES (?, ?, 2, 0, 9, 180, 180, 9)",
        [
            ("synthetic-001", (END - timedelta(days=15)).isoformat()),
            ("synthetic-001", END.isoformat()),
            ("synthetic-002", (END - timedelta(days=1)).isoformat()),
        ],
    )

    summary = render_summary(aggregate_summary(database, "synthetic-001", END))

    assert summary.bullets == (
        "Приверженность замерам — 96.43%.",
        "Пропуски приёма лекарств — 2.",
        "Изменение систолического АД утром — +4.0, вечером — -2.0 мм рт. ст.",
        "Срабатывания порогов тревоги — 1.",
    )


def test_missing_day_is_not_treated_as_zero_activity(database):
    database.execute("DELETE FROM daily_stats WHERE day = '2026-11-16'")
    with pytest.raises(ValueError, match="за все 14 дней"):
        aggregate_summary(database, "synthetic-001", END)


def test_no_planned_measurements_cannot_produce_adherence(database):
    database.execute(
        "UPDATE daily_stats SET planned_measurements = 0, completed_measurements = 0"
    )
    with pytest.raises(ValueError, match="нет запланированных замеров"):
        aggregate_summary(database, "synthetic-001", END)


def test_missing_morning_measurements_cannot_produce_trend(database):
    database.execute(
        "UPDATE daily_stats SET morning_systolic_avg = NULL WHERE day < '2026-11-23'"
    )
    with pytest.raises(ValueError, match="утренний замер"):
        aggregate_summary(database, "synthetic-001", END)
