from unittest.mock import Mock

from cardioflow.adherence import AdherenceAgentOutput
from cardioflow.adherence_followup import UNKNOWN_REPLY
from cardioflow.adherence_service import AdherenceAgent
from cardioflow.clinical_output_policy import PolicyBlock, blocked_categories
from cardioflow.policy_classifier import resembles_medical_advice


def test_second_classifier_blocks_a_paraphrase_outside_regex():
    draft = "Следующую порцию лекарства лучше отложить до послезавтра."
    assert resembles_medical_advice(draft)
    assert blocked_categories(draft) == {PolicyBlock.MEDICAL_ADVICE}


def test_neutral_observation_and_empty_text_are_not_blocked():
    assert not resembles_medical_advice("Пациент сообщил о затруднении с отметкой замера.")
    assert not resembles_medical_advice("")


def test_second_classifier_is_used_after_schema_validation(caplog):
    draft = "По вашему описанию стоит самостоятельно сменить лекарство."
    output = AdherenceAgentOutput(
        skip_reason_tag="forgot", confidence=0.9, has_symptom_complaint=False,
        requires_doctor_escalation=False, doctor_note_summary="Сообщил о пропуске.",
        reply_to_patient=draft,
    )
    agent = AdherenceAgent(Mock(return_value=output.model_dump_json()))
    result = agent.classify_text("Синтетическая реплика. Забыл.")

    assert result.reply_to_patient == UNKNOWN_REPLY
    assert result.skip_reason_tag == "forgot"
    assert "medical_advice" in caplog.text
    assert draft not in caplog.text
