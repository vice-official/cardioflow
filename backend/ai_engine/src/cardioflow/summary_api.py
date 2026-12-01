"""Внутренний HTTP API для backend CardioFlow."""

import os
import re
from contextlib import ExitStack, asynccontextmanager
from datetime import date, timedelta
from secrets import compare_digest
from uuid import UUID

import psycopg

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, ValidationError, field_validator
from redis import Redis

from .adherence_alert_api import router as alert_router
from .adherence_api import router as adherence_router
from .adherence_examples import classify_fixture
from .adherence_openai import request_openai_classification
from .adherence_postgres import PostgresAdherenceLog
from .adherence_redis import RedisAdherenceStore
from .adherence_service import AdherenceClassificationError
from .api_contracts import SUMMARY_DB_PATH, SummaryMode, SummaryResponse, SyntheticRequest
from .doctor_summary import SummaryMetrics, render_summary
from .mis_summary import SyntheticMisExtract, summary_with_mis_context
from .model_telemetry import synthetic_usage_subject, telemetry_from_env
from .organizational_api import router as organizational_router
from .organizational_rag import OrganizationalKnowledgeBase
from .pressure_api import router as pressure_router
from .red_alerts_postgres import PostgresRedAlerts
from .summary_aggregation import SummaryDataError
from .summary_generator import DoctorSummaryGenerator, SummaryGenerationError
from .summary_openai import request_openai_summary
from .summary_timescale import TimescaleSummarySource


class SummaryRequest(SyntheticRequest):
    metrics: SummaryMetrics


class SummaryWindowRequest(SyntheticRequest):
    patient_id: UUID = Field(strict=False)
    end_exclusive: date = Field(strict=False)
    expected_mode: SummaryMode | None = None

    @field_validator("end_exclusive", mode="before")
    @classmethod
    def require_iso_date(cls, value: object) -> object:
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            raise ValueError("Укажите дату в формате YYYY-MM-DD.")
        return value

    @field_validator("end_exclusive")
    @classmethod
    def require_full_window(cls, value: date) -> date:
        if value < date.min + timedelta(days=14):
            raise ValueError("Дата окончания слишком ранняя для 14-дневного окна.")
        return value


class SummaryWindowWithMisRequest(SummaryWindowRequest):
    extract: SyntheticMisExtract


