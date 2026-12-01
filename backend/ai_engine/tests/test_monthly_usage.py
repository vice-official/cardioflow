from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import TypeAdapter

from cardioflow.monthly_usage import TokenRate, UsageEvent, monthly_report


FIXTURES = Path(__file__).parent / "fixtures"
ZONE = ZoneInfo("Europe/Moscow")


@pytest.fixture
def samples():
    return TypeAdapter(list[UsageEvent]).validate_json((FIXTURES / "synthetic_usage_events.json").read_bytes())


def report(events, rates):
    return monthly_report(events, month="2026-11", zone=ZONE, rates=rates)


def test_monthly_report_deduplicates_and_uses_local_month(samples):
    rates = TypeAdapter(dict[str, TokenRate]).validate_json(
        (FIXTURES / "synthetic_token_rates.json").read_bytes()
    )
    usage = report([*samples, samples[0]], rates)

    assert usage["active_subjects"] == usage["requests"] == 2
    assert usage["p95_ms"] == 810
    assert Decimal(usage["total_cost_usd"]) == Decimal("0.00054")
    assert Decimal(usage["cost_per_active_subject_usd"]) == Decimal("0.00027")
    assert usage["below_0_05_usd"]
    assert usage["per_subject"][str(samples[0].subject_key)]["output_tokens"] == 30


def test_unknown_rate_cannot_count_as_pass(samples):
    outcome = report(samples, {})
    assert outcome["unknown_rates"] == ["synthetic-model"]
    assert outcome["cost_per_active_subject_usd"] is None
    assert outcome["below_0_05_usd"] is None


def test_exact_cost_boundary_and_conflicting_request_id(samples):
    rates = {"synthetic-model": TokenRate(input_per_million=Decimal(1), output_per_million=Decimal(0))}
    modified = samples[0].model_copy(update={"input_tokens": 50_000})

    result = report([modified], rates)
    assert Decimal(result["cost_per_active_subject_usd"]) == Decimal("0.05")
    assert result["below_0_05_usd"] is False

    with pytest.raises(ValueError, match="одним request_id"):
        report([samples[0], modified], rates)
