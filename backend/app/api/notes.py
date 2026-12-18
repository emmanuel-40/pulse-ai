import json
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.errors import IdempotencyConflict, NoteNotFound
from app.db.session import get_db
from app.schemas.note import NoteCreate, NoteOut
from app.services.cache import (
    ITEM_TTL_SECONDS,
    LIST_TTL_SECONDS,
    Cache,
    get_cache,
    item_cache_key,
    list_cache_key,
    safe_get,
    safe_set,
)
from app.services.notes import create_note, delete_note, get_note, list_notes

router = APIRouter(prefix="/api/notes", tags=["notes"])


def _to_out(note) -> NoteOut:
    analysis = getattr(note, "analysis", None)
    return NoteOut(
        id=str(note.id),
        title=note.title,
        source_type=note.source_type,
        content=note.content,
        status=note.status,
        created_at=note.created_at.isoformat(),
        updated_at=note.updated_at.isoformat(),
        summary=analysis.summary if analysis else None,
        action_items=analysis.action_items if analysis else [],
        keywords=analysis.keywords if analysis else [],
        category=analysis.category if analysis else None,
    )


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def create_note_endpoint(
    payload: NoteCreate,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> NoteOut:
    if not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key must be between 8 and 128 characters",
        )

    try:
        note = create_note(db, payload, idempotency_key, cache)
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    return _to_out(note)


@router.get("", response_model=list[NoteOut])
def list_notes_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> list[NoteOut]:
    key = list_cache_key(cache, limit, offset)
    cached = safe_get(cache, key)
    if cached is not None:
        return json.loads(cached)

    notes = [_to_out(note) for note in list_notes(db, limit=limit, offset=offset)]
    safe_set(cache, key, json.dumps([note.model_dump(mode="json") for note in notes]), LIST_TTL_SECONDS)
    return notes


@router.get("/{note_id}", response_model=NoteOut)
def get_note_endpoint(
    note_id: UUID,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> NoteOut:
    key = item_cache_key(note_id)
    cached = safe_get(cache, key)
    if cached is not None:
        return json.loads(cached)

    try:
        note = get_note(db, note_id)
    except NoteNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    out = _to_out(note)
    safe_set(cache, key, json.dumps(out.model_dump(mode="json")), ITEM_TTL_SECONDS)
    return out


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note_endpoint(
    note_id: UUID,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> Response:
    try:
        delete_note(db, note_id, cache)
    except NoteNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
