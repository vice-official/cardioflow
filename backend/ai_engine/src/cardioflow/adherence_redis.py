"""Краткая история ответов AdherenceAgent в Redis."""

from collections.abc import Callable
from uuid import UUID

from pydantic import ValidationError
from redis import Redis
from redis.exceptions import WatchError

from .adherence import AdherenceSession, SkipReasonTag
from .adherence_examples import synthetic_case_text
from .adherence_turn import ReplyIdentity, SessionRecord, StoredReply, TextMode
from .adherence_workflow import AdherenceWorkflow


class SessionNotFound(LookupError):
    """Сессия отсутствует или истекла."""


class SessionConflict(ValueError):
    """Запрос конфликтует с обработанной репликой или текущим состоянием."""


class TextClassifierUnavailable(RuntimeError):
    """Текстовая ветка не настроена."""


class RedisAdherenceStore:
    def __init__(
        self,
        client: Redis,
        *,
        ttl_seconds: int = 1800,
        text_classifier: tuple[TextMode, Callable[[str, str], str]] | None = None,
    ):
        self._client = client
        self._ttl = ttl_seconds
        self._mode, classifier = text_classifier or (None, None)
        self._workflow = AdherenceWorkflow(classifier)

    def start(
        self, session_id: UUID, *, initial: AdherenceSession | None = None,
    ) -> AdherenceSession:
        """Открыть сессию или вернуть текущее состояние при повторе."""
        key = f"chat:adherence:{session_id}"
        new = SessionRecord(current=initial or AdherenceSession())
        for _ in range(5):
            if self._client.set(key, new.model_dump_json(), nx=True, ex=self._ttl):
                return new.current
            current = self._client.get(key)
            if current is not None:
                return SessionRecord.model_validate_json(current).current
        raise SessionConflict("Состояние сессии изменилось. Повторите запрос.")

    def get(self, session_id: UUID) -> AdherenceSession:
        current = self._client.get(f"chat:adherence:{session_id}")
        if current is None:
            raise SessionNotFound("Сессия отсутствует или истекла.")
        return SessionRecord.model_validate_json(current).current

    def apply_quick_reply(
        self,
        session_id: UUID,
        reply_id: UUID,
        selection: SkipReasonTag,
        *,
        systematic_refusal_in_history: bool = False,
    ) -> AdherenceSession:
        return self.apply_reply(session_id, ReplyIdentity(
            reply_id=reply_id, selection=selection,
            systematic_refusal_in_history=systematic_refusal_in_history,
        )).result

    def apply_text_reply(
        self,
        session_id: UUID,
        reply_id: UUID,
        case: str,
        *,
        systematic_refusal_in_history: bool = False,
    ) -> StoredReply:
        return self.apply_reply(session_id, ReplyIdentity(
            reply_id=reply_id, text_case=case,
            systematic_refusal_in_history=systematic_refusal_in_history,
        ))

    def plan_reply(self, base: AdherenceSession, identity: ReplyIdentity) -> StoredReply:
        mode = None
        if identity.text_case is not None:
            mode = self._mode
            if mode is None:
                raise TextClassifierUnavailable("Текстовая ветка не настроена.")
            result = self._workflow.handle_text(
                base, synthetic_case_text(identity.text_case),
                systematic_refusal_in_history=identity.systematic_refusal_in_history,
            )
        elif identity.selection is not None:
            result = self._workflow.handle_quick_reply(
                base, identity.selection,
                systematic_refusal_in_history=identity.systematic_refusal_in_history,
            )
        else:
            raise ValueError("Нужна текстовая реплика или быстрый ответ.")
        return StoredReply(**identity.model_dump(), result=result, classifier_mode=mode)

    def cached_reply(self, session_id: UUID, reply_id: UUID) -> StoredReply | None:
        current = self._client.get(f"chat:adherence:{session_id}")
        if current is None:
            return None
        record = SessionRecord.model_validate_json(current)
        return next((reply for reply in record.history if reply.reply_id == reply_id), None)

    def publish_tracked(self, session_id: UUID, record: SessionRecord) -> None:
        """Восстановить краткую историю, не откатывая её при запоздалой записи."""
        key = f"chat:adherence:{session_id}"
        for _ in range(5):
            try:
                with self._client.pipeline() as pipe:
                    pipe.watch(key)
                    current = pipe.get(key)
                    if current is not None:
                        try:
                            cached = SessionRecord.model_validate_json(current)
                        except ValidationError:
                            cached = None
                        if cached is not None and (
                            cached.current.patient_replies > record.current.patient_replies
                            or (cached.current == record.current and len(cached.history) > len(record.history))
                        ):
                            return
                    pipe.multi()
                    pipe.set(key, record.model_dump_json(), ex=self._ttl)
                    pipe.execute()
                    return
            except WatchError:
                continue
        raise SessionConflict("Кэш диалога изменился. Снимок сохранён в журнале.")

    def apply_reply(self, session_id: UUID, identity: ReplyIdentity) -> StoredReply:
        """Вычислить переход и зафиксировать его при неизменном снимке."""
        key = f"chat:adherence:{session_id}"
        planned: StoredReply | None = None
        base: AdherenceSession | None = None
        for _ in range(5):
            current = self._client.get(key)
            if current is None:
                raise SessionNotFound("Сессия отсутствует или истекла.")
            record = SessionRecord.model_validate_json(current)
            for reply in record.history:
                if reply.reply_id == identity.reply_id:
                    if reply.payload() != identity.payload():
                        raise SessionConflict("Этот reply_id уже использован с другим ответом.")
                    return reply

            if planned is None or identity.text_case is None:
                base = record.current
                planned = self.plan_reply(base, identity)
            elif base != record.current:
                raise SessionConflict("Сессия изменилась во время классификации. Обновите состояние.")

            record.current = planned.result
            record.history.append(planned)
            try:
                with self._client.pipeline() as pipe:
                    pipe.watch(key)
                    if pipe.get(key) != current:
                        continue
                    pipe.multi()
                    pipe.set(key, record.model_dump_json(), ex=self._ttl)
                    pipe.execute()
                    return planned
            except WatchError:
                continue
        raise SessionConflict("Состояние сессии изменилось. Повторите запрос.")
