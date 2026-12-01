"""Один или повторяющиеся циклы напоминаний PostgreSQL для синтетического стенда."""

import argparse
import os
from datetime import datetime, timedelta, timezone
from math import isfinite
from time import sleep
from uuid import UUID

import httpx
import psycopg

from .adherence_postgres import PostgresAdherenceLog
from .push_http import HttpPushSender
from .reminder_worker import ReminderRun
from .reminders import MissedEvent, PushDeliveryError, PushSender


_DUE = """
    SELECT s.event_id, s.patient_id, s.kind
    FROM scheduled_actions AS s
    LEFT JOIN adherence_logs AS log ON log.event_id = s.event_id
    WHERE s.closes_at <= %(now)s
      AND (s.completed_at IS NULL OR s.completed_at > %(now)s)
      AND log.delivery_sent IS DISTINCT FROM TRUE
    ORDER BY s.closes_at, s.event_id
"""


def _require_aware(when: datetime) -> None:
    if when.utcoffset() is None:
        raise ValueError("Укажите время с часовым поясом.")


class PostgresReminderWorker:
    def __init__(self, dsn: str, sender: PushSender):
        self._dsn = dsn
        self._journal = PostgresAdherenceLog(dsn)
        self._sender = sender

    def _connect(self):
        return psycopg.connect(self._dsn, connect_timeout=2)

    def schedule(self, event: MissedEvent, *, closes_at: datetime) -> None:
        _require_aware(closes_at)
        expected = (event.patient_id, event.kind, closes_at)
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            tx.execute(
                """
                INSERT INTO scheduled_actions (event_id, patient_id, kind, closes_at)
                VALUES (%s, %s, %s, %s) ON CONFLICT (event_id) DO NOTHING
                """,
                (event.event_id, *expected),
            )
            saved = tx.execute(
                "SELECT patient_id, kind, closes_at FROM scheduled_actions WHERE event_id = %s",
                (event.event_id,),
            ).fetchone()
            if saved != expected:
                raise ValueError("UUID уже связан с другим расписанием.")

    def complete(self, event_id: UUID, *, completed_at: datetime) -> None:
        _require_aware(completed_at)
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            updated = tx.execute(
                """
                UPDATE scheduled_actions SET completed_at = LEAST(completed_at, %s)
                WHERE event_id = %s
                """,
                (completed_at, event_id),
            )
            if updated.rowcount != 1:
                raise LookupError("Запланированное действие не найдено.")

    def run(self, *, now: datetime) -> ReminderRun:
        _require_aware(now)
        with self._connect() as tx:
            tx.execute("SET LOCAL statement_timeout = '3s'")
            due = tx.execute(_DUE, {"now": now}).fetchall()
        delivered: list[UUID] = []
        retry_later: list[UUID] = []
        for action in due:
            event = MissedEvent(*action)
            self._journal.stage_reminder(event)
            with self._connect() as tx:
                tx.execute("SET LOCAL statement_timeout = '3s'")
                available = tx.execute(
                    """
                    SELECT completed_at IS NULL OR completed_at > %s
                    FROM scheduled_actions WHERE event_id = %s
                    """,
                    (now, event.event_id),
                ).fetchone()
            if available != (True,):
                continue
            try:
                self._journal.deliver_reminder(event.event_id, self._sender)
            except (OSError, PushDeliveryError):
                retry_later.append(event.event_id)
            else:
                delivered.append(event.event_id)
        return ReminderRun(tuple(delivered), tuple(retry_later))


class ConsoleTestPush:
    def send(self, *, patient_id: UUID, message: str, idempotency_key: str) -> None:
        print(f"Тестовый пуш {idempotency_key}: {message}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, help="Секунды между циклами. По умолчанию один цикл.")
    parser.add_argument("--http-push", action="store_true", help="Отправлять синтетические пуши в backend по HTTP.")
    parser.add_argument("--seed-demo", action="store_true", help="Добавить фиксированное синтетическое окно.")
    args = parser.parse_args()
    if args.interval is not None and (not isfinite(args.interval) or args.interval <= 0):
        parser.error("Интервал должен быть положительным конечным числом.")
    dsn = os.getenv("CARDIOFLOW_ALERTS_PG_DSN", "").strip()
    if not dsn:
        parser.error("Задайте CARDIOFLOW_ALERTS_PG_DSN тестовой базы.")
    try:
        with httpx.Client(trust_env=False) as client:
            sender: PushSender = ConsoleTestPush()
            if args.http_push:
                sender = HttpPushSender(
                    endpoint=os.getenv("CARDIOFLOW_PUSH_URL", "").strip(),
                    token=os.getenv("CARDIOFLOW_PUSH_TOKEN", "").strip(),
                    client=client,
                )
            worker = PostgresReminderWorker(dsn, sender)
            if args.seed_demo:
                worker.schedule(
                    MissedEvent(
                        UUID("00000000-0000-4000-8000-000000000501"),
                        UUID("00000000-0000-4000-8000-000000000502"), "medication",
                    ),
                    closes_at=datetime(2026, 11, 30, 18, tzinfo=timezone(timedelta(hours=3))),
                )
            while True:
                result = worker.run(now=datetime.now(timezone.utc))
                print(f"Синтетический цикл. Подтверждено: {len(result.delivered)}. Повторить: {len(result.retry_later)}.", flush=True)
                if args.interval is None:
                    return
                sleep(args.interval)
    except httpx.InvalidURL:
        parser.error("Некорректный URL пуш-адаптера.")
    except ValueError as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        return
    except psycopg.Error:
        parser.exit(1, "PostgreSQL для напоминаний недоступен или миграции не применены.\n")


if __name__ == "__main__":
    main()
