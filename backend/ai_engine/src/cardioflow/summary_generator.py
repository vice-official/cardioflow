"""Генерация четырёх пунктов сводки и сверка фактов."""

import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from .doctor_summary import DoctorSummary, SummaryMetrics


SYSTEM_PROMPT = """Сформулируй четыре кратких фактологических пункта для врача.
Вход — JSON агрегатов за 14 дней. Копируй числа из соответствующих полей.
Порядок и допустимые формулировки:
1. Приверженность замерам — {measurement_adherence_pct}%.
   Или: Выполнено плановых замеров — {measurement_adherence_pct}%.
2. Пропуски приёма лекарств — {missed_doses}.
   Или: Пропущено приёмов лекарств — {missed_doses}.
3. Изменение систолического АД утром — {morning_systolic_change},
   вечером — {evening_systolic_change} мм рт. ст.
   Или: Динамика систолического АД утром — {morning_systolic_change},
   вечером — {evening_systolic_change} мм рт. ст.
4. Срабатывания порогов тревоги — {alert_count}.
   Или: Зафиксировано пороговых алертов — {alert_count}.
Каждый пункт — одна строка до 15 слов. Для динамики укажи знак плюс
или минус. Используй только эти формулировки, без выводов и рекомендаций.
"""

NUMBER = r"[+\-−]?[0-9]+(?:[.,][0-9]+)?(?:[eE][+\-]?[0-9]+)?"
PATTERNS = (
    re.compile(rf"(?:Приверженность замерам|Выполнено плановых замеров) — ({NUMBER})%\."),
    re.compile(r"(?:Пропуски приёма лекарств|Пропущено приёмов лекарств) — ([0-9]+)\."),
    re.compile(
        rf"(?:Изменение|Динамика) систолического АД утром — ({NUMBER}), "
        rf"вечером — ({NUMBER}) мм рт\. ст\."
    ),
    re.compile(r"(?:Срабатывания порогов тревоги|Зафиксировано пороговых алертов) — ([0-9]+)\."),
)


class SummaryGenerationError(ValueError):
    """Сводку модели нельзя показать врачу."""


class DoctorSummaryGenerator:
    def __init__(self, request_summary: Callable[[str, str], str]):
        self._request_summary = request_summary

    def generate(self, metrics: SummaryMetrics) -> DoctorSummary:
        response = self._request_summary(SYSTEM_PROMPT, metrics.model_dump_json())
        try:
            summary = DoctorSummary.model_validate_json(response)
        except ValidationError:
            raise SummaryGenerationError("Ответ модели не прошёл проверку схемы.") from None

        expected = (
            (metrics.measurement_adherence_pct,),
            (metrics.missed_doses,),
            (metrics.morning_systolic_change, metrics.evening_systolic_change),
            (metrics.alert_count,),
        )
        for position, (bullet, pattern, values) in enumerate(
            zip(summary.bullets, PATTERNS, expected, strict=True), start=1
        ):
            match = pattern.fullmatch(bullet)
            if match is None or len(bullet.split()) > 15:
                raise SummaryGenerationError(f"Недопустимая формулировка в пункте {position}.")
            if position == 3 and any(value[0] not in "+-−" for value in match.groups()):
                raise SummaryGenerationError("В динамике АД нужно явно указать знаки.")
            try:
                actual = tuple(
                    Decimal(value.replace(",", ".").replace("−", "-"))
                    for value in match.groups()
                )
            except InvalidOperation:
                raise SummaryGenerationError(f"Некорректное число в пункте {position}.") from None
            if actual != tuple(Decimal(str(value)) for value in values):
                raise SummaryGenerationError(f"Расхождение с агрегатами в пункте {position}.")
        return summary
