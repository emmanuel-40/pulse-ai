from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.schemas.note import (
    RagAskRequest,
    RagAskResponse,
    RagChunkOut,
    RagReindexRequest,
    RagReindexResponse,
    RagSearchRequest,
    RagSearchResponse,
)
from app.services.rag import answer_question, reindex_note_chunks, search_note_chunks

router = APIRouter(prefix="/api/rag", tags=["rag"])


@router.post("/search", response_model=RagSearchResponse)
def search_rag_endpoint(payload: RagSearchRequest, db: Session = Depends(get_db)) -> RagSearchResponse:
    matches = search_note_chunks(db, payload.query, limit=payload.limit)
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


# Convenience GET for quick local/manual testing.
@router.get("/search", response_model=RagSearchResponse)
def search_rag_get_endpoint(
    q: str = Query(min_length=1, max_length=1000),
    limit: int = Query(default=5, ge=1, le=20),
    db: Session = Depends(get_db),
) -> RagSearchResponse:
    return search_rag_endpoint(RagSearchRequest(query=q, limit=limit), db)


@router.post("/ask", response_model=RagAskResponse)
def ask_rag_endpoint(payload: RagAskRequest, db: Session = Depends(get_db)) -> RagAskResponse:
    result = answer_question(db, payload.question, limit=payload.limit)
    return RagAskResponse(
        question=payload.question.strip(),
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


@router.post("/reindex", response_model=RagReindexResponse)
def reindex_rag_endpoint(
    payload: RagReindexRequest = RagReindexRequest(),
    db: Session = Depends(get_db),
) -> RagReindexResponse:
    result = reindex_note_chunks(db, limit=payload.limit, force=payload.force)
    return RagReindexResponse(
        scanned_notes=result.scanned_notes,
        indexed_notes=result.indexed_notes,
        chunks_written=result.chunks_written,
        rag_enabled=settings.rag_enabled,
    )
