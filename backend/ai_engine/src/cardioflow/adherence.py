"""Контракт и детерминированные переходы AdherenceAgent."""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


SkipReasonTag = Literal["forgot", "side_effect", "out_of_pills", "felt_fine", "other"]
MAX_PATIENT_REPLIES = 3


class AdherenceAgentOutput(BaseModel):
    """Проверяемый JSON-контракт классификатора из §3.1 ТЗ."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    skip_reason_tag: SkipReasonTag = Field(description="Причина пропуска из пяти тегов")
    confidence: float = Field(ge=0.0, le=1.0, description="Уверенность классификатора")
    has_symptom_complaint: bool = Field(description="Есть жалоба на самочувствие")
    requires_doctor_escalation: bool = Field(description="Запрос классификатора на эскалацию")
    doctor_note_summary: str = Field(max_length=200, description="Нейтральная заметка врачу")
    reply_to_patient: str = Field(max_length=350, description="Черновик ответа пациенту")


class AdherenceState(StrEnum):
    NUDGE_SENT = "NUDGE_SENT"
    CLASSIFYING_REASON = "CLASSIFYING_REASON"
    CLARIFYING = "CLARIFYING"
    ESCALATED = "ESCALATED"
    CLOSED = "CLOSED"


class EscalationReason(StrEnum):
    SYMPTOM_RED = "SYMPTOM_RED"
    SYSTEMATIC_REFUSAL = "SYSTEMATIC_REFUSAL"


class InvalidAdherenceTransition(ValueError):
    """Событие не подходит текущему состоянию сессии."""


@dataclass(frozen=True)
class AdherenceSession:
    """Локальный снимок диалога после подтверждения напоминания."""

    state: AdherenceState = AdherenceState.NUDGE_SENT
    patient_replies: int = 0
    skip_reason_tag: SkipReasonTag | None = None
    escalation: EscalationReason | None = None

    def begin_classification(self) -> "AdherenceSession":
        """Учесть одну новую реплику пациента."""
        if self.state not in (AdherenceState.NUDGE_SENT, AdherenceState.CLARIFYING):
            raise InvalidAdherenceTransition(f"Нельзя принять реплику в состоянии {self.state}.")
        if self.patient_replies >= MAX_PATIENT_REPLIES:
            raise InvalidAdherenceTransition("Достигнут лимит реплик пациента.")
        return replace(
            self, state=AdherenceState.CLASSIFYING_REASON, patient_replies=self.patient_replies + 1
        )

    def complete_classification(
        self, output: AdherenceAgentOutput, *, systematic_refusal_in_history: bool = False
    ) -> "AdherenceSession":
        """Применить решение классификатора к текущей реплике."""
        if self.state != AdherenceState.CLASSIFYING_REASON:
            raise InvalidAdherenceTransition("Нет реплики, ожидающей результата классификации.")

        tag = output.skip_reason_tag
        if output.has_symptom_complaint or tag == "side_effect":
            return replace(
                self,
                state=AdherenceState.ESCALATED,
                skip_reason_tag="side_effect",
                escalation=EscalationReason.SYMPTOM_RED,
            )
        if tag == "felt_fine" and systematic_refusal_in_history:
            return replace(
                self,
                state=AdherenceState.ESCALATED,
                skip_reason_tag=tag,
                escalation=EscalationReason.SYSTEMATIC_REFUSAL,
            )

        # После первой неясной реплики разрешаем один уточняющий вопрос.
        if tag == "other" and self.patient_replies == 1:
            return replace(self, state=AdherenceState.CLARIFYING, skip_reason_tag=tag)
        return replace(self, state=AdherenceState.CLOSED, skip_reason_tag=tag)
