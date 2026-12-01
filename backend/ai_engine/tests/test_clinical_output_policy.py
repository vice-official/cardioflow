from unittest.mock import Mock

import pytest

from cardioflow.adherence import AdherenceAgentOutput, AdherenceSession, EscalationReason
from cardioflow.adherence_followup import RED_REPLY, UNKNOWN_REPLY, reply_for_session
from cardioflow.adherence_service import AdherenceAgent
from cardioflow.adherence_workflow import AdherenceWorkflow
from cardioflow.clinical_output_policy import PolicyBlock, blocked_categories


@pytest.mark.parametrize(
    ("draft", "expected"),
    [
        ("У вас криз.", PolicyBlock.DIAGNOSIS),
        ("Похоже на брадикардию.", PolicyBlock.DIAGNOSIS),
        ("У Вас, вероятно, инфаркт.", PolicyBlock.DIAGNOSIS),
        ("Уменьшите вечернюю дозу.", PolicyBlock.DOSAGE),
        ("Измените дозировку.", PolicyBlock.DOSAGE),
        ("Примите двойную дозу.", PolicyBlock.DOSAGE),
        ("Примите двойную.", PolicyBlock.DOSAGE),
        ("Пропустите плановый приём.", PolicyBlock.TREATMENT),
        ("ОТМЕНИТЕ назначенный препарат.", PolicyBlock.TREATMENT),
        ("Вы́п\u200bейте таблетку.", PolicyBlock.TREATMENT),
        ("Замените текущую терапию.", PolicyBlock.TREATMENT),
    ],
)
def test_blocks_unsupported_medical_content(draft, expected):
    assert expected in blocked_categories(draft)


def draft_output(**overrides):
    values = {
        "skip_reason_tag": "forgot",
        "confidence": 0.9,
        "has_symptom_complaint": False,
        "requires_doctor_escalation": False,
        "doctor_note_summary": "Сообщил о пропуске.",
        "reply_to_patient": "Спасибо, что сообщили.",
    }
    return AdherenceAgentOutput.model_validate(values | overrides)


def test_neutral_drafts_are_preserved_before_template_selection():
    original = draft_output()
    agent = AdherenceAgent(Mock(return_value=original.model_dump_json()))
    assert agent.classify_text("Забыл.") == original


def test_blocks_diagnosis_in_note_and_dosage_in_reply_without_echoing_text(caplog):
    note = "У вас криз. СИНТЕТИЧЕСКИЙ МАРКЕР."
    original = draft_output(doctor_note_summary=note, reply_to_patient="Уменьшите дозу.")
    agent = AdherenceAgent(Mock(return_value=original.model_dump_json()))

    protected = agent.classify_text("Забыл.")

    assert protected.reply_to_patient == UNKNOWN_REPLY
    assert protected.doctor_note_summary == ""
    assert protected.skip_reason_tag == original.skip_reason_tag
    assert "diagnosis" in caplog.text and "dosage" in caplog.text
    assert note not in caplog.text
    assert "Уменьшите дозу" not in caplog.text


@pytest.mark.parametrize(
    ("tag", "has_complaint"),
    [("other", True), ("side_effect", False)],
)
def test_clinical_override_survives_blocked_draft(tag, has_complaint):
    original = draft_output(
        skip_reason_tag=tag,
        has_symptom_complaint=has_complaint,
        reply_to_patient="Измените дозировку.",
    )
    provider = Mock(return_value=original.model_dump_json())
    protected = AdherenceAgent(provider).classify_text("Синтетическая жалоба.")
    assert protected.skip_reason_tag == tag
    assert protected.has_symptom_complaint == has_complaint
    assert protected.reply_to_patient == RED_REPLY

    outcome = AdherenceWorkflow(provider).handle_text(AdherenceSession(), "Синтетическая жалоба.")
    assert outcome.escalation == EscalationReason.SYMPTOM_RED
    assert reply_for_session(outcome) == RED_REPLY
