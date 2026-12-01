import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from cardioflow.summary_api import app_from_env
from cardioflow.summary_openai import ModelOutput
from cardioflow.summary_timescale import TimescaleSummarySource


ENDPOINT = "/internal/v1/doctor-summaries/from-db"
PATIENT = UUID("00000000-0000-4000-8000-000000000001")
END = date(2026, 11, 30)
REQUEST = {"synthetic": True, "patient_id": str(PATIENT), "end_exclusive": END.isoformat()}


@pytest.fixture
def api_settings(monkeypatch):
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODE", "disabled")
    monkeypatch.delenv("CARDIOFLOW_SUMMARY_PG_DSN", raising=False)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def timescale_dsn():
    dsn = os.getenv("CARDIOFLOW_TEST_TIMESCALE_DSN")
    if not dsn:
        pytest.skip("Укажите CARDIOFLOW_TEST_TIMESCALE_DSN для прогона с TimescaleDB.")
    schema = f"cf_summary_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True) as admin:
        extension = admin.execute(
            """
            SELECT nspname
            FROM pg_extension JOIN pg_namespace ON extnamespace = pg_namespace.oid
            WHERE extname = 'timescaledb'
            """
        ).fetchone()
        assert extension is not None, "В тестовой базе должен быть включён TimescaleDB."
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        extension_schema = sql.Identifier(extension[0]).as_string(admin)
        options = conninfo_to_dict(dsn).get("options", "")
        test_dsn = make_conninfo(
            dsn, options=f"{options} -c search_path={schema},{extension_schema}".strip(),
        )
        try:
            scripts = Path(__file__).resolve().parents[1] / "sql" / "timescale"
            with psycopg.connect(test_dsn) as connection:
                for script in sorted(scripts.glob("*.sql")):
                    connection.execute(script.read_text(encoding="utf-8"))
            yield test_dsn
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_db_summary_requires_backend_token_and_connection(api_settings):
    with TestClient(app_from_env()) as client:
        assert client.post(ENDPOINT, json=REQUEST).status_code == 401
        assert client.post(ENDPOINT, headers=api_settings, json=REQUEST).status_code == 503


@pytest.mark.parametrize("end_exclusive", [0, "2026-11-31", "2026-11-30T00:00:00", "0001-01-01"])
def test_db_summary_requires_valid_calendar_date(api_settings, end_exclusive):
    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=api_settings, json=REQUEST | {
            "end_exclusive": end_exclusive,
        })
    assert response.status_code == 422


def test_hypertable_aggregates_only_one_patient_and_14_days(timescale_dsn):
    with psycopg.connect(timescale_dsn) as connection:
        assert connection.execute(
            """
            SELECT 1 FROM timescaledb_information.hypertables
            WHERE hypertable_schema = current_schema() AND hypertable_name = 'daily_stats'
            """
        ).fetchone() == (1,)
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO daily_stats VALUES (%s, %s, 2, 0, 9, 180, 180, 9, TRUE)",
                [(PATIENT, END - timedelta(days=15)), (PATIENT, END),
                 (uuid4(), END - timedelta(days=1))],
            )

    metrics = TimescaleSummarySource(timescale_dsn).aggregate(PATIENT, END)

    assert metrics.model_dump() == {
        "days": 14, "measurement_adherence_pct": 96.43, "missed_doses": 2,
        "morning_systolic_change": 4.0, "evening_systolic_change": -2.0, "alert_count": 1,
    }


def test_http_returns_four_bullets_and_rejects_missing_days(timescale_dsn, api_settings, monkeypatch):
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_PG_DSN", timescale_dsn)
    with TestClient(app_from_env()) as client:
        success = client.post(ENDPOINT, headers=api_settings, json=REQUEST)
        assert success.status_code == 200
        assert success.json() == {
            "mode": "template",
            "bullets": [
                "Приверженность замерам — 96.43%.",
                "Пропуски приёма лекарств — 2.",
                "Изменение систолического АД утром — +4.0, вечером — -2.0 мм рт. ст.",
                "Срабатывания порогов тревоги — 1.",
            ],
        }
        incomplete = client.post(ENDPOINT, headers=api_settings, json=REQUEST | {
            "end_exclusive": (END - timedelta(days=1)).isoformat(),
        })
        assert incomplete.status_code == 422
        assert "за все 14 дней" in incomplete.json()["detail"]


