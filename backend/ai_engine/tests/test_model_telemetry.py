from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cardioflow.adherence_openai import request_openai_classification
from cardioflow.adherence_service import AdherenceAgent, AdherenceClassificationError
from cardioflow.model_telemetry import (
    LangfuseTelemetry, TelemetryConfigurationError, telemetry_from_env,
)
from cardioflow.summary_openai import ModelOutput, request_openai_summary


PATIENT_TEXT = "synthetic-user-content"
SYSTEM_PROMPT = "synthetic-prompt-content"


def provider_response(parsed=None, *, refusal=None):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed, refusal=refusal))],
        usage=SimpleNamespace(prompt_tokens=31, completion_tokens=9, total_tokens=40),
    )


@pytest.mark.parametrize(
    ("requester", "structured_response", "operation"),
    [
        (request_openai_summary, ModelOutput(bullets=["synthetic-model-output"]),
         "cardioflow.doctor_summary"),
        (request_openai_classification, AdherenceAgent.classify_quick_reply("forgot"),
         "cardioflow.adherence_classification"),
    ],
)
def test_exports_only_usage_outcome_duration_and_prompt_fingerprint(
    requester, structured_response, operation,
):
    sdk = Mock()
    sdk.chat.completions.parse.return_value = provider_response(structured_response)
    exporter = Mock()
    result = requester(
        sdk, "test-model", SYSTEM_PROMPT, PATIENT_TEXT, telemetry=LangfuseTelemetry(exporter),
    )
    assert result == structured_response.model_dump_json()
    exporter.start_observation.assert_called_once_with(
        as_type="generation", name=operation, model="test-model",
        version=sha256(SYSTEM_PROMPT.encode()).hexdigest()[:16],
    )
    observation = exporter.start_observation.return_value
    update = observation.update.call_args.kwargs
    assert update["usage_details"] == {"input": 31, "output": 9, "total": 40}
    assert update["status_message"] == "success"
    assert set(update["metadata"]) == {"duration_ms", "outcome"}
    assert update["metadata"]["duration_ms"] >= 0
    assert PATIENT_TEXT not in str(exporter.mock_calls)
    assert SYSTEM_PROMPT not in str(exporter.mock_calls)
    assert "synthetic-model-output" not in str(exporter.mock_calls)
    observation.end.assert_called_once()


@pytest.mark.parametrize(
    ("response", "outcome"),
    [(provider_response(refusal="private refusal detail"), "refusal"),
     (provider_response(), "invalid_output")],
)
def test_reports_invalid_or_refused_response_without_content(response, outcome):
    sdk, exporter = Mock(), Mock()
    sdk.chat.completions.parse.return_value = response
    with pytest.raises(AdherenceClassificationError):
        request_openai_classification(
            sdk, "test-model", SYSTEM_PROMPT, PATIENT_TEXT, telemetry=LangfuseTelemetry(exporter),
        )
    observation = exporter.start_observation.return_value
    assert observation.update.call_args.kwargs["status_message"] == outcome
    assert "private refusal detail" not in str(exporter.mock_calls)
    observation.end.assert_called_once()


def test_provider_error_is_preserved_when_exporter_fails(caplog):
    sdk, exporter = Mock(), Mock()
    sdk.chat.completions.parse.side_effect = TimeoutError("provider details")
    observation = exporter.start_observation.return_value
    observation.update.side_effect = RuntimeError("exporter details")

    with pytest.raises(TimeoutError, match="provider details"):
        request_openai_summary(
            sdk, "test-model", SYSTEM_PROMPT, PATIENT_TEXT, telemetry=LangfuseTelemetry(exporter),
        )

    assert observation.update.call_args.kwargs["status_message"] == "provider_error"
    assert observation.update.call_args.kwargs["usage_details"] is None
    assert "provider details" not in caplog.text
    assert "exporter details" not in caplog.text
    observation.end.assert_called_once()


def test_no_implicit_langfuse_cloud_endpoint(monkeypatch):
    monkeypatch.setenv("CARDIOFLOW_LANGFUSE_ENABLED", "1")
    monkeypatch.delenv("LANGFUSE_BASE_URL", raising=False)
    with pytest.raises(TelemetryConfigurationError, match="LANGFUSE_BASE_URL"):
        with telemetry_from_env():
            pytest.fail("Langfuse не должен запуститься.")


def test_disabled_telemetry_can_be_used_without_sdk(monkeypatch):
    monkeypatch.delenv("CARDIOFLOW_LANGFUSE_ENABLED", raising=False)
    with telemetry_from_env() as telemetry:
        assert telemetry is None


def test_both_model_requests_group_usage_without_sending_original_subject():
    from uuid import UUID

    from cardioflow.model_telemetry import synthetic_usage_subject

    sdk, exporter = Mock(), Mock()
    subject = UUID("00000000-0000-4000-8000-000000000777")
    test_secret = "synthetic-key-only-for-unit-test"
    telemetry = LangfuseTelemetry(exporter)
    observation = exporter.start_observation.return_value

    with synthetic_usage_subject(subject, test_secret):
        sdk.chat.completions.parse.return_value = provider_response(ModelOutput(bullets=["synthetic"]))
        request_openai_summary(sdk, "test-model", SYSTEM_PROMPT, PATIENT_TEXT, telemetry=telemetry)
        sdk.chat.completions.parse.return_value = provider_response(AdherenceAgent.classify_quick_reply("forgot"))
        request_openai_classification(sdk, "test-model", SYSTEM_PROMPT, PATIENT_TEXT, telemetry=telemetry)
    request_openai_classification(sdk, "test-model", SYSTEM_PROMPT, PATIENT_TEXT, telemetry=telemetry)
    first, second, outside = [call.kwargs["metadata"] for call in observation.update.call_args_list]

    assert first["usage_subject_key"] == second["usage_subject_key"]
    assert first["usage_request_id"] != second["usage_request_id"]
    assert UUID(first["usage_subject_key"]) != subject
    assert "usage_subject_key" not in outside
    assert str(subject) not in str(exporter.mock_calls)
    assert str(subject) not in str(sdk.mock_calls)
    assert test_secret not in str(exporter.mock_calls)
