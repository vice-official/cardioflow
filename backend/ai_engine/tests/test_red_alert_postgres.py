import json
import os
import socket
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from secrets import token_urlsafe
from threading import Barrier, Thread
from time import monotonic, sleep
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
import pytest
import uvicorn
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from redis import Redis

from cardioflow.doctor_inbox_demo import OTHER_DOCTOR, TARGET_DOCTOR, inbox_contains, run_demo
from cardioflow.red_alerts_postgres import AlertConflict, PostgresRedAlerts
from cardioflow.summary_api import app_from_env


PREFIX = "/internal/v1/adherence/sessions"


@pytest.fixture
def postgres_dsn():
    dsn = os.getenv("CARDIOFLOW_TEST_PG_DSN")
    if not dsn:
        pytest.skip("Укажите CARDIOFLOW_TEST_PG_DSN для интеграционного теста.")
    schema = f"cf_test_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        test_dsn = make_conninfo(
            dsn, options=f"{conninfo_to_dict(dsn).get('options', '')} -c search_path={schema}".strip(),
        )
        migrations = sorted((Path(__file__).resolve().parents[1] / "sql").glob("*.sql"))
        try:
            with psycopg.connect(test_dsn) as test_connection:
                for migration in migrations:
                    test_connection.execute(migration.read_text(encoding="utf-8"))
            yield test_dsn
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def alert_api(postgres_dsn, monkeypatch):
    redis_url = os.getenv("CARDIOFLOW_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Укажите CARDIOFLOW_TEST_REDIS_URL для интеграционного теста.")
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODE", "disabled")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_REDIS_URL", redis_url)
    monkeypatch.setenv("CARDIOFLOW_ALERTS_PG_DSN", postgres_dsn)
    session_id = uuid4()
    with Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2) as redis:
        with TestClient(app_from_env()) as client:
            yield client, {"Authorization": f"Bearer {token}"}, session_id, redis
        redis.delete(f"chat:adherence:{session_id}")


