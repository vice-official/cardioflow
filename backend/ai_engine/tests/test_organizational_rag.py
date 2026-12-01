import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from cardioflow.organizational_rag import OrganizationalKnowledgeBase


@pytest.fixture
def knowledge():
    dsn = os.getenv("CARDIOFLOW_TEST_VECTOR_DSN")
    if not dsn:
        pytest.skip("Укажите CARDIOFLOW_TEST_VECTOR_DSN для прогона с pgvector.")
    schema = f"cf_knowledge_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True) as admin:
        ext_schema = admin.execute(
            """
            SELECT nspname FROM pg_extension JOIN pg_namespace ON extnamespace = pg_namespace.oid
            WHERE extname = 'vector'
            """
        ).fetchone()
        assert ext_schema is not None, "В тестовой базе должен быть включён pgvector."
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        options = conninfo_to_dict(dsn).get("options", "")
        test_dsn = make_conninfo(
            dsn, options=f"{options} -c search_path={schema},{sql.Identifier(ext_schema[0]).as_string(admin)}".strip(),
        )
        try:
            migration = Path(__file__).resolve().parents[1] / "sql" / "knowledge" / "001_create_organizational_kb.sql"
            with psycopg.connect(test_dsn) as connection:
                connection.execute(migration.read_text(encoding="utf-8"))
            kb = OrganizationalKnowledgeBase(test_dsn)
            kb.seed_synthetic_entries()
            kb.seed_synthetic_entries()
            yield kb, test_dsn
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_real_pgvector_returns_fixed_answer_and_source(knowledge):
    kb, dsn = knowledge
    with psycopg.connect(dsn) as connection:
        row = connection.execute(
            "SELECT COUNT(*), MIN(vector_dims(embedding)) FROM organizational_kb"
        ).fetchone()
    assert row == (4, 256)

    match = kb.answer("Где открыть историю прошлых замеров?")
    assert match is not None
    assert match.source == "demo-measurement-history"
    assert "раздела «Замеры»" in match.answer


def test_pgvector_returns_no_answer_for_unrelated_question(knowledge):
    kb, _ = knowledge
    assert kb.answer("Как доставляют мебель в другой город?") is None


def test_medical_request_never_opens_database_connection():
    kb = OrganizationalKnowledgeBase("не используется в этом тесте")
    assert kb.answer("Как изменить дозировку лекарства?") is None
    assert kb.answer("   ") is None


@pytest.mark.parametrize(
    ("question", "source"),
    [
        ("Где врачу найти входящие уведомления?", "demo-alert-inbox"),
        ("Как связаться с технической поддержкой?", "demo-feedback"),
        ("Где выгрузка отчёта?", "demo-export-summary"),
    ],
)
def test_other_approved_organizational_sources(knowledge, question, source):
    kb, _ = knowledge
    result = kb.answer(question)
    assert result is not None and result.source == source


def test_http_reuses_real_knowledge_and_abstains(knowledge, monkeypatch):
    from secrets import token_urlsafe

    from fastapi.testclient import TestClient

    from cardioflow.summary_api import app_from_env

    _, dsn = knowledge
    token = token_urlsafe(24)
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", token)
    monkeypatch.setenv("CARDIOFLOW_SUMMARY_MODE", "template")
    monkeypatch.setenv("CARDIOFLOW_ADHERENCE_MODE", "disabled")
    monkeypatch.setenv("CARDIOFLOW_KB_PG_DSN", dsn)
    allowed = {"synthetic": True, "question": "Где открыть историю прошлых замеров?"}
    auth = {"Authorization": f"Bearer {token}"}
    route = "/internal/v1/knowledge/organization"
    with TestClient(app_from_env()) as client:
        assert client.post(route, json=allowed).status_code == 401
        assert client.post(route, headers=auth, json=allowed | {"synthetic": False}).status_code == 422
        result = client.post(route, headers=auth, json=allowed)
        assert result.status_code == 200
        assert result.json()["source"] == "demo-measurement-history"
        abstain = client.post(route, headers=auth, json=allowed | {"question": "Что делать с дозой лекарства?"})
        assert abstain.status_code == 200 and abstain.json() is None
