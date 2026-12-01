"""CLI для прогона сводки на синтетических данных через OpenAI API."""

import argparse
import os
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel, ConfigDict, ValidationError

from .doctor_summary import SummaryMetrics
from .model_request import request_structured_output
from .model_telemetry import LangfuseTelemetry, TelemetryConfigurationError, telemetry_from_env
from .summary_generator import DoctorSummaryGenerator, SummaryGenerationError


class ModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bullets: list[str]


def request_openai_summary(
    client, model: str, system_prompt: str, metrics_json: str,
    *, telemetry: LangfuseTelemetry | None = None,
) -> str:
    parsed = request_structured_output(
        client, model, system_prompt, metrics_json, schema=ModelOutput,
        operation="cardioflow.doctor_summary", telemetry=telemetry,
    )
    if parsed is None:
        raise SummaryGenerationError("Провайдер не вернул структурированную сводку.")
    return parsed.model_dump_json()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path, help="JSON с синтетическими агрегатами")
    parser.add_argument("--model", required=True, help="Модель с поддержкой Structured Outputs")
    parser.add_argument("--local-llm", metavar="URL", help="Локальный OpenAI-совместимый сервер")
    args = parser.parse_args()
    try:
        metrics = SummaryMetrics.model_validate_json(args.metrics.read_bytes())
    except (OSError, ValidationError):
        parser.error("Не удалось загрузить синтетические агрегаты.")

    if args.local_llm:
        import httpx

        from .local_llm import LocalLLM, LocalModelError

        started = perf_counter()
        try:
            with httpx.Client(timeout=20, trust_env=False) as client:
                local_model = LocalLLM(client, args.local_llm, args.model)
                summary = DoctorSummaryGenerator(
                    lambda prompt, data: local_model.generate(prompt, data, schema=ModelOutput),
                ).generate(metrics)
        except (LocalModelError, SummaryGenerationError, ValueError, httpx.InvalidURL) as error:
            parser.exit(1, f"Локальная модель: {error}\n")
        print(f"Синтетические данные · локальная LLM · вызов и проверка: {perf_counter() - started:.3f} с")
        for bullet in summary.bullets:
            print(f"- {bullet}")
        return

    if not os.getenv("OPENAI_API_KEY"):
        parser.error("Задайте OPENAI_API_KEY в окружении.")
    try:
        from openai import OpenAI, OpenAIError
    except ImportError:
        parser.error("Установите официальный пакет openai.")

    started = perf_counter()
    try:
        with telemetry_from_env() as telemetry, OpenAI(timeout=5.0, max_retries=0) as client:
            generator = DoctorSummaryGenerator(
                lambda prompt, data: request_openai_summary(
                    client, args.model, prompt, data, telemetry=telemetry,
                )
            )
            summary = generator.generate(metrics)
    except (SummaryGenerationError, TelemetryConfigurationError) as error:
        parser.exit(1, f"{error}\n")
    except (OpenAIError, ValidationError) as error:
        parser.exit(1, f"Ошибка OpenAI API: {type(error).__name__}.\n")

    print(f"Синтетические данные · OpenAI · вызов и проверка: {perf_counter() - started:.3f} с")
    for bullet in summary.bullets:
        print(f"- {bullet}")


if __name__ == "__main__":
    main()
