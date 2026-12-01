"""Идемпотентная запись RED-алертов в PostgreSQL."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import Connection, IsolationLevel, connect
from psycopg.rows import class_row


PressureTrigger = Literal["ABSOLUTE", "TREND", "BOTH"]


class AlertConflict(ValueError):
    """Событие или сессия уже связаны с другим алертом."""


@dataclass(frozen=True)
class RedAlert:
    event_id: UUID
    session_id: UUID | None
    priority: Literal["RED"]
    status: str
    created_at: datetime
    pressure_trigger: PressureTrigger | None = None


class PostgresRedAlerts:
    def __init__(self, dsn: str):
        self._dsn = dsn

    def _connect(self) -> Connection[RedAlert]:
        return connect(
            self._dsn,
            connect_timeout=2,
            row_factory=class_row(RedAlert),
        )

    @staticmethod
    def _lookup(connection: Connection, event_id: UUID, session_id: UUID) -> RedAlert | None:
        with connection.cursor(row_factory=class_row(RedAlert)) as cursor:
            cursor.execute(
                """
                SELECT event_id, session_id, priority, status, created_at, pressure_trigger
                FROM escalations
                WHERE event_id = %s OR session_id = %s
                """,
                (event_id, session_id),
            )
            rows = cursor.fetchall()
        if not rows:
            return None
        if len(rows) != 1 or (rows[0].event_id, rows[0].session_id) != (event_id, session_id):
            raise AlertConflict("Событие или сессия уже связаны с другим RED-алертом.")
        return rows[0]

    def find(self, event_id: UUID, session_id: UUID) -> RedAlert | None:
        with self._connect() as connection:
            connection.execute("SET LOCAL statement_timeout = '3s'")
            return self._lookup(connection, event_id, session_id)

    def record(self, event_id: UUID, session_id: UUID) -> RedAlert:
        with self._connect() as connection:
            connection.isolation_level = IsolationLevel.READ_COMMITTED
            connection.execute("SET LOCAL statement_timeout = '3s'")
            return self.record_in(connection, event_id, session_id)

    @classmethod
    def record_in(cls, connection: Connection, event_id: UUID, session_id: UUID) -> RedAlert:
        connection.execute(
            """
            INSERT INTO escalations (event_id, session_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (event_id, session_id),
        )
        alert = cls._lookup(connection, event_id, session_id)
        if alert is None:
            raise AlertConflict("Не удалось подтвердить запись RED-алерта.")
        return alert

    def route_pressure(self, event_id: UUID, trigger: PressureTrigger | None) -> RedAlert | None:
        with self._connect() as connection:
            connection.isolation_level = IsolationLevel.READ_COMMITTED
            connection.execute("SET LOCAL statement_timeout = '3s'")
            if trigger is not None:
                connection.execute(
                    """
                    INSERT INTO escalations (event_id, pressure_trigger)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                    """,
                    (event_id, trigger),
                )
            alert = connection.execute(
                """
                SELECT event_id, session_id, priority, status, created_at, pressure_trigger
                FROM escalations WHERE event_id = %s
                """,
                (event_id,),
            ).fetchone()
            if alert is not None and (alert.session_id is not None or alert.pressure_trigger != trigger):
                raise AlertConflict("UUID события уже связан с другим решением об алерте.")
            return alert

    def list_pending(self, excluded_ids: list[UUID], *, limit: int) -> list[RedAlert]:
        with self._connect() as connection:
            connection.execute("SET LOCAL statement_timeout = '3s'")
            return connection.execute(
                """
                SELECT event_id, session_id, priority, status, created_at, pressure_trigger
                FROM escalations
                WHERE status = 'pending' AND event_id <> ALL(%s::uuid[])
                ORDER BY created_at, event_id
                LIMIT %s
                """,
                (excluded_ids, limit),
            ).fetchall()

    def acknowledge_delivery(self, event_id: UUID) -> RedAlert | None:
        """Записать подтверждение backend. Повтор вернёт ту же запись."""
        with self._connect() as connection:
            connection.isolation_level = IsolationLevel.READ_COMMITTED
            connection.execute("SET LOCAL statement_timeout = '3s'")
            alert = connection.execute(
                """
                UPDATE escalations
                SET status = 'delivered'
                WHERE event_id = %s AND status = 'pending'
                RETURNING event_id, session_id, priority, status, created_at, pressure_trigger
                """,
                (event_id,),
            ).fetchone()
            if alert is not None:
                return alert
            return connection.execute(
                """
                SELECT event_id, session_id, priority, status, created_at, pressure_trigger
                FROM escalations
                WHERE event_id = %s AND status = 'delivered'
                """,
                (event_id,),
            ).fetchone()
