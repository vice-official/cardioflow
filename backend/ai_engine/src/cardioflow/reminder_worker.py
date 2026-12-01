"""Поиск закрытых окон и доставка напоминаний на локальном стенде."""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from .reminders import MissedEvent, PushDeliveryError, PushSender, deliver_reminder, stage_reminder


SCHEDULE_SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduled_actions (
    event_id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('medication', 'measurement')),
    closes_at TEXT NOT NULL,
    completed_at TEXT
)
"""

_DUE_ACTIONS_QUERY = """
SELECT s.event_id, s.patient_id, s.kind
FROM scheduled_actions AS s
LEFT JOIN adherence_logs AS log ON log.event_id = s.event_id
WHERE s.closes_at <= ?
  AND (s.completed_at IS NULL OR s.completed_at > ?)
  AND (
      log.delivery_sent IS NULL OR log.delivery_sent = 0
      OR log.patient_id <> s.patient_id OR log.kind <> s.kind
  )
ORDER BY s.closes_at, s.event_id
"""


@dataclass(frozen=True)
class ReminderRun:
    delivered: tuple[UUID, ...]
    retry_later: tuple[UUID, ...]


def _utc_timestamp(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("Укажите время с часовым поясом.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def schedule_action(
    connection: sqlite3.Connection, event: MissedEvent, *, closes_at: datetime
) -> None:
    """Связать стабильный UUID события с запланированным окном."""
    key = str(event.event_id)
    fields = (str(event.patient_id), event.kind, _utc_timestamp(closes_at))
    with connection:
        connection.execute(
            """
            INSERT INTO scheduled_actions (event_id, patient_id, kind, closes_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (event_id) DO NOTHING
            """,
            (key, *fields),
        )
        stored = connection.execute(
            "SELECT patient_id, kind, closes_at FROM scheduled_actions WHERE event_id = ?",
            (key,),
        ).fetchone()
        if tuple(stored) != fields:
            raise ValueError("Идентификатор уже связан с другим запланированным действием.")


def record_completion(
    connection: sqlite3.Connection, event_id: UUID, *, completed_at: datetime
) -> None:
    """Сохранить самую раннюю известную отметку о выполнении."""
    stamp = _utc_timestamp(completed_at)
    with connection:
        result = connection.execute(
            """
            UPDATE scheduled_actions
            SET completed_at = CASE
                WHEN completed_at IS NULL OR completed_at > ? THEN ?
                ELSE completed_at
            END
            WHERE event_id = ?
            """,
            (stamp, stamp, str(event_id)),
        )
        if result.rowcount == 0:
            raise LookupError("Запланированное действие не найдено.")


def run_reminder_worker(
    connection: sqlite3.Connection, *, now: datetime, sender: PushSender
) -> ReminderRun:
    """Выполнить один цикл. Соединение выделяется воркеру."""
    stamp = _utc_timestamp(now)
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        due = [
            MissedEvent(UUID(event_id), UUID(patient_id), kind)
            for event_id, patient_id, kind in connection.execute(_DUE_ACTIONS_QUERY, (stamp, stamp))
        ]
        for event in due:
            stage_reminder(connection, event)

    delivered: list[UUID] = []
    retry_later: list[UUID] = []
    for event in due:
        completion = connection.execute(
            "SELECT completed_at FROM scheduled_actions WHERE event_id = ?", (str(event.event_id),)
        ).fetchone()
        if completion is None or (completion[0] is not None and completion[0] <= stamp):
            continue
        try:
            deliver_reminder(connection, event.event_id, sender)
        except (OSError, PushDeliveryError):
            retry_later.append(event.event_id)
        else:
            delivered.append(event.event_id)

    return ReminderRun(tuple(delivered), tuple(retry_later))
