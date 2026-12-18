import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import IdempotencyConflict, NoteNotFound
from app.db.session import get_db
from app.models.note import Note
from app.models.user import User
from app.schemas.note import NoteCreate, NoteOut
from app.services.auth import get_current_user
from app.services.cache import (
    Cache,
    ITEM_TTL_SECONDS,
    LIST_TTL_SECONDS,
    dumps,
    get_cache,
    get_list_version,
    item_cache_key,
    list_cache_key,
    loads,
    safe_get,
    safe_set,
)
from app.services.limits import DailyLimitExceeded, enforce_daily_limit, raise_limit_http
from app.services.notes import create_note, delete_note, get_note, list_notes

router = APIRouter(prefix="/api/notes", tags=["notes"])


def _serialize_note(note: Note) -> dict:
    analysis = note.analysis
    return {
        "id": str(note.id),
        "title": note.title,
        "source_type": note.source_type,
        "content": note.content,
        "status": note.status.value,
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
        "summary": analysis.summary if analysis else None,
        "action_items": list(analysis.action_items) if analysis and analysis.action_items else [],
        "keywords": list(analysis.keywords) if analysis and analysis.keywords else [],
        "category": analysis.category if analysis else None,
    }
