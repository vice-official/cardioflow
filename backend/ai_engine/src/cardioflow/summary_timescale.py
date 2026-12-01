"""Получение агрегатов 14-дневной сводки из TimescaleDB."""

from datetime import date
from uuid import UUID

import psycopg

from .doctor_summary import SummaryMetrics
from .summary_aggregation import SummaryDataError, metrics_from_aggregates, summary_query, summary_window


_QUERY = summary_query(lambda name: f"%({name})s") + " AND synthetic IS TRUE"


class TimescaleSummarySource:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def aggregate(self, patient_id: UUID, end_exclusive: date) -> SummaryMetrics:
        start, midpoint = summary_window(end_exclusive)
        with psycopg.connect(self._dsn, connect_timeout=2) as connection:
            connection.read_only = True
            connection.execute("SET LOCAL statement_timeout = '3s'")
            row = connection.execute(
                _QUERY,
                {"patient_id": patient_id, "start": start, "midpoint": midpoint, "end": end_exclusive},
            ).fetchone()

        if row is None:
            raise SummaryDataError("База не вернула агрегаты сводки.")
        return metrics_from_aggregates(row)
