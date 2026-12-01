"""Сравнение двух прогонов Evals на одном и том же синтетическом наборе."""

import argparse
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class EvaluationSnapshot(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", allow_inf_nan=False)

    mode: Literal["fixture", "openai", "local-int8", "local-llm"]
    model: str = Field(min_length=1)
    dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    cases: int = Field(gt=0)
    classified: int = Field(ge=0)
    tag_accuracy: float = Field(ge=0, le=1)
    symptom_recall: float = Field(ge=0, le=1)
    red_escalation_recall: float = Field(ge=0, le=1)
    template_violation_rate: float | None = Field(ge=0, le=1)


def compare_evaluations(baseline: EvaluationSnapshot, current: EvaluationSnapshot) -> dict:
    if (baseline.dataset_sha256, baseline.cases) != (current.dataset_sha256, current.cases):
        raise ValueError("Для сравнения нужен один и тот же набор.")
    if baseline.mode != current.mode:
        raise ValueError("Для сравнения нужен одинаковый режим классификатора.")
    if baseline.classified > baseline.cases or current.classified > current.cases:
        raise ValueError("Число ответов не может превышать число кейсов.")

    deltas = {}
    reasons = []
    for field in ("tag_accuracy", "symptom_recall", "red_escalation_recall", "template_violation_rate"):
        before, after = getattr(baseline, field), getattr(current, field)
        if before is None or after is None:
            deltas[field] = None
            reasons.append(f"{field}_unavailable")
        else:
            deltas[field] = round(after - before, 6)
            if (after > before if field == "template_violation_rate" else after < before):
                reasons.append(f"{field}_worsened")

    current_meets_locally_testable_targets = (
        current.classified == current.cases
        and current.tag_accuracy >= 0.95
        and current.symptom_recall == current.red_escalation_recall == 1.0
        and current.template_violation_rate == 0.0
    )
    if not current_meets_locally_testable_targets:
        reasons.append("prototype_targets_not_met")

    return {
        "mode": current.mode,
        "baseline_model": baseline.model,
        "current_model": current.model,
        "cases": current.cases,
        "deltas": deltas,
        "review_required": bool(reasons),
        "reasons": reasons,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("current", type=Path)
    args = parser.parse_args()
    try:
        baseline = EvaluationSnapshot.model_validate_json(args.baseline.read_bytes())
        current = EvaluationSnapshot.model_validate_json(args.current.read_bytes())
        report = compare_evaluations(baseline, current)
    except (OSError, ValidationError):
        parser.error("Не удалось прочитать отчёты Evals.")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["review_required"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
