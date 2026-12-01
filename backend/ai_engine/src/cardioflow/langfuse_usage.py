"""Месячный отчёт по синтетическим наблюдениям self-hosted Langfuse v4."""

import argparse
import json
import os
from datetime import datetime, time, timezone
from math import ceil
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, ValidationError

from .model_telemetry import OPERATIONS
from .monthly_usage import TokenRate, UsageEvent, monthly_report, parse_month


class ObservationMetadata(BaseModel):
    usage_subject_key: UUID
    usage_request_id: UUID
    duration_ms: float = Field(ge=0, allow_inf_nan=False)


class TokenUsage(BaseModel):
    input: int = Field(ge=0, strict=True)
    output: int = Field(ge=0, strict=True)


class UsageObservation(BaseModel):
    occurred_at: AwareDatetime = Field(alias="startTime")
    model: str = Field(min_length=1)
    metadata: ObservationMetadata
    tokens: TokenUsage | None = Field(default=None, alias="usageDetails")

    @classmethod
    def read(cls, row: dict) -> "UsageObservation":
        tokens = row.get("usageDetails")
        if tokens is None or (isinstance(tokens, dict) and not {"input", "output"} <= tokens.keys()):
            # Статистика времени сохраняется даже при отсутствии тарифицируемых токенов.
            return cls.model_validate(row | {"usageDetails": None})
        return cls.model_validate(row)


class _Cursor(BaseModel):
    cursor: str | None = None


class _ObservationPage(BaseModel):
    data: list[dict]
    meta: _Cursor


def report_from_langfuse(
    client: httpx.Client, *, month: str, zone: ZoneInfo, rates: dict[str, TokenRate],
) -> dict:
    first = parse_month(month)
    following = first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)
    params = {
        "fields": "core,basic,metadata,model,usage",
        "type": "GENERATION",
        "fromStartTime": datetime.combine(first, time.min, zone).astimezone(timezone.utc).isoformat(),
        "toStartTime": datetime.combine(following, time.min, zone).astimezone(timezone.utc).isoformat(),
        "filter": json.dumps([{
            "type": "stringObject", "column": "metadata", "key": "usage_synthetic",
            "operator": "=", "value": "true",
        }]),
        "limit": "500",
    }
    observations: dict[UUID, UsageObservation] = {}
    seen_cursors: set[str] = set()
    while True:
        response = client.get("api/public/v2/observations", params=params, follow_redirects=False)
        response.raise_for_status()
        page = _ObservationPage.model_validate_json(response.content)
        for row in page.data:
            metadata = row.get("metadata")
            if row.get("name") not in OPERATIONS or not isinstance(metadata, dict) or metadata.get("usage_synthetic") != "true":
                continue
            item = UsageObservation.read(row)
            local = item.occurred_at.astimezone(zone).date()
            if not first <= local < following:
                continue
            request_id = item.metadata.usage_request_id
            if observations.setdefault(request_id, item) != item:
                raise ValueError("Два наблюдения с одним usage_request_id расходятся.")
        cursor = page.meta.cursor
        if cursor is None:
            break
        if not cursor or cursor in seen_cursors:
            raise ValueError("Langfuse вернул повторяющийся или пустой курсор.")
        seen_cursors.add(cursor)
        params["cursor"] = cursor

    metered = [
        UsageEvent(
            synthetic=True, request_id=item.metadata.usage_request_id,
            subject_key=item.metadata.usage_subject_key, occurred_at=item.occurred_at,
            model=item.model, input_tokens=item.tokens.input, output_tokens=item.tokens.output,
            duration_ms=item.metadata.duration_ms,
        )
        for item in observations.values() if item.tokens is not None
    ]
    report = monthly_report(metered, month=month, zone=zone, rates=rates)
    latencies = sorted(item.metadata.duration_ms for item in observations.values())
    unmetered = len(observations) - len(metered)
    report.update(
        mode="synthetic-langfuse",
        attributed_requests=len(observations),
        unmetered_requests=unmetered,
        budget_complete=bool(observations) and not unmetered and not report["unknown_rates"],
        p95_ms=latencies[ceil(0.95 * len(latencies)) - 1] if latencies else None,
    )
    if unmetered:
        report.update(total_cost_usd=None, cost_per_active_subject_usd=None, below_0_05_usd=None)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rates", type=Path, required=True)
    parser.add_argument("--month", required=True)
    parser.add_argument("--timezone", default="Europe/Moscow")
    args = parser.parse_args()
    base_url, public_key, secret_key = (
        os.getenv(name, "").strip()
        for name in ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")
    )
    if not (base_url and public_key and secret_key):
        parser.error("Задайте LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY и LANGFUSE_SECRET_KEY тестового проекта.")
    try:
        zone = ZoneInfo(args.timezone)
        rates = TypeAdapter(dict[str, TokenRate]).validate_json(args.rates.read_bytes())
        with httpx.Client(base_url=base_url, auth=(public_key, secret_key), timeout=10.0, trust_env=False) as client:
            report = report_from_langfuse(client, month=args.month, zone=zone, rates=rates)
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValidationError, ValueError, ZoneInfoNotFoundError):
        parser.exit(1, "Не удалось построить отчёт. Проверьте параметры и доступность Observations API v2.\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
