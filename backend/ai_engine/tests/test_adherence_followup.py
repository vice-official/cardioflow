import sqlite3
from contextlib import closing
from unittest.mock import Mock
from uuid import UUID

import pytest

from cardioflow.adherence import AdherenceAgentOutput, AdherenceSession
from cardioflow.adherence_followup import ESCALATION_SCHEMA, finalize_turn
from cardioflow.adherence_service import AdherenceAgent
from cardioflow.reminders import REMINDER_SCHEMA, MissedEvent, deliver_reminder, enqueue_reminder


EVENT = MissedEvent(UUID(int=1), UUID(int=2), "medication")


@pytest.fixture
def database():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(REMINDER_SCHEMA)
        connection.execute(ESCALATION_SCHEMA)
        yield connection


def test_complaint_records_red_once_and_uses_fixed_reply(database):
    enqueue_reminder(database, EVENT)
    deliver_reminder(database, EVENT.event_id, Mock())
    model_output = AdherenceAgentOutput(
        skip_reason_tag="forgot",
        confidence=0.8,
        has_symptom_complaint=True,
        requires_doctor_escalation=False,
        doctor_note_summary="Синтетический сценарий.",
        reply_to_patient="Измените дозировку.",
    )
    agent = AdherenceAgent(lambda *_: model_output.model_dump_json())
    session = agent.handle_text(AdherenceSession(), "Кружится голова.")

    first_reply = finalize_turn(database, EVENT.event_id, session)
    second_reply = finalize_turn(database, EVENT.event_id, session)

    assert first_reply == second_reply == "Спасибо, что сообщили о самочувствии."
    assert database.execute(
        "SELECT event_id, priority, status FROM escalations"
    ).fetchall() == [(str(EVENT.event_id), "RED", "pending")]


def test_lost_push_confirmation_does_not_block_alert(database):
    enqueue_reminder(database, EVENT)
    session = AdherenceAgent(Mock()).handle_quick_reply(AdherenceSession(), "side_effect")

    finalize_turn(database, EVENT.event_id, session)

    assert database.execute("SELECT priority FROM escalations").fetchall() == [("RED",)]


def test_unknown_event_cannot_create_unlinked_alert(database):
    session = AdherenceAgent(Mock()).handle_quick_reply(AdherenceSession(), "side_effect")
    with pytest.raises(LookupError, match="известное событие"):
        finalize_turn(database, EVENT.event_id, session)
    assert database.execute("SELECT COUNT(*) FROM escalations").fetchone() == (0,)


def test_regular_reply_creates_no_alert(database):
    session = AdherenceAgent(Mock()).handle_quick_reply(AdherenceSession(), "forgot")
    assert finalize_turn(database, EVENT.event_id, session) == "Спасибо, что сообщили причину пропуска."
    assert database.execute("SELECT COUNT(*) FROM escalations").fetchone() == (0,)
