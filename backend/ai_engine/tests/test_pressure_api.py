import json
from pathlib import Path
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from cardioflow.summary_api import app_from_env


ENDPOINT = "/internal/v1/pressure/evaluate"


@pytest.fixture
def http(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODE", "disabled")
    monkeypatch.delenv("CARDIOFLOW_ADHERENCE_REDIS_URL", raising=False)
    monkeypatch.delenv("CARDIOFLOW_ALERTS_PG_DSN", raising=False)
    monkeypatch.delenv("CARDIOFLOW_SUMMARY_PG_DSN", raising=False)
    with TestClient(app_from_env()) as client:
        yield client, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def pressure_case():
    path = Path(__file__).parent / "fixtures" / "synthetic_pressure_request.json"
    return json.loads(path.read_bytes())


def test_backend_receives_both_technical_flags(http, pressure_case):
    client, headers = http
    response = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert response.status_code == 200
    assert response.json() == {
        "absolute_threshold_reached": True,
        "systolic_trend": "TRIGGERED",
    }


def test_missing_baseline_keeps_threshold_independent(http, pressure_case):
    client, headers = http
    del pressure_case["baseline_systolic"]
    response = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert response.status_code == 200
    assert response.json() == {
        "absolute_threshold_reached": True,
        "systolic_trend": "INSUFFICIENT_DATA",
    }


def test_threshold_mode_is_taken_from_the_request(http, pressure_case):
    client, headers = http
    pressure_case["readings"][-1]["diastolic"] = 99

    both = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert both.status_code == 200
    assert both.json()["absolute_threshold_reached"] is False

    pressure_case["policy"]["threshold_mode"] = "either"
    either = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert either.status_code == 200
    assert either.json()["absolute_threshold_reached"] is True


def test_pressure_requires_authentication(http, pressure_case):
    client, _headers = http
    response = client.post(ENDPOINT, json=pressure_case)
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("synthetic", False),
        ("synthetic", 1),
        ("patient_id", "synthetic-identifier"),
        ("baseline_systolic", 0),
        ("readings", []),
    ],
)
def test_pressure_rejects_unexpected_or_invalid_request_fields(http, pressure_case, field, value):
    client, headers = http
    response = client.post(ENDPOINT, headers=headers, json=pressure_case | {field: value})
    assert response.status_code == 422
    assert response.json() == {"detail": "Некорректный запрос CardioFlow."}


@pytest.mark.parametrize("stamp", ["2026-11-30T09:00:00", 1796029200])
def test_pressure_rejects_unqualified_or_epoch_timestamps(http, pressure_case, stamp):
    client, headers = http
    pressure_case["readings"][0]["measured_at"] = stamp
    response = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert response.status_code == 422


@pytest.mark.parametrize("window", [86400, "P0D", "not-a-duration"])
def test_pressure_rejects_invalid_iso_window(http, pressure_case, window):
    client, headers = http
    pressure_case["policy"]["trend_window"] = window
    response = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert response.status_code == 422


def test_pressure_checks_chronological_order(http, pressure_case):
    client, headers = http
    pressure_case["readings"].reverse()
    response = client.post(ENDPOINT, headers=headers, json=pressure_case)
    assert response.status_code == 422
    assert response.json() == {"detail": "Время замеров должно строго возрастать."}
