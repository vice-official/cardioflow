import sqlite3
from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest

from cardioflow.reminders import (
    REMINDER_SCHEMA,
    MissedEvent,
    deliver_reminder,
    enqueue_reminder,
)


EVENT = MissedEvent(UUID(int=1), UUID(int=2), "medication")


@pytest.fixture
def database():
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute(REMINDER_SCHEMA)
        yield connection
    finally:
        connection.close()


def test_medication_reminder_records_pending_and_sends_once(database):
    sender = Mock()

    enqueue_reminder(database, EVENT)
    enqueue_reminder(database, EVENT)
    deliver_reminder(database, EVENT.event_id, sender)
    deliver_reminder(database, EVENT.event_id, sender)

    assert database.execute(
        "SELECT status, delivery_sent FROM adherence_logs"
    ).fetchall() == [("pending", 1)]
    sender.send.assert_called_once_with(
        patient_id=EVENT.patient_id,
        message="Добрый вечер! Не видим отметку о приеме лекарств. Все в порядке?",
        idempotency_key=f"cardioflow-reminder:{EVENT.event_id}",
    )


def test_measurement_reminder_has_its_own_template(database):
    event = replace(EVENT, kind="measurement")
    sender = Mock()

    enqueue_reminder(database, event)
    deliver_reminder(database, event.event_id, sender)

    assert sender.send.call_args.kwargs["message"] == (
        "Не видим отметку о плановом замере давления. Всё в порядке?"
    )


def test_retry_after_lost_confirmation_uses_same_key(tmp_path):
    path = tmp_path / "reminders.sqlite"
    sender = Mock()
    accepted = set()

    def simulate_provider(**kwargs):
        key = kwargs["idempotency_key"]
        if key not in accepted:
            accepted.add(key)
            raise TimeoutError("Тестовый канал принял пуш, подтверждение потерялось.")

    sender.send.side_effect = simulate_provider
    connection = sqlite3.connect(path)
    try:
        connection.execute(REMINDER_SCHEMA)
        enqueue_reminder(connection, EVENT)
        with pytest.raises(TimeoutError):
            deliver_reminder(connection, EVENT.event_id, sender)
        assert connection.execute(
            "SELECT status, delivery_sent FROM adherence_logs"
        ).fetchone() == ("pending", 0)
    finally:
        connection.close()

    connection = sqlite3.connect(path)
    try:
        deliver_reminder(connection, EVENT.event_id, sender)
        assert connection.execute(
            "SELECT status, delivery_sent FROM adherence_logs"
        ).fetchone() == ("pending", 1)
    finally:
        connection.close()

    first_call, retry = sender.send.call_args_list
    assert first_call == retry
    assert len(accepted) == 1


def test_conflicting_duplicate_does_not_change_original_event(database):
    enqueue_reminder(database, EVENT)
    with pytest.raises(ValueError, match="другим событием"):
        enqueue_reminder(database, replace(EVENT, patient_id=UUID(int=3)))
    assert database.execute(
        "SELECT patient_id, kind FROM adherence_logs"
    ).fetchall() == [(str(EVENT.patient_id), "medication")]


def test_unknown_event_is_not_sent(database):
    sender = Mock()
    with pytest.raises(LookupError):
        deliver_reminder(database, EVENT.event_id, sender)
    sender.send.assert_not_called()
