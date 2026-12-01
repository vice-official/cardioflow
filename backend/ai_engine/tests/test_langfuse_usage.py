import json
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from cardioflow.langfuse_usage import report_from_langfuse
from cardioflow.monthly_usage import TokenRate


ZONE = ZoneInfo("Europe/Moscow")
RATES = {"test-model": TokenRate(input_per_million=Decimal("3"), output_per_million=Decimal("5"))}


def usage(index, *, duration=100, tokens=None):
    return {
        "name": "cardioflow.doctor_summary",
        "model": "test-model",
        "startTime": "2026-11-09T08:00:00-05:00",
        "metadata": {
            "usage_synthetic": "true",
            "usage_subject_key": "00000000-0000-4000-8000-000000000001",
            "usage_request_id": f"00000000-0000-4000-8000-{index:012}",
            "duration_ms": duration,
        },
        "usageDetails": tokens,
    }


def test_monthly_export_pages_without_requesting_contents():
    first = usage(1, tokens={"input": 100, "output": 20})
    second = usage(2, duration=1700, tokens={"input": 15, "output": 30})
    ignored = {"name": "cardioflow.doctor_summary", "metadata": {"other": "synthetic-ignore"}}
    wrong_range = usage(3) | {"startTime": "2026-11-30T21:00:00Z"}
    pages = {
        None: {"data": [first, ignored], "meta": {"cursor": "A"}},
        "A": {"data": [], "meta": {"cursor": "B"}},
        "B": {"data": [second, first, wrong_range], "meta": {"cursor": None}},
    }
    seen = []

    def handle(request):
        assert request.url.path == "/api/public/v2/observations"
        assert request.headers["authorization"].startswith("Basic ")
        params = request.url.params
        assert set(params["fields"].split(",")) == {"core", "basic", "metadata", "model", "usage"}
        bound = [params["fromStartTime"], params["toStartTime"]]
        assert bound == ["2026-10-31T21:00:00+00:00", "2026-11-30T21:00:00+00:00"]
        assert json.loads(params["filter"])[0]["key"] == "usage_synthetic"
        seen.append(params.get("cursor"))
        return httpx.Response(200, json=pages[seen[-1]])

    with httpx.Client(
        base_url="https://langfuse.example.invalid", auth=("test", "only"), transport=httpx.MockTransport(handle),
    ) as client:
        report = report_from_langfuse(client, month="2026-11", zone=ZONE, rates=RATES)

    assert seen == [None, "A", "B"]
    assert report["attributed_requests"] == 2
    assert report["p95_ms"] == 1700
    assert report["total_cost_usd"] == "0.000595"
    assert report["budget_complete"] is True


def test_export_with_unknown_usage_cannot_confirm_budget():
    data = [usage(1, tokens={"input": 10, "output": 5}), usage(2, duration=2000, tokens={"total": 42})]
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"data": data, "meta": {}}))
    with httpx.Client(base_url="https://langfuse.example.invalid", transport=transport) as client:
        report = report_from_langfuse(client, month="2026-11", zone=ZONE, rates=RATES)

    assert report["attributed_requests"] == 2
    assert report["unmetered_requests"] == 1
    assert report["p95_ms"] == 2000
    assert report["budget_complete"] is False
    assert report["below_0_05_usd"] is None


def test_repeated_cursor_does_not_report_a_partial_month():
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"data": [], "meta": {"cursor": "same"}}),
    )
    with httpx.Client(base_url="https://langfuse.example.invalid", transport=transport) as client:
        with pytest.raises(ValueError, match="курсор"):
            report_from_langfuse(client, month="2026-11", zone=ZONE, rates=RATES)
