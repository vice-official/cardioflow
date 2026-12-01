import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cardioflow.doctor_summary import SummaryMetrics
from cardioflow.summary_generator import DoctorSummaryGenerator, SummaryGenerationError
from cardioflow.summary_openai import ModelOutput, request_openai_summary


BULLETS = (
    "Выполнено плановых замеров — 87,5%.",
    "Пропущено приёмов лекарств — 2.",
    "Динамика систолического АД утром — +3,5, вечером — −1,5 мм рт. ст.",
    "Зафиксировано пороговых алертов — 0.",
)


@pytest.fixture
def metrics():
    path = Path(__file__).parent / "fixtures" / "synthetic_summary_metrics.json"
    return SummaryMetrics.model_validate_json(path.read_bytes())


def test_returns_validated_model_text(metrics):
    request = Mock(return_value=json.dumps({"bullets": BULLETS}))
    assert DoctorSummaryGenerator(request).generate(metrics).bullets == BULLETS
    prompt, payload = request.call_args.args
    assert "до 15 слов" in prompt
    assert json.loads(payload) == metrics.model_dump()


@pytest.mark.parametrize(
    ("position", "replacement"),
    [
        (0, "Выполнено плановых замеров — 95%."),
        (0, "Выполнено плановых замеров — 8e99999999999999999999%."),
        (1, "Пропущено приёмов лекарств — 0."),
        (2, "Динамика систолического АД утром — −1,5, вечером — +3,5 мм рт. ст."),
        (2, "Динамика систолического АД утром — +3,5, вечером — +1,5 мм рт. ст."),
        (3, "Зафиксировано пороговых алертов — 0. Измените лечение."),
    ],
)
def test_rejects_changed_facts_or_extra_advice(metrics, position, replacement):
    bullets = list(BULLETS)
    bullets[position] = replacement
    with pytest.raises(SummaryGenerationError):
        DoctorSummaryGenerator(lambda *_: json.dumps({"bullets": bullets})).generate(metrics)


@pytest.mark.parametrize("response", ["не JSON", json.dumps({"bullets": BULLETS[:3]})])
def test_rejects_invalid_structure(metrics, response):
    with pytest.raises(SummaryGenerationError, match="схемы"):
        DoctorSummaryGenerator(lambda *_: response).generate(metrics)


def test_openai_adapter_requests_structured_output():
    client = Mock()
    client.chat.completions.parse.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(
            refusal=None, parsed=ModelOutput(bullets=list(BULLETS))
        ))]
    )
    response = request_openai_summary(client, "test-model", "prompt", "{}")
    assert json.loads(response) == {"bullets": list(BULLETS)}
    assert client.chat.completions.parse.call_args.kwargs["response_format"] is ModelOutput


def test_openai_adapter_rejects_refusal():
    client = Mock()
    client.chat.completions.parse.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(refusal="refused", parsed=None))]
    )
    with pytest.raises(SummaryGenerationError):
        request_openai_summary(client, "test-model", "prompt", "{}")
