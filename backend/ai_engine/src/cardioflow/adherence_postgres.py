"""Устойчивый журнал напоминаний и результатов диалога на синтетическом стенде."""

from dataclasses import dataclass
from uuid import UUID, uuid5

from psycopg import Connection, connect
from psycopg.types.json import Jsonb

from .adherence import AdherenceSession, AdherenceState, EscalationReason, SkipReasonTag
from .adherence_turn import ReplyIdentity, SessionRecord, StoredReply
from .red_alerts_postgres import PostgresRedAlerts
from .reminders import MissedEvent, PushSender, TEMPLATES


_SESSION_NAMESPACE = UUID("95278042-b31e-42f5-bd9e-2930966f3486")
_REPLY_STATUS = {
    AdherenceState.CLARIFYING: "clarifying",
    AdherenceState.CLOSED: "closed",
    AdherenceState.ESCALATED: "escalated",
}


class ReminderMissing(LookupError):
    """Событие напоминания ещё не записано."""


class AdherenceLogConflict(ValueError):
    """Идентификатор или состояние расходится с журналом."""


@dataclass(frozen=True)
class TrackedDialogue:
    subject: UUID
    record: SessionRecord

    def replay(self, identity: ReplyIdentity) -> StoredReply | None:
        for reply in self.record.history:
            if reply.reply_id == identity.reply_id:
                if reply.payload() != identity.payload():
                    raise AdherenceLogConflict("Этот reply_id уже использован с другим ответом.")
                return reply
        return None


def _state(status: str, count: int, tag: SkipReasonTag | None, escalation: str | None) -> AdherenceSession:
    return AdherenceSession(
        state=AdherenceState.NUDGE_SENT if status == "pending" else AdherenceState(status.upper()),
        patient_replies=count, skip_reason_tag=tag,
        escalation=EscalationReason(escalation) if escalation is not None else None,
    )


class PostgresAdherenceLog:
    def __init__(self, dsn: str):
        self._dsn = dsn

    def _connect(self):
        return connect(self._dsn, connect_timeout=2)

    def stage_reminder(self, event: MissedEvent) -> None:
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            tx.execute(
                """
                INSERT INTO adherence_logs (event_id, patient_id, kind, message)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING
                """,
                (event.event_id, event.patient_id, event.kind, TEMPLATES[event.kind]),
            )
            row = tx.execute(
                "SELECT patient_id, kind FROM adherence_logs WHERE event_id = %s", (event.event_id,),
            ).fetchone()
            if row != (event.patient_id, event.kind):
                raise AdherenceLogConflict("UUID уже связан с другим событием напоминания.")

    def deliver_reminder(self, event_id: UUID, sender: PushSender) -> None:
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            row = tx.execute(
                "SELECT patient_id, message, delivery_sent FROM adherence_logs WHERE event_id = %s",
                (event_id,),
            ).fetchone()
        if row is None:
            raise ReminderMissing("Событие напоминания не найдено.")
        patient_id, message, delivered = row
        if delivered:
            return
        sender.send(
            patient_id=patient_id, message=message,
            idempotency_key=f"cardioflow-reminder:{event_id}",
        )
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            tx.execute("UPDATE adherence_logs SET delivery_sent = TRUE WHERE event_id = %s", (event_id,))

    def bind_session(self, event_id: UUID) -> tuple[UUID, AdherenceSession]:
        """Для доставленного напоминания выдать один устойчивый UUID сессии."""
        session_id = uuid5(_SESSION_NAMESPACE, str(event_id))
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            row = tx.execute(
                """
                SELECT delivery_sent, session_id, status, patient_replies, skip_reason_tag, escalation
                FROM adherence_logs WHERE event_id = %s FOR UPDATE
                """,
                (event_id,),
            ).fetchone()
            if row is None:
                raise ReminderMissing("Событие напоминания не найдено.")
            delivered, bound, status, count, tag, escalation = row
            if not delivered:
                raise AdherenceLogConflict("Нужна подтверждённая отправка напоминания.")
            if bound is None:
                tx.execute("UPDATE adherence_logs SET session_id = %s WHERE event_id = %s", (session_id, event_id))
            elif bound != session_id:
                raise AdherenceLogConflict("Событие уже связано с другой сессией.")
        return session_id, _state(status, count, tag, escalation)

    def is_tracked(self, session_id: UUID) -> bool:
        return self.subject_for_session(session_id) is not None

    def subject_for_session(self, session_id: UUID) -> UUID | None:
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            row = tx.execute(
                "SELECT patient_id FROM adherence_logs WHERE session_id = %s", (session_id,),
            ).fetchone()
            return None if row is None else row[0]

    @staticmethod
    def _load_dialogue(tx: Connection, session_id: UUID, *, write: bool) -> tuple[UUID, TrackedDialogue] | None:
        lock = "FOR UPDATE" if write else "FOR SHARE"
        row = tx.execute(
            f"""
            SELECT event_id, patient_id, status, patient_replies, skip_reason_tag, escalation
            FROM adherence_logs WHERE session_id = %s {lock}
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        event_id, subject, *state_fields = row
        rows = tx.execute(
            "SELECT result FROM adherence_reply_receipts WHERE session_id = %s ORDER BY turn",
            (session_id,),
        ).fetchall()
        history = [StoredReply.model_validate(result) for (result,) in rows]
        return event_id, TrackedDialogue(subject, SessionRecord(current=_state(*state_fields), history=history))

    def read_dialogue(self, session_id: UUID) -> TrackedDialogue | None:
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            linked = self._load_dialogue(tx, session_id, write=False)
            return None if linked is None else linked[1]

    def commit_reply(
        self, session_id: UUID, base: AdherenceSession, reply: StoredReply,
    ) -> tuple[StoredReply, SessionRecord]:
        """Зафиксировать переход, квитанцию и возможный RED в одной транзакции."""
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            linked = self._load_dialogue(tx, session_id, write=True)
            if linked is None:
                raise AdherenceLogConflict("Событие диалога отсутствует в журнале.")
            event_id, dialogue = linked
            saved = dialogue.replay(reply)
            if saved is not None:
                return saved, dialogue.record
            if dialogue.record.current != base:
                raise AdherenceLogConflict("Состояние диалога изменилось. Повторите запрос.")

            result = reply.result
            if (
                base.state not in (AdherenceState.NUDGE_SENT, AdherenceState.CLARIFYING)
                or result.state not in _REPLY_STATUS
                or result.patient_replies != base.patient_replies + 1
            ):
                raise AdherenceLogConflict("Некорректный переход состояния диалога.")
            tx.execute(
                """
                UPDATE adherence_logs
                SET status = %s, skip_reason_tag = %s, escalation = %s, patient_replies = %s
                WHERE event_id = %s
                """,
                (_REPLY_STATUS[result.state], result.skip_reason_tag, result.escalation,
                 result.patient_replies, event_id),
            )
            tx.execute(
                """
                INSERT INTO adherence_reply_receipts (session_id, reply_id, turn, result)
                VALUES (%s, %s, %s, %s)
                """,
                (session_id, reply.reply_id, result.patient_replies, Jsonb(reply.model_dump(mode="json"))),
            )
            if result.escalation == EscalationReason.SYMPTOM_RED:
                PostgresRedAlerts.record_in(tx, event_id, session_id)
            return reply, SessionRecord(current=result, history=[*dialogue.record.history, reply])
