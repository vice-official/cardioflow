"""Внутренний HTTP-контракт для синтетических проверок АД."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import psycopg

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, field_validator

from .adherence_alert_api import require_alerts
from .api_contracts import SyntheticRequest
from .pressure_rules import PressureDecision, PressurePolicy, PressureReading, TrendResult, evaluate_pressure
from .red_alerts_postgres import AlertConflict, PressureTrigger, RedAlert


class PressureReadingRequest(PressureReading):
    @field_validator("measured_at", mode="before")
    @classmethod
    def parse_timestamp(cls, value: object) -> datetime:
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("Используйте дату и время ISO 8601 с часовым поясом.")
        return datetime.fromisoformat(value)


class PressurePolicyRequest(PressurePolicy):
    trend_window: timedelta = Field(gt=timedelta(0), strict=False)

    @field_validator("trend_window", mode="before")
    @classmethod
    def require_iso_duration(cls, value: object) -> object:
        if not isinstance(value, str) or not value.startswith("P"):
            raise ValueError("Задайте положительную длительность ISO 8601.")
        return value


class PressureEvaluationRequest(SyntheticRequest):
    readings: list[PressureReadingRequest] = Field(min_length=1)
    baseline_systolic: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    policy: PressurePolicyRequest


router = APIRouter()


@router.post("/internal/v1/pressure/evaluate")
def evaluate_pressure_request(body: PressureEvaluationRequest) -> PressureDecision:
    try:
        return evaluate_pressure(
            body.readings, baseline_systolic=body.baseline_systolic, policy=body.policy,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


class PressureRoutingRequest(PressureEvaluationRequest):
    event_id: UUID = Field(strict=False)


@dataclass(frozen=True)
class PressureRoutingResponse:
    decision: PressureDecision
    alert: RedAlert | None


@router.post("/internal/v1/pressure/route")
def route_pressure_request(body: PressureRoutingRequest, request: Request) -> PressureRoutingResponse:
    rule = request.app.state.pressure_alert_rule
    if rule is None:
        raise HTTPException(status_code=503, detail="Синтетическая маршрутизация АД отключена.")
    alerts = require_alerts(request)
    decision = evaluate_pressure_request(body)
    absolute = rule in ("absolute", "either") and decision.absolute_threshold_reached
    trend = rule in ("trend", "either") and decision.systolic_trend == TrendResult.TRIGGERED
    trigger: PressureTrigger | None = None
    if absolute and trend:
        trigger = "BOTH"
    elif absolute:
        trigger = "ABSOLUTE"
    elif trend:
        trigger = "TREND"
    try:
        alert = alerts.route_pressure(body.event_id, trigger)
    except AlertConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Хранилище RED-алертов временно недоступно.") from None
    return PressureRoutingResponse(decision, alert)
