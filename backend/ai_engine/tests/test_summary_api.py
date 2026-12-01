import json
import sys
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from cardioflow.summary_api import app_from_env
from cardioflow.summary_openai import ModelOutput


ENDPOINT = "/internal/v1/doctor-summaries"


@pytest.fixture
def settings(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def payload():
    fixture = Path(__file__).parent / "fixtures" / "synthetic_summary_metrics.json"
    return {"synthetic": True, "metrics": json.loads(fixture.read_bytes())}


def test_backend_receives_four_template_bullets(settings, payload):
    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=settings, json=payload)
    assert response.status_code == 200
    assert response.json() == {
        "mode": "template",
        "bullets": [
            "Приверженность замерам — 87.5%.",
            "Пропуски приёма лекарств — 2.",
            "Изменение систолического АД утром — +3.5, вечером — -1.5 мм рт. ст.",
            "Срабатывания порогов тревоги — 0.",
        ],
    }


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
def test_missing_or_wrong_backend_token_is_rejected(settings, payload, headers):
    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=headers, json=payload)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("changes", [{"synthetic": False}, {"synthetic": "true"}, {"synthetic": 1}])
def test_rejects_input_without_strict_synthetic_declaration(settings, payload, changes):
    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=settings, json=payload | changes)
    assert response.status_code == 422


def test_validation_error_does_not_echo_input(settings, payload):
    payload["metrics"]["unexpected"] = "synthetic-string-to-be-rejected"
    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=settings, json=payload)
    assert response.status_code == 422
    assert response.json() == {"detail": "Некорректный запрос сводки."}
    assert "synthetic-string-to-be-rejected" not in response.text


def test_requires_backend_token_on_startup(monkeypatch):
    monkeypatch.delenv("CARDIOFLOW_API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="CARDIOFLOW_API_TOKEN"):
        app_from_env()


@pytest.mark.parametrize("wrong_value", [False, True])
def test_openai_mode_validates_provider_without_falling_back(
    settings, payload, monkeypatch, wrong_value
):
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "openai")
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODEL", "synthetic-test-model")
    monkeypatch.setenv("OPENAI_API_KEY", token_urlsafe(24))
    sdk = MagicMock()
    sdk_client = sdk.OpenAI.return_value.__enter__.return_value
    sdk_client.chat.completions.parse.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(
            refusal=None,
            parsed=ModelOutput(bullets=[
                f"Выполнено плановых замеров — {95 if wrong_value else 87.5}%.",
                "Пропуски приёма лекарств — 2.",
                "Динамика систолического АД утром — +3.5, вечером — -1.5 мм рт. ст.",
                "Срабатывания порогов тревоги — 0.",
            ]),
        ))],
    )
    monkeypatch.setitem(sys.modules, "openai", sdk)

    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=settings, json=payload)

    args = sdk_client.chat.completions.parse.call_args.kwargs
    assert args["model"] == "synthetic-test-model"
    assert json.loads(args["messages"][1]["content"]) == payload["metrics"]
    if wrong_value:
        assert response.status_code == 502
        assert "bullets" not in response.json()
    else:
        assert response.status_code == 200
        assert response.json()["mode"] == "openai"
        assert response.json()["bullets"][0] == "Выполнено плановых замеров — 87.5%."
