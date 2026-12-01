"""Шаблонные напоминания и очередь доставки на локальном SQLite-стенде."""

import sqlite3
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


MissedKind = Literal["medication", "measurement"]

TEMPLATES: dict[MissedKind, str] = {
    "medication": "Добрый вечер! Не видим отметку о приеме лекарств. Все в порядке?",
    "measurement": "Не видим отметку о плановом замере давления. Всё в порядке?",
}

REMINDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS adherence_logs (
    event_id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('medication', 'measurement')),
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    delivery_sent INTEGER NOT NULL DEFAULT 0 CHECK (delivery_sent IN (0, 1))
)
"""


@dataclass(frozen=True)
class MissedEvent:
    event_id: UUID
    patient_id: UUID
    kind: MissedKind


class PushDeliveryError(RuntimeError):
    """Временная ошибка PUSH-канала, которую можно повторить позже."""


class PushSender(Protocol):
    def send(self, *, patient_id: UUID, message: str, idempotency_key: str) -> None:
        """Подтвердить приём пуша. Повтор того же ключа не создаёт второй пуш."""


def stage_reminder(connection: sqlite3.Connection, event: MissedEvent) -> None:
    """Записать напоминание внутри открытой транзакции вызывающего кода."""
    event_id = str(event.event_id)
    patient_id = str(event.patient_id)
    connection.execute(
        """
        INSERT INTO adherence_logs (event_id, patient_id, kind, message)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (event_id) DO NOTHING
        """,
        (event_id, patient_id, event.kind, TEMPLATES[event.kind]),
    )
    stored = connection.execute(
        "SELECT patient_id, kind FROM adherence_logs WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    if (stored[0], stored[1]) != (patient_id, event.kind):
        raise ValueError("Идентификатор уже связан с другим событием пропуска.")


def enqueue_reminder(connection: sqlite3.Connection, event: MissedEvent) -> None:
    """Сохранить событие и текст. Повтор с теми же данными безопасен."""
    with connection:
        stage_reminder(connection, event)


def deliver_reminder(
    connection: sqlite3.Connection, event_id: UUID, sender: PushSender
) -> None:
    """Передать сохранённый пуш и отметить подтверждение канала доставки."""
    event_key = str(event_id)
    reminder = connection.execute(
        "SELECT patient_id, message, delivery_sent FROM adherence_logs WHERE event_id = ?",
        (event_key,),
    ).fetchone()
    if reminder is None:
        raise LookupError("Напоминание не найдено.")
    patient_id, message, delivery_sent = reminder
    if delivery_sent:
        return

    sender.send(
        patient_id=UUID(patient_id),
        message=message,
        idempotency_key=f"cardioflow-reminder:{event_key}",
    )
    with connection:
        connection.execute(
            "UPDATE adherence_logs SET delivery_sent = 1 WHERE event_id = ?",
            (event_key,),
        )
