from pathlib import Path

import pytest

from cardioflow.adherence_evals import evaluation_dataset_hash, load_dataset
from cardioflow.quality_drift import EvaluationSnapshot, compare_evaluations


FIXTURES = Path(__file__).parent / "fixtures"


def snapshot(name):
    return EvaluationSnapshot.model_validate_json((FIXTURES / name).read_bytes())


def test_fingerprint_is_order_independent():
    cases = load_dataset()
    assert evaluation_dataset_hash(cases) == evaluation_dataset_hash(list(reversed(cases)))
    changed = [cases[0].model_copy(update={"text": cases[0].text + " Синтетическое уточнение."}), *cases[1:]]
    assert evaluation_dataset_hash(changed) != evaluation_dataset_hash(cases)


def test_detector_flags_quality_drop_without_calling_model():
    baseline = snapshot("synthetic_evaluation_baseline.json")
    current = snapshot("synthetic_evaluation_current.json")

    assert baseline.dataset_sha256 == evaluation_dataset_hash(load_dataset())
    result = compare_evaluations(baseline, current)
    assert result["mode"] == "fixture"
    assert result["deltas"]["tag_accuracy"] == -0.045455
    assert result["deltas"]["symptom_recall"] == -0.045455
    assert "symptom_recall_worsened" in result["reasons"]
    assert result["review_required"]
    assert not compare_evaluations(baseline, baseline)["review_required"]


def test_detector_requires_same_dataset_and_source():
    baseline = snapshot("synthetic_evaluation_baseline.json")
    with pytest.raises(ValueError, match="тот же набор"):
        compare_evaluations(baseline, baseline.model_copy(update={"dataset_sha256": "f" * 64}))
    with pytest.raises(ValueError, match="режим классификатора"):
        compare_evaluations(baseline, baseline.model_copy(update={"mode": "openai"}))