def test_timescale_table_refuses_non_synthetic_rows(timescale_dsn):
    with psycopg.connect(timescale_dsn) as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                "INSERT INTO daily_stats VALUES (%s, %s, 2, 0, 0, 120, 130, 0, FALSE)",
                (uuid4(), END),
            )
        connection.rollback()


def test_template_benchmark_cannot_call_openai_api(api_settings, monkeypatch):
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "openai")
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODEL", "synthetic-test-model")
    monkeypatch.setenv("OPENAI_API_KEY", token_urlsafe(24))
    monkeypatch.delenv("CARDIOFLOW_LANGFUSE_ENABLED", raising=False)
    sdk = MagicMock()
    monkeypatch.setitem(sys.modules, "openai", sdk)

    with TestClient(app_from_env()) as client:
        response = client.post(ENDPOINT, headers=api_settings, json=REQUEST | {
            "expected_mode": "template",
        })
    assert response.status_code == 409
    sdk.OpenAI.return_value.__enter__.return_value.chat.completions.parse.assert_not_called()


def test_timescale_sends_only_verified_metrics_to_provider(timescale_dsn, api_settings, monkeypatch):
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_PG_DSN", timescale_dsn)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "openai")
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODEL", "synthetic-test-model")
    monkeypatch.setenv("OPENAI_API_KEY", token_urlsafe(24))
    monkeypatch.delenv("CARDIOFLOW_LANGFUSE_ENABLED", raising=False)
    sdk = MagicMock()
    monkeypatch.setitem(sys.modules, "openai", sdk)
    provider = sdk.OpenAI.return_value.__enter__.return_value
    valid_bullets = [
        "Выполнено плановых замеров — 96.43%.",
        "Пропуски приёма лекарств — 2.",
        "Динамика систолического АД утром — +4.0, вечером — -2.0 мм рт. ст.",
        "Зафиксировано пороговых алертов — 1.",
    ]

    def completion(bullets):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            parsed=ModelOutput(bullets=bullets), refusal=None,
        ))])

    provider.chat.completions.parse.side_effect = [
        completion(valid_bullets),
        completion([*valid_bullets[:3], "Зафиксировано пороговых алертов — 3."]),
        completion(valid_bullets),
    ]
    with TestClient(app_from_env()) as client:
        body = REQUEST | {"expected_mode": "openai"}
        accepted = client.post(ENDPOINT, headers=api_settings, json=body)
        assert accepted.status_code == 200
        assert accepted.json() == {"mode": "openai", "bullets": valid_bullets}
        rejected = client.post(ENDPOINT, headers=api_settings, json=body)
        assert rejected.status_code == 502

        extract = json.loads((Path(__file__).parent / "fixtures" / "synthetic_mis_extract.json").read_text())
        route = f"{ENDPOINT}-with-mis"
        invalid = client.post(route, headers=api_settings, json=body | {"extract": extract | {"synthetic": False}})
        assert invalid.status_code == 422
        ranked = client.post(route, headers=api_settings, json=body | {"extract": extract})
        assert ranked.status_code == 200
        assert ranked.json()["bullets"] == [valid_bullets[2], *valid_bullets[:2], valid_bullets[3]]
        secret_marker = extract["chart_reference"]
        assert secret_marker not in ranked.text
        assert secret_marker not in str(provider.mock_calls)
        assert extract["raw_excerpt"] not in str(provider.mock_calls)

    sent = provider.chat.completions.parse.call_args.kwargs["messages"][1]["content"]
    assert json.loads(sent) == {
        "days": 14, "measurement_adherence_pct": 96.43, "missed_doses": 2,
        "morning_systolic_change": 4.0, "evening_systolic_change": -2.0, "alert_count": 1,
    }
