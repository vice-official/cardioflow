import json
import subprocess
import sys

import httpx
import pytest

from cardioflow.api_contracts import SUMMARY_DB_PATH
from cardioflow.summary_benchmark import main, run_benchmark


BULLETS = ["Первый пункт.", "Второй пункт.", "Третий пункт.", "Четвёртый пункт."]


def test_benchmark_measures_http_and_applies_strict_latency_threshold():
    def handle(request):
        assert request.url.path == SUMMARY_DB_PATH
        payload = json.loads(request.content)
        assert payload["synthetic"] is True
        assert payload["expected_mode"] == "template"
        return httpx.Response(200, json={"mode": "template", "bullets": BULLETS})

    times = iter([0.0, 0.1, 0.0, 0.2, 0.0, 1.5])
    with httpx.Client(base_url="http://test.invalid", transport=httpx.MockTransport(handle)) as client:
        report = run_benchmark(client, requests=3, expected_mode="template", clock=lambda: next(times))

    assert report["successful"] == 3
    assert report["successful_under_target"] == 2
    assert report["p50_ms"] == 200.0
    assert report["p95_ms"] == report["max_ms"] == 1500.0
    assert not report["all_requests_under_target"]


def test_benchmark_stops_on_mode_conflict_without_retries():
    attempts = 0

    def handle(request):
        nonlocal attempts
        attempts += 1
        assert json.loads(request.content)["expected_mode"] == "openai"
        return httpx.Response(409)

    with httpx.Client(base_url="http://test.invalid", transport=httpx.MockTransport(handle)) as client:
        report = run_benchmark(client, requests=3, expected_mode="openai")

    assert attempts == report["requests_attempted"] == 1
    assert report["failures"] == {"http_409": 1}
    assert report["p95_ms"] is None
    assert not report["all_requests_under_target"]


def test_fast_error_is_not_counted_as_a_valid_summary():
    responses = iter([
        httpx.Response(502),
        httpx.Response(200, json={"mode": "template", "bullets": BULLETS[:3]}),
        httpx.Response(200, json={"mode": "template", "bullets": BULLETS}),
    ])
    with httpx.Client(
        base_url="http://test.invalid",
        transport=httpx.MockTransport(lambda _request: next(responses)),
    ) as client:
        report = run_benchmark(client, requests=3, expected_mode="template")

    assert report["failures"] == {"http_502": 1, "invalid_response": 1}
    assert report["successful"] == report["successful_under_target"] == 1
    assert not report["all_requests_under_target"]


def test_benchmark_cli_starts_without_server_dependencies():
    script = """
import importlib.abc
import runpy
import sys

class BlockServerDependencies(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".", 1)[0] in {"psycopg", "redis", "fastapi", "uvicorn", "langgraph"}:
            raise ModuleNotFoundError(fullname)
        return None

sys.meta_path.insert(0, BlockServerDependencies())
sys.argv = ["summary_benchmark", "--help"]
runpy.run_module("cardioflow.summary_benchmark", run_name="__main__")
"""
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True, timeout=10,
    )
    assert "--mode" in result.stdout


def test_cli_explains_unreachable_server(monkeypatch, capsys):
    def unreachable(request):
        raise httpx.ConnectError("test connection refused", request=request)

    client = httpx.Client(
        base_url="http://test.invalid", transport=httpx.MockTransport(unreachable),
    )
    monkeypatch.setenv("CARDIOFLOW_API_TOKEN", "test-token-not-a-secret")
    monkeypatch.setattr(sys, "argv", ["summary_benchmark", "--mode", "template", "--requests", "1"])
    monkeypatch.setattr("cardioflow.summary_benchmark.httpx.Client", lambda **_kwargs: client)

    with pytest.raises(SystemExit) as exit_code:
        main()

    assert exit_code.value.code == 1
    output = capsys.readouterr()
    assert json.loads(output.out)["failures"] == {"transport_error": 1}
    assert "API не отвечает на 127.0.0.1:8010" in output.err