def app_from_env() -> FastAPI:
    token = os.getenv("CARDIOFLOW_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Задайте CARDIOFLOW_API_TOKEN в окружении.")
    mode = os.getenv("CARDIOFLOW_SUMMARY_MODE", "template")
    if mode not in ("template", "openai"):
        raise RuntimeError("CARDIOFLOW_SUMMARY_MODE должен быть template или openai.")

    redis_url = os.getenv("CARDIOFLOW_ADHERENCE_REDIS_URL", "").strip()
    alerts_dsn = os.getenv("CARDIOFLOW_ALERTS_PG_DSN", "").strip()
    pressure_alert_rule = os.getenv("CARDIOFLOW_PRESSURE_ALERT_RULE", "").strip() or None
    if pressure_alert_rule not in (None, "absolute", "trend", "either"):
        raise RuntimeError("CARDIOFLOW_PRESSURE_ALERT_RULE должен быть absolute, trend или either.")
    use_adherence_journal = os.getenv("CARDIOFLOW_ADHERENCE_JOURNAL", "0") == "1"
    if use_adherence_journal and not alerts_dsn:
        raise RuntimeError("Для журнала задайте CARDIOFLOW_ALERTS_PG_DSN.")
    knowledge_dsn = os.getenv("CARDIOFLOW_KB_PG_DSN", "").strip()
    summary_dsn = os.getenv("CARDIOFLOW_SUMMARY_PG_DSN", "").strip()
    text_mode = os.getenv("CARDIOFLOW_ADHERENCE_MODE", "disabled")
    if text_mode not in ("disabled", "fixture", "openai"):
        raise RuntimeError("CARDIOFLOW_ADHERENCE_MODE должен быть disabled, fixture или openai.")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with ExitStack() as resources:
            app.state.usage_hmac_key = (
                os.getenv("CARDIOFLOW_USAGE_HMAC_KEY", "")
                if os.getenv("CARDIOFLOW_LANGFUSE_ENABLED") == "1" else ""
            )
            app.state.pressure_alert_rule = pressure_alert_rule
            app.state.adherence_store = None
            app.state.adherence_journal = PostgresAdherenceLog(alerts_dsn) if use_adherence_journal else None
            app.state.red_alerts = PostgresRedAlerts(alerts_dsn) if alerts_dsn else None
            app.state.organizational_kb = OrganizationalKnowledgeBase(knowledge_dsn) if knowledge_dsn else None
            app.state.summary_source = TimescaleSummarySource(summary_dsn) if summary_dsn else None
            app.state.generate = render_summary
            if mode == "openai" or (redis_url and text_mode == "openai"):
                api_key = os.getenv("OPENAI_API_KEY", "").strip()
                if not api_key:
                    raise RuntimeError("Для режима openai задайте OPENAI_API_KEY.")
                from openai import OpenAI, OpenAIError

                telemetry = resources.enter_context(telemetry_from_env())
                openai_client = resources.enter_context(
                    OpenAI(api_key=api_key, timeout=5.0, max_retries=0)
                )

            if mode == "openai":
                summary_model = os.getenv("CARDIOFLOW_SUMMARY_MODEL", "").strip()
                if not summary_model:
                    raise RuntimeError("Для openai задайте CARDIOFLOW_SUMMARY_MODEL.")

                def request_summary(prompt: str, payload: str) -> str:
                    try:
                        return request_openai_summary(
                            openai_client, summary_model, prompt, payload, telemetry=telemetry,
                        )
                    except (OpenAIError, ValidationError):
                        raise SummaryGenerationError("Провайдер не сформировал сводку.") from None

                app.state.generate = DoctorSummaryGenerator(request_summary).generate

            if redis_url:
                text_classifier = None
                if text_mode == "fixture":
                    text_classifier = ("fixture", classify_fixture)
                elif text_mode == "openai":
                    adherence_model = os.getenv("CARDIOFLOW_ADHERENCE_MODEL", "").strip()
                    if not adherence_model:
                        raise RuntimeError("Для openai задайте CARDIOFLOW_ADHERENCE_MODEL.")

                    def request_classification(prompt: str, text: str) -> str:
                        try:
                            return request_openai_classification(
                                openai_client, adherence_model, prompt, text, telemetry=telemetry,
                            )
                        except (OpenAIError, ValidationError):
                            raise AdherenceClassificationError("Провайдер не классифицировал реплику.") from None

                    text_classifier = ("openai", request_classification)
                redis_client = resources.enter_context(
                    Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2)
                )
                app.state.adherence_store = RedisAdherenceStore(redis_client, text_classifier=text_classifier)
            yield

    app = FastAPI(title="CardioFlow Internal API", version="1.0.0", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)

    def require_backend(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        if credentials is None or not compare_digest(credentials.credentials.encode(), token.encode()):
            raise HTTPException(
                status_code=401, detail="Требуется токен backend.", headers={"WWW-Authenticate": "Bearer"}
            )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, _error: RequestValidationError) -> JSONResponse:
        detail = (
            "Некорректный запрос сводки."
            if request.scope.get("endpoint") in (create_summary, create_summary_from_db, create_summary_with_mis)
            else "Некорректный запрос CardioFlow."
        )
        return JSONResponse(status_code=422, content={"detail": detail})

    def generate_response(
        metrics: SummaryMetrics, request: Request, *, extract: SyntheticMisExtract | None = None,
    ) -> SummaryResponse:
        generate = request.app.state.generate
        try:
            summary = generate(metrics) if extract is None else summary_with_mis_context(
                metrics, extract, generate=generate,
            )
        except SummaryGenerationError:
            raise HTTPException(status_code=502, detail="Сводка провайдера недоступна.") from None
        return SummaryResponse(mode=mode, bullets=summary.bullets)

    @app.post("/internal/v1/doctor-summaries", dependencies=[Depends(require_backend)])
    def create_summary(body: SummaryRequest, request: Request) -> SummaryResponse:
        return generate_response(body.metrics, request)

    def summarize_window(
        body: SummaryWindowRequest, request: Request, *, extract: SyntheticMisExtract | None = None,
    ) -> SummaryResponse:
        if body.expected_mode is not None and body.expected_mode != mode:
            raise HTTPException(status_code=409, detail="Запрошенный режим сводки не совпадает с режимом API.")
        source = request.app.state.summary_source
        if source is None:
            raise HTTPException(status_code=503, detail="TimescaleDB для сводки не настроен.")
        try:
            metrics = source.aggregate(body.patient_id, body.end_exclusive)
        except SummaryDataError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        except ValidationError:
            raise HTTPException(status_code=422, detail="Агрегаты из БД не прошли проверку.") from None
        except psycopg.Error:
            raise HTTPException(status_code=503, detail="Хранилище сводки временно недоступно.") from None
        with synthetic_usage_subject(body.patient_id, request.app.state.usage_hmac_key):
            return generate_response(metrics, request, extract=extract)

    @app.post(SUMMARY_DB_PATH, dependencies=[Depends(require_backend)])
    def create_summary_from_db(body: SummaryWindowRequest, request: Request) -> SummaryResponse:
        return summarize_window(body, request)

    @app.post("/internal/v1/doctor-summaries/from-db-with-mis", dependencies=[Depends(require_backend)])
    def create_summary_with_mis(body: SummaryWindowWithMisRequest, request: Request) -> SummaryResponse:
        return summarize_window(body, request, extract=body.extract)

    app.include_router(adherence_router, dependencies=[Depends(require_backend)])
    app.include_router(alert_router, dependencies=[Depends(require_backend)])
    app.include_router(pressure_router, dependencies=[Depends(require_backend)])
    app.include_router(organizational_router, dependencies=[Depends(require_backend)])
    return app
