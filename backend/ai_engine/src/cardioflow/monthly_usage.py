"""Локальный отчёт по синтетическим событиям потребления LLM."""

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import ceil
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from .api_contracts import SyntheticRequest


class UsageEvent(SyntheticRequest):
    request_id: UUID
    subject_key: UUID
    occurred_at: AwareDatetime
    model: str = Field(min_length=1)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    duration_ms: float = Field(ge=0, allow_inf_nan=False)


class TokenRate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    input_per_million: Decimal = Field(ge=0, allow_inf_nan=False)
    output_per_million: Decimal = Field(ge=0, allow_inf_nan=False)


@dataclass
class _Usage:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: Decimal = Decimal(0)
    missing_rate: bool = False


def parse_month(month: str) -> date:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}", month) is None:
        raise ValueError("Месяц должен быть в формате YYYY-MM.")
    return date.fromisoformat(f"{month}-01")


def monthly_report(
    events: Iterable[UsageEvent],
    *,
    month: str,
    zone: ZoneInfo,
    rates: Mapping[str, TokenRate],
) -> dict:
    first_day = parse_month(month)

    deduplicated: dict[UUID, UsageEvent] = {}
    for event in events:
        if event.request_id in deduplicated and deduplicated[event.request_id] != event:
            raise ValueError("Два расхода с одним request_id расходятся.")
        deduplicated[event.request_id] = event

    subjects: dict[UUID, _Usage] = defaultdict(_Usage)
    unknown_rates: set[str] = set()
    latency: list[float] = []
    for event in deduplicated.values():
        local = event.occurred_at.astimezone(zone)
        if (local.year, local.month) != (first_day.year, first_day.month):
            continue
        usage = subjects[event.subject_key]
        usage.requests += 1
        usage.input_tokens += event.input_tokens
        usage.output_tokens += event.output_tokens
        latency.append(event.duration_ms)
        rate = rates.get(event.model)
        if rate is None:
            usage.missing_rate = True
            unknown_rates.add(event.model)
        else:
            usage.cost += (
                event.input_tokens * rate.input_per_million
                + event.output_tokens * rate.output_per_million
            ) / 1_000_000

    total = None if unknown_rates else sum((usage.cost for usage in subjects.values()), Decimal(0))
    average = total / len(subjects) if total is not None and subjects else None
    latency.sort()
    return {
        "mode": "synthetic-usage",
        "month": month,
        "timezone": zone.key,
        "active_subjects": len(subjects),
        "requests": len(latency),
        "p95_ms": latency[ceil(0.95 * len(latency)) - 1] if latency else None,
        "total_cost_usd": str(total) if total is not None else None,
        "cost_per_active_subject_usd": str(average) if average is not None else None,
        "below_0_05_usd": average < Decimal("0.05") if average is not None else None,
        "unknown_rates": sorted(unknown_rates),
        "per_subject": {
            str(subject): {
                "requests": usage.requests,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cost_usd": None if usage.missing_rate else str(usage.cost),
            }
            for subject, usage in sorted(subjects.items())
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path)
    parser.add_argument("--rates", type=Path, required=True)
    parser.add_argument("--month", required=True)
    parser.add_argument("--timezone", default="Europe/Moscow")
    args = parser.parse_args()
    try:
        events = TypeAdapter(list[UsageEvent]).validate_json(args.events.read_bytes())
        rates = TypeAdapter(dict[str, TokenRate]).validate_json(args.rates.read_bytes())
        report = monthly_report(events, month=args.month, zone=ZoneInfo(args.timezone), rates=rates)
    except (OSError, ValidationError, ZoneInfoNotFoundError, ValueError):
        parser.error("Проверьте синтетический JSON, цены, месяц и часовой пояс.")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
