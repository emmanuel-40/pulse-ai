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
from app.services.note_intent import recent_notes_count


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
    """Split text into small overlapping chunks for retrieval."""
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
    score = hits / len(q_tokens)

    # Small boosts for intent words so "meeting time/day" questions prefer meeting notes.
    q = query.lower()
    if "meeting" in q and "meeting" in text:
        score += 0.35
    if any(w in q for w in ("time", "when", "day", "date")) and re.search(r"\b\d{1,2}(:\d{2})?\s?(am|pm)\b|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)\b", text):
        score += 0.35
    if "how many" in q and re.search(r"\b\d+\b", text):
        score += 0.1
    return score


def sync_note_chunks(db: Session, note: Note, *, embedder: Embedder | None = None, embed: bool = True) -> int:
    """Rebuild stored chunks for a note (idempotent)."""
    chunks = chunk_text(note.content)
    vectors = _embed_texts([c.content for c in chunks], embedder=embedder) if embed else [None] * len(chunks)

    try:
        with db.begin_nested():
            db.execute(delete(NoteChunk).where(NoteChunk.note_id == note.id))
            for chunk, vector in zip(chunks, vectors, strict=False):
                db.add(NoteChunk(note_id=note.id, chunk_index=chunk.index, content=chunk.content, embedding=vector))
            db.flush()
        return len(chunks)
    except Exception:
        try:
            with db.begin_nested():
                db.execute(delete(NoteChunk).where(NoteChunk.note_id == note.id))
                for chunk in chunks:
                    db.add(NoteChunk(note_id=note.id, chunk_index=chunk.index, content=chunk.content, embedding=None))
                db.flush()
            return len(chunks)
        except Exception:
            return 0


def reindex_note_chunks(
    db: Session,
    *,
    owner_id: UUID | None = None,
    limit: int = 200,
    force: bool = False,
    embedder: Embedder | None = None,
) -> ReindexResult:
    stmt = select(Note).order_by(Note.created_at.desc()).limit(max(1, min(limit, 1000)))
    if owner_id is not None:
        stmt = stmt.where(Note.owner_id == owner_id)
    notes = list(db.scalars(stmt).all())
    written = 0
    indexed = 0

    for note in notes:
        existing = db.scalar(select(NoteChunk.id).where(NoteChunk.note_id == note.id).limit(1))
        has_embedding = None
        try:
            has_embedding = db.scalar(
                select(NoteChunk.id)
                .where(NoteChunk.note_id == note.id, NoteChunk.embedding.is_not(None))
                .limit(1)
            )
        except Exception:
            has_embedding = None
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
    note_id: UUID | None = None,
    embedder: Embedder | None = None,
) -> list[ChunkMatch]:
    q = query.strip()
    if not q:
        return []

    max_results = max(1, min(limit, 20))
    matches: dict[tuple[UUID, int], ChunkMatch] = {}

    def add(match: ChunkMatch) -> None:
        key = (match.note_id, match.chunk_index)
        current = matches.get(key)
        if current is None or match.score > current.score:
            matches[key] = match

    # Semantic path (pgvector) for notes that already have embeddings.
    if settings.rag_enabled:
        active = embedder or get_embedder()
        try:
            query_vector = active.embed_query(q)
        except Exception:
            query_vector = None
        if query_vector:
            try:
                distance = NoteChunk.embedding.cosine_distance(query_vector)
                filters = [Note.owner_id == owner_id, NoteChunk.embedding.is_not(None)]
                if note_id is not None:
                    filters.append(Note.id == note_id)
                rows = db.execute(
                    select(NoteChunk, distance.label("distance"))
                    .join(Note, Note.id == NoteChunk.note_id)
                    .where(*filters)
                    .order_by(distance.asc(), NoteChunk.created_at.desc())
                    .limit(max_results)
                ).all()
                for chunk, dist in rows:
                    add(
                        ChunkMatch(
                            note_id=chunk.note_id,
                            chunk_index=chunk.chunk_index,
                            content=chunk.content,
                            score=round(max(0.0, 1.0 - float(dist)), 4),
                        )
                    )
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

    # Lexical path: still needed for notes whose embeddings are not ready, and
    # for exact words the embedding model may not rank first.
    tokens = [t for t in re.findall(r"[a-zA-Z0-9']+", q.lower()) if len(t) > 2]
    like_terms = tokens[:8] or [q.lower()]
    conditions = []
    for term in like_terms:
        like = f"%{term}%"
        conditions.extend([NoteChunk.content.ilike(like), Note.content.ilike(like)])

    filters = [Note.owner_id == owner_id, or_(*conditions)]
    if note_id is not None:
        filters.append(Note.id == note_id)
    stmt = (
        select(NoteChunk)
        .join(Note, Note.id == NoteChunk.note_id)
        .where(*filters)
        .order_by(NoteChunk.created_at.desc())
        .limit(200)
    )
    for row in db.scalars(stmt).all():
        add(
            ChunkMatch(
                note_id=row.note_id,
                chunk_index=row.chunk_index,
                content=row.content,
                score=round(_lexical_score(q, row.content), 4),
            )
        )

    ranked = []
    for m in matches.values():
        # Blend lexical intent boost even for semantic matches.
        boosted = m.score + max(0.0, _lexical_score(q, m.content)) * 0.15
        ranked.append(ChunkMatch(note_id=m.note_id, chunk_index=m.chunk_index, content=m.content, score=round(boosted, 4)))
    return sorted(ranked, key=lambda item: (item.score, -item.chunk_index), reverse=True)[:max_results]


