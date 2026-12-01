from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from cardioflow.summary_api import app_from_env


ENDPOINT = "/internal/v1/adherence/quick-replies"
FIRST_REPLY = {"synthetic": True, "state": "NUDGE_SENT", "selection": "forgot"}


@pytest.fixture
def api(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    with TestClient(app_from_env()) as client:
        yield client, {"Authorization": f"Bearer {token}"}


def test_quick_reply_closes_without_provider(api):
    client, headers = api
    response = client.post(ENDPOINT, headers=headers, json=FIRST_REPLY)
    assert response.status_code == 200
    assert response.json() == {
        "state": "CLOSED",
        "patient_replies": 1,
        "skip_reason_tag": "forgot",
        "escalation": None,
        "reply_to_patient": "Спасибо, что сообщили причину пропуска.",
    }


def test_quick_reply_requests_clarification_then_returns_red_decision(api):
    client, headers = api
    first = client.post(ENDPOINT, headers=headers, json=FIRST_REPLY | {"selection": "other"})
    assert first.status_code == 200
    assert first.json()["state"] == "CLARIFYING"

    second = FIRST_REPLY | {"state": first.json()["state"], "selection": "side_effect"}
    result = client.post(ENDPOINT, headers=headers, json=second)
    assert result.status_code == 200
    assert result.json() == {
        "state": "ESCALATED",
        "patient_replies": 2,
        "skip_reason_tag": "side_effect",
        "escalation": "SYMPTOM_RED",
        "reply_to_patient": "Спасибо, что сообщили о самочувствии.",
    }
    assert client.post(ENDPOINT, headers=headers, json=second).json() == result.json()


def test_second_unclear_reply_closes_dialog(api):
    client, headers = api
    result = client.post(
        ENDPOINT, headers=headers, json=FIRST_REPLY | {"state": "CLARIFYING", "selection": "other"}
    )
    assert result.status_code == 200
    assert result.json()["state"] == "CLOSED"
    assert result.json()["patient_replies"] == 2
    assert result.json()["escalation"] is None


def test_refusal_review_requires_history_flag(api):
    client, headers = api
    first = FIRST_REPLY | {"selection": "felt_fine"}
    single = client.post(ENDPOINT, headers=headers, json=first)
    repeated = client.post(
        ENDPOINT, headers=headers, json=first | {"systematic_refusal_in_history": True}
    )
    assert single.status_code == repeated.status_code == 200
    assert single.json()["escalation"] is None
    assert repeated.json()["escalation"] == "SYSTEMATIC_REFUSAL"


@pytest.mark.parametrize(
    "changes",
    [
        {"state": "CLOSED"},
        {"state": "ESCALATED"},
        {"selection": "invalid-reply"},
        {"synthetic": 1},
        {"text": "example@example.invalid"},
        {"systematic_refusal_in_history": "true"},
    ],
)
def test_invalid_requests_are_rejected_without_echo(api, changes):
    client, headers = api
    response = client.post(ENDPOINT, headers=headers, json=FIRST_REPLY | changes)
    assert response.status_code == 422
    assert response.json() == {"detail": "Некорректный запрос CardioFlow."}


def test_quick_reply_requires_backend_authentication(api):
    client, _headers = api
    response = client.post(ENDPOINT, json=FIRST_REPLY)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
