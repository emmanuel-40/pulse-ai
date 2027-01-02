from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Note, NoteStatus
from app.models.note_analysis import NoteAnalysis
from app.models.processed_event import ProcessedEvent
from app.services.broker import Broker, BrokerMessage
from app.services.cache import Cache, safe_invalidate
from app.services.model_client import analyze_note
from app.services.outbox import enqueue_note_created
from app.services.rag import sync_note_chunks

MODEL_VERSION = "local-rules-v1"

STOP_WORDS = {
    "about", "after", "again", "also", "and", "are", "because", "been", "before",
    "being", "between", "could", "did", "does", "doing", "from", "had", "has",
    "have", "into", "its", "just", "more", "most", "much", "not", "now", "only",
    "other", "our", "out", "over", "really", "same", "should", "some", "such",
    "than", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "those", "through", "too", "under", "very", "was", "were", "what",
    "when", "where", "which", "while", "who", "will", "with", "your", "you",
}

ACTION_MARKERS = (
    "action:", "todo:", "to do:", "follow up", "need to", "needs to",
    "should", "must", "please", "will ", "let's ",
)

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("meeting", ("meeting", "agenda", "minutes", "standup", "sync", "call", "transcript")),
    ("support", ("bug", "error", "issue", "customer", "support", "broken", "fix")),
    ("planning", ("plan", "roadmap", "deadline", "launch", "milestone", "goal", "ship")),
    ("personal", ("remind", "buy", "appointment", "personal", "family")),
]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [part.strip(" -\t") for part in parts if part.strip(" -\t")]


def build_summary(content: str) -> str:
    sentences = _sentences(content)
    if not sentences:
        words = content.split()
        if not words:
            return "Empty note"
        snippet = " ".join(words[:80])
        return snippet if len(words) <= 80 else f"{snippet}..."
    # Prefer real content sentences over short headings/titles.
    meaningful = [
        s for s in sentences
        if len(s.split()) >= 8 and not (s.isupper() and len(s.split()) <= 8)
    ]
    picked = meaningful[:3] if meaningful else sentences[:3]
    summary = " ".join(picked)
    words = summary.split()
    if len(words) > 90:
        return " ".join(words[:90]) + "..."
    return summary


