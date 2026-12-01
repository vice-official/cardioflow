"""Запуск шаблонной сводки на синтетических агрегатах."""

import argparse
from pathlib import Path

from pydantic import ValidationError

from .doctor_summary import SummaryMetrics, render_summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path, help="JSON с синтетическими агрегатами")
    args = parser.parse_args()

    try:
        metrics = SummaryMetrics.model_validate_json(args.metrics.read_bytes())
    except OSError as error:
        parser.error(f"Не удалось прочитать файл: {error.strerror}")
    except ValidationError as error:
        parser.error(f"Агрегаты не прошли проверку ({error.error_count()} ошибок)")

    print("Синтетические данные · шаблонная сводка за 14 дней")
    for bullet in render_summary(metrics).bullets:
        print(f"- {bullet}")


if __name__ == "__main__":
    main()
