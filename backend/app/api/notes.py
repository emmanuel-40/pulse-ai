import uuid

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import IdempotencyConflict, NoteNotFound
from app.db.session import get_db
from app.models.note import Note
from app.models.user import User
from app.schemas.note import (
    NoteCreate,
    NoteOut,
    TranscribeJobResponse,
    TranscribeStatusResponse,
)
from app.services.auth import get_current_user
from app.services.cache import (
    ITEM_TTL_SECONDS,
    LIST_TTL_SECONDS,
    Cache,
    dumps,
    get_cache,
    get_list_version,
    item_cache_key,
    list_cache_key,
    loads,
    safe_get,
    safe_set,
)
from app.services.limits import DailyLimitExceeded, enforce_usage_limit, raise_limit_http
from app.services.notes import create_note, delete_note, get_note, list_notes
from app.services.transcription import TranscriptionError, transcribe_audio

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


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def create_note_endpoint(
    payload: NoteCreate,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> NoteOut:
    if not idempotency_key:
        idempotency_key = str(uuid.uuid4())
    if len(idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key is too long (max 128 chars)")

    try:
        enforce_usage_limit(
            cache,
            action="notes",
            user_limit=settings.daily_note_limit,
            global_limit=settings.daily_note_global_limit,
            user_id=current_user.id,
        )
    except DailyLimitExceeded as exc:
        raise_limit_http(exc)

    try:
        note = create_note(db, payload, idempotency_key, owner_id=current_user.id, cache=cache)
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    return NoteOut.model_validate(_serialize_note(note))


def _transcribe_job_key(job_id: str) -> str:
    return f"transcribe:job:{job_id}"


def _set_transcribe_job(cache: Cache, job_id: str, payload: dict) -> None:
    safe_set(cache, _transcribe_job_key(job_id), dumps(payload), 60 * 30)


ALLOWED_TRANSCRIBE_LANGUAGES = {"ig", "fr", "pt", "es"}


def _run_transcribe_job(
    cache: Cache,
    *,
    job_id: str,
    data: bytes,
    content_type: str | None,
    filename: str,
    transcript_cache_key: str,
    language: str | None = None,
) -> None:
    try:
        result = transcribe_audio(data=data, content_type=content_type, filename=filename, language=language)
        safe_set(cache, transcript_cache_key, result.text, 60 * 60 * 24)
        _set_transcribe_job(cache, job_id, {
            "job_id": job_id,
            "status": "completed",
            "filename": filename,
            "text": result.text,
            "error": None,
        })
    except TranscriptionError as exc:
        _set_transcribe_job(cache, job_id, {
            "job_id": job_id,
            "status": "failed",
            "filename": filename,
            "text": None,
            "error": str(exc),
        })
    except Exception:
        _set_transcribe_job(cache, job_id, {
            "job_id": job_id,
            "status": "failed",
            "filename": filename,
            "text": None,
            "error": "Could not transcribe that audio. Please try again.",
        })


@router.post("/transcribe", response_model=TranscribeJobResponse)
async def transcribe_note_audio_endpoint(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    language: str | None = Form(default=None),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> TranscribeJobResponse:
    selected_language = (language or "").strip().lower() or None
    if selected_language and selected_language not in ALLOWED_TRANSCRIBE_LANGUAGES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported transcription language.")
    try:
        # Blocking Redis call: keep it off the event loop (this endpoint is async).
        await run_in_threadpool(
            enforce_usage_limit,
            cache,
            action="transcribe",
            user_limit=settings.daily_transcribe_limit,
            global_limit=settings.daily_transcribe_global_limit,
            user_id=current_user.id,
        )
    except DailyLimitExceeded as exc:
        raise_limit_http(exc)

    data = await file.read()
    max_bytes = settings.max_audio_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Audio file is too large. Max size is {settings.max_audio_upload_mb} MB.",
        )

    # Cache transcript for identical audio to avoid re-transcribing the same file.
    import hashlib
    audio_hash = hashlib.sha256(data).hexdigest()
    transcript_cache_key = f"transcript:{audio_hash}:{selected_language or 'auto'}"
    cached = safe_get(cache, transcript_cache_key)
    filename = file.filename or "voice-note.webm"
    job_id = uuid.uuid4().hex
    if cached:
        _set_transcribe_job(cache, job_id, {
            "job_id": job_id,
            "status": "completed",
            "filename": filename,
            "text": cached,
            "error": None,
        })
        return TranscribeJobResponse(job_id=job_id, status="completed", filename=filename)

    _set_transcribe_job(cache, job_id, {
        "job_id": job_id,
        "status": "pending",
        "filename": filename,
        "text": None,
        "error": None,
    })
    background_tasks.add_task(
        _run_transcribe_job,
        cache,
        job_id=job_id,
        data=data,
        content_type=file.content_type,
        filename=filename,
        transcript_cache_key=transcript_cache_key,
        language=selected_language,
    )
    return TranscribeJobResponse(job_id=job_id, status="pending", filename=filename)


@router.get("/transcribe/{job_id}", response_model=TranscribeStatusResponse)
def get_transcribe_job_endpoint(
    job_id: str,
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> TranscribeStatusResponse:
    cached = safe_get(cache, _transcribe_job_key(job_id))
    if not cached:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transcription job not found.")
    payload = loads(cached)
    return TranscribeStatusResponse(**payload)


@router.get("", response_model=list[NoteOut])
def list_notes_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> list[NoteOut]:
    version = get_list_version(cache, current_user.id)
    key = list_cache_key(current_user.id, version, limit, offset)
    cached = safe_get(cache, key)
    if cached:
        return [NoteOut.model_validate(item) for item in loads(cached)]

    notes = list_notes(db, limit=limit, offset=offset, owner_id=current_user.id)
    payload = [_serialize_note(note) for note in notes]
    safe_set(cache, key, dumps(payload), LIST_TTL_SECONDS)
    return [NoteOut.model_validate(item) for item in payload]


@router.get("/{note_id}", response_model=NoteOut)
def get_note_endpoint(
    note_id: uuid.UUID,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> NoteOut:
    """Serve one note, from cache when possible.

    The list version is read *before* the DB read: if a mutation invalidates
    the note in between, this request writes under the old version, which no
    later reader will ask for, instead of resurrecting stale data.
    """
    version = get_list_version(cache, current_user.id)
    key = item_cache_key(current_user.id, note_id, version)
    cached = safe_get(cache, key)
    if cached:
        return NoteOut.model_validate(loads(cached))

    try:
        note = get_note(db, note_id, owner_id=current_user.id)
    except NoteNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    payload = _serialize_note(note)
    safe_set(cache, key, dumps(payload), ITEM_TTL_SECONDS)
    return NoteOut.model_validate(payload)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_note_endpoint(
    note_id: uuid.UUID,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
    current_user: User = Depends(get_current_user),
) -> Response:
    try:
        delete_note(db, note_id, owner_id=current_user.id, cache=cache)
    except NoteNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
