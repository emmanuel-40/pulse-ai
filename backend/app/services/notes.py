import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.errors import IdempotencyConflict, InvalidStatusTransition, NoteNotFound
from app.models.idempotency import IdempotencyKey
from app.models.note import ALLOWED_TRANSITIONS, Note, NoteStatus
from app.schemas.note import NoteCreate
from app.services.cache import Cache, safe_invalidate
from app.services.outbox import enqueue_note_created
from app.services.rag import sync_note_chunks


def _request_fingerprint(payload: NoteCreate) -> str:
    raw = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_note(
    db: Session,
    payload: NoteCreate,
    idempotency_key: str,
    *,
    owner_id: UUID,
    cache: Cache | None = None,
) -> Note:
    fingerprint = _request_fingerprint(payload)

    try:
        note = Note(
            owner_id=owner_id,
            title=payload.title,
            content=payload.content,
            source_type=payload.source_type,
        )
        db.add(note)
        db.flush()  # ensures note.id exists before FK insert

        record = IdempotencyKey(
            owner_id=owner_id,
            key=idempotency_key,
            request_fingerprint=fingerprint,
            note_id=note.id,
        )
        db.add(record)

        # Same transaction: note + outbox event are committed together.
        enqueue_note_created(db, note)
        db.commit()
        db.refresh(note)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(IdempotencyKey).where(
                IdempotencyKey.key == idempotency_key,
                IdempotencyKey.owner_id == owner_id,
            )
        )
        if existing is None:
            raise
        if existing.request_fingerprint != fingerprint:
            raise IdempotencyConflict()

        return get_note(db, existing.note_id, owner_id=owner_id)

    # Best-effort chunk indexing after commit so it never breaks note creation/idempotency.
    try:
        sync_note_chunks(db, note, embed=False)
        db.commit()
    except Exception:
        db.rollback()
    safe_invalidate(cache, note_id=note.id, owner_id=owner_id)
    return note

def list_notes(
    db: Session,
    limit: int = 20,
    offset: int = 0,
    *,
    owner_id: UUID,
) -> list[Note]:
    stmt = (
        select(Note)
        .where(Note.owner_id == owner_id)
        .options(selectinload(Note.analysis))
        .order_by(Note.created_at.desc(), Note.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(stmt).all())


def count_notes(db: Session, *, owner_id: UUID) -> int:
    return int(db.scalar(select(func.count()).select_from(Note).where(Note.owner_id == owner_id)) or 0)


def get_note(db: Session, note_id: UUID, *, owner_id: UUID) -> Note:
    stmt = (
        select(Note)
        .where(Note.id == note_id, Note.owner_id == owner_id)
        .options(selectinload(Note.analysis))
    )
    note = db.scalar(stmt)
    if note is None:
        raise NoteNotFound()
    return note


def delete_note(db: Session, note_id: UUID, *, owner_id: UUID, cache: Cache | None = None) -> None:
    note = get_note(db, note_id, owner_id=owner_id)
    db.delete(note)
    db.commit()
    safe_invalidate(cache, note_id=note_id, owner_id=owner_id)


def transition_note_status(
    db: Session,
    note_id: UUID,
    to_status: NoteStatus,
    *,
    owner_id: UUID | None = None,
) -> Note:
    filters = [Note.id == note_id]
    if owner_id is not None:
        filters.append(Note.owner_id == owner_id)
    note = db.scalar(select(Note).where(*filters))
    if note is None:
        raise NoteNotFound()

    allowed = ALLOWED_TRANSITIONS[note.status]
    if to_status not in allowed:
        raise InvalidStatusTransition(
            f"Cannot transition note from '{note.status.value}' to '{to_status.value}'"
        )

    note.status = to_status
    note.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(note)
    return note


def mark_note_processing(db: Session, note_id: UUID) -> Note | None:
    """Atomically claim a note for processing.

    Returns the updated note only for the worker that won the claim.
    """
    stmt = (
        update(Note)
        .where(Note.id == note_id, Note.status == NoteStatus.pending)
        .values(status=NoteStatus.processing, updated_at=datetime.now(timezone.utc))
        .returning(Note.id)
    )
    claimed_id = db.scalar(stmt)
    db.commit()
    if claimed_id is None:
        return None
    return db.get(Note, claimed_id)


def mark_note_completed(
    db: Session,
    note_id: UUID,
    *,
    analysis: dict | None = None,
    cache: Cache | None = None,
) -> Note:
    note = transition_note_status(db, note_id, NoteStatus.completed)
    if analysis is not None:
        from app.services.analysis import upsert_note_analysis

        upsert_note_analysis(db, note_id, analysis)
        db.commit()
        db.refresh(note)
        # Keep RAG chunks in sync for completed notes.
        try:
            sync_note_chunks(db, note, embed=False)
            db.commit()
        except Exception:
            db.rollback()
    safe_invalidate(cache, note_id=note.id, owner_id=note.owner_id)
    return note


def mark_note_failed(db: Session, note_id: UUID, *, cache: Cache | None = None) -> Note:
    note = transition_note_status(db, note_id, NoteStatus.failed)
    safe_invalidate(cache, note_id=note.id, owner_id=note.owner_id)
    return note

