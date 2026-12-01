"""Пример подключения backend к SSE на одном синтетическом событии."""

import argparse
import os
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from pydantic import TypeAdapter, ValidationError

from .red_alerts_postgres import RedAlert


STREAM_PATH = "/internal/v1/escalations/stream"
TARGET_DOCTOR = "doctor-demo-a"
OTHER_DOCTOR = "doctor-demo-b"

SCHEMA = """
CREATE TABLE IF NOT EXISTS demo_doctor_assignments (
    event_id TEXT PRIMARY KEY,
    doctor_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS demo_doctor_inbox (
    event_id TEXT PRIMARY KEY,
    doctor_id TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority = 'RED')
);
"""

_ALERT = TypeAdapter(RedAlert)


class InboxDemoError(RuntimeError):
    """Синтетический сценарий не завершился."""


def iter_red_alerts(lines: Iterable[str]) -> Iterator[RedAlert]:
    event_type = ""
    event_id = ""
    data: list[str] = []
    for line in lines:
        if line == "":
            if event_type == "stream-unavailable":
                raise InboxDemoError("Поток RED-алертов временно недоступен.")
            if event_type == "red-alert":
                try:
                    alert = _ALERT.validate_json("\n".join(data))
                except ValidationError:
                    raise InboxDemoError("Некорректный JSON RED-алерта.") from None
                if event_id != str(alert.event_id):
                    raise InboxDemoError("Идентификаторы в кадре SSE и JSON различаются.")
                yield alert
            event_type, event_id, data = "", "", []
            continue
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            event_type = value
        elif field == "id":
            event_id = value
        elif field == "data":
            data.append(value)


def save_and_acknowledge(
    api: httpx.Client, inbox: sqlite3.Connection, alert: RedAlert
) -> str | None:
    """Сначала сохранить уведомление для назначенного врача, затем отправить ACK."""
    with inbox:
        identifier = str(alert.event_id)
        assignment = inbox.execute(
            "SELECT doctor_id FROM demo_doctor_assignments WHERE event_id = ?", (identifier,)
        ).fetchone()
        if assignment is None:
            return None
        doctor_id = assignment[0]
        inbox.execute(
            """
            INSERT INTO demo_doctor_inbox (event_id, doctor_id, priority)
            VALUES (?, ?, ?)
            ON CONFLICT (event_id) DO NOTHING
            """,
            (identifier, doctor_id, alert.priority),
        )
        stored = inbox.execute(
            "SELECT doctor_id FROM demo_doctor_inbox WHERE event_id = ?", (identifier,)
        ).fetchone()
        if stored != (doctor_id,):
            raise InboxDemoError("Событие уже сохранено для другого получателя.")

    response = api.post(
        f"/internal/v1/escalations/{alert.event_id}/delivery-ack", json={"synthetic": True}
    )
    response.raise_for_status()
    acknowledged = _ALERT.validate_json(response.content)
    if acknowledged.event_id != alert.event_id or acknowledged.status != "delivered":
        raise InboxDemoError("Backend не получил подтверждение обработки.")
    return doctor_id


def inbox_contains(inbox: sqlite3.Connection, doctor_id: str, event_id: UUID) -> bool:
    return inbox.execute(
        "SELECT 1 FROM demo_doctor_inbox WHERE doctor_id = ? AND event_id = ?",
        (doctor_id, str(event_id)),
    ).fetchone() is not None


def run_demo(
    api: httpx.Client, inbox: sqlite3.Connection, *, scheduled_event_id: UUID | None = None,
) -> RedAlert:
    event_id = scheduled_event_id or uuid4()
    session_id = uuid4()
    if scheduled_event_id is not None:
        opened = api.put(f"/internal/v1/adherence/reminders/{event_id}/session", json={"synthetic": True})
        opened.raise_for_status()
        session_id = UUID(opened.json()["session_id"])
    inbox.executescript(SCHEMA)
    with inbox:
        inbox.execute(
            "INSERT INTO demo_doctor_assignments (event_id, doctor_id) VALUES (?, ?)",
            (str(event_id), TARGET_DOCTOR),
        )

    session_path = f"/internal/v1/adherence/sessions/{session_id}"
    if scheduled_event_id is None:
        api.put(session_path, json={"synthetic": True}).raise_for_status()
    complaint = api.post(f"{session_path}/quick-replies", json={
        "synthetic": True, "reply_id": str(uuid4()), "selection": "side_effect",
    })
    complaint.raise_for_status()
    if complaint.json().get("escalation") != "SYMPTOM_RED":
        raise InboxDemoError("Агент не вернул ожидаемое решение RED.")
    if scheduled_event_id is None:
        api.post(
            f"{session_path}/red-alert", json={"synthetic": True, "event_id": str(event_id)}
        ).raise_for_status()

    with api.stream("GET", STREAM_PATH) as response:
        response.raise_for_status()
        if response.headers.get("content-type", "").split(";")[0] != "text/event-stream":
            raise InboxDemoError("Сервис не вернул SSE-поток.")
        for alert in iter_red_alerts(response.iter_lines()):
            if alert.event_id == event_id and save_and_acknowledge(api, inbox, alert) == TARGET_DOCTOR:
                return alert
    raise InboxDemoError("Поток завершился до получения синтетического алерта.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", type=Path, required=True, help="Путь отдельной тестовой SQLite-базы")
    parser.add_argument("--port", type=int, default=8010, help="Локальный порт внутреннего API")
    parser.add_argument("--scheduled-event", type=UUID, help="UUID доставленного синтетического напоминания")
    args = parser.parse_args()
    token = os.getenv("CARDIOFLOW_API_TOKEN", "").strip()
    if not token:
        parser.error("Задайте CARDIOFLOW_API_TOKEN в окружении.")
    try:
        with closing(sqlite3.connect(args.inbox)) as inbox, httpx.Client(
            base_url=f"http://127.0.0.1:{args.port}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
            trust_env=False,
        ) as api:
            alert = run_demo(api, inbox, scheduled_event_id=args.scheduled_event)
            if not inbox_contains(inbox, TARGET_DOCTOR, alert.event_id):
                raise InboxDemoError("Алерт отсутствует в тестовом кабинете получателя.")
            if inbox_contains(inbox, OTHER_DOCTOR, alert.event_id):
                raise InboxDemoError("Алерт попал в чужой кабинет.")
    except (httpx.HTTPError, sqlite3.Error, ValidationError, InboxDemoError) as error:
        message = str(error) if isinstance(error, InboxDemoError) else type(error).__name__
        parser.exit(1, f"Демо остановлено: {message}.\n")

    print(f"Синтетический RED-алерт {alert.event_id} сохранён во входящих {TARGET_DOCTOR}.")
    print(f"Во входящих {OTHER_DOCTOR} этого алерта нет.")
    print("Backend отправил ACK. CardioFlow подтвердил статус delivered.")


if __name__ == "__main__":
    main()
