"""Внутренний HTTP-контракт для быстрых ответов пациента."""

import logging
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
from redis.exceptions import RedisError

from .adherence import (
    AdherenceSession, AdherenceState, EscalationReason, InvalidAdherenceTransition, SkipReasonTag,
)
from .adherence_examples import find_synthetic_case
from .adherence_followup import reply_for_session
from .adherence_postgres import AdherenceLogConflict, ReminderMissing
from .adherence_redis import (
    RedisAdherenceStore, SessionConflict, SessionNotFound, TextClassifierUnavailable,
)
from .adherence_service import AdherenceClassificationError
from .adherence_turn import ReplyIdentity, SessionRecord, StoredReply, TextMode
from .adherence_workflow import AdherenceWorkflow
from .api_contracts import SyntheticRequest
from .model_telemetry import synthetic_usage_subject
from .red_alerts_postgres import AlertConflict


class QuickReplyInput(SyntheticRequest):
    selection: SkipReasonTag
    systematic_refusal_in_history: bool = False


class QuickReplyRequest(QuickReplyInput):
    state: Literal["NUDGE_SENT", "CLARIFYING"]


class StoredQuickReplyRequest(QuickReplyInput):
    reply_id: UUID = Field(strict=False)


class StoredTextReplyRequest(SyntheticRequest):
    reply_id: UUID = Field(strict=False)
    text: str = Field(min_length=1, max_length=350)
    systematic_refusal_in_history: bool = False


class QuickReplyResponse(BaseModel):
    state: AdherenceState
    patient_replies: int
    skip_reason_tag: SkipReasonTag
    escalation: EscalationReason | None
    reply_to_patient: str


class StoredTextReplyResponse(QuickReplyResponse):
    classifier_mode: TextMode


router = APIRouter()
_workflow = AdherenceWorkflow()
_logger = logging.getLogger(__name__)


@router.post("/internal/v1/adherence/quick-replies")
def apply_quick_reply(body: QuickReplyRequest) -> QuickReplyResponse:
    state = AdherenceState(body.state)
    # CLARIFYING выдаётся после первого ответа other.
    session = AdherenceSession(
        state=state,
        patient_replies=1 if state == AdherenceState.CLARIFYING else 0,
    )
    updated = _workflow.handle_quick_reply(
        session, body.selection,
        systematic_refusal_in_history=body.systematic_refusal_in_history,
    )
    return quick_reply_response(updated)


def quick_reply_response(updated: AdherenceSession) -> QuickReplyResponse:
    return QuickReplyResponse(
        state=updated.state,
        patient_replies=updated.patient_replies,
        skip_reason_tag=updated.skip_reason_tag,
        escalation=updated.escalation,
        reply_to_patient=reply_for_session(updated),
    )


def require_store(request: Request) -> RedisAdherenceStore:
    store = request.app.state.adherence_store
    if store is None:
        raise HTTPException(status_code=503, detail="Redis для сессий не настроен.")
    return store


class OpenedReminderSession(BaseModel):
    session_id: UUID
    session: AdherenceSession


