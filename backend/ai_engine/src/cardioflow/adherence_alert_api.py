"""HTTP-операции записи, потока и подтверждения RED-алертов."""

from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool

from .adherence import AdherenceState, EscalationReason
from .adherence_api import require_store
from .adherence_redis import SessionNotFound
from .api_contracts import SyntheticRequest
from .red_alert_stream import BATCH_SIZE, stream_pending_alerts
from .red_alerts_postgres import AlertConflict, PostgresRedAlerts, RedAlert


class RedAlertRequest(SyntheticRequest):
    event_id: UUID = Field(strict=False)


router = APIRouter()


def require_alerts(request: Request) -> PostgresRedAlerts:
    alerts = request.app.state.red_alerts
    if alerts is None:
        raise HTTPException(status_code=503, detail="PostgreSQL для RED-алертов не настроен.")
    return alerts


@router.post("/internal/v1/adherence/sessions/{session_id}/red-alert")
def record_red_alert(session_id: UUID, body: RedAlertRequest, request: Request) -> RedAlert:
    alerts = require_alerts(request)
    try:
        existing = alerts.find(body.event_id, session_id)
        if existing is not None:
            return existing
        journal = request.app.state.adherence_journal
        if journal is not None and journal.is_tracked(session_id):
            raise HTTPException(status_code=409, detail="Для записи RED-алерта повторите запрос реплики.")
        session = require_store(request).get(session_id)
        if session.state != AdherenceState.ESCALATED or session.escalation != EscalationReason.SYMPTOM_RED:
            raise HTTPException(status_code=409, detail="Нет подтверждённого решения SYMPTOM_RED.")
        return alerts.record(body.event_id, session_id)
    except SessionNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except AlertConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except (psycopg.Error, RedisError):
        raise HTTPException(status_code=503, detail="Хранилище RED-алертов временно недоступно.") from None


@router.get("/internal/v1/escalations/stream", response_class=StreamingResponse)
async def alert_stream(request: Request) -> StreamingResponse:
    alerts = require_alerts(request)
    try:
        first_batch = await run_in_threadpool(alerts.list_pending, [], limit=BATCH_SIZE)
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Хранилище RED-алертов временно недоступно.") from None
    return StreamingResponse(
        stream_pending_alerts(request, alerts, first_batch),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/internal/v1/escalations/{event_id}/delivery-ack")
def acknowledge_alert(event_id: UUID, _body: SyntheticRequest, request: Request) -> RedAlert:
    alerts = require_alerts(request)
    try:
        alert = alerts.acknowledge_delivery(event_id)
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Хранилище RED-алертов временно недоступно.") from None
    if alert is None:
        raise HTTPException(status_code=404, detail="RED-алерт не найден.")
    return alert
