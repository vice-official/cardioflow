import os
import subprocess
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cardioflow.adherence import AdherenceAgentOutput, AdherenceSession, AdherenceState, EscalationReason
from cardioflow.adherence_openai import request_openai_classification
from cardioflow.adherence_service import AdherenceClassificationError
from cardioflow.adherence_workflow import AdherenceWorkflow


def test_graph_passes_cleaned_text_and_applies_openai_result():
    client = Mock()
    output = AdherenceAgentOutput(
        skip_reason_tag="other",
        confidence=0.8,
        has_symptom_complaint=True,
        requires_doctor_escalation=False,
        doctor_note_summary="Синтетическая жалоба.",
        reply_to_patient="Черновик.",
    )
    client.chat.completions.parse.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(refusal=None, parsed=output))]
    )
    classifier = partial(request_openai_classification, client, "test-model")

    result = AdherenceWorkflow(classifier).handle_text(
        AdherenceSession(), "Тестовый email case@example.invalid; кружится голова."
    )

    call = client.chat.completions.parse.call_args.kwargs
    assert call["model"] == "test-model"
    assert call["messages"][1] == {
        "role": "user", "content": "Тестовый email [ID]; кружится голова."
    }
    assert call["response_format"] is AdherenceAgentOutput
    assert result.state == AdherenceState.ESCALATED
    assert result.escalation == EscalationReason.SYMPTOM_RED


@pytest.mark.parametrize(
    "choices",
    [
        [],
        [SimpleNamespace(message=SimpleNamespace(refusal="Синтетический отказ.", parsed=None))],
        [SimpleNamespace(message=SimpleNamespace(refusal=None, parsed=None))],
    ],
)
def test_adapter_rejects_missing_structured_output(choices):
    client = Mock()
    client.chat.completions.parse.return_value = SimpleNamespace(choices=choices)

    with pytest.raises(AdherenceClassificationError):
        request_openai_classification(client, "test-model", "system", "Синтетическая реплика.")


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["forgot"], "Задайте OPENAI_API_KEY"),
        (["любой текст"], "invalid choice"),
    ],
)
def test_cli_reports_missing_credentials_and_only_accepts_named_cases(arguments, expected):
    root = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "PYTHONPATH": str(root / "src")}
    environment.pop("OPENAI_API_KEY", None)
    result = subprocess.run(
        [sys.executable, "-m", "cardioflow.adherence_openai", *arguments],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 2
    assert expected in result.stderr
    assert result.stdout == ""
