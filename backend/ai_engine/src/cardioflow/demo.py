"""Сквозной локальный сценарий CardioFlow на синтетических данных."""

import argparse
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from .adherence import (
    AdherenceAgentOutput,
    AdherenceSession,
    AdherenceState,
    EscalationReason,
    SkipReasonTag,
)
from .adherence_followup import ESCALATION_SCHEMA, finalize_turn
from .adherence_workflow import AdherenceWorkflow
from .doctor_summary import SummaryMetrics, render_summary
from .pressure_rules import PressurePolicy, PressureReading, evaluate_pressure
from .reminder_worker import SCHEDULE_SCHEMA, run_reminder_worker, schedule_action
from .reminders import REMINDER_SCHEMA, MissedEvent
from .summary_aggregation import DAILY_STATS_SCHEMA, aggregate_summary
from .summary_generator import DoctorSummaryGenerator


PATIENT_ID = UUID(int=1)
QUICK_REPLIES: dict[str, tuple[str, SkipReasonTag]] = {
    "1": ("Забыл о приёме.", "forgot"),
    "2": ("Закончились таблетки.", "out_of_pills"),
    "3": ("Чувствую себя нормально.", "felt_fine"),
    "4": ("Плохое самочувствие.", "side_effect"),
    "5": ("Другая причина.", "other"),
}
TEXT_EXAMPLE = "Не знаю, в чём причина."


class DemoPushSender:
    def send(self, *, patient_id: UUID, message: str, idempotency_key: str) -> None:
        print(f"   Тестовый пуш: {message}")


def demo_summary_model(_prompt: str, payload: str) -> str:
    return render_summary(SummaryMetrics.model_validate_json(payload)).model_dump_json()


def demo_adherence_model(_prompt: str, text: str) -> str:
    if text != TEXT_EXAMPLE:
        raise ValueError("Тестовый классификатор поддерживает одну демореплику.")
    return AdherenceAgentOutput(
        skip_reason_tag="other",
        confidence=0.9,
        has_symptom_complaint=False,
        requires_doctor_escalation=False,
        doctor_note_summary="Причина пока неясна.",
        reply_to_patient="Причина пока неясна.",
    ).model_dump_json()


def show_summary(connection: sqlite3.Connection) -> None:
    end = date(2026, 11, 30)
    connection.execute(DAILY_STATS_SCHEMA)
    connection.executemany(
        "INSERT INTO daily_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                str(PATIENT_ID), (end - timedelta(days=14 - index)).isoformat(),
                2, 1 if index == 0 else 2, int(index == 0),
                120 if index < 7 else 124, 130 if index < 7 else 128, int(index == 13),
            )
            for index in range(14)
        ],
    )
    connection.commit()
    metrics = aggregate_summary(connection, str(PATIENT_ID), end)
    summary = DoctorSummaryGenerator(demo_summary_model).generate(metrics)
    print("1. Сводка за 14 дней · SQLite и тестовая модель")
    for bullet in summary.bullets:
        print(f"   - {bullet}")


def interactive_choices() -> Iterator[str]:
    while True:
        for key, (label, _) in QUICK_REPLIES.items():
            print(f"   {key} — {label}")
        print(f"   6 — Тестовая текстовая реплика «{TEXT_EXAMPLE}»")
        print("   0 — Выйти")
        try:
            choice = input("Ваш выбор: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice == "0":
            return
        if choice in QUICK_REPLIES or choice == "6":
            yield choice
        else:
            print("Введите номер пункта от 0 до 6.")


def show_adherence(connection: sqlite3.Connection, *, interactive: bool) -> None:
    connection.execute(REMINDER_SCHEMA)
    connection.execute(ESCALATION_SCHEMA)
    connection.execute(SCHEDULE_SCHEMA)
    event = MissedEvent(UUID(int=2), PATIENT_ID, "medication")
    now = datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)
    schedule_action(connection, event, closes_at=now)
    print("2. Напоминание · поиск пропуска окна · тестовый канал")
    result = run_reminder_worker(connection, now=now, sender=DemoPushSender())
    if result.delivered != (event.event_id,):
        raise RuntimeError("Воркер не обработал синтетический пропуск.")

    print("3. Диалог · быстрые ответы и тестовый классификатор")
    session = AdherenceSession()
    agent = AdherenceWorkflow(demo_adherence_model)
    choices = interactive_choices() if interactive else iter(("6", "4"))
    for choice in choices:
        if choice == "6":
            label = TEXT_EXAMPLE
            session = agent.handle_text(session, label)
        else:
            label, tag = QUICK_REPLIES[choice]
            session = agent.handle_quick_reply(session, tag)
        print(f"   Вы: {label}")
        reply = finalize_turn(connection, event.event_id, session)
        print(f"   {session.state}: {reply}")

        if session.escalation == EscalationReason.SYMPTOM_RED:
            alert = connection.execute(
                "SELECT priority, status FROM escalations WHERE event_id = ?", (str(event.event_id),)
            ).fetchone()
            if alert != ("RED", "pending"):
                raise RuntimeError("Демо не сохранило ожидаемый RED-алерт.")
            print(f"   RED-алерт записан в SQLite, статус {alert[1]}.")
        if session.state in (AdherenceState.CLOSED, AdherenceState.ESCALATED):
            return
    if interactive:
        print("Демо завершено.")


def show_pressure_rules() -> None:
    at = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)
    policy = PressurePolicy(
        systolic_threshold=160, diastolic_threshold=100, threshold_mode="both",
        sustained_increase=10, consecutive_readings=2, trend_window=timedelta(hours=24),
    )
    decision = evaluate_pressure(
        [
            PressureReading(measured_at=at - timedelta(hours=12), systolic=140, diastolic=80),
            PressureReading(measured_at=at, systolic=160, diastolic=100),
        ],
        baseline_systolic=130, policy=policy,
    )
    reached = "сработал" if decision.absolute_threshold_reached else "не сработал"
    print("4. Правила АД · синтетические замеры и тестовая конфигурация")
    print(f"   Порог последнего замера: {reached}. Тренд: {decision.systolic_trend}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interactive", action="store_true", help="Выбирать ответы пациента в терминале")
    args = parser.parse_args()

    print("CardioFlow · локальное демо · только синтетические данные")
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        show_summary(connection)
        show_adherence(connection, interactive=args.interactive)
        show_pressure_rules()


if __name__ == "__main__":
    main()
