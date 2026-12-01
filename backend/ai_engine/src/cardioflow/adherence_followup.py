"""Финальные шаблоны и локальная запись RED-алерта."""

import sqlite3
from uuid import UUID

from .adherence import AdherenceSession, AdherenceState, EscalationReason


ESCALATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS escalations (
    event_id TEXT PRIMARY KEY REFERENCES adherence_logs (event_id),
    priority TEXT NOT NULL CHECK (priority = 'RED'),
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

CLARIFY_REPLY = "Подскажите, что помешало: Вы забыли или была другая причина?"
CLOSED_REPLY = "Спасибо, что сообщили причину пропуска."
UNKNOWN_REPLY = "Спасибо за ответ."
RED_REPLY = "Спасибо, что сообщили о самочувствии."


def reply_for_session(session: AdherenceSession) -> str:
    """Подобрать фиксированный ответ по результату обработки."""
    if session.state == AdherenceState.CLARIFYING:
        return CLARIFY_REPLY
    if session.state == AdherenceState.CLOSED:
        return UNKNOWN_REPLY if session.skip_reason_tag == "other" else CLOSED_REPLY
    if session.state != AdherenceState.ESCALATED:
        raise ValueError("Сначала завершите классификацию текущей реплики.")
    if session.escalation == EscalationReason.SYSTEMATIC_REFUSAL:
        return CLOSED_REPLY
    if session.escalation == EscalationReason.SYMPTOM_RED:
        return RED_REPLY
    raise ValueError("У эскалации отсутствует поддерживаемая причина.")


def finalize_turn(
    connection: sqlite3.Connection, event_id: UUID, session: AdherenceSession
) -> str:
    """Вернуть ответ. Для RED сначала сохранить локальный алерт."""
    reply = reply_for_session(session)
    if session.state != AdherenceState.ESCALATED or session.escalation != EscalationReason.SYMPTOM_RED:
        return reply

    key = str(event_id)
    with connection:
        connection.execute(
            """
            INSERT INTO escalations (event_id, priority)
            SELECT event_id, 'RED'
            FROM adherence_logs
            WHERE event_id = ?
            ON CONFLICT (event_id) DO NOTHING
            """,
            (key,),
        )
        recorded = connection.execute(
            "SELECT 1 FROM escalations WHERE event_id = ?", (key,)
        ).fetchone()
        if recorded is None:
            raise LookupError("Для RED-алерта нужно известное событие пропуска.")
    return reply
