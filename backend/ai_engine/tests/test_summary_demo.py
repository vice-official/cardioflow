import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_summary_metrics.json"


def run_demo(metrics_path):
    return subprocess.run(
        [sys.executable, "-m", "cardioflow.summary_demo", str(metrics_path)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
    )


def test_demo_prints_four_bullets():
    result = run_demo(FIXTURE)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "Синтетические данные · шаблонная сводка за 14 дней",
        "- Приверженность замерам — 87.5%.",
        "- Пропуски приёма лекарств — 2.",
        "- Изменение систолического АД утром — +3.5, вечером — -1.5 мм рт. ст.",
        "- Срабатывания порогов тревоги — 0.",
    ]


def test_demo_rejects_invalid_input(tmp_path):
    invalid = tmp_path / "invalid.json"
    invalid.write_text('{"days": 13}', encoding="utf-8")

    result = run_demo(invalid)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "Агрегаты не прошли проверку" in result.stderr
    assert "Traceback" not in result.stderr
