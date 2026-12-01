import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import UUID

import pytest

from cardioflow.reminder_worker import (
    SCHEDULE_SCHEMA,
    record_completion,
    run_reminder_worker,
    schedule_action,
)
from cardioflow.reminders import (
    REMINDER_SCHEMA, TEMPLATES, MissedEvent, PushDeliveryError, deliver_reminder, enqueue_reminder,
)


NOW = datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)
PATIENT = UUID(int=10)
MEDICATION = MissedEvent(UUID(int=1), PATIENT, "medication")
MEASUREMENT = MissedEvent(UUID(int=2), PATIENT, "measurement")


def create_schema(connection):
    connection.execute(REMINDER_SCHEMA)
    connection.execute(SCHEDULE_SCHEMA)


@pytest.fixture
def database():
    with closing(sqlite3.connect(":memory:")) as connection:
        create_schema(connection)
        yield connection


def test_worker_sends_only_closed_uncompleted_windows_once(database):
    future = MissedEvent(UUID(int=3), PATIENT, "measurement")
    completed = MissedEvent(UUID(int=4), PATIENT, "medication")
    schedule_action(database, MEDICATION, closes_at=NOW - timedelta(minutes=2))
    schedule_action(database, MEASUREMENT, closes_at=NOW)
    schedule_action(database, future, closes_at=NOW + timedelta(microseconds=1))
    schedule_action(database, completed, closes_at=NOW)
    record_completion(database, completed.event_id, completed_at=NOW - timedelta(minutes=3))
    sender = Mock()

    first = run_reminder_worker(database, now=NOW, sender=sender)
    second = run_reminder_worker(database, now=NOW, sender=sender)

    assert first.delivered == (MEDICATION.event_id, MEASUREMENT.event_id)
    assert first.retry_later == second.delivered == ()
    assert [call.kwargs["message"] for call in sender.send.call_args_list] == [
        TEMPLATES["medication"], TEMPLATES["measurement"],
    ]
    assert database.execute(
        "SELECT status, delivery_sent FROM adherence_logs ORDER BY event_id"
    ).fetchall() == [("pending", 1), ("pending", 1)]


def test_same_window_with_timezone_offset_is_idempotent(database):
    moscow_offset = timezone(timedelta(hours=3))
    local_close = NOW.astimezone(moscow_offset)
    schedule_action(database, MEDICATION, closes_at=local_close)
    schedule_action(database, MEDICATION, closes_at=NOW)
    sender = Mock()

    assert run_reminder_worker(
        database, now=NOW - timedelta(microseconds=1), sender=sender,
    ).delivered == ()
    sender.send.assert_not_called()
    assert run_reminder_worker(database, now=NOW, sender=sender).delivered == (MEDICATION.event_id,)


def test_failure_does_not_stop_other_reminders_and_retries_after_restart(tmp_path):
    path = tmp_path / "schedule.sqlite"
    sender = Mock()
    calls = {}

    def send(**kwargs):
        key = kwargs["idempotency_key"]
        calls[key] = calls.get(key, 0) + 1
        if key.endswith(str(MEDICATION.event_id)) and calls[key] == 1:
            raise PushDeliveryError("Временный сбой тестового канала.")

    sender.send.side_effect = send
    with closing(sqlite3.connect(path)) as database:
        create_schema(database)
        schedule_action(database, MEDICATION, closes_at=NOW)
        schedule_action(database, MEASUREMENT, closes_at=NOW)
        first = run_reminder_worker(database, now=NOW, sender=sender)
        assert first.delivered == (MEASUREMENT.event_id,)
        assert first.retry_later == (MEDICATION.event_id,)

    with closing(sqlite3.connect(path)) as database:
        second = run_reminder_worker(database, now=NOW + timedelta(seconds=1), sender=sender)
        assert second.delivered == (MEDICATION.event_id,)
        assert second.retry_later == ()
        assert database.execute(
            "SELECT delivery_sent FROM adherence_logs ORDER BY event_id"
        ).fetchall() == [(1,), (1,)]
    assert calls == {
        f"cardioflow-reminder:{MEDICATION.event_id}": 2,
        f"cardioflow-reminder:{MEASUREMENT.event_id}": 1,
    }


def test_late_checkin_prevents_retry(database):
    schedule_action(database, MEDICATION, closes_at=NOW)
    first_sender = Mock()
    first_sender.send.side_effect = TimeoutError("Не получено подтверждение.")
    assert run_reminder_worker(database, now=NOW, sender=first_sender).retry_later == (
        MEDICATION.event_id,
    )
    record_completion(database, MEDICATION.event_id, completed_at=NOW + timedelta(seconds=1))
    sender = Mock()

    result = run_reminder_worker(database, now=NOW + timedelta(seconds=2), sender=sender)

    assert result.delivered == result.retry_later == ()
    sender.send.assert_not_called()


def test_schedule_rejects_conflict_and_naive_datetime(database):
    with pytest.raises(ValueError, match="часовым поясом"):
        schedule_action(database, MEDICATION, closes_at=NOW.replace(tzinfo=None))
    schedule_action(database, MEDICATION, closes_at=NOW)
    with pytest.raises(ValueError, match="другим запланированным"):
        schedule_action(database, MEDICATION, closes_at=NOW + timedelta(hours=1))


def test_confirmed_notification_for_another_patient_is_a_conflict(database):
    conflicting = MissedEvent(MEDICATION.event_id, UUID(int=99), "medication")
    enqueue_reminder(database, conflicting)
    deliver_reminder(database, conflicting.event_id, Mock())
    schedule_action(database, MEDICATION, closes_at=NOW)
    sender = Mock()

    with pytest.raises(ValueError, match="другим событием"):
        run_reminder_worker(database, now=NOW, sender=sender)

    sender.send.assert_not_called()
    assert not database.in_transaction
