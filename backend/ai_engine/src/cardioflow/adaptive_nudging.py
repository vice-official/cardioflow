"""Выбор времени организационных напоминаний по синтетической истории."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from typing import Literal
from zoneinfo import ZoneInfo


Tone = Literal["neutral", "brief"]


@dataclass(frozen=True)
class ReminderPreference:
    hour: int
    tone: Tone


@dataclass(frozen=True)
class ReminderObservation:
    sent_at: datetime
    tone: Tone
    followed_by_checkin: bool


def recommend_preference(
    observations: Iterable[ReminderObservation],
    *,
    zone: ZoneInfo,
    allowed_hours: set[int],
    min_observations: int,
    fallback: ReminderPreference,
) -> ReminderPreference:
    """Выбрать сочетание часа и тона по доле отметок после напоминаний."""
    if type(min_observations) is not int or min_observations < 1:
        raise ValueError("Нужен положительный минимум наблюдений.")
    if any(type(hour) is not int or not 0 <= hour <= 23 for hour in allowed_hours):
        raise ValueError("Допустимые часы задаются целыми числами от 0 до 23.")
    if (
        type(fallback.hour) is not int
        or fallback.hour not in allowed_hours
        or fallback.tone not in ("neutral", "brief")
    ):
        raise ValueError("Исходная настройка должна входить в допустимое окно.")

    outcomes: dict[ReminderPreference, list[bool]] = defaultdict(list)
    for observation in observations:
        if observation.sent_at.utcoffset() is None:
            raise ValueError("История напоминаний должна содержать часовой пояс.")
        if observation.tone not in ("neutral", "brief") or type(observation.followed_by_checkin) is not bool:
            raise ValueError("История содержит недопустимый тон или некорректную отметку.")
        hour = observation.sent_at.astimezone(zone).hour
        if hour in allowed_hours:
            outcomes[ReminderPreference(hour, observation.tone)].append(observation.followed_by_checkin)

    candidates = [
        (preference, values) for preference, values in outcomes.items()
        if len(values) >= min_observations
    ]
    if not candidates:
        return fallback

    def rank(candidate: tuple[ReminderPreference, list[bool]]) -> tuple:
        preference, values = candidate
        return (
            Fraction(sum(values), len(values)), len(values), preference == fallback,
            -preference.hour, preference.tone == "neutral",
        )

    return max(candidates, key=rank)[0]
