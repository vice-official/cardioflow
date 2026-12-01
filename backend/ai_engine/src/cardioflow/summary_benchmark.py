"""Сквозной HTTP-замер сводки на синтетическом наборе TimescaleDB."""

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from math import ceil
from time import perf_counter

import httpx
from pydantic import ValidationError

from .api_contracts import SUMMARY_DB_PATH, SummaryMode, SummaryResponse


TARGET_MS = 1500
SYNTHETIC_WINDOW = {
    "synthetic": True,
    "patient_id": "00000000-0000-4000-8000-000000000001",
    "end_exclusive": "2026-11-30",
}


def percentile_ms(samples: Sequence[float], percentile: float) -> float | None:
    if not samples:
        return None
    ordered = sorted(samples)
    return round(ordered[ceil(percentile * len(ordered)) - 1], 2)


def run_benchmark(
    client: httpx.Client,
    *,
    requests: int,
    expected_mode: SummaryMode,
    clock: Callable[[], float] = perf_counter,
) -> dict:
    if requests < 1:
        raise ValueError("Число запросов должно быть положительным.")

    latencies: list[float] = []
    failures: Counter[str] = Counter()
    request = SYNTHETIC_WINDOW | {"expected_mode": expected_mode}

    for _ in range(requests):
        start = clock()
        try:
            response = client.post(SUMMARY_DB_PATH, json=request)
        except httpx.RequestError:
            failures["transport_error"] += 1
            continue
        elapsed_ms = (clock() - start) * 1000

        if response.status_code != 200:
            failures[f"http_{response.status_code}"] += 1
            if response.status_code == 409:
                break
            continue
        try:
            summary = SummaryResponse.model_validate_json(response.content)
        except ValidationError:
            failures["invalid_response"] += 1
            continue
        if summary.mode != expected_mode:
            failures["unexpected_mode"] += 1
            break
        if any(not bullet.strip() for bullet in summary.bullets):
            failures["invalid_response"] += 1
            continue
        latencies.append(elapsed_ms)

    under_target = sum(duration < TARGET_MS for duration in latencies)
    return {
        "mode": expected_mode,
        "synthetic": True,
        "requests_planned": requests,
        "requests_attempted": len(latencies) + sum(failures.values()),
        "successful": len(latencies),
        "failures": dict(failures),
        "target_ms": TARGET_MS,
        "successful_under_target": under_target,
        "all_requests_under_target": under_target == requests,
        "p50_ms": percentile_ms(latencies, 0.50),
        "p95_ms": percentile_ms(latencies, 0.95),
        "max_ms": round(max(latencies), 2) if latencies else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("template", "openai"), required=True)
    parser.add_argument("--requests", type=int, default=5, help="Число последовательных запросов")
    parser.add_argument("--port", type=int, default=8010, help="Порт локального API")
    args = parser.parse_args()
    if args.requests < 1:
        parser.error("--requests должен быть положительным.")
    if not 1 <= args.port <= 65535:
        parser.error("--port должен быть от 1 до 65535.")
    token = os.getenv("CARDIOFLOW_API_TOKEN", "").strip()
    if not token:
        parser.error("Задайте CARDIOFLOW_API_TOKEN в окружении.")

    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
        trust_env=False,
    ) as client:
        report = run_benchmark(client, requests=args.requests, expected_mode=args.mode)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["all_requests_under_target"]:
        if report["failures"].get("transport_error") == report["requests_attempted"]:
            print(
                f"API не отвечает на 127.0.0.1:{args.port}. Запустите CardioFlow API в другом терминале.",
                file=sys.stderr,
            )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
