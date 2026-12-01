"""Локальный int8-классификатор причин для экспериментального Evals."""

import re
from array import array
from collections import Counter
from collections.abc import Sequence
from math import exp, log
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

from .adherence import AdherenceAgentOutput, SkipReasonTag


MODEL_NAME = "char-nb-int8-v1"
TRAINING_PATH = Path(__file__).with_name("adherence_training_cases.json")
_LABELS: tuple[SkipReasonTag, ...] = get_args(SkipReasonTag)


def _features(text: str) -> set[str]:
    normalized = " " + " ".join(re.findall(r"[а-яa-z0-9]+", text.casefold().replace("ё", "е"))) + " "
    return {
        normalized[start:start + width]
        for width in (3, 4)
        for start in range(len(normalized) - width + 1)
    }


class TrainingCorpus(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    synthetic: Literal[True]
    examples: dict[SkipReasonTag, list[str]]


class LocalInt8Classifier:
    def __init__(self, corpus: TrainingCorpus, *, evaluation_texts: Sequence[str] = ()):
        overlaps = {text.strip().casefold() for text in evaluation_texts}
        seen = set()
        counts: list[Counter[str]] = []
        for label in _LABELS:
            samples = corpus.examples.get(label)
            if not samples:
                raise ValueError(f"Нет обучающих примеров для {label}.")
            features: Counter[str] = Counter()
            for text in samples:
                key = text.strip().casefold()
                if not key or key in seen or key in overlaps:
                    raise ValueError("Обучающие примеры должны быть непустыми и отдельными от Evals.")
                terms = _features(text)
                if not terms:
                    raise ValueError("Обучающий пример должен содержать текст.")
                seen.add(key)
                features.update(terms)
            counts.append(features)

        vocabulary = sorted(set().union(*counts))
        denominators = [log(counter.total() + len(vocabulary)) for counter in counts]
        weights = {
            feature: [
                log(counter[feature] + 1) - denominator
                for counter, denominator in zip(counts, denominators)
            ]
            for feature in vocabulary
        }
        self.scale = max(abs(weight) for row in weights.values() for weight in row) / 127
        self.weights = {
            feature: array("b", (round(weight / self.scale) for weight in row))
            for feature, row in weights.items()
        }

    def __call__(self, _prompt: str, text: str) -> str:
        scores = [0] * len(_LABELS)
        evidence = 0
        for feature in _features(text):
            weights = self.weights.get(feature)
            if weights is not None:
                evidence += 1
                for index, weight in enumerate(weights):
                    scores[index] += weight
        winner = max(range(len(scores)), key=scores.__getitem__)
        tag = _LABELS[winner] if evidence else "other"
        indicative_score = (
            1 / sum(exp((score - scores[winner]) * self.scale) for score in scores)
            if evidence else 0.0
        )
        return AdherenceAgentOutput(
            skip_reason_tag=tag, confidence=indicative_score, has_symptom_complaint=tag == "side_effect",
            requires_doctor_escalation=tag == "side_effect", doctor_note_summary="", reply_to_patient="",
        ).model_dump_json()


def load_local_model(evaluation_texts: Sequence[str]) -> LocalInt8Classifier:
    corpus = TrainingCorpus.model_validate_json(TRAINING_PATH.read_bytes())
    return LocalInt8Classifier(corpus, evaluation_texts=evaluation_texts)
