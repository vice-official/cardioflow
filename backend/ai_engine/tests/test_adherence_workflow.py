from unittest.mock import Mock

import pytest

from cardioflow.adherence import AdherenceAgentOutput, AdherenceSession, AdherenceState, EscalationReason
from cardioflow.adherence_service import AdherenceClassificationError
from cardioflow.adherence_workflow import AdherenceWorkflow


def other_response() -> str:
    return AdherenceAgentOutput(
        skip_reason_tag="other",
        confidence=0.9,
        has_symptom_complaint=False,
        requires_doctor_escalation=False,
        doctor_note_summary="Синтетический пример.",
        reply_to_patient="Спасибо за ответ.",
    ).model_dump_json()


def test_text_then_button_uses_shared_graph_and_preserves_escalation():
    classify = Mock(return_value=other_response())
    graph = AdherenceWorkflow(classify)
    first = graph.handle_text(
        AdherenceSession(), "Тестовый контакт case@example.invalid; не знаю."
    )
    second = graph.handle_quick_reply(first, "side_effect")

    assert first.state == AdherenceState.CLARIFYING
    assert second.state == AdherenceState.ESCALATED
    assert second.patient_replies == 2
    assert second.escalation == EscalationReason.SYMPTOM_RED
    classify.assert_called_once()
    assert classify.call_args.args[1] == "Тестовый контакт [ID]; не знаю."


def test_graph_can_process_buttons_without_configuring_text_provider():
    graph = AdherenceWorkflow()
    assert graph.handle_quick_reply(AdherenceSession(), "forgot").state == AdherenceState.CLOSED

    with pytest.raises(AdherenceClassificationError, match="не настроен"):
        graph.handle_text(AdherenceSession(), "Тестовая реплика.")


def test_invalid_text_classification_can_be_retried_with_same_session():
    graph = AdherenceWorkflow(Mock(side_effect=["invalid", other_response()]))
    session = AdherenceSession()
    with pytest.raises(AdherenceClassificationError, match="JSON-контракт"):
        graph.handle_text(session, "Не знаю.")

    assert session.state == AdherenceState.NUDGE_SENT
    assert graph.handle_text(session, "Не знаю.").patient_replies == 1


def test_clarification_prompts_include_state_without_previous_message():
    from cardioflow.adherence_service import AdherenceAgent

    calls = []

    def classify(prompt, text):
        calls.append((prompt, text))
        tag = "other" if len(calls) == 1 else "out_of_pills"
        return AdherenceAgent.classify_quick_reply(tag).model_dump_json()

    workflow = AdherenceWorkflow(classify)
    first = workflow.handle_text(AdherenceSession(), "Первая синтетическая реплика")
    second = workflow.handle_text(first, "Уточняющая синтетическая реплика")

    assert second.skip_reason_tag == "out_of_pills"
    assert "Ранее причина осталась неясной" not in calls[0][0]
    assert "Ранее причина осталась неясной" in calls[1][0]
    assert calls[0][1] not in calls[1][0]
