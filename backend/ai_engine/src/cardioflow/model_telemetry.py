"""Передача метаданных вызовов модели в явно настроенный Langfuse."""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
from hmac import digest
from time import perf_counter
from typing import Literal
from uuid import UUID, uuid4


Operation = Literal["cardioflow.doctor_summary", "cardioflow.adherence_classification"]
Outcome = Literal["success", "refusal", "invalid_output", "provider_error"]
OPERATIONS = ("cardioflow.doctor_summary", "cardioflow.adherence_classification")

_logger = logging.getLogger(__name__)
_usage_subject: ContextVar[UUID | None] = ContextVar("usage_subject", default=None)


@contextmanager
def synthetic_usage_subject(subject: UUID | None, key: str) -> Iterator[None]:
    """Привязать вызов модели к псевдониму синтетического участника."""
    pseudonym = None
    if subject is not None and key:
        pseudonym = UUID(bytes=digest(key.encode("utf-8"), subject.bytes, "sha256")[:16])
    token = _usage_subject.set(pseudonym)
    try:
        yield
    finally:
        _usage_subject.reset(token)


class TelemetryConfigurationError(RuntimeError):
    """Трассировка включена, но её параметры неполны."""


@dataclass
class ModelMeasurement:
    outcome: Outcome = "provider_error"
    usage: dict[str, int] = field(default_factory=dict)


class LangfuseTelemetry:
    def __init__(self, client):
        self._client = client

    def start(self, operation: Operation, model: str, prompt_version: str):
        try:
            return self._client.start_observation(
                as_type="generation", name=operation, model=model, version=prompt_version,
            )
        except Exception:
            _logger.warning("Не удалось открыть событие телеметрии LLM.")
            return None

    @staticmethod
    def finish(observation, measurement: ModelMeasurement, duration_ms: float) -> None:
        try:
            metadata = {"duration_ms": duration_ms, "outcome": measurement.outcome}
            subject = _usage_subject.get()
            if subject is not None:
                metadata.update(usage_synthetic="true", usage_subject_key=str(subject), usage_request_id=str(uuid4()))
            try:
                observation.update(
                    level="DEFAULT" if measurement.outcome == "success" else "ERROR",
                    status_message=measurement.outcome,
                    metadata=metadata,
                    usage_details=measurement.usage or None,
                )
            finally:
                observation.end()
        except Exception:
            _logger.warning("Не удалось завершить событие телеметрии LLM.")


@contextmanager
def measure_model_call(
    telemetry: LangfuseTelemetry | None,
    operation: Operation,
    model: str,
    system_prompt: str,
) -> Iterator[ModelMeasurement]:
    measurement = ModelMeasurement()
    observation = None
    if telemetry is not None:
        fingerprint = sha256(system_prompt.encode("utf-8")).hexdigest()[:16]
        observation = telemetry.start(operation, model, fingerprint)

    began = perf_counter()
    try:
        yield measurement
    finally:
        if observation is not None:
            LangfuseTelemetry.finish(observation, measurement, round((perf_counter() - began) * 1000, 3))


@contextmanager
def telemetry_from_env() -> Iterator[LangfuseTelemetry | None]:
    if os.getenv("CARDIOFLOW_LANGFUSE_ENABLED") != "1":
        yield None
        return

    base_url = os.getenv("LANGFUSE_BASE_URL", "").strip()
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not (base_url and public_key and secret_key):
        raise TelemetryConfigurationError(
            "Для Langfuse задайте LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY и LANGFUSE_SECRET_KEY."
        )
    try:
        from langfuse import Langfuse
        from opentelemetry.sdk.trace import TracerProvider
    except ImportError:
        raise TelemetryConfigurationError("Для телеметрии установите langfuse версии 5.") from None

    client = Langfuse(
        base_url=base_url,
        public_key=public_key,
        secret_key=secret_key,
        tracer_provider=TracerProvider(),
        should_export_span=lambda span: span.name in OPERATIONS,
    )
    try:
        yield LangfuseTelemetry(client)
    finally:
        try:
            client.shutdown()
        except Exception:
            _logger.warning("Не удалось завершить работу клиента телеметрии.")
