"""
Интегрированный AI-модуль CardioFlow.
Использует граф состояний LangGraph (AdherenceWorkflow), политику клинической безопасности
(clinical_output_policy), локальный int8-классификатор (LocalInt8Classifier) / OpenAI
и детерминированный генератор сводки врача (DoctorSummary / render_summary) из пакета CardioFlow-AI.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Добавляем ai_engine/src в sys.path для локального запуска без Docker
_AI_SRC = Path(__file__).resolve().parents[2] / "ai_engine" / "src"
if _AI_SRC.exists() and str(_AI_SRC) not in sys.path:
    sys.path.insert(0, str(_AI_SRC))

from app.core.config import settings
from app.schemas import AiReplyRequest, AiReplyResponse

from cardioflow.adherence import AdherenceAgentOutput, AdherenceSession, AdherenceState, EscalationReason
from cardioflow.adherence_examples import classify_fixture, find_synthetic_case
from cardioflow.adherence_followup import reply_for_session
from cardioflow.adherence_local_model import LocalInt8Classifier, TRAINING_PATH, TrainingCorpus
from cardioflow.adherence_service import AdherenceClassificationError
from cardioflow.adherence_workflow import AdherenceWorkflow
from cardioflow.clinical_output_policy import protect_adherence_output
from cardioflow.doctor_summary import SummaryMetrics, render_summary


class IntegratedAdherenceAdapter:
    def __init__(self) -> None:
        self._local_classifier: LocalInt8Classifier | None = None
        if TRAINING_PATH.exists():
            corpus = TrainingCorpus.model_validate_json(TRAINING_PATH.read_text(encoding="utf-8"))
            self._local_classifier = LocalInt8Classifier(corpus)

        self._workflow = AdherenceWorkflow(classify_text=self._classify_text)

    def _classify_text(self, prompt: str, text: str) -> str:
        # 1. Если задан OPENAI_API_KEY и режим openai — вызываем OpenAI с жёсткой JSON-схемой
        if settings.AI_AGENT_MODE == "openai" and settings.OPENAI_API_KEY:
            from cardioflow.adherence_openai import request_openai_classification
            return request_openai_classification(
                prompt,
                text,
                api_key=settings.OPENAI_API_KEY,
                model=settings.OPENAI_MODEL,
            )

        # 2. Проверяем синтетический каталог примеров
        if find_synthetic_case(text) is not None:
            return classify_fixture(prompt, text)

        # 3. Классифицируем локальной int8-моделью (LocalInt8Classifier) + ключевые слова безопасности
        lower = text.lower()
        if any(w in lower for w in ("круж", "тошн", "плохо", "побоч", "болит", "слабост", "давит", "одышк")):
            tag = "side_effect"
            confidence = 0.96
        elif self._local_classifier is not None:
            raw = json.loads(self._local_classifier(prompt, text))
            tag = raw["skip_reason_tag"]
            confidence = raw["confidence"]
        else:
            tag = "other"
            confidence = 0.5

        has_symptom = tag == "side_effect"
        out = AdherenceAgentOutput(
            skip_reason_tag=tag,
            confidence=confidence,
            has_symptom_complaint=has_symptom,
            requires_doctor_escalation=has_symptom or tag == "out_of_pills",
            doctor_note_summary=f"Причина пропуска пациента: {tag}.",
            reply_to_patient="Спасибо за ответ.",
        )
        return protect_adherence_output(out).model_dump_json()

    def process_patient_reply(self, payload: AiReplyRequest) -> AiReplyResponse:
        session = AdherenceSession(state=AdherenceState.NUDGE_SENT, patient_replies=0)
        try:
            if payload.quick_reply_tag:
                updated = self._workflow.handle_quick_reply(session, payload.quick_reply_tag)
            else:
                updated = self._workflow.handle_text(session, payload.message_text)
        except AdherenceClassificationError:
            updated = self._workflow.handle_quick_reply(session, "other")

        tag = updated.skip_reason_tag or "other"
        escalated = (
            updated.state == AdherenceState.ESCALATED
            or updated.escalation == EscalationReason.SYMPTOM_RED
            or tag in ("side_effect", "out_of_pills")
        )

        # Обогащаем канонический ответ из adherence_followup понятным клиническим контекстом
        base_reply = reply_for_session(updated)
        if tag == "side_effect":
            reply = (
                f"{base_reply} Мы уже передали информацию вашему лечащему врачу с высоким приоритетом. "
                "Пожалуйста, не меняйте схему приема самостоятельно — врач или координатор свяжется с вами."
            )
        elif tag == "out_of_pills":
            reply = (
                f"{base_reply} Мы уведомили координатора клиники, чтобы помочь с обновлением рецепта."
            )
        elif tag == "felt_fine":
            reply = (
                f"{base_reply} Напоминаем, что регулярный прием терапии важен даже при хорошем самочувствии."
            )
        elif updated.state == AdherenceState.CLARIFYING:
            reply = base_reply
        else:
            reply = f"{base_reply} Зафиксировал информацию в вашем дневнике для лечащего врача."

        return AiReplyResponse(
            agent_reply=reply,
            detected_tag=tag,
            escalated_to_doctor=escalated,
            is_closed=(updated.state in (AdherenceState.CLOSED, AdherenceState.ESCALATED)),
        )

    def build_doctor_highlights(self, metrics: dict) -> list[str]:
        summary_metrics = SummaryMetrics(
            days=14,
            measurement_adherence_pct=float(metrics.get("measurement_completion_pct", 0)),
            missed_doses=int(metrics.get("missed_doses_count", 0)),
            morning_systolic_change=float(metrics.get("morning_systolic_change", 0.0)),
            evening_systolic_change=float(metrics.get("evening_systolic_change", 0.0)),
            alert_count=int(metrics.get("alert_threshold_hits", 0)),
        )
        summary = render_summary(summary_metrics)
        bullets = list(summary.bullets)
        bullets.append(
            f"Среднее АД за период: утро {metrics.get('avg_morning_bp', '—')}, "
            f"вечер {metrics.get('avg_evening_bp', '—')} мм рт. ст."
        )
        return bullets


ai_agent_adapter = IntegratedAdherenceAdapter()
