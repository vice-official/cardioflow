"""Внутренний HTTP-контракт организационного поиска на синтетическом стенде."""

import psycopg
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .api_contracts import SyntheticRequest
from .organizational_rag import KnowledgeAnswer


router = APIRouter()


class KnowledgeRequest(SyntheticRequest):
    question: str = Field(min_length=1, max_length=350)


@router.post("/internal/v1/knowledge/organization")
def search_organizational_answer(body: KnowledgeRequest, request: Request) -> KnowledgeAnswer | None:
    knowledge = request.app.state.organizational_kb
    if knowledge is None:
        raise HTTPException(status_code=503, detail="Синтетическая база знаний не настроена.")
    try:
        return knowledge.answer(body.question)
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Синтетическая база знаний временно недоступна.") from None
