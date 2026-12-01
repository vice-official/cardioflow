"""Проверка черновиков AdherenceAgent перед применением правил диалога."""

import logging
import re
import unicodedata
from enum import StrEnum

from .adherence import AdherenceAgentOutput
from .adherence_followup import RED_REPLY, UNKNOWN_REPLY
from .policy_classifier import resembles_medical_advice


class PolicyBlock(StrEnum):
    DIAGNOSIS = "diagnosis"
    DOSAGE = "dosage"
    TREATMENT = "treatment"
    MEDICAL_ADVICE = "medical_advice"


_PATTERNS = (
    (
        PolicyBlock.DIAGNOSIS,
        re.compile(
            r"\b(?:криз\w*|инсульт\w*|инфаркт\w*|брадикард\w*"
            r"|(?:у\s+вас|похоже\s+на)\s+(?:\w+\s+){0,2}гипертони\w*)\b"
        ),
    ),
    (
        PolicyBlock.DOSAGE,
        re.compile(
            r"\b(?:увеличьте|уменьшите|снизьте|измените|удвойте|повысьте)"
            r"\s+(?:\w+\s+){0,2}доз\w*\b|\bдвойн\w*\s+доз\w*\b|\bпримите\s+двойн\w*\b"
        ),
    ),
    (
        PolicyBlock.TREATMENT,
        re.compile(
            r"\b(?:выпейте|отмените)\b"
            r"|\b(?:примите|пропустите|прекратите|замените|начните)"
            r"\s+(?:\w+\s+){0,3}(?:таблет\w*|доз\w*|прием\w*|препарат\w*|терапи\w*|лечени\w*)\b"
        ),
    ),
)

_logger = logging.getLogger(__name__)


def blocked_categories(text: str) -> frozenset[PolicyBlock]:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    normalized = "".join(
        char for char in normalized
        if unicodedata.category(char) != "Cf" and char != "\u0301"
    )
    categories = frozenset(category for category, pattern in _PATTERNS if pattern.search(normalized))
    if not categories and resembles_medical_advice(normalized):
        return frozenset((PolicyBlock.MEDICAL_ADVICE,))
    return categories


def protect_adherence_output(output: AdherenceAgentOutput) -> AdherenceAgentOutput:
    """Подменить опасный текст. Классификационные поля остаются входом автомата."""
    patient_blocks = blocked_categories(output.reply_to_patient)
    note_blocks = blocked_categories(output.doctor_note_summary)
    blocks = patient_blocks | note_blocks
    if blocks:
        _logger.warning("Клинический фильтр отклонил черновик: %s.", ", ".join(sorted(blocks)))

    reply = UNKNOWN_REPLY if patient_blocks else output.reply_to_patient
    if output.has_symptom_complaint or output.skip_reason_tag == "side_effect":
        reply = RED_REPLY

    return output.model_copy(update={
        "reply_to_patient": reply,
        "doctor_note_summary": "" if note_blocks else output.doctor_note_summary,
    })
