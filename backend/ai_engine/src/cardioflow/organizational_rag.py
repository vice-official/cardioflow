"""Векторный поиск по фиксированной организационной базе синтетического стенда."""

import argparse
import json
import os
import re
import unicodedata
from dataclasses import asdict, dataclass
from hashlib import blake2b

import psycopg


_EMBEDDING_SIZE = 256
_EMBEDDING_VERSION = "ru-char-3-4-v1"
_MIN_SIMILARITY = 0.38
_MIN_MARGIN = 0.05
_MEDICAL_TOPICS = re.compile(
    r"\b(?:доз\w*|таблет\w*|лекарств\w*|лечени\w*|симптом\w*|диагноз\w*|терапи\w*)\b"
)


@dataclass(frozen=True)
class KnowledgeEntry:
    source: str
    retrieval_text: str
    answer: str


@dataclass(frozen=True)
class KnowledgeAnswer:
    source: str
    answer: str


_ENTRIES = (
    KnowledgeEntry(
        "demo-measurement-history",
        "Где посмотреть историю измерений? Как открыть прошлые замеры в тестовом кабинете?",
        "В тестовом кабинете история измерений открывается из раздела «Замеры».",
    ),
    KnowledgeEntry(
        "demo-alert-inbox",
        "Где врачу найти входящие уведомления и RED-алерты? Как открыть кабинет врача?",
        "В демонстрации уведомление сохраняется во входящих назначенного врача.",
    ),
    KnowledgeEntry(
        "demo-feedback",
        "Куда сообщить об ошибке приложения? Как связаться с технической поддержкой?",
        "Если демонстрация завершилась ошибкой, сообщите команде, на каком шаге это произошло.",
    ),
    KnowledgeEntry(
        "demo-export-summary",
        "Как скачать или экспортировать файл со сводкой? Где выгрузка отчёта?",
        "В синтетическом примере сводка возвращается через API в виде четырёх пунктов.",
    ),
)
_BY_SOURCE = {entry.source: entry for entry in _ENTRIES}


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(re.findall(r"\w+", folded))


def _embedding(text: str) -> str | None:
    normalized = _normalize(text)
    counts = [0] * _EMBEDDING_SIZE
    for width in (3, 4):
        for index in range(len(normalized) - width + 1):
            value = int.from_bytes(
                blake2b(normalized[index:index + width].encode(), digest_size=8).digest(),
                "big",
            )
            counts[value % _EMBEDDING_SIZE] += 1 if value & (1 << 63) else -1
    if not any(counts):
        return None
    return json.dumps(counts, separators=(",", ":"))


class OrganizationalKnowledgeBase:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def seed_synthetic_entries(self) -> None:
        with psycopg.connect(self._dsn, connect_timeout=2) as connection, connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO organizational_kb (source, embedding_version, embedding)
                VALUES (%s, %s, %s::vector)
                ON CONFLICT (source) DO UPDATE SET
                    embedding_version = EXCLUDED.embedding_version,
                    embedding = EXCLUDED.embedding
                """,
                [(entry.source, _EMBEDDING_VERSION, _embedding(entry.retrieval_text)) for entry in _ENTRIES],
            )

    def answer(self, question: str) -> KnowledgeAnswer | None:
        if _MEDICAL_TOPICS.search(_normalize(question)):
            return None
        query_vector = _embedding(question)
        if query_vector is None:
            return None

        with psycopg.connect(self._dsn, connect_timeout=2) as connection:
            connection.read_only = True
            connection.execute("SET LOCAL statement_timeout = '3s'")
            matches = connection.execute(
                """
                SELECT source, embedding <=> %s::vector AS distance
                FROM organizational_kb
                WHERE embedding_version = %s AND source = ANY(%s::text[])
                ORDER BY distance, source
                LIMIT 2
                """,
                (query_vector, _EMBEDDING_VERSION, list(_BY_SOURCE)),
            ).fetchall()

        if not matches:
            return None
        source, nearest_distance = matches[0]
        if nearest_distance is None or 1 - nearest_distance < _MIN_SIMILARITY:
            return None
        if len(matches) > 1 and matches[1][1] - nearest_distance < _MIN_MARGIN:
            return None
        return KnowledgeAnswer(source=source, answer=_BY_SOURCE[source].answer)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--seed", action="store_true", help="Загрузить синтетические записи")
    actions.add_argument("--question", help="Синтетический организационный вопрос")
    args = parser.parse_args()
    dsn = os.getenv("CARDIOFLOW_KB_PG_DSN", "").strip()
    if not dsn:
        parser.error("Задайте CARDIOFLOW_KB_PG_DSN для тестовой базы pgvector.")
    knowledge = OrganizationalKnowledgeBase(dsn)
    try:
        if args.seed:
            knowledge.seed_synthetic_entries()
            print(f"Синтетические документы в pgvector: {len(_ENTRIES)}")
            return
        answer = knowledge.answer(args.question)
    except psycopg.Error:
        parser.exit(1, "Не удалось обратиться к синтетической базе знаний.\n")
    print(json.dumps(asdict(answer) if answer else None, ensure_ascii=False))


if __name__ == "__main__":
    main()