@router.put("/internal/v1/adherence/reminders/{event_id}/session")
def open_reminder_session(
    event_id: UUID, _body: SyntheticRequest, request: Request,
    store: RedisAdherenceStore = Depends(require_store),
) -> OpenedReminderSession:
    journal = request.app.state.adherence_journal
    if journal is None:
        raise HTTPException(status_code=503, detail="PostgreSQL для журнала не настроен.")
    try:
        session_id, durable = journal.bind_session(event_id)
        dialogue = journal.read_dialogue(session_id)
        record = dialogue.record if dialogue is not None else SessionRecord(current=durable)
        refresh_tracked_cache(store, session_id, record)
        return OpenedReminderSession(session_id=session_id, session=record.current)
    except ReminderMissing as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except (AdherenceLogConflict, SessionConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except (psycopg.Error, RedisError):
        raise HTTPException(status_code=503, detail="Хранилище диалога временно недоступно.") from None


def refresh_tracked_cache(store: RedisAdherenceStore, session_id: UUID, record: SessionRecord) -> None:
    try:
        store.publish_tracked(session_id, record)
    except (RedisError, SessionConflict):
        _logger.warning("Не удалось обновить краткий кэш сессии после записи журнала.")


def process_stored_reply(
    request: Request, store: RedisAdherenceStore, session_id: UUID, identity: ReplyIdentity,
) -> StoredReply:
    journal = request.app.state.adherence_journal
    try:
        dialogue = journal.read_dialogue(session_id) if journal is not None else None
        if dialogue is None:
            return store.apply_reply(session_id, identity)

        saved = dialogue.replay(identity)
        base = dialogue.record.current
        if saved is None and len(dialogue.record.history) < base.patient_replies:
            # Старые записи журнала могли сохранить снимок до появления квитанций.
            try:
                prior = store.cached_reply(session_id, identity.reply_id)
            except (RedisError, ValidationError):
                prior = None
            if prior is not None and (
                prior.result == base or prior.result.patient_replies < base.patient_replies
            ):
                if prior.payload() != identity.payload():
                    raise AdherenceLogConflict("Этот reply_id уже использован с другим ответом.")
                return prior

        if saved is not None:
            refresh_tracked_cache(store, session_id, dialogue.record)
            return saved

        with synthetic_usage_subject(dialogue.subject, request.app.state.usage_hmac_key):
            planned = store.plan_reply(base, identity)
        saved, record = journal.commit_reply(session_id, base, planned)
        refresh_tracked_cache(store, session_id, record)
        return saved
    except SessionNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except (SessionConflict, InvalidAdherenceTransition, AdherenceLogConflict, AlertConflict) as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except TextClassifierUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    except AdherenceClassificationError:
        raise HTTPException(status_code=502, detail="Классификация недоступна.") from None
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Журнал диалога временно недоступен.") from None
    except RedisError:
        raise HTTPException(status_code=503, detail="Redis для сессий недоступен.") from None


@router.put("/internal/v1/adherence/sessions/{session_id}")
def start_session(
    session_id: UUID, _body: SyntheticRequest, request: Request, store: RedisAdherenceStore = Depends(require_store)
) -> AdherenceSession:
    try:
        journal = request.app.state.adherence_journal
        if journal is not None and journal.is_tracked(session_id):
            raise HTTPException(status_code=409, detail="Откройте сессию через событие напоминания.")
        return store.start(session_id)
    except SessionConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except (RedisError, psycopg.Error):
        raise HTTPException(status_code=503, detail="Redis для сессий недоступен.") from None


@router.post("/internal/v1/adherence/sessions/{session_id}/quick-replies")
def apply_stored_quick_reply(
    session_id: UUID,
    body: StoredQuickReplyRequest,
    request: Request,
    store: RedisAdherenceStore = Depends(require_store),
) -> QuickReplyResponse:
    saved = process_stored_reply(request, store, session_id, ReplyIdentity(
        reply_id=body.reply_id, selection=body.selection,
        systematic_refusal_in_history=body.systematic_refusal_in_history,
    ))
    return quick_reply_response(saved.result)


@router.post("/internal/v1/adherence/sessions/{session_id}/text-replies")
def apply_stored_text_reply(
    session_id: UUID,
    body: StoredTextReplyRequest,
    request: Request,
    store: RedisAdherenceStore = Depends(require_store),
) -> StoredTextReplyResponse:
    case = find_synthetic_case(body.text)
    if case is None:
        raise HTTPException(status_code=422, detail="Используйте подготовленную синтетическую реплику.")
    saved = process_stored_reply(request, store, session_id, ReplyIdentity(
        reply_id=body.reply_id, text_case=case,
        systematic_refusal_in_history=body.systematic_refusal_in_history,
    ))
    return StoredTextReplyResponse(
        **quick_reply_response(saved.result).model_dump(),
        classifier_mode=saved.classifier_mode,
    )
