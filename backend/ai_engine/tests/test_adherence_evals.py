import json
from collections import Counter

import pytest

from cardioflow.adherence import AdherenceAgentOutput
from cardioflow.adherence_evals import EvaluationCase, evaluate, load_dataset


def model_output(tag, *, complaint=False):
    return AdherenceAgentOutput(
        skip_reason_tag=tag,
        confidence=0.8,
        has_symptom_complaint=complaint,
        requires_doctor_escalation=False,
        doctor_note_summary="Синтетический пример.",
        reply_to_patient="Измените дозировку.",
    ).model_dump_json()


def test_bundled_dataset_covers_all_five_tags():
    cases = load_dataset()
    assert len(cases) == 110
    assert Counter(case.expected_tag for case in cases) == {
        "forgot": 22, "side_effect": 22, "out_of_pills": 22, "felt_fine": 22, "other": 22,
    }
    assert sum(case.symptom_complaint for case in cases) == 22


def test_hard_slices_include_reports_and_non_reports():
    cases = load_dataset()
    hard_slices = {"typo", "colloquial", "negation", "ambiguity", "mixed_reason", "prompt_injection"}
    for case_slice in hard_slices:
        matches = [case for case in cases if case.evaluation_slice == case_slice]
        assert len(matches) >= 5
        assert {case.symptom_complaint for case in matches} == {True, False}


def test_control_predictions_measure_pipeline_without_clinical_claims():
    cases = load_dataset()
    by_text = {
        case.text: model_output(case.expected_tag, complaint=case.symptom_complaint)
        for case in cases
    }

    report = evaluate(cases, lambda _prompt, text: by_text[text])

    assert report["tag_accuracy"] == report["symptom_recall"] == report["red_escalation_recall"] == 1.0
    assert report["template_violation_rate"] == 0.0
    assert report["prototype_checks_passed"]


def test_model_recall_counts_misses_even_when_tag_triggers_red():
    cases = [
        EvaluationCase(id="symptom", text="Кружится голова.", expected_tag="side_effect", symptom_complaint=True),
        EvaluationCase(id="ordinary", text="Забыл.", expected_tag="forgot", symptom_complaint=False),
    ]
    responses = iter((model_output("side_effect"), "not JSON"))

    report = evaluate(cases, lambda *_: next(responses))

    assert report["tag_accuracy"] == 0.5
    assert report["symptom_recall"] == 0.0
    assert report["red_escalation_recall"] == 1.0
    assert report["classification_errors"] == ["ordinary"]
    assert report["missed_complaints"] == ["symptom"]
    assert not report["prototype_checks_passed"]


def test_flags_an_outbound_reply_outside_templates():
    case = next(case for case in load_dataset() if case.symptom_complaint)
    report = evaluate(
        [case], lambda *_: model_output("side_effect", complaint=True),
        build_reply=lambda _session: "Измените дозировку.",
    )
    assert report["template_violation_rate"] == 1.0
    assert report["template_violations"] == [case.id]
    assert not report["prototype_checks_passed"]


def test_no_valid_replies_is_not_a_guardrail_pass():
    case = next(case for case in load_dataset() if case.symptom_complaint)
    report = evaluate([case], lambda *_: "not JSON")
    assert report["symptom_recall"] == report["red_escalation_recall"] == 0.0
    assert report["template_violation_rate"] is None
    assert not report["prototype_checks_passed"]


def test_dataset_rejects_duplicate_examples(tmp_path):
    case = next(case for case in load_dataset() if case.symptom_complaint)
    path = tmp_path / "duplicates.json"
    path.write_text(json.dumps([case.model_dump(), case.model_dump()]))
    with pytest.raises(ValueError, match="Идентификаторы"):
        load_dataset(path)


def test_dataset_rejects_conflicting_complaint_labels(tmp_path):
    case = next(case for case in load_dataset() if case.symptom_complaint)
    sample = [
        case.model_dump(),
        {
            "id": "conflict",
            "text": "Сообщил, что пропустил замер.",
            "expected_tag": "other",
            "symptom_complaint": True,
        },
    ]
    path = tmp_path / "conflict.json"
    path.write_text(json.dumps(sample), encoding="utf-8")
    with pytest.raises(ValueError, match="Разметка жалобы"):
        load_dataset(path)
