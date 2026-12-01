import json

import pytest
from pydantic import ValidationError

from cardioflow.adherence import (
    MAX_PATIENT_REPLIES,
    AdherenceAgentOutput,
    AdherenceSession,
    AdherenceState,
    EscalationReason,
    InvalidAdherenceTransition,
)


SYNTHETIC_OUTPUT = {
    "skip_reason_tag": "forgot",
    "confidence": 0.9,
    "has_symptom_complaint": False,
    "requires_doctor_escalation": False,
    "doctor_note_summary": "Сообщил, что забыл о приёме.",
    "reply_to_patient": "Спасибо, что сообщили.",
}


def output(**overrides):
    return AdherenceAgentOutput.model_validate_json(json.dumps(SYNTHETIC_OUTPUT | overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        {"skip_reason_tag": "unknown"},
        {"confidence": -0.1},
        {"confidence": 1.1},
        {"confidence": "0.9"},
        {"has_symptom_complaint": "false"},
        {"doctor_note_summary": "а" * 201},
        {"reply_to_patient": "а" * 351},
        {"unexpected": True},
    ],
)
def test_rejects_invalid_classifier_output(overrides):
    with pytest.raises(ValidationError):
        output(**overrides)


@pytest.mark.parametrize("tag", ["forgot", "out_of_pills", "felt_fine"])
def test_known_reason_closes_after_first_reply(tag):
    session = AdherenceSession()
    assert session.state == AdherenceState.NUDGE_SENT

    classifying = session.begin_classification()
    assert classifying.state == AdherenceState.CLASSIFYING_REASON
    finished = classifying.complete_classification(output(skip_reason_tag=tag))

    assert finished.state == AdherenceState.CLOSED
    assert finished.patient_replies == 1
    assert finished.skip_reason_tag == tag
    assert finished.escalation is None


@pytest.mark.parametrize("second_tag", ["forgot", "other"])
def test_other_allows_one_clarification(second_tag):
    clarifying = AdherenceSession().begin_classification().complete_classification(
        output(skip_reason_tag="other")
    )
    assert clarifying.state == AdherenceState.CLARIFYING

    finished = clarifying.begin_classification().complete_classification(
        output(skip_reason_tag=second_tag)
    )

    assert finished.state == AdherenceState.CLOSED
    assert finished.patient_replies == 2
    assert finished.skip_reason_tag == second_tag


@pytest.mark.parametrize(
    "overrides",
    [
        {"skip_reason_tag": "other", "has_symptom_complaint": True},
        {"skip_reason_tag": "side_effect", "has_symptom_complaint": False},
    ],
)
def test_complaint_takes_precedence_over_other_flags(overrides):
    finished = AdherenceSession().begin_classification().complete_classification(output(**overrides))

    assert finished.state == AdherenceState.ESCALATED
    assert finished.skip_reason_tag == "side_effect"
    assert finished.escalation == EscalationReason.SYMPTOM_RED


def test_complaint_on_last_allowed_reply_still_escalates():
    session = AdherenceSession(
        state=AdherenceState.CLARIFYING, patient_replies=MAX_PATIENT_REPLIES - 1
    )
    finished = session.begin_classification().complete_classification(
        output(has_symptom_complaint=True)
    )
    assert finished.patient_replies == MAX_PATIENT_REPLIES
    assert finished.escalation == EscalationReason.SYMPTOM_RED


def test_model_flag_does_not_replace_confirmed_refusal_history():
    session = AdherenceSession().begin_classification()
    response = output(skip_reason_tag="felt_fine", requires_doctor_escalation=True)

    assert session.complete_classification(response).state == AdherenceState.CLOSED

    escalated = session.complete_classification(response, systematic_refusal_in_history=True)
    assert escalated.state == AdherenceState.ESCALATED
    assert escalated.escalation == EscalationReason.SYSTEMATIC_REFUSAL


def test_cannot_count_another_reply_while_classification_is_pending():
    classifying = AdherenceSession().begin_classification()
    with pytest.raises(InvalidAdherenceTransition):
        classifying.begin_classification()


@pytest.mark.parametrize("state", [AdherenceState.CLOSED, AdherenceState.ESCALATED])
def test_terminal_session_rejects_more_events(state):
    session = AdherenceSession(state=state)
    with pytest.raises(InvalidAdherenceTransition):
        session.begin_classification()
    with pytest.raises(InvalidAdherenceTransition):
        session.complete_classification(output())


def test_refuses_a_fourth_reply():
    session = AdherenceSession(
        state=AdherenceState.CLARIFYING, patient_replies=MAX_PATIENT_REPLIES
    )
    with pytest.raises(InvalidAdherenceTransition, match="лимит"):
        session.begin_classification()
