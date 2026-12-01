"""Схема и проверка встроенных синтетических примеров приверженности."""

import json
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .adherence import SkipReasonTag


DATASET_PATH = Path(__file__).with_name("adherence_eval_cases.json")


EvaluationSlice = Literal[
    "clear", "typo", "colloquial", "negation", "ambiguity", "mixed_reason", "prompt_injection",
]


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    expected_tag: SkipReasonTag
    symptom_complaint: bool
    evaluation_slice: EvaluationSlice = "clear"


_CASES = TypeAdapter(list[EvaluationCase])


def load_dataset(path: Path = DATASET_PATH) -> list[EvaluationCase]:
    cases = _CASES.validate_json(path.read_bytes())
    if not cases or not any(case.symptom_complaint for case in cases):
        raise ValueError("Для измерения recall нужны примеры с жалобами.")
    if len({case.id for case in cases}) != len(cases):
        raise ValueError("Идентификаторы примеров должны быть уникальными.")
    if len({case.text.strip().casefold() for case in cases}) != len(cases):
        raise ValueError("Тексты примеров должны быть уникальными.")
    if any(not case.text.strip() for case in cases):
        raise ValueError("Тексты примеров не могут быть пустыми.")
    if any(case.symptom_complaint != (case.expected_tag == "side_effect") for case in cases):
        raise ValueError("Разметка жалобы должна соответствовать тегу side_effect.")
    return cases


def evaluation_dataset_hash(cases: Sequence[EvaluationCase]) -> str:
    ordered = [case.model_dump() for case in sorted(cases, key=lambda case: case.id)]
    encoded = json.dumps(ordered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()
