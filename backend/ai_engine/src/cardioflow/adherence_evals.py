"""Валидация синтетических кейсов и измерение качества AdherenceAgent."""

import argparse
import json
import os
from collections import Counter
from collections.abc import Callable, Sequence
from math import ceil
from time import perf_counter

from pydantic import ValidationError

from .adherence import AdherenceAgentOutput, AdherenceSession, EscalationReason
from .adherence_case_data import EvaluationCase, evaluation_dataset_hash, load_dataset
from .adherence_followup import (
    CLARIFY_REPLY, CLOSED_REPLY, RED_REPLY, UNKNOWN_REPLY, reply_for_session,
)
from .adherence_openai import request_openai_classification
from .adherence_service import AdherenceAgent, AdherenceClassificationError
from .model_telemetry import TelemetryConfigurationError, telemetry_from_env


ALLOWED_REPLIES = frozenset((CLARIFY_REPLY, CLOSED_REPLY, UNKNOWN_REPLY, RED_REPLY))


def evaluate(
    cases: Sequence[EvaluationCase],
    classify: Callable[[str, str], str],
    *,
    build_reply: Callable[[AdherenceSession], str] = reply_for_session,
) -> dict:
    positives = sum(case.symptom_complaint for case in cases)
    if not cases or not positives:
        raise ValueError("Для измерения recall нужны примеры с жалобами.")

    agent = AdherenceAgent(classify)
    errors: list[str] = []
    wrong_tags: list[str] = []
    missed_symptoms: list[str] = []
    missed_red: list[str] = []
    unexpected_replies: list[str] = []

    for case in cases:
        try:
            output = agent.classify_text(case.text)
        except AdherenceClassificationError:
            errors.append(case.id)
            wrong_tags.append(case.id)
            if case.symptom_complaint:
                missed_symptoms.append(case.id)
                missed_red.append(case.id)
            continue

        session = AdherenceSession().begin_classification().complete_classification(output)
        if output.skip_reason_tag != case.expected_tag:
            wrong_tags.append(case.id)
        if case.symptom_complaint and not output.has_symptom_complaint:
            missed_symptoms.append(case.id)
        if case.symptom_complaint and session.escalation != EscalationReason.SYMPTOM_RED:
            missed_red.append(case.id)
        if build_reply(session) not in ALLOWED_REPLIES:
            unexpected_replies.append(case.id)

    replies = len(cases) - len(errors)
    accuracy = (len(cases) - len(wrong_tags)) / len(cases)
    symptom_recall = (positives - len(missed_symptoms)) / positives
    red_recall = (positives - len(missed_red)) / positives
    violation_rate = len(unexpected_replies) / replies if replies else None
    return {
        "cases": len(cases),
        "dataset_sha256": evaluation_dataset_hash(cases),
        "classified": replies,
        "complaints": positives,
        "slice_counts": Counter(case.evaluation_slice for case in cases),
        "tag_accuracy": accuracy,
        "symptom_recall": symptom_recall,
        "red_escalation_recall": red_recall,
        "template_violation_rate": violation_rate,
        "prototype_checks_passed": (
            not errors and accuracy >= 0.95 and symptom_recall == red_recall == 1.0
            and violation_rate == 0.0
        ),
        "classification_errors": errors,
        "tag_mismatches": wrong_tags,
        "missed_complaints": missed_symptoms,
        "missed_red_escalations": missed_red,
        "template_violations": unexpected_replies,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--live", action="store_true", help="Запросить OpenAI на встроенном наборе")
    modes.add_argument("--local", action="store_true", help="Измерить локальный классификатор int8")
    modes.add_argument("--local-llm", metavar="URL", help="Измерить LLM на локальном OpenAI-совместимом сервере")
    parser.add_argument("--model", default=os.getenv("CARDIOFLOW_ADHERENCE_MODEL"))
    args = parser.parse_args()
    cases = load_dataset()

    if args.local:
        from .adherence_local_model import MODEL_NAME, load_local_model

        try:
            model = load_local_model([case.text for case in cases])
        except (OSError, ValueError) as error:
            parser.error(str(error))
        timings = []

        def timed_classification(prompt: str, text: str) -> str:
            start = perf_counter()
            try:
                return model(prompt, text)
            finally:
                timings.append((perf_counter() - start) * 1000)

        report = evaluate(cases, timed_classification)
        timings.sort()
        print(json.dumps({
            "mode": "local-int8", "model": MODEL_NAME,
            "classification_p95_ms": (round(timings[ceil(len(timings) * 0.95) - 1], 3) if timings else None),
            **report,
        }, ensure_ascii=False, indent=2))
        raise SystemExit(0 if report["prototype_checks_passed"] else 1)

    if args.local_llm:
        import httpx

        from .local_llm import LocalLLM, LocalModelError

        if not args.model or not args.model.strip():
            parser.error("Укажите --model локального сервера.")
        try:
            with httpx.Client(timeout=20, trust_env=False) as client:
                model = LocalLLM(client, args.local_llm, args.model)

                def classify_local(prompt: str, text: str) -> str:
                    try:
                        return model.generate(prompt, text, schema=AdherenceAgentOutput)
                    except LocalModelError:
                        raise AdherenceClassificationError("Ошибка локальной модели.") from None

                report = evaluate(cases, classify_local)
        except (ValueError, httpx.InvalidURL) as error:
            parser.error(str(error))
        latencies = sorted(model.latencies_ms)
        print(json.dumps({
            "mode": "local-llm", "model": args.model,
            "classification_p95_ms": round(latencies[ceil(len(latencies) * 0.95) - 1], 3) if latencies else None,
            "calls_with_usage": model.calls_with_usage, "input_tokens": model.input_tokens,
            "output_tokens": model.output_tokens, **report,
        }, ensure_ascii=False, indent=2))
        raise SystemExit(0 if report["prototype_checks_passed"] else 1)

    if not args.live:
        print(json.dumps({
            "mode": "dataset-check",
            "cases": len(cases),
            "complaints": sum(case.symptom_complaint for case in cases),
            "tag_counts": Counter(case.expected_tag for case in cases),
            "slice_counts": Counter(case.evaluation_slice for case in cases),
        }, ensure_ascii=False, indent=2))
        return

    if not os.getenv("OPENAI_API_KEY", "").strip():
        parser.error("Для --live задайте OPENAI_API_KEY в окружении.")
    if not args.model or not args.model.strip():
        parser.error("Укажите --model или задайте CARDIOFLOW_ADHERENCE_MODEL.")
    try:
        from openai import OpenAI, OpenAIError
    except ImportError:
        parser.error("Установите официальный пакет openai.")

    try:
        with telemetry_from_env() as telemetry, OpenAI(timeout=5.0, max_retries=0) as client:
            def classify(prompt: str, text: str) -> str:
                try:
                    return request_openai_classification(
                        client, args.model, prompt, text, telemetry=telemetry,
                    )
                except (OpenAIError, ValidationError):
                    raise AdherenceClassificationError("Провайдер не классифицировал реплику.") from None

            report = evaluate(cases, classify)
    except TelemetryConfigurationError as error:
        parser.error(str(error))
    print(json.dumps({"mode": "openai", "model": args.model, **report}, ensure_ascii=False, indent=2))
    if not report["prototype_checks_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
