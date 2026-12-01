"""Прогон текстовой ветки AdherenceAgent через OpenAI на синтетических репликах."""

import argparse
import os
from functools import partial
from time import perf_counter

from pydantic import ValidationError

from .adherence import AdherenceAgentOutput, AdherenceSession
from .adherence_examples import SYNTHETIC_CASES
from .adherence_service import AdherenceClassificationError
from .adherence_workflow import AdherenceWorkflow
from .model_request import request_structured_output
from .model_telemetry import LangfuseTelemetry, TelemetryConfigurationError, telemetry_from_env


def request_openai_classification(
    client, model: str, system_prompt: str, cleaned_text: str,
    *, telemetry: LangfuseTelemetry | None = None,
) -> str:
    parsed = request_structured_output(
        client, model, system_prompt, cleaned_text, schema=AdherenceAgentOutput,
        operation="cardioflow.adherence_classification", telemetry=telemetry,
    )
    if parsed is None:
        raise AdherenceClassificationError("Провайдер не вернул структурированную классификацию.")
    return parsed.model_dump_json()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=SYNTHETIC_CASES, help="Готовая синтетическая реплика")
    parser.add_argument("--model", default=os.getenv("CARDIOFLOW_ADHERENCE_MODEL"))
    args = parser.parse_args()
    if not os.getenv("OPENAI_API_KEY", "").strip():
        parser.error("Задайте OPENAI_API_KEY в окружении.")
    if not args.model or not args.model.strip():
        parser.error("Укажите --model или задайте CARDIOFLOW_ADHERENCE_MODEL.")
    try:
        from openai import OpenAI, OpenAIError
    except ImportError:
        parser.error("Установите официальный пакет openai.")

    started = perf_counter()
    try:
        with telemetry_from_env() as telemetry, OpenAI(timeout=5.0, max_retries=0) as client:
            classifier = partial(request_openai_classification, client, args.model, telemetry=telemetry)
            workflow = AdherenceWorkflow(classifier)
            result = workflow.handle_text(AdherenceSession(), SYNTHETIC_CASES[args.case])
    except (AdherenceClassificationError, TelemetryConfigurationError) as error:
        parser.exit(1, f"{error}\n")
    except (OpenAIError, ValidationError) as error:
        parser.exit(1, f"Ошибка OpenAI API: {type(error).__name__}.\n")

    print(f"Синтетический сценарий {args.case} · OpenAI · {perf_counter() - started:.3f} с")
    print(f"Состояние: {result.state}; тег: {result.skip_reason_tag}; эскалация: {result.escalation or 'нет'}.")


if __name__ == "__main__":
    main()
