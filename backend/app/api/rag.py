import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.rag_job import RagIndexJob
from app.models.user import User
from app.schemas.note import (
    RagAskRequest,
    RagAskResponse,
    RagChunkOut,
    RagReindexRequest,
    RagReindexResponse,
    RagSearchRequest,
    RagSearchResponse,
)
from app.services.auth import get_current_user
from app.services.cache import Cache, get_cache
from app.services.limits import DailyLimitExceeded, enforce_usage_limit, raise_limit_http
from app.services.rag import answer_question, search_note_chunks
from app.services.rag_jobs import enqueue_reindex, get_reindex_job
from app.services.notes import count_notes

router = APIRouter(prefix="/api/rag", tags=["rag"])


def _job_response(job: RagIndexJob) -> RagReindexResponse:
    return RagReindexResponse(
        job_id=str(job.id),
        status=job.status,
        scanned_notes=job.scanned_notes,
        indexed_notes=job.indexed_notes,
        chunks_written=job.chunks_written,
        rag_enabled=settings.rag_enabled,
    )


@router.post("/search", response_model=RagSearchResponse)
def search_rag_endpoint(
    payload: RagSearchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RagSearchResponse:
    matches = search_note_chunks(db, payload.query, owner_id=current_user.id, limit=payload.limit)
    return RagSearchResponse(
        query=payload.query.strip(),
        results=[
            RagChunkOut(
                note_id=str(m.note_id),
                chunk_index=m.chunk_index,
                content=m.content,
                score=m.score,
            )
            for m in matches
        ],
    )


def _is_count_question(question: str) -> bool:
    q = question.strip().lower()
    return bool(
        re.search(r"\b(how many|number of|count)\b.*\bnotes?\b", q)
        or re.search(r"\bnotes?\b.*\b(count|how many)\b", q)
    )


@router.post("/ask", response_model=RagAskResponse)
def ask_rag_endpoint(
    payload: RagAskRequest,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> RagAskResponse:
    question = payload.question.strip()
    if _is_count_question(question):
        total = count_notes(db, owner_id=current_user.id)
        label = "note" if total == 1 else "notes"
        return RagAskResponse(
            question=question,
            answer=f"You have {total} {label}.",
            provider="notes-count",
            model=None,
            sources=[],
        )

    try:
        enforce_usage_limit(
            cache,
            action="AI answers",
            user_limit=settings.daily_ai_limit,
            global_limit=settings.daily_ai_global_limit,
            user_id=current_user.id,
        )
    except DailyLimitExceeded as exc:
        raise_limit_http(exc)

    result = answer_question(db, question, owner_id=current_user.id, limit=payload.limit)
    return RagAskResponse(
        question=question,
        answer=result.answer,
        provider=result.provider,
        model=result.model,
        sources=[
            RagChunkOut(
                note_id=str(m.note_id),
                chunk_index=m.chunk_index,
                content=m.content,
                score=m.score,
            )
            for m in result.matches
        ],
    )


@router.post("/reindex", response_model=RagReindexResponse, status_code=status.HTTP_202_ACCEPTED)
def reindex_rag_endpoint(
    payload: RagReindexRequest,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> RagReindexResponse:
    try:
        enforce_usage_limit(
            cache,
            action="reindex",
            user_limit=settings.daily_reindex_limit,
            global_limit=settings.daily_reindex_global_limit,
            user_id=current_user.id,
        )
    except DailyLimitExceeded as exc:
        raise_limit_http(exc)
    job = enqueue_reindex(db, owner_id=current_user.id, limit=payload.limit, force=payload.force)
    return _job_response(job)


@router.get("/reindex/{job_id}", response_model=RagReindexResponse)
def get_reindex_job_endpoint(
    job_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RagReindexResponse:
    job = get_reindex_job(db, job_id, owner_id=current_user.id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reindex job not found")
    return _job_response(job)
