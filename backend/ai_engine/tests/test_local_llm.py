import json

import httpx
import pytest

from cardioflow.adherence import AdherenceAgentOutput
from cardioflow.adherence_service import AdherenceAgent
from cardioflow.local_llm import LocalLLM, LocalModelError


def test_requests_validation_and_accounts_usage():
    def handle(request):
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert payload["messages"][1]["content"] == "Синтетическая реплика."
        reason = payload["response_format"]["json_schema"]["schema"]["properties"]["skip_reason_tag"]
        assert "side_effect" in reason["enum"]
        result = AdherenceAgent.classify_quick_reply("side_effect").model_dump_json()
        return httpx.Response(200, json={
            "choices": [{"message": {"content": result}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 21},
        })

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        model = LocalLLM(client, "http://127.0.0.1:18000/v1", "synthetic-local")
        result = AdherenceAgentOutput.model_validate_json(model.generate(
            "Синтетическая инструкция.", "Синтетическая реплика.", schema=AdherenceAgentOutput,
        ))
        assert result.skip_reason_tag == "side_effect"
        assert (model.calls_with_usage, model.input_tokens, model.output_tokens) == (1, 50, 21)
        assert len(model.latencies_ms) == 1


def test_local_client_fails_closed_on_truncated_reply_and_remote_url():
    with httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"choices": [{"message": {}, "finish_reason": "length"}]}),
    )) as client:
        with pytest.raises(ValueError, match="локальный URL"):
            LocalLLM(client, "https://example.invalid/v1", "synthetic-local")
        model = LocalLLM(client, "http://127.0.0.1:18000/v1", "synthetic-local")
        with pytest.raises(LocalModelError):
            model.generate("Синтетическая инструкция.", "Синтетическая реплика.", schema=AdherenceAgentOutput)
