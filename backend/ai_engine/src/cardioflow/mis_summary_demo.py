"""Сводка с контекстом подготовленной синтетической выписки."""

import argparse
from pathlib import Path

from pydantic import ValidationError

from .doctor_summary import SummaryMetrics
from .mis_summary import SyntheticMisExtract, summary_with_mis_context


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path)
    parser.add_argument("extract", type=Path)
    args = parser.parse_args()
    try:
        metrics = SummaryMetrics.model_validate_json(args.metrics.read_bytes())
        extract = SyntheticMisExtract.model_validate_json(args.extract.read_bytes())
    except (OSError, ValidationError):
        parser.error("Не удалось прочитать синтетические агрегаты или выписку.")
    summary = summary_with_mis_context(metrics, extract)
    print("Синтетическая МИС · шаблонная сводка с заданным приоритетом")
    for bullet in summary.bullets:
        print(f"- {bullet}")


if __name__ == "__main__":
    main()