def _build_grounded_fallback_answer(question: str, matches: list[ChunkMatch]) -> str:
    if not matches:
        return (
            "I could not find relevant notes yet. Try reindexing notes or asking with different keywords."
        )

    snippets: list[str] = []
    for match in matches[:3]:
        snippet = re.sub(r"\s+", " ", match.content).strip()
        if len(snippet) > 220:
            snippet = snippet[:217].rstrip() + "..."
        snippets.append(snippet)

    if len(snippets) == 1:
        return f"From your notes: {snippets[0]}"
    joined = "\n".join(f"- {s}" for s in snippets)
    return f"From your notes (most relevant):\n{joined}"


def _answer_recent_notes(db: Session, *, owner_id: UUID, count: int) -> RagAnswer | None:
    # Local import avoids a circular import (notes imports rag for chunk sync).
    from app.services.notes import list_notes

    notes = list_notes(db, limit=count, offset=0, owner_id=owner_id)
    if not notes:
        return RagAnswer(
            answer="You have not saved any notes yet.",
            matches=[],
            model=None,
            provider="recent-notes",
        )
    lines = []
    for note in notes:
        title = (note.title or "Untitled").strip()
        when = note.created_at.strftime("%d %b %Y")
        snippet = re.sub(r"\s+", " ", note.content).strip()[:140]
        lines.append(f"- {title} ({when}): {snippet}")
    return RagAnswer(
        answer="Your newest notes, newest first:\n" + "\n".join(lines),
        matches=[],
        model=None,
        provider="recent-notes",
    )


def answer_question(
    db: Session,
    question: str,
    *,
    owner_id: UUID,
    limit: int = 5,
) -> RagAnswer:
    recent_count = recent_notes_count(question)
    if recent_count is not None:
        recent = _answer_recent_notes(db, owner_id=owner_id, count=recent_count)
        if recent is not None:
            return recent

    matches = search_note_chunks(db, question, owner_id=owner_id, limit=limit)
    context_blocks = [m.content for m in matches[: max(1, min(limit, 5))]]
    llm = generate_grounded_answer(question=question, context_blocks=context_blocks)
    if llm is not None:
        return RagAnswer(answer=llm.answer, matches=matches, model=llm.model, provider=llm.provider)

    answer = _build_grounded_fallback_answer(question, matches)
    return RagAnswer(answer=answer, matches=matches, model=None, provider="retrieval-fallback")

