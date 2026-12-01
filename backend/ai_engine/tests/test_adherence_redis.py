import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis

from cardioflow.adherence import AdherenceState
from cardioflow.adherence_examples import SYNTHETIC_CASES
from cardioflow.adherence_redis import RedisAdherenceStore, SessionConflict, SessionNotFound
from cardioflow.adherence_service import AdherenceAgent
from cardioflow.summary_api import app_from_env


PREFIX = "/internal/v1/adherence/sessions"


@pytest.fixture
def redis_session():
    url = os.getenv("CARDIOFLOW_TEST_REDIS_URL")
    if not url:
        pytest.skip("Укажите CARDIOFLOW_TEST_REDIS_URL для интеграционного теста.")
    session_id = uuid4()
    with Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2) as client:
        client.ping()
        yield url, client, session_id
        client.delete(f"chat:adherence:{session_id}")


def test_missing_redis_configuration_returns_503(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.delenv("CARDIOFLOW_ADHERENCE_REDIS_URL", raising=False)
    with TestClient(app_from_env()) as client:
        response = client.put(
            f"{PREFIX}/{uuid4()}", headers={"Authorization": f"Bearer {token}"},
            json={"synthetic": True},
        )
    assert response.status_code == 503


def test_http_session_continues_after_app_restart(redis_session, monkeypatch):
    url, redis, session_id = redis_session
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_REDIS_URL", url)
    headers = {"Authorization": f"Bearer {token}"}
    session_path = f"{PREFIX}/{session_id}"
    replies_path = f"{session_path}/quick-replies"
    first_body = {"synthetic": True, "reply_id": str(uuid4()), "selection": "other"}
    second_body = {"synthetic": True, "reply_id": str(uuid4()), "selection": "side_effect"}

    with TestClient(app_from_env()) as client:
        assert client.post(replies_path, headers=headers, json=first_body).status_code == 404
        assert client.put(session_path, json={"synthetic": True}).status_code == 401
        assert client.put(session_path, headers=headers, json={"synthetic": True}).json()[
            "state"
        ] == "NUDGE_SENT"
        first = client.post(replies_path, headers=headers, json=first_body)
        assert first.status_code == 200
        assert first.json()["state"] == "CLARIFYING"

    with TestClient(app_from_env()) as client:
        existing = client.put(session_path, headers=headers, json={"synthetic": True})
        assert existing.json()["state"] == "CLARIFYING"

        second = client.post(replies_path, headers=headers, json=second_body)
        assert second.status_code == 200
        assert second.json()["state"] == "ESCALATED"
        assert second.json()["escalation"] == "SYMPTOM_RED"
        assert second.json()["patient_replies"] == 2
        assert client.post(replies_path, headers=headers, json=second_body).json() == second.json()
        assert client.post(replies_path, headers=headers, json=first_body).json() == first.json()

        conflict = client.post(
            replies_path, headers=headers, json=second_body | {"selection": "forgot"}
        )
        assert conflict.status_code == 409
        terminal = client.post(
            replies_path, headers=headers, json=second_body | {"reply_id": str(uuid4())}
        )
        assert terminal.status_code == 409
        assert client.put(session_path, headers=headers, json={"synthetic": True}).json()[
            "state"
        ] == "ESCALATED"

    assert 0 < redis.ttl(f"chat:adherence:{session_id}") <= 1800


def test_concurrent_retry_counts_once(redis_session):
    _url, redis, session_id = redis_session
    store = RedisAdherenceStore(redis)
    store.start(session_id)
    reply_id = uuid4()
    gate = Barrier(2, timeout=5)

    def submit():
        gate.wait()
        return store.apply_quick_reply(session_id, reply_id, "other")

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = [executor.submit(submit) for _ in range(2)]
        assert first.result() == second.result()
    assert store.start(session_id).state == AdherenceState.CLARIFYING
    assert store.start(session_id).patient_replies == 1


def test_expired_session_is_not_recreated_by_a_reply(redis_session):
    _url, redis, session_id = redis_session
    store = RedisAdherenceStore(redis, ttl_seconds=1)
    store.start(session_id)
    key = f"chat:adherence:{session_id}"
    assert 0 < redis.pttl(key) <= 1000
    redis.pexpire(key, 0)

    with pytest.raises(SessionNotFound):
        store.apply_quick_reply(session_id, uuid4(), "other")


@pytest.fixture
def text_api_settings(redis_session, monkeypatch):
    url, _, session_id = redis_session
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_REDIS_URL", url)
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODE", "fixture")
    return f"{PREFIX}/{session_id}", {"Authorization": f"Bearer {token}"}


def test_text_followup_survives_restart_and_stores_codes_only(redis_session, text_api_settings):
    _, redis, session_id = redis_session
    session_path, headers = text_api_settings
    text_path = f"{session_path}/text-replies"
    first_body = {"synthetic": True, "reply_id": str(uuid4()), "text": SYNTHETIC_CASES["other"]}
    second_body = {
        "synthetic": True, "reply_id": str(uuid4()), "text": SYNTHETIC_CASES["side-effect"],
    }
    with TestClient(app_from_env()) as client:
        assert client.put(session_path, headers=headers, json={"synthetic": True}).status_code == 200
        first = client.post(text_path, headers=headers, json=first_body)
        assert first.status_code == 200
        assert first.json()["state"] == "CLARIFYING"
        assert first.json()["classifier_mode"] == "fixture"

    with TestClient(app_from_env()) as client:
        second = client.post(text_path, headers=headers, json=second_body)
        assert second.status_code == 200
        assert second.json()["state"] == "ESCALATED"
        assert second.json()["escalation"] == "SYMPTOM_RED"
        assert second.json()["patient_replies"] == 2
        assert client.post(text_path, headers=headers, json=second_body).json() == second.json()
        assert client.post(text_path, headers=headers, json=first_body).json() == first.json()
        assert client.post(f"{session_path}/quick-replies", headers=headers, json={
            "synthetic": True, "reply_id": first_body["reply_id"], "selection": "other",
        }).status_code == 409

    stored = redis.get(f"chat:adherence:{session_id}").decode()
    assert SYNTHETIC_CASES["other"] not in stored
    assert SYNTHETIC_CASES["side-effect"] not in stored
    assert '"text_case":"side-effect"' in stored


def test_accepts_legacy_quick_reply_history_and_continues_with_text(redis_session, text_api_settings):
    _, redis, session_id = redis_session
    session_path, headers = text_api_settings
    quick_body = {"synthetic": True, "reply_id": str(uuid4()), "selection": "other"}
    with TestClient(app_from_env()) as client:
        client.put(session_path, headers=headers, json={"synthetic": True}).raise_for_status()
        quick = client.post(f"{session_path}/quick-replies", headers=headers, json=quick_body)
        quick.raise_for_status()
    key = f"chat:adherence:{session_id}"
    record = json.loads(redis.get(key))
    for field in ("text_case", "classifier_mode"):
        del record["history"][0][field]
    redis.set(key, json.dumps(record), keepttl=True)

    with TestClient(app_from_env()) as client:
        assert client.post(f"{session_path}/quick-replies", headers=headers, json=quick_body).json() == quick.json()
        second = client.post(f"{session_path}/text-replies", headers=headers, json={
            "synthetic": True, "reply_id": str(uuid4()), "text": SYNTHETIC_CASES["forgot"],
        })
        assert second.status_code == 200
        assert second.json()["state"] == "CLOSED"
        assert second.json()["patient_replies"] == 2


def test_unknown_text_is_rejected_without_advancing_session(text_api_settings):
    session_path, headers = text_api_settings
    unlisted = "Неподготовленная реплика case@example.invalid"
    with TestClient(app_from_env()) as client:
        client.put(session_path, headers=headers, json={"synthetic": True}).raise_for_status()
        response = client.post(f"{session_path}/text-replies", headers=headers, json={
            "synthetic": True, "reply_id": str(uuid4()), "text": unlisted,
        })
        assert response.status_code == 422
        assert unlisted not in response.text
        current = client.put(session_path, headers=headers, json={"synthetic": True})
        assert current.json()["patient_replies"] == 0


def test_disabled_text_does_not_affect_quick_replies(text_api_settings, monkeypatch):
    session_path, headers = text_api_settings
    monkeypatch.delenv("CARDIOFLOW_ADHERENCE_MODE", raising=False)
    with TestClient(app_from_env()) as client:
        client.put(session_path, headers=headers, json={"synthetic": True}).raise_for_status()
        reply_id = str(uuid4())
        response = client.post(f"{session_path}/text-replies", headers=headers, json={
            "synthetic": True, "reply_id": reply_id, "text": SYNTHETIC_CASES["forgot"],
        })
        assert response.status_code == 503
        quick = client.post(f"{session_path}/quick-replies", headers=headers, json={
            "synthetic": True, "reply_id": reply_id, "selection": "forgot",
        })
        assert quick.status_code == 200
        assert quick.json()["patient_replies"] == 1


def test_openai_mode_replays_fixture_result_and_never_falls_back(
    text_api_settings, monkeypatch
):
    session_path, headers = text_api_settings
    text_path = f"{session_path}/text-replies"
    first_body = {"synthetic": True, "reply_id": str(uuid4()), "text": SYNTHETIC_CASES["other"]}
    next_body = {
        "synthetic": True, "reply_id": str(uuid4()), "text": SYNTHETIC_CASES["side-effect"],
    }
    with TestClient(app_from_env()) as client:
        client.put(session_path, headers=headers, json={"synthetic": True}).raise_for_status()
        first = client.post(text_path, headers=headers, json=first_body)
        first.raise_for_status()

    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODE", "openai")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODEL", "synthetic-test-model")
    monkeypatch.setenv("OPENAI_API_KEY", token_urlsafe(24))
    sdk = MagicMock()
    sdk.OpenAIError = type("OpenAIError", (Exception,), {})
    sdk_client = sdk.OpenAI.return_value.__enter__.return_value
    sdk_client.chat.completions.parse.side_effect = sdk.OpenAIError("Test transport failure")
    monkeypatch.setitem(sys.modules, "openai", sdk)
    with TestClient(app_from_env()) as client:
        assert client.post(text_path, headers=headers, json=first_body).json() == first.json()
        sdk_client.chat.completions.parse.assert_not_called()
        failed = client.post(text_path, headers=headers, json=next_body)
        assert failed.status_code == 502
        assert "Test transport failure" not in failed.text
        current = client.put(session_path, headers=headers, json={"synthetic": True})
        assert current.json()["state"] == "CLARIFYING"

        sdk_client.chat.completions.parse.side_effect = None
        sdk_client.chat.completions.parse.return_value.choices = [
            SimpleNamespace(message=SimpleNamespace(refusal=None, parsed=AdherenceAgent.classify_quick_reply(
                "side_effect"
            ))),
        ]
        second = client.post(text_path, headers=headers, json=next_body)
        assert second.status_code == 200
        assert second.json()["classifier_mode"] == "openai"
        assert second.json()["escalation"] == "SYMPTOM_RED"
        request = sdk_client.chat.completions.parse.call_args.kwargs
        assert request["messages"][1]["content"] == SYNTHETIC_CASES["side-effect"]
        assert second.json()["patient_replies"] == 2


def test_text_result_cannot_overwrite_a_newer_quick_reply(redis_session):
    _, redis, session_id = redis_session
    quick = RedisAdherenceStore(redis)

    def classify(_prompt, _text):
        quick.apply_quick_reply(session_id, uuid4(), "other")
        return AdherenceAgent.classify_quick_reply("side_effect").model_dump_json()

    text = RedisAdherenceStore(redis, text_classifier=("fixture", classify))
    text.start(session_id)
    with pytest.raises(SessionConflict, match="во время классификации"):
        text.apply_text_reply(session_id, uuid4(), "side-effect")
    assert text.start(session_id).state == AdherenceState.CLARIFYING
    assert text.start(session_id).patient_replies == 1
