import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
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
    cache: Cache | None = None,
) -> Note:
    fingerprint = _request_fingerprint(payload)

    try:
        note = Note(
            title=payload.title,
            content=payload.content,
            source_type=payload.source_type,
        )
        db.add(note)
        db.flush()
        sync_note_chunks(db, note)

        db.add(
            IdempotencyKey(
                key=idempotency_key,
                request_fingerprint=fingerprint,
                note_id=note.id,
            )
        )
        enqueue_note_created(db, note)
        db.commit()
        db.refresh(note)
        if cache is not None:
            safe_invalidate(cache, note.id)
        return note
    except IntegrityError:
        db.rollback()

        existing = db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == idempotency_key))
        if existing is None:
            raise

        if existing.request_fingerprint != fingerprint:
            raise IdempotencyConflict() from None

        note = db.get(Note, existing.note_id)
        if note is None:
            raise IdempotencyConflict("Stored idempotency record has no matching note") from None
        if cache is not None:
            safe_invalidate(cache, note.id)
        return note
    except Exception:
        db.rollback()
        raise


def get_note(db: Session, note_id: UUID) -> Note:
    note = db.scalar(
        select(Note)
        .where(Note.id == note_id)
        .options(selectinload(Note.analysis))
    )
    if note is None:
        raise NoteNotFound()
    return note


def delete_note(db: Session, note_id: UUID, cache: Cache | None = None) -> bool:
    """Delete a note and everything derived from it (analysis, chunks via cascade)."""
    note = db.scalar(
        select(Note)
        .where(Note.id == note_id)
        .options(selectinload(Note.analysis), selectinload(Note.chunks))
    )
    if note is None:
        raise NoteNotFound()

    db.delete(note)
    db.commit()
    if cache is not None:
        safe_invalidate(cache, note_id)
    return True


def list_notes(db: Session, limit: int = 20, offset: int = 0) -> list[Note]:
    stmt = (
        select(Note)
        .options(selectinload(Note.analysis))
        .order_by(Note.created_at.desc(), Note.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(stmt).all())


def transition_note_status(
    db: Session,
    note_id: UUID,
    expected_status: NoteStatus,
    new_status: NoteStatus,
    cache: Cache | None = None,
) -> bool:
    if new_status not in ALLOWED_TRANSITIONS.get(expected_status, set()):
        raise InvalidStatusTransition(
            f"Cannot move note from {expected_status.value} to {new_status.value}"
        )

    result = db.execute(
        update(Note)
        .where(Note.id == note_id, Note.status == expected_status)
        .values(status=new_status, updated_at=datetime.now(timezone.utc))
    )
    db.commit()
    if result.rowcount == 1 and cache is not None:
        safe_invalidate(cache, note_id)
    return result.rowcount == 1
