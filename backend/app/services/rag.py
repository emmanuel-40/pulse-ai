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

    max_chars = max(100, min(max_chars, 2000))
    overlap = max(0, min(overlap, max_chars // 2))

    chunks: list[Chunk] = []
    start = 0
    index = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        # Prefer breaking on a sentence/word boundary for readability.
        if end < len(cleaned):
            window = cleaned[start:end]
            split_at = max(window.rfind(". "), window.rfind("! "), window.rfind("? "), window.rfind(" "))
            if split_at >= max_chars // 2:
                end = start + split_at + 1
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(Chunk(index=index, content=piece))
            index += 1
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _embedder() -> Embedder:
    return get_embedder(
        model_name=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
        prefer_local=True,
    )


def sync_note_chunks(db: Session, note: Note, *, force: bool = False) -> int:
    """(Re)build stored chunks for a note.

    When RAG is disabled, chunks are removed unless force=True.
    Embeddings are best-effort: if embedding fails, chunks are still stored (embedding=NULL).
    """
    db.execute(delete(NoteChunk).where(NoteChunk.note_id == note.id))
    if not settings.rag_enabled and not force:
        return 0

    chunks = chunk_text(note.content)
    if not chunks:
        return 0

    vectors: list[list[float] | None] = [None] * len(chunks)
    try:
        embedder = _embedder()
        embedded = embedder.embed_texts([c.content for c in chunks])
        if len(embedded) == len(chunks):
            vectors = embedded
    except Exception:  # noqa: BLE001 - embeddings are best-effort; keep note creation reliable
        vectors = [None] * len(chunks)

    for chunk, vector in zip(chunks, vectors, strict=True):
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
    limit: int = 200,
    note_id: UUID | None = None,
    force: bool = False,
    commit: bool = True,
) -> ReindexResult:
    """Rebuild chunks/embeddings for existing notes.

    Safe to rerun (idempotent per note: old chunks are replaced).
    """
    if not settings.rag_enabled and not force:
        return ReindexResult(scanned_notes=0, indexed_notes=0, chunks_written=0)

    limit = max(1, min(limit, 1000))
    stmt = select(Note).order_by(Note.created_at.desc()).limit(limit)
    if note_id is not None:
        stmt = stmt.where(Note.id == note_id)
    notes = list(db.scalars(stmt).all())

    scanned = 0
    indexed = 0
    written = 0
    for note in notes:
        scanned += 1
        count = sync_note_chunks(db, note, force=force or settings.rag_enabled)
        if count > 0:
            indexed += 1
            written += count
    if commit:
        db.commit()
    return ReindexResult(scanned_notes=scanned, indexed_notes=indexed, chunks_written=written)


def search_note_chunks(
    db: Session,
    query: str,
    *,
    limit: int = 5,
    note_id: UUID | None = None,
) -> list[ChunkMatch]:
    """Return top matching chunks. Uses vector cosine distance when possible.

    Falls back to simple lexical matching when embeddings/query vector are unavailable.
    """
    q = re.sub(r"\s+", " ", query).strip()
    if not q:
        return []
    limit = max(1, min(limit, 20))

    # Try vector search first.
    try:
        embedder = _embedder()
        query_vector = embedder.embed_texts([q])[0]
        distance = NoteChunk.embedding.cosine_distance(query_vector)
        stmt = (
            select(NoteChunk, distance.label("distance"))
            .where(NoteChunk.embedding.is_not(None))
            .order_by(distance.asc(), NoteChunk.created_at.desc())
            .limit(limit)
        )
        if note_id is not None:
            stmt = stmt.where(NoteChunk.note_id == note_id)
        rows = db.execute(stmt).all()
        matches: list[ChunkMatch] = []
        for chunk, dist in rows:
            # cosine distance: 0 = identical, 2 = opposite. Convert to a simple similarity score.
            dist_f = float(dist) if dist is not None else 2.0
            score = max(0.0, 1.0 - dist_f)
            matches.append(
                ChunkMatch(
                    note_id=chunk.note_id,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    score=round(score, 4),
                )
            )
        if matches:
            return matches
    except Exception as exc:  # noqa: BLE001 - fallback to lexical search keeps endpoint usable
        _ = exc

    # Lexical fallback (works without pgvector runtime/query vector).
    # Match on meaningful tokens so natural-language questions still find chunks.
    stopwords = {
        "a", "an", "and", "are", "did", "do", "does", "for", "from", "i", "in",
        "is", "it", "me", "my", "of", "on", "the", "to", "was", "what", "when",
        "where", "which", "who", "why", "with", "you", "your",
    }
    tokens = [
        token
        for token in re.findall(r"[\w'-]+", q.lower())
        if len(token) > 2 and token not in stopwords
    ][:8]
    if not tokens:
        tokens = [q.lower()]

    stmt = select(NoteChunk).where(or_(*[NoteChunk.content.ilike(f"%{t}%") for t in tokens]))
    if note_id is not None:
        stmt = stmt.where(NoteChunk.note_id == note_id)
    chunks = db.scalars(stmt.limit(limit * 3)).all()

    scored: list[tuple[int, NoteChunk]] = []
    for chunk in chunks:
        haystack = chunk.content.lower()
        hits = sum(1 for token in tokens if token in haystack)
        if hits:
            scored.append((hits, chunk))
    scored.sort(key=lambda item: str(item[1].created_at), reverse=True)
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        ChunkMatch(
            note_id=chunk.note_id,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
            score=round(hits / len(tokens), 4),
        )
        for hits, chunk in scored[:limit]
    ]


def _fallback_answer(question: str, matches: list[ChunkMatch]) -> str:
    if not matches:
        return "I couldn't find relevant notes for that question yet. Try adding a note or asking with different words."
    top = matches[0].content.strip()
    snippet = top if len(top) <= 280 else top[:277].rstrip() + "..."
    return f"Based on your notes, the most relevant point is: {snippet}"


def answer_question(
    db: Session,
    question: str,
    *,
    limit: int = 5,
    note_id: UUID | None = None,
) -> RagAnswer:
    matches = search_note_chunks(db, question, limit=limit, note_id=note_id)
    context_blocks = [m.content for m in matches]
    llm = generate_grounded_answer(question=question, context_blocks=context_blocks)
    if llm is not None:
        return RagAnswer(answer=llm.answer, matches=matches, model=llm.model, provider=llm.provider)
    return RagAnswer(answer=_fallback_answer(question, matches), matches=matches, model=None, provider="retrieval-fallback")
