"""Локальная очистка распространённых форматов PII для синтетического стенда."""

import re
import unicodedata


DOCUMENT_ID = re.compile(
    r"\b(?:снилс|инн|паспорт|номер медкарты|номер медицинской карты)"
    r"[ \t]*(?:[:=]|no[ \t]*[:=]?)[ \t]*(?:[0-9]+[ \t-]+)*[0-9]+\b",
    re.IGNORECASE,
)
BIRTH_DATE = re.compile(
    r"\b(?:дата[ \t]+рождения|д\.[ \t]*р\.)[ \t]*[:=][ \t]*"
    r"(?:[0-9]{4}[-./][0-9]{1,2}[-./][0-9]{1,2}|[0-9]{1,2}[-./][0-9]{1,2}[-./][0-9]{4})\b",
    re.IGNORECASE,
)
EMAIL = re.compile(r"[\w.%+-]+@(?:[\w-]+\.)+[\w-]+")
LABELED_PII = re.compile(
    r"\b(?:фио|имя|дата рождения|адрес|номер полиса|полис|номер карты|карта)"
    r"[ \t]*[:=][ \t]*[^;\n]+",
    re.IGNORECASE,
)
PHONE = re.compile(
    r"(?<!\w)(?:\+7|7|8)[ .-]*(?:\([0-9]{3}\)|[0-9]{3})"
    r"[ .-]*[0-9]{3}[ .-]*[0-9]{2}[ .-]*[0-9]{2}(?!\w)"
)
LONG_ID = re.compile(r"(?<!\d)(?:[0-9][ -]?){12,18}[0-9](?![ -]?[0-9])")


def redact_adherence_text(text: str) -> str:
    """Заменить совпадения плейсхолдерами и сохранить остальной текст."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Cf")
    redacted = DOCUMENT_ID.sub("[ID]", normalized)
    redacted = BIRTH_DATE.sub("[ID]", redacted)
    redacted = LABELED_PII.sub("[ID]", redacted)
    redacted = EMAIL.sub("[ID]", redacted)
    redacted = LONG_ID.sub("[ID]", redacted)
    return PHONE.sub("[PHONE]", redacted).strip()