def test_unconfigured_storage_returns_503(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.delenv("CARDIOFLOW_ALERTS_PG_DSN", raising=False)
    with TestClient(app_from_env()) as client:
        response = client.post(
            f"{PREFIX}/{uuid4()}/red-alert", headers={"Authorization": f"Bearer {token}"},
            json={"synthetic": True, "event_id": str(uuid4())},
        )
    assert response.status_code == 503


def test_api_persists_only_red_and_replays_after_redis_expiry(alert_api, postgres_dsn):
    client, headers, session_id, redis = alert_api
    path = f"{PREFIX}/{session_id}"
    event_id = uuid4()
    body = {"synthetic": True, "event_id": str(event_id)}
    assert client.post(f"{path}/red-alert", json=body).status_code == 401
    assert client.post(f"{path}/red-alert", headers=headers, json=body).status_code == 404
    client.put(path, headers=headers, json={"synthetic": True}).raise_for_status()
    assert client.post(f"{path}/red-alert", headers=headers, json=body).status_code == 409
    complaint = client.post(f"{path}/quick-replies", headers=headers, json={
        "synthetic": True, "reply_id": str(uuid4()), "selection": "side_effect",
    })
    assert complaint.status_code == 200 and complaint.json()["escalation"] == "SYMPTOM_RED"
    stored = client.post(f"{path}/red-alert", headers=headers, json=body)
    assert stored.status_code == 200
    assert stored.json()["status"] == "pending"
    assert stored.json()["priority"] == "RED"
    assert stored.json()["event_id"] == str(event_id)

    redis.pexpire(f"chat:adherence:{session_id}", 0)
    assert client.post(f"{path}/red-alert", headers=headers, json=body).json() == stored.json()
    assert client.post(
        f"{path}/red-alert", headers=headers, json=body | {"event_id": str(uuid4())},
    ).status_code == 409
    with psycopg.connect(postgres_dsn) as connection:
        assert connection.execute("SELECT event_id, session_id FROM escalations").fetchall() == [
            (event_id, session_id)
        ]


def test_concurrent_writes_preserve_one_alert(postgres_dsn):
    repository = PostgresRedAlerts(postgres_dsn)
    event_id, session_id = uuid4(), uuid4()
    gate = Barrier(2, timeout=5)

    def write():
        gate.wait()
        return repository.record(event_id, session_id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = [executor.submit(write) for _ in range(2)]
        assert first.result() == second.result()

    with pytest.raises(AlertConflict):
        repository.record(event_id, uuid4())
    with psycopg.connect(postgres_dsn) as connection:
        assert connection.execute("SELECT count(*) FROM escalations").fetchone() == (1,)


STREAM_PATH = "/internal/v1/escalations/stream"


def test_stream_and_ack_require_authentication(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.delenv("CARDIOFLOW_ALERTS_PG_DSN", raising=False)
    headers = {"Authorization": f"Bearer {token}"}
    ack_path = f"/internal/v1/escalations/{uuid4()}/delivery-ack"
    with TestClient(app_from_env()) as client:
        assert client.get(STREAM_PATH).status_code == 401
        assert client.post(ack_path, json={"synthetic": True}).status_code == 401
        assert client.get(STREAM_PATH, headers=headers).status_code == 503
        assert client.post(ack_path, headers=headers, json={"synthetic": True}).status_code == 503


@pytest.fixture
def live_alert_http(postgres_dsn, monkeypatch):
    if os.getenv("CARDIOFLOW_TEST_SSE") != "1":
        pytest.skip("Укажите CARDIOFLOW_TEST_SSE=1 для теста на локальном HTTP-сокете.")
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_JOURNAL", "1")
    monkeypatch.setenv("CARDIOFLOW_PRESSURE_ALERT_RULE", "either")
    monkeypatch.setenv("CARDIOFLOW_ALERTS_PG_DSN", postgres_dsn)
    redis_url = os.getenv("CARDIOFLOW_TEST_REDIS_URL")
    if redis_url:
        monkeypatch.setenv("CARDIOFLOW_ADHERENCE_REDIS_URL", redis_url)
    else:
        monkeypatch.delenv("CARDIOFLOW_ADHERENCE_REDIS_URL", raising=False)
    server = uvicorn.Server(uvicorn.Config(app_from_env(), log_level="error", ws="none"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        runner = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        runner.start()
        try:
            end = monotonic() + 5
            while not server.started and runner.is_alive() and monotonic() < end:
                sleep(0.01)
            assert server.started, "Uvicorn не запустился."
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=5,
                trust_env=False,
            ) as client:
                yield client
        finally:
            server.should_exit = True
            runner.join(timeout=5)
            assert not runner.is_alive(), "Uvicorn не остановился."


def read_red_event(lines):
    fields = {}
    for line in lines:
        if not line:
            if "data" in fields:
                assert fields["event"] == "red-alert"
                return fields["id"], json.loads(fields["data"])
            fields.clear()
        elif not line.startswith(":"):
            key, value = line.split(":", 1)
            fields[key] = value.lstrip()
    raise AssertionError("SSE завершился до получения алерта.")


def test_live_stream_replays_pending_and_stops_after_ack(postgres_dsn, live_alert_http):
    http = live_alert_http
    repository = PostgresRedAlerts(postgres_dsn)
    first = repository.record(uuid4(), uuid4())

    with http.stream("GET", STREAM_PATH) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].split(";")[0] == "text/event-stream"
        lines = response.iter_lines()
        identifier, body = read_red_event(lines)
        assert identifier == str(first.event_id) == body["event_id"]
        assert body["status"] == "pending"

        second = repository.record(uuid4(), uuid4())
        identifier, body = read_red_event(lines)
        assert identifier == str(second.event_id) == body["event_id"]

    with http.stream("GET", STREAM_PATH, headers={"Last-Event-ID": str(second.event_id)}) as response:
        identifier, _ = read_red_event(response.iter_lines())
        assert identifier == str(first.event_id)

    ack_path = f"/internal/v1/escalations/{first.event_id}/delivery-ack"
    ack = http.post(ack_path, json={"synthetic": True})
    assert ack.status_code == 200 and ack.json()["status"] == "delivered"
    assert http.post(ack_path, json={"synthetic": True}).json() == ack.json()
    assert http.post(
        f"/internal/v1/escalations/{uuid4()}/delivery-ack", json={"synthetic": True},
    ).status_code == 404

    with http.stream("GET", STREAM_PATH) as response:
        identifier, _ = read_red_event(response.iter_lines())
        assert identifier == str(second.event_id)


def test_live_complaint_reaches_only_assigned_doctors_inbox(postgres_dsn, live_alert_http, tmp_path):
    redis_url = os.getenv("CARDIOFLOW_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Укажите CARDIOFLOW_TEST_REDIS_URL для сквозного сценария.")
    database = tmp_path / "synthetic-doctor-inbox.sqlite"
    with closing(sqlite3.connect(database)) as inbox:
        alert = run_demo(live_alert_http, inbox)

    try:
        with closing(sqlite3.connect(database)) as inbox:
            assert inbox_contains(inbox, TARGET_DOCTOR, alert.event_id)
            assert not inbox_contains(inbox, OTHER_DOCTOR, alert.event_id)
        stored = PostgresRedAlerts(postgres_dsn).find(alert.event_id, alert.session_id)
        assert stored is not None and stored.status == "delivered"
    finally:
        with Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2) as redis:
            redis.delete(f"chat:adherence:{alert.session_id}")


def test_postgresql_worker_stages_and_retries_confirmed_delivery(postgres_dsn):
    from datetime import datetime, timedelta, timezone

    from cardioflow.reminder_postgres_worker import PostgresReminderWorker
    from cardioflow.reminders import MissedEvent, PushDeliveryError, TEMPLATES

    calls = []

    class TestPush:
        def send(self, **delivery):
            calls.append(delivery)
            if len(calls) == 1:
                raise PushDeliveryError("Тестовый сбой канала.")

    worker = PostgresReminderWorker(postgres_dsn, TestPush())
    now = datetime(2026, 11, 30, 17, tzinfo=timezone.utc)
    event = MissedEvent(uuid4(), uuid4(), "measurement")
    completed = MissedEvent(uuid4(), uuid4(), "medication")
    future = MissedEvent(uuid4(), uuid4(), "medication")
    worker.schedule(event, closes_at=now)
    worker.schedule(event, closes_at=now)
    worker.schedule(completed, closes_at=now)
    worker.schedule(future, closes_at=now + timedelta(minutes=1))
    worker.complete(completed.event_id, completed_at=now)
    worker.complete(completed.event_id, completed_at=now + timedelta(seconds=1))

    assert worker.run(now=now).retry_later == (event.event_id,)
    with psycopg.connect(postgres_dsn) as db:
        assert db.execute("SELECT event_id, status, delivery_sent FROM adherence_logs").fetchall() == [
            (event.event_id, "pending", False),
        ]
    assert worker.run(now=now).delivered == (event.event_id,)
    assert worker.run(now=now).delivered == ()
    assert calls == [{
        "patient_id": event.patient_id, "message": TEMPLATES["measurement"],
        "idempotency_key": f"cardioflow-reminder:{event.event_id}",
    }] * 2


@pytest.mark.parametrize("selection", ["forgot", "side_effect"])
def test_bound_session_persists_tag_and_red_atomically(alert_api, postgres_dsn, selection):
    from cardioflow.adherence_postgres import PostgresAdherenceLog
    from cardioflow.reminders import MissedEvent

    _client, headers, _legacy_session, redis = alert_api
    event = MissedEvent(uuid4(), uuid4(), "medication")
    repo = PostgresAdherenceLog(postgres_dsn)

    class TestPush:
        def send(self, **_delivery):
            pass

    with patch.dict(os.environ, CARDIOFLOW_ADHERENCE_JOURNAL="1"):
        app = app_from_env()
    bind = f"/internal/v1/adherence/reminders/{event.event_id}/session"
    with TestClient(app) as client:
        assert client.put(bind, headers=headers, json={"synthetic": True}).status_code == 404
        repo.stage_reminder(event)
        assert client.put(bind, headers=headers, json={"synthetic": True}).status_code == 409
        repo.deliver_reminder(event.event_id, TestPush())
        opened = client.put(bind, headers=headers, json={"synthetic": True})
        assert opened.status_code == 200
        session_id = opened.json()["session_id"]
        key = f"chat:adherence:{session_id}"
        try:
            path = f"{PREFIX}/{session_id}"
            clarify = {"synthetic": True, "reply_id": str(uuid4()), "selection": "other"}
            end = {"synthetic": True, "reply_id": str(uuid4()), "selection": selection}
            assert client.post(f"{path}/quick-replies", headers=headers, json=clarify).json()["state"] == "CLARIFYING"
            with patch.object(PostgresAdherenceLog, "commit_reply", side_effect=psycopg.OperationalError):
                assert client.post(f"{path}/quick-replies", headers=headers, json=end).status_code == 503
            with psycopg.connect(postgres_dsn) as db:
                assert db.execute("SELECT status FROM adherence_logs").fetchone() == ("clarifying",)
                assert db.execute("SELECT count(*) FROM escalations").fetchone() == (0,)
            redis.delete(key)
            result = client.post(f"{path}/quick-replies", headers=headers, json=end)
            assert result.status_code == 200
            assert client.post(f"{path}/quick-replies", headers=headers, json=clarify).status_code == 200
            assert client.post(f"{path}/quick-replies", headers=headers, json=end).json() == result.json()
            red = selection == "side_effect"
            with psycopg.connect(postgres_dsn) as db:
                assert db.execute(
                    "SELECT status, skip_reason_tag, patient_replies FROM adherence_logs",
                ).fetchone() == ("escalated" if red else "closed", selection, 2)
                assert db.execute("SELECT event_id FROM escalations").fetchall() == (
                    [(event.event_id,)] if red else []
                )
            redis.delete(key)
            assert client.post(f"{path}/quick-replies", headers=headers, json=clarify).json()["state"] == "CLARIFYING"
            assert client.post(f"{path}/quick-replies", headers=headers, json=end).json() == result.json()
            assert client.post(
                f"{path}/quick-replies", headers=headers, json=end | {"selection": "out_of_pills"},
            ).status_code == 409
            assert json.loads(redis.get(key))["current"]["state"] == result.json()["state"]
            redis.delete(key)
            restored = client.put(bind, headers=headers, json={"synthetic": True}).json()["session"]
            assert restored["skip_reason_tag"] == selection
            assert restored["state"] == result.json()["state"]
            assert client.put(path, headers=headers, json={"synthetic": True}).status_code == 409
        finally:
            redis.delete(key)


def test_pressure_routes_once_and_delivers_through_real_sse(live_alert_http, postgres_dsn):
    route = "/internal/v1/pressure/route"
    fixture = Path(__file__).parent / "fixtures" / "synthetic_pressure_request.json"
    payload = json.loads(fixture.read_text())
    unaffected_id, routed_id = uuid4(), uuid4()
    normal = payload | {
        "event_id": str(unaffected_id),
        "policy": payload["policy"] | {
            "systolic_threshold": 999, "diastolic_threshold": 999, "sustained_increase": 999,
        },
    }
    response = live_alert_http.post(route, json=normal)
    response.raise_for_status()
    assert response.json()["alert"] is None

    triggered = payload | {"event_id": str(routed_id)}
    response = live_alert_http.post(route, json=triggered)
    response.raise_for_status()
    alert = response.json()["alert"]
    assert (alert["event_id"], alert["session_id"], alert["pressure_trigger"]) == (str(routed_id), None, "BOTH")
    assert live_alert_http.post(route, json=triggered).json()["alert"] == alert
    assert live_alert_http.post(route, json=normal | {"event_id": str(routed_id)}).status_code == 409

    with live_alert_http.stream("GET", STREAM_PATH) as response:
        response.raise_for_status()
        identifier, streamed = read_red_event(response.iter_lines())
        assert identifier == str(routed_id)
        assert streamed == alert
    ack = live_alert_http.post(f"/internal/v1/escalations/{routed_id}/delivery-ack", json={"synthetic": True})
    ack.raise_for_status()
    assert ack.json()["status"] == "delivered"
    with psycopg.connect(postgres_dsn) as db:
        assert db.execute("SELECT event_id FROM escalations").fetchall() == [(routed_id,)]


def test_red_conflict_rolls_back_adherence_tag(postgres_dsn):
    from cardioflow.adherence import AdherenceSession
    from cardioflow.adherence_postgres import PostgresAdherenceLog
    from cardioflow.adherence_service import AdherenceAgent
    from cardioflow.adherence_turn import StoredReply
    from cardioflow.reminders import MissedEvent

    event = MissedEvent(uuid4(), uuid4(), "medication")
    repo = PostgresAdherenceLog(postgres_dsn)
    repo.stage_reminder(event)

    class TestPush:
        def send(self, **_delivery):
            pass

    repo.deliver_reminder(event.event_id, TestPush())
    session_id, initial = repo.bind_session(event.event_id)
    conflicting = PostgresRedAlerts(postgres_dsn).record(event.event_id, uuid4())
    result = AdherenceAgent.handle_quick_reply(AdherenceSession(), "side_effect")
    reply = StoredReply(reply_id=uuid4(), selection="side_effect", systematic_refusal_in_history=False, result=result)
    with pytest.raises(AlertConflict):
        repo.commit_reply(session_id, initial, reply)

    assert repo.bind_session(event.event_id) == (session_id, initial)
    with psycopg.connect(postgres_dsn) as db:
        assert db.execute("SELECT count(*) FROM adherence_reply_receipts").fetchone() == (0,)
        assert db.execute("SELECT event_id, session_id FROM escalations").fetchall() == [
            (conflicting.event_id, conflicting.session_id),
        ]



def test_live_worker_to_doctors_inbox_with_automatic_alert(postgres_dsn, live_alert_http, tmp_path):
    from datetime import datetime, timezone

    from cardioflow.reminder_postgres_worker import ConsoleTestPush, PostgresReminderWorker
    from cardioflow.reminders import MissedEvent

    redis_url = os.getenv("CARDIOFLOW_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Укажите CARDIOFLOW_TEST_REDIS_URL для сквозного сценария.")
    event = MissedEvent(uuid4(), uuid4(), "medication")
    worker = PostgresReminderWorker(postgres_dsn, ConsoleTestPush())
    now = datetime(2026, 11, 30, 17, tzinfo=timezone.utc)
    worker.schedule(event, closes_at=now)
    assert worker.run(now=now).delivered == (event.event_id,)

    with closing(sqlite3.connect(tmp_path / "new-flow.sqlite")) as inbox:
        alert = run_demo(live_alert_http, inbox, scheduled_event_id=event.event_id)
        try:
            assert alert.event_id == event.event_id
            assert inbox_contains(inbox, TARGET_DOCTOR, alert.event_id)
            assert not inbox_contains(inbox, OTHER_DOCTOR, alert.event_id)
            stored = PostgresRedAlerts(postgres_dsn).find(alert.event_id, alert.session_id)
            assert stored is not None and stored.status == "delivered"
        finally:
            with Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2) as redis:
                redis.delete(f"chat:adherence:{alert.session_id}")


def test_tracked_receipt_commits_once_under_concurrent_retry(postgres_dsn):
    from cardioflow.adherence_postgres import PostgresAdherenceLog
    from cardioflow.adherence_service import AdherenceAgent
    from cardioflow.adherence_turn import StoredReply
    from cardioflow.reminder_postgres_worker import ConsoleTestPush
    from cardioflow.reminders import MissedEvent

    event = MissedEvent(uuid4(), uuid4(), "medication")
    repo = PostgresAdherenceLog(postgres_dsn)
    repo.stage_reminder(event)
    repo.deliver_reminder(event.event_id, ConsoleTestPush())
    session, initial = repo.bind_session(event.event_id)
    planned = StoredReply(
        reply_id=uuid4(), selection="side_effect", systematic_refusal_in_history=False,
        result=AdherenceAgent.handle_quick_reply(initial, "side_effect"),
    )
    gate = Barrier(2, timeout=5)

    def commit():
        gate.wait()
        return repo.commit_reply(session, initial, planned)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = [executor.submit(commit) for _ in range(2)]
        assert first.result() == second.result()

    with psycopg.connect(postgres_dsn) as db:
        assert db.execute("SELECT reply_id FROM adherence_reply_receipts").fetchall() == [(planned.reply_id,)]
        assert db.execute("SELECT event_id FROM escalations").fetchall() == [(event.event_id,)]


def test_tracked_text_reply_stays_committed_when_redis_is_unavailable(alert_api, postgres_dsn):
    from redis.exceptions import ConnectionError as RedisConnectionError

    from cardioflow.adherence_examples import SYNTHETIC_CASES
    from cardioflow.adherence_postgres import PostgresAdherenceLog
    from cardioflow.reminder_postgres_worker import ConsoleTestPush
    from cardioflow.reminders import MissedEvent

    _client, headers, _legacy_id, redis = alert_api
    event = MissedEvent(uuid4(), uuid4(), "medication")
    repo = PostgresAdherenceLog(postgres_dsn)
    repo.stage_reminder(event)
    repo.deliver_reminder(event.event_id, ConsoleTestPush())

    with patch.dict(os.environ, CARDIOFLOW_ADHERENCE_JOURNAL="1", CARDIOFLOW_ADHERENCE_MODE="fixture"):
        app = app_from_env()
    bind = f"/internal/v1/adherence/reminders/{event.event_id}/session"
    with TestClient(app) as client:
        opened = client.put(bind, headers=headers, json={"synthetic": True})
        opened.raise_for_status()
        session_id = opened.json()["session_id"]
        key = f"chat:adherence:{session_id}"
        store = app.state.adherence_store
        route = f"{PREFIX}/{session_id}/text-replies"
        body = {"synthetic": True, "reply_id": str(uuid4()), "text": SYNTHETIC_CASES["side-effect"]}
        redis.delete(key)
        try:
            with patch.object(store, "publish_tracked", side_effect=RedisConnectionError):
                first = client.post(route, headers=headers, json=body)
            first.raise_for_status()
            assert first.json()["state"] == "ESCALATED"
            assert redis.get(key) is None

            with patch.object(store, "plan_reply", side_effect=AssertionError("Повторный вызов классификатора")):
                again = client.post(route, headers=headers, json=body)
            assert again.json() == first.json()
            assert json.loads(redis.get(key))["current"]["state"] == "ESCALATED"
            with psycopg.connect(postgres_dsn) as db:
                (receipt,) = db.execute("SELECT result FROM adherence_reply_receipts").fetchone()
                assert receipt["text_case"] == "side-effect"
                assert body["text"] not in json.dumps(receipt, ensure_ascii=False)
                assert db.execute("SELECT count(*) FROM escalations").fetchone() == (1,)
        finally:
            redis.delete(key)
