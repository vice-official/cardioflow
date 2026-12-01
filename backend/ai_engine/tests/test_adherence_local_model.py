import json

import pytest

from cardioflow.adherence import AdherenceAgentOutput
from cardioflow.adherence_evals import evaluate, load_dataset
from cardioflow.adherence_local_model import TRAINING_PATH, LocalInt8Classifier, TrainingCorpus


def test_local_model_uses_int8_and_evaluates_held_out_examples():
    cases = load_dataset()
    corpus = TrainingCorpus.model_validate_json(TRAINING_PATH.read_bytes())
    model = LocalInt8Classifier(corpus, evaluation_texts=[case.text for case in cases])

    assert model.scale > 0
    assert all(row.itemsize == 1 and all(-127 <= value <= 127 for value in row) for row in model.weights.values())
    report = evaluate(cases, model)
    assert report["classified"] == len(cases)
    assert report["tag_accuracy"] > 0.2
    assert report["template_violation_rate"] == 0.0
    example = AdherenceAgentOutput.model_validate_json(model("", "Аптека, таблетки кончились"))
    assert example.skip_reason_tag == "out_of_pills"


def test_local_model_rejects_leakage_and_abstains_without_terms():
    corpus = TrainingCorpus.model_validate_json(TRAINING_PATH.read_bytes())
    with pytest.raises(ValueError, match="отдельными"):
        LocalInt8Classifier(corpus, evaluation_texts=[corpus.examples["forgot"][0]])
    model = LocalInt8Classifier(corpus)
    report = AdherenceAgentOutput.model_validate(json.loads(model("", "ΩΩΩ")))
    assert report.skip_reason_tag == "other"
    assert report.confidence == 0


def test_shared_catalog_preserves_legacy_key_and_resolves_unseen_example_from_dataset():
    from cardioflow.adherence_examples import SYNTHETIC_CASES, classify_fixture, find_synthetic_case
    from cardioflow.adherence_privacy import redact_adherence_text

    assert find_synthetic_case(SYNTHETIC_CASES["forgot"]) == "forgot"
    case = next(case for case in load_dataset() if case.id == "side_effect-20")
    assert find_synthetic_case(case.text) == case.id
    classified = AdherenceAgentOutput.model_validate_json(classify_fixture("", redact_adherence_text(case.text)))
    assert classified.skip_reason_tag == case.expected_tag
    assert find_synthetic_case("Фраза вне синтетического каталога.") is None
