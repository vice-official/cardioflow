"""SSE-поток неподтверждённых RED-алертов для backend."""

from asyncio import get_running_loop, sleep
from collections.abc import AsyncIterator
from uuid import UUID

import psycopg
from fastapi import Request
from pydantic import TypeAdapter
from starlette.concurrency import run_in_threadpool

from .red_alerts_postgres import PostgresRedAlerts, RedAlert


BATCH_SIZE = 100
MAX_EVENTS_PER_CONNECTION = 500
STREAM_SECONDS = 60
HEARTBEAT_SECONDS = 10

_ALERT_JSON = TypeAdapter(RedAlert)


async def stream_pending_alerts(
    request: Request, alerts: PostgresRedAlerts, first_batch: list[RedAlert]
) -> AsyncIterator[bytes]:
    clock = get_running_loop().time
    deadline = clock() + STREAM_SECONDS
    heartbeat_at = clock() + HEARTBEAT_SECONDS
    emitted: list[UUID] = []
    batch = first_batch
    yield b": connected\nretry: 3000\n\n"

    while clock() < deadline:
        for alert in batch:
            emitted.append(alert.event_id)
            header = f"id: {alert.event_id}\nevent: red-alert\ndata: ".encode("ascii")
            yield header + _ALERT_JSON.dump_json(alert) + b"\n\n"

        remaining = MAX_EVENTS_PER_CONNECTION - len(emitted)
        if not remaining:
            return
        await sleep(1)
        if clock() >= deadline or await request.is_disconnected():
            return
        if clock() >= heartbeat_at:
            yield b": heartbeat\n\n"
            heartbeat_at = clock() + HEARTBEAT_SECONDS
        try:
            batch = await run_in_threadpool(alerts.list_pending, emitted, limit=min(BATCH_SIZE, remaining))
        except psycopg.Error:
            yield b'event: stream-unavailable\ndata: {}\n\n'
            return
