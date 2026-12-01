import os
import subprocess
import sys
from pathlib import Path


def run_demo(*args: str, input_text: str | None = None) -> str:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "cardioflow.demo", *args],
        input=input_text,
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return result.stdout


def test_local_demo_shows_all_four_steps():
    stdout = run_demo()

    assert "только синтетические данные" in stdout
    assert "SQLite и тестовая модель" in stdout
    assert sum(line.startswith("   - ") for line in stdout.splitlines()) == 4
    assert "поиск пропуска окна" in stdout
    assert "Тестовый пуш" in stdout
    assert "CLARIFYING" in stdout
    assert "ESCALATED" in stdout
    assert "Правила АД · синтетические замеры и тестовая конфигурация" in stdout
    assert "Порог последнего замера: сработал. Тренд: TRIGGERED." in stdout
    assert "RED-алерт записан в SQLite, статус pending" in stdout


def test_interactive_demo_closes_after_known_reason():
    stdout = run_demo("--interactive", input_text="1\n")
    assert "Ваш выбор:" in stdout
    assert "Вы: Забыл о приёме." in stdout
    assert "CLOSED" in stdout
    assert "RED-алерт записан" not in stdout


def test_interactive_demo_clarifies_then_records_complaint():
    stdout = run_demo("--interactive", input_text="6\n4\n")
    assert stdout.count("Ваш выбор:") == 2
    assert stdout.index("CLARIFYING") < stdout.index("ESCALATED")
    assert "RED-алерт записан в SQLite, статус pending" in stdout


def test_interactive_demo_retries_invalid_choice_and_exits():
    stdout = run_demo("--interactive", input_text="99\n0\n")
    assert "Введите номер пункта от 0 до 6." in stdout
    assert stdout.count("Ваш выбор:") == 2
    assert "Демо завершено." in stdout
    assert "RED-алерт записан" not in stdout
