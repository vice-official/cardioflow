import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from pydantic import TypeAdapter

from cardioflow.doctor_inbox_demo import (
    OTHER_DOCTOR, SCHEMA, TARGET_DOCTOR, InboxDemoError, inbox_contains, iter_red_alerts,
    save_and_acknowledge,
)
from cardioflow.red_alerts_postgres import RedAlert


def test_consumer_commits_before_ack_and_retry_does_not_duplicate(tmp_path):
    path = tmp_path / "synthetic-inbox.sqlite"
    event_id, session_id = uuid4(), uuid4()
    alert = RedAlert(event_id, session_id, "RED", "pending", datetime.now(timezone.utc))
    calls = 0

    def acknowledge(request):
        nonlocal calls
        calls += 1
        assert str(event_id) in request.url.path
        with closing(sqlite3.connect(path)) as observer:
            assert inbox_contains(observer, TARGET_DOCTOR, event_id)
            assert not inbox_contains(observer, OTHER_DOCTOR, event_id)
        if calls == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=TypeAdapter(RedAlert).dump_json(
            RedAlert(event_id, session_id, "RED", "delivered", alert.created_at)
        ))

    with closing(sqlite3.connect(path)) as inbox, httpx.Client(
        base_url="http://test.invalid", transport=httpx.MockTransport(acknowledge),
    ) as api:
        inbox.executescript(SCHEMA)
        assert save_and_acknowledge(api, inbox, alert) is None
        assert calls == 0
        with inbox:
            inbox.execute(
                "INSERT INTO demo_doctor_assignments VALUES (?, ?)", (str(event_id), TARGET_DOCTOR)
            )

        with pytest.raises(httpx.HTTPStatusError):
            save_and_acknowledge(api, inbox, alert)
        assert save_and_acknowledge(api, inbox, alert) == TARGET_DOCTOR
        assert calls == 2
        assert inbox.execute("SELECT count(*) FROM demo_doctor_inbox").fetchone() == (1,)


def test_corrupt_sse_identifier_is_rejected():
    alert = RedAlert(uuid4(), uuid4(), "RED", "pending", datetime.now(timezone.utc))
    data = TypeAdapter(RedAlert).dump_json(alert).decode()
    with pytest.raises(InboxDemoError, match="различаются"):
        list(iter_red_alerts([f"id: {uuid4()}", "event: red-alert", f"data: {data}", ""]))
