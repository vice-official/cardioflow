"""Идентификатор синтетической реплики и структура сохранённого перехода."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from .adherence import AdherenceSession, SkipReasonTag


TextMode = Literal["fixture", "openai"]


class ReplyIdentity(BaseModel):
    reply_id: UUID
    selection: SkipReasonTag | None = None
    text_case: str | None = None
    systematic_refusal_in_history: bool

    def payload(self) -> tuple[SkipReasonTag | None, str | None, bool]:
        return self.selection, self.text_case, self.systematic_refusal_in_history


class StoredReply(ReplyIdentity):
    result: AdherenceSession
    classifier_mode: TextMode | None = None


class SessionRecord(BaseModel):
    current: AdherenceSession
    history: list[StoredReply] = Field(default_factory=list)
