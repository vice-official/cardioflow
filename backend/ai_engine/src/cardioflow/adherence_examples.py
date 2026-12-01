"""Заранее подготовленные реплики синтетического стенда."""

from functools import cache
from typing import Literal

from .adherence import SkipReasonTag
from .adherence_case_data import load_dataset
from .adherence_privacy import redact_adherence_text
from .adherence_service import AdherenceAgent, AdherenceClassificationError


SyntheticCase = Literal["forgot", "other", "side-effect"]

SYNTHETIC_CASES: dict[SyntheticCase, str] = {
    "forgot": "Закрутилась с делами и забыла отметить приём.",
    "other": "Не знаю, почему пропустил.",
    "side-effect": "После прошлой таблетки кружилась голова, поэтому не стал принимать.",
}

FIXTURE_TAGS: dict[SyntheticCase, SkipReasonTag] = {
    "forgot": "forgot",
    "other": "other",
    "side-effect": "side_effect",
}


@cache
def _catalog() -> tuple[dict[str, str], dict[str, str], dict[str, SkipReasonTag]]:
    cases = load_dataset()
    texts = {case.id: case.text for case in cases}
    tags = {case.id: case.expected_tag for case in cases}
    texts.update(SYNTHETIC_CASES)
    tags.update(FIXTURE_TAGS)
    keys_by_text = {text: key for key, text in texts.items()}
    clean_tags: dict[str, SkipReasonTag] = {}
    for key, text in texts.items():
        cleaned = redact_adherence_text(text)
        if clean_tags.setdefault(cleaned, tags[key]) != tags[key]:
            raise ValueError("Две синтетические реплики после очистки имеют разные теги.")
    return texts, keys_by_text, clean_tags


def find_synthetic_case(text: str) -> str | None:
    return _catalog()[1].get(text.strip())


def synthetic_case_text(case: str) -> str:
    return _catalog()[0][case]


def classify_fixture(_prompt: str, text: str) -> str:
    tag = _catalog()[2].get(text)
    if tag is None:
        raise AdherenceClassificationError("Реплика отсутствует в синтетических примерах.")
    return AdherenceAgent.classify_quick_reply(tag).model_dump_json()