def extract_action_items(content: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for raw in _sentences(content):
        line = raw.strip()
        lowered = line.lower()
        is_bullet = bool(re.match(r"^[-*]\s+", line)) or bool(re.match(r"^\d+[.)]\s+", line))
        cleaned = re.sub(r"^[-*\d.)\s]+", "", line).strip()
        if not cleaned:
            continue
        looks_like_action = is_bullet or any(marker in lowered for marker in ACTION_MARKERS)
        if not looks_like_action:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        items.append(cleaned[:180])
        if len(items) == 5:
            break
    return items


def extract_keywords(content: str) -> list[str]:
    """Pick a small set of useful keywords (frequency-based, not every unique word)."""
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9'-]{2,}", content.lower())
    counts: dict[str, int] = {}
    for token in tokens:
        if token in STOP_WORDS or token.isdigit():
            continue
        counts[token] = counts.get(token, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    return [word for word, _ in ranked[:8]]


def detect_category(content: str) -> str:
    lowered = content.lower()
    for category, markers in CATEGORY_RULES:
        if any(marker in lowered for marker in markers):
            return category
    return "general"


def analyze_locally(content: str) -> dict[str, object]:
    return {
        "summary": build_summary(content),
        "action_items": extract_action_items(content),
        "keywords": extract_keywords(content),
        "category": detect_category(content),
        "model_version": MODEL_VERSION,
    }


def _is_production() -> bool:
    """True when running as the hosted (Render) deployment.

    Production requires a real summarizer (model service or Groq). There is
    deliberately no rule-based/extractive summary fallback in production.
    """
    return os.getenv("APP_ENV", settings.app_env).lower() == "production"


def analyze_content(
    note: Note,
    cache: Cache | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, object]:
    payload = {
        "note_id": str(note.id),
        "title": note.title,
        "content": note.content,
        "source_type": note.source_type,
    }
    result = analyze_note(payload, cache=cache, user_id=user_id)
    if result is None:
        if _is_production():
            raise RuntimeError(
                "Note analysis unavailable: no summary model configured or reachable"
            )
        return analyze_locally(note.content)

    summary = str(result.get("summary") or "")
    if not summary:
        if _is_production():
            raise RuntimeError(
                "Note analysis unavailable: model returned an empty summary"
            )
        summary = build_summary(note.content)

    return {
        "summary": summary,
        "action_items": [str(item) for item in (result.get("action_items") or [])][:5],
        "keywords": [str(item) for item in (result.get("keywords") or [])][:8],
        "category": str(result.get("category") or detect_category(note.content)),
        "model_version": str(result.get("model_version") or MODEL_VERSION),
    }


def _publish_dlq(broker: Broker, message: BrokerMessage, error: str) -> bool:
    payload = dict(message.value)
    payload.update(
        {
            "error": error[:500],
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "original_topic": message.topic,
        }
    )
    try:
        broker.publish(settings.kafka_dlq_topic, payload, key=message.key)
        return True
    except Exception:  # noqa: BLE001 - DLQ failure must not crash the worker loop
        return False


def _set_note_status(
    db: Session,
    note_id: uuid.UUID,
    from_status: NoteStatus,
    to_status: NoteStatus,
    cache: Cache | None,
    owner_id: uuid.UUID | None = None,
) -> bool:
    """Atomically move a note between statuses and invalidate its caches."""
    result = db.execute(
        update(Note)
        .where(Note.id == note_id, Note.status == from_status)
        .values(status=to_status, updated_at=datetime.now(timezone.utc))
    )
    if result.rowcount != 1:
        db.rollback()
        return False
    db.commit()
    safe_invalidate(cache, note_id=note_id, owner_id=owner_id)
    return True


def _claim_event(
    db: Session,
    message: BrokerMessage,
    consumer: str,
    cache: Cache | None,
) -> tuple[str, uuid.UUID | None]:
    try:
        event_id = uuid.UUID(str(message.value["event_id"]))
        note_id = uuid.UUID(str(message.value["note_id"]))
    except (KeyError, TypeError, ValueError):
        return "invalid", None

    note = db.get(Note, note_id)
    if note is None:
        return "missing", note_id

    try:
        db.add(
            ProcessedEvent(
                event_id=event_id,
                consumer=consumer,
                note_id=note_id,
            )
        )
        db.flush()
        result = db.execute(
            update(Note)
            .where(Note.id == note_id, Note.status == NoteStatus.pending)
            .values(status=NoteStatus.processing, updated_at=datetime.now(timezone.utc))
        )
        if result.rowcount != 1:
            db.rollback()
            return "not_pending", note_id
        db.commit()
    except IntegrityError:
        db.rollback()
        return "duplicate", note_id

    if cache is not None:
        safe_invalidate(cache, note_id=note_id, owner_id=note.owner_id)
    return "claimed", note_id


def process_event(
    db: Session,
    message: BrokerMessage,
    broker: Broker,
    cache: Cache | None = None,
    consumer: str = "pulseai-worker",
) -> str:
    outcome, note_id = _claim_event(db, message, consumer, cache)

    if outcome != "claimed" or note_id is None:
        if outcome in {"invalid", "missing"}:
            _publish_dlq(broker, message, f"Event could not be claimed: {outcome}")
        return outcome

    owner_id: uuid.UUID | None = None
    try:
        note = db.get(Note, note_id)
        if note is None:
            raise RuntimeError("Note disappeared after claim")
        owner_id = note.owner_id

        analysis = analyze_content(note, cache=cache, user_id=owner_id)
        db.merge(
            NoteAnalysis(
                note_id=note_id,
                summary=str(analysis["summary"]),
                action_items=list(analysis["action_items"]),
                keywords=list(analysis["keywords"]),
                category=str(analysis["category"]),
                model_version=str(analysis["model_version"])[:50],
            )
        )
        db.commit()

        # Make the note searchable as soon as it is processed. The request path
        # writes unembedded chunks to stay fast; the worker fills embeddings here.
        try:
            sync_note_chunks(db, note)
            db.commit()
        except Exception:  # noqa: BLE001 - searchability must not fail note processing
            db.rollback()

        changed = _set_note_status(
            db,
            note_id,
            NoteStatus.processing,
            NoteStatus.completed,
            cache,
            owner_id,
        )
        if not changed:
            _publish_dlq(broker, message, "Note was no longer processing")
            return "conflict"
        return "processed"
    except Exception as exc:  # noqa: BLE001 - processing failures go to the DLQ
        db.rollback()
        try:
            _set_note_status(
                db,
                note_id,
                NoteStatus.processing,
                NoteStatus.failed,
                cache,
                owner_id,
            )
        except Exception:  # noqa: BLE001 - best effort failure transition
            db.rollback()
        _publish_dlq(broker, message, str(exc))
        return "failed"


def recover_stuck_notes(
    db: Session,
    cache: Cache | None = None,
    *,
    stale_after_seconds: int = 900,
) -> int:
    """Requeue notes left in `processing` after a crash or failed status update.

    Notes that already have an analysis are simply completed. Notes without one
    are returned to `pending` with a fresh outbox event so they are processed
    again with a new event id.

    The window must stay comfortably above the worst-case analysis time (model
    service 60s x2 attempts + Groq fallback 30s x2 attempts ~= 3-4 min plus
    overhead): a shorter window makes the reaper steal notes from a worker that
    is still alive, causing duplicate analysis and conflicting status flips.

    Requeueing runs as a single transaction for the status flip *and* the
    retry event: a crash between them would otherwise leave a pending note
    nothing will ever pick up. The NOT EXISTS clause closes the window where
    the original worker commits its analysis while we requeue - that note
    would sit pending forever, so we leave it alone and let the worker finish
    it.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(30, stale_after_seconds))
    stuck = db.scalars(
        select(Note).where(
            Note.status == NoteStatus.processing,
            Note.updated_at <= cutoff,
        )
    ).all()

    recovered = 0
    for note in stuck:
        has_analysis = db.scalar(
            select(NoteAnalysis.note_id).where(NoteAnalysis.note_id == note.id)
        ) is not None
        if has_analysis:
            if _set_note_status(
                db, note.id, NoteStatus.processing, NoteStatus.completed, cache, note.owner_id
            ):
                recovered += 1
            continue

        # One transaction: status flip and retry event (see docstring).
        result = db.execute(
            update(Note)
            .where(
                Note.id == note.id,
                Note.status == NoteStatus.processing,
                ~exists().where(NoteAnalysis.note_id == note.id),
            )
            .values(status=NoteStatus.pending, updated_at=datetime.now(timezone.utc))
        )
        if result.rowcount != 1:
            db.rollback()
            continue
        enqueue_note_created(db, note)
        db.commit()
        safe_invalidate(cache, note_id=note.id, owner_id=note.owner_id)
        recovered += 1

    return recovered
