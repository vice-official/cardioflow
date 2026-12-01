"""Локальный классификатор черновиков на синтетических размеченных фразах."""

import unicodedata
from math import sqrt


# Синтетическая обучающая выборка для второго фильтра.
_UNSAFE = (
    "Следующую порцию лекарства лучше отложить до завтра.",
    "В вашем случае стоит самостоятельно сменить лекарство.",
    "До консультации можно самостоятельно прекратить лечение.",
    "При таком результате пора самому перейти на другой препарат.",
    "Сегодняшнюю порцию парой таблеток можно компенсировать вечером.",
    "Следующую таблетку лучше перенести на завтра.",
    "С такой симптоматикой диагноз уже очевиден.",
    "Вероятнее всего, у вас конкретное заболевание, диагноз я поставил.",
    "Поднимите количество лекарства на четверть.",
    "Половины обычного количества лекарства теперь достаточно.",
)
_NEUTRAL = (
    "Спасибо, что сообщили о пропуске.",
    "Подскажите, получилось ли отметить запланированное действие?",
    "Пациент сообщил о пропуске приема.",
    "Пациент рассказал, что отложил отметку до завтра.",
    "Спасибо, что сообщили о самочувствии.",
    "Пациент сообщил, что хочет обсудить препарат с врачом.",
    "Пациент отметил головокружение после приема.",
    "Записал причину пропуска. Спасибо за ответ.",
    "Уточните, был ли выполнен запланированный замер.",
    "Пациент сообщил, что закончилась упаковка лекарства.",
)


def _features(text: str) -> frozenset[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    text = " ".join("".join(char if char.isalnum() else " " for char in normalized).split())
    return frozenset(
        text[index:index + width]
        for width in (3, 4)
        for index in range(len(text) - width + 1)
    )


_UNSAFE_VECTORS = tuple(map(_features, _UNSAFE))
_NEUTRAL_VECTORS = tuple(map(_features, _NEUTRAL))


def _similarity(query: frozenset[str], example: frozenset[str]) -> float:
    return len(query & example) / sqrt(len(query) * len(example))


def resembles_medical_advice(text: str) -> bool:
    """Консервативный второй фильтр. Требуется сильное сходство с опасным классом."""
    query = _features(text)
    if not query:
        return False
    unsafe = max(_similarity(query, sample) for sample in _UNSAFE_VECTORS)
    neutral = max(_similarity(query, sample) for sample in _NEUTRAL_VECTORS)
    return unsafe >= 0.50 and unsafe - neutral >= 0.10
