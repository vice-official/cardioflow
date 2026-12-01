import json
from unittest.mock import Mock

import pytest

from cardioflow.adherence import AdherenceSession, AdherenceState, EscalationReason, InvalidAdherenceTransition
from cardioflow.adherence_privacy import redact_adherence_text
from cardioflow.adherence_service import AdherenceAgent, AdherenceClassificationError


def model_response(tag, *, complaint=False):
    return json.dumps(
        {
            "skip_reason_tag": tag,
            "confidence": 0.9,
            "has_symptom_complaint": complaint,
            "requires_doctor_escalation": False,
            "doctor_note_summary": "Синтетический пример.",
            "reply_to_patient": "Измените дозировку.",
        }
    )


@pytest.mark.parametrize(
    ("source", "result"),
    [
        ("Тестовый контакт +7 (000) 000-00-00", "Тестовый контакт [PHONE]"),
        ("Тестовый адрес case@example.invalid", "Тестовый адрес [ID]"),
        ("ФИО: Тестовый Пациент; забыл", "[ID]; забыл"),
        ("Дата рождения: 01.01.2000; забыл", "[ID]; забыл"),
        ("Адрес: Тестовая улица, дом 1; забыл", "[ID]; забыл"),
        ("Номер 0000 0000 0000 0000; забыл", "Номер [ID]; забыл"),
        ("Замер 160/100; забыл", "Замер 160/100; забыл"),
    ],
)
def test_redacts_supported_formats(source, result):
    assert redact_adherence_text(source) == result


def test_text_is_cleaned_before_classifier_and_complaint_escalates():
    classify = Mock(return_value=model_response("other", complaint=True))
    result = AdherenceAgent(classify).handle_text(
        AdherenceSession(), "ФИО: Тестовый Пациент; кружится голова, +7 (000) 000-00-00"
    )
    assert classify.call_args.args[1] == "[ID]; кружится голова, [PHONE]"
    assert result.state == AdherenceState.ESCALATED
    assert result.skip_reason_tag == "side_effect"
    assert result.escalation == EscalationReason.SYMPTOM_RED


def test_text_then_quick_reply_reuses_same_dialog():
    classify = Mock(return_value=model_response("other"))
    agent = AdherenceAgent(classify)

    clarifying = agent.handle_text(AdherenceSession(), "Не знаю.")
    closed = agent.handle_quick_reply(clarifying, "out_of_pills")

    assert clarifying.state == AdherenceState.CLARIFYING
    assert closed.state == AdherenceState.CLOSED
    assert closed.patient_replies == 2
    assert closed.skip_reason_tag == "out_of_pills"
    classify.assert_called_once()


def test_quick_complaint_escalates_without_model():
    classify = Mock()
    result = AdherenceAgent(classify).handle_quick_reply(AdherenceSession(), "side_effect")
    assert result.escalation == EscalationReason.SYMPTOM_RED
    classify.assert_not_called()


@pytest.mark.parametrize("text", ["   ", "case@example.invalid", "+7 (000) 000-00-00"])
def test_empty_or_fully_redacted_text_does_not_call_model(text):
    classify = Mock()
    with pytest.raises(AdherenceClassificationError, match="нет текста"):
        AdherenceAgent(classify).handle_text(AdherenceSession(), text)
    classify.assert_not_called()


def test_invalid_json_does_not_advance_session():
    classify = Mock(side_effect=["не JSON", model_response("forgot")])
    agent = AdherenceAgent(classify)
    session = AdherenceSession()
    with pytest.raises(AdherenceClassificationError, match="JSON-контракт"):
        agent.handle_text(session, "Забыл")
    assert session.patient_replies == 0
    assert agent.handle_text(session, "Забыл").patient_replies == 1


def test_unknown_quick_reply_does_not_call_model():
    classify = Mock()
    with pytest.raises(AdherenceClassificationError, match="Неизвестный вариант"):
        AdherenceAgent(classify).handle_quick_reply(AdherenceSession(), "unknown")
    classify.assert_not_called()


def test_closed_session_does_not_call_model():
    classify = Mock()
    with pytest.raises(InvalidAdherenceTransition):
        AdherenceAgent(classify).handle_text(AdherenceSession(state=AdherenceState.CLOSED), "Забыл")
    classify.assert_not_called()


@pytest.mark.parametrize(
    ("synthetic_text", "expected"),
    [
        ("Паспорт: 0000 000000, кружится голова.", "[ID], кружится голова."),
        ("Паспорт № 0000 000000, кружится голова.", "[ID], кружится голова."),
        ("СНИЛС: 000-000-000 00, жалоб нет.", "[ID], жалоб нет."),
        ("Номер медкарты: 0000123; слабость.", "[ID]; слабость."),
        ("д. р.: 2000-01-01, тошнит.", "[ID], тошнит."),
        ("Дата рождения: 01.01.2000, забыл.", "[ID], забыл."),
        ("Тестовый контакт ca\u200bse@example.invalid; забыл.",
         "Тестовый контакт [ID]; забыл."),
    ],
)
def test_redacts_documents_without_erasing_adjacent_symptom(synthetic_text, expected):
    assert redact_adherence_text(synthetic_text) == expected
