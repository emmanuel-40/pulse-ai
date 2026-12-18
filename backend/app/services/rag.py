from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Note
from app.models.note_chunk import NoteChunk
from app.services.embeddings import Embedder, get_embedder
from app.services.llm import generate_grounded_answer


@dataclass(frozen=True)
class Chunk:
    index: int
    content: str


@dataclass(frozen=True)
class ChunkMatch:
    note_id: UUID
    chunk_index: int
    content: str
    score: float


@dataclass(frozen=True)
class RagAnswer:
    answer: str
    matches: list[ChunkMatch]
    model: str | None
    provider: str


@dataclass(frozen=True)
class ReindexResult:
    scanned_notes: int
    indexed_notes: int
    chunks_written: int


def chunk_text(text: str, *, max_chars: int = 500, overlap: int = 80) -> list[Chunk]:
    """Split text into small overlapping chunks for retrieval.

    Deterministic and cheap (no ML dependency). Embeddings can be attached later.
    """
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []

    max_chars = max(100, max_chars)
    overlap = max(0, min(overlap, max_chars - 1))

    chunks: list[Chunk] = []
    start = 0
    index = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        # Prefer breaking on a boundary near the end.
        if end < len(cleaned):
            boundary = max(cleaned.rfind(". ", start, end), cleaned.rfind(" ", start, end))
            if boundary > start + 120:
                end = boundary + 1
        content = cleaned[start:end].strip()
        if content:
            chunks.append(Chunk(index=index, content=content))
            index += 1
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _lexical_score(query: str, content: str) -> float:
    q_tokens = {t for t in re.findall(r"[a-zA-Z0-9']+", query.lower()) if len(t) > 2}
    if not q_tokens:
        return 0.0
    text = content.lower()
    hits = sum(1 for t in q_tokens if t in text)
    return hits / len(q_tokens)


def sync_note_chunks(db: Session, note: Note, *, embedder: Embedder | None = None) -> int:
    """Rebuild stored chunks for a note (idempotent)."""
    db.execute(delete(NoteChunk).where(NoteChunk.note_id == note.id))
    chunks = chunk_text(note.content)
    vectors = _embed_texts([c.content for c in chunks], embedder=embedder)
    for chunk, vector in zip(chunks, vectors, strict=False):
        db.add(
            NoteChunk(
                note_id=note.id,
                chunk_index=chunk.index,
                content=chunk.content,
                embedding=vector,
            )
        )
    return len(chunks)


def reindex_note_chunks(
    db: Session,
    *,
    owner_id: UUID | None = None,
    limit: int = 200,
    force: bool = False,
    embedder: Embedder | None = None,
) -> ReindexResult:
    """Backfill chunks for existing notes (and optionally recompute embeddings)."""
    stmt = select(Note).order_by(Note.created_at.desc()).limit(max(1, min(limit, 1000)))
    if owner_id is not None:
        stmt = stmt.where(Note.owner_id == owner_id)
    notes = list(db.scalars(stmt).all())
    written = 0
    indexed = 0

    for note in notes:
        existing = db.scalar(select(NoteChunk.id).where(NoteChunk.note_id == note.id).limit(1))
        has_embedding = db.scalar(
            select(NoteChunk.id)
            .where(NoteChunk.note_id == note.id, NoteChunk.embedding.is_not(None))
            .limit(1)
        )
        needs_embedding_backfill = settings.rag_enabled and has_embedding is None
        if existing is not None and not force and not needs_embedding_backfill:
            continue
        written += sync_note_chunks(db, note, embedder=embedder)
        indexed += 1

    db.commit()
    return ReindexResult(scanned_notes=len(notes), indexed_notes=indexed, chunks_written=written)


def _embed_texts(texts: list[str], *, embedder: Embedder | None = None) -> list[list[float] | None]:
    if not settings.rag_enabled or not texts:
        return [None] * len(texts)
    active = embedder or get_embedder()
    return active.embed_texts(texts)


def search_note_chunks(
    db: Session,
    query: str,
    *,
    owner_id: UUID,
    limit: int = 5,
    embedder: Embedder | None = None,
) -> list[ChunkMatch]:
    q = query.strip()
    if not q:
        return []

    # Semantic path (pgvector) when embeddings exist.
    if settings.rag_enabled:
        active = embedder or get_embedder()
        query_vector = active.embed_query(q)
        if query_vector:
            distance = NoteChunk.embedding.cosine_distance(query_vector)
            rows = db.execute(
                select(NoteChunk, distance.label("distance"))
                .join(Note, Note.id == NoteChunk.note_id)
                .where(
                    Note.owner_id == owner_id,
                    NoteChunk.embedding.is_not(None),
                )
                .order_by(distance.asc(), NoteChunk.created_at.desc())
                .limit(max(1, min(limit, 20)))
            ).all()
            vector_matches = [
                ChunkMatch(
                    note_id=chunk.note_id,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    score=round(max(0.0, 1.0 - float(dist)), 4),
                )
                for chunk, dist in rows
            ]
            if vector_matches:
                return vector_matches
            # Fall back to lexical search when embeddings/chunks are not present yet.

    like = f"%{q.lower()}%"
    stmt = (
        select(NoteChunk)
        .join(Note, Note.id == NoteChunk.note_id)
        .where(
            Note.owner_id == owner_id,
            or_(
                NoteChunk.content.ilike(like),
                Note.content.ilike(like),
            ),
        )
        .order_by(NoteChunk.created_at.desc())
        .limit(200)
    )
    rows = list(db.scalars(stmt).all())
    scored = [
        ChunkMatch(
            note_id=row.note_id,
            chunk_index=row.chunk_index,
            content=row.content,
            score=round(_lexical_score(q, row.content), 4),
        )
        for row in rows
    ]
    scored.sort(key=lambda item: (item.score, -item.chunk_index), reverse=True)
    filtered = [item for item in scored if item.score > 0]
    return (filtered or scored)[: max(1, min(limit, 20))]


def _build_grounded_fallback_answer(query: str, matches: list[ChunkMatch]) -> str:
    if not matches:
        return (
            "I could not find relevant notes yet. Try reindexing notes or asking with different keywords."
        )

    snippets: list[str] = []
    for match in matches[:3]:
        snippet = re.sub(r"\s+", " ", match.content).strip()
        if len(snippet) > 180:
            snippet = snippet[:177].rstrip() + "..."
        snippets.append(f"- {snippet}")

    joined = "\n".join(snippets)
    return (
        "Based on your saved notes, here is the most relevant context I found:\n"
        f"{joined}\n\n"
        "Answer (grounded summary): the notes above contain the closest information for your question. "
        "If you want a more precise answer, ask a narrower question."
    )


def answer_question(
    db: Session,
    question: str,
    *,
    owner_id: UUID,
    limit: int = 5,
) -> RagAnswer:
    matches = search_note_chunks(db, question, owner_id=owner_id, limit=limit)
    context_blocks = [m.content for m in matches[: max(1, min(limit, 5))]]
    llm = generate_grounded_answer(question=question, context_blocks=context_blocks)
    if llm is not None:
        return RagAnswer(answer=llm.answer, matches=matches, model=llm.model, provider=llm.provider)

    answer = _build_grounded_fallback_answer(question, matches)
    return RagAnswer(answer=answer, matches=matches, model=None, provider="retrieval-fallback")
