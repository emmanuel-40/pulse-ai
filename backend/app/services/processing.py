from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Note, NoteStatus
from app.models.note_analysis import NoteAnalysis
from app.models.processed_event import ProcessedEvent
from app.services.broker import Broker, BrokerMessage
from app.services.cache import Cache, safe_invalidate
from app.services.model_client import analyze_note
from app.services.notes import transition_note_status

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
        snippet = " ".join(words[:40])
        return snippet if len(words) <= 40 else f"{snippet}..."
    summary = " ".join(sentences[:2])
    words = summary.split()
    if len(words) > 45:
        return " ".join(words[:45]) + "..."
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
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9'-]{2,}", content.lower())
    unique = dict.fromkeys(token for token in tokens if token not in STOP_WORDS)
    return list(unique)[:8]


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


def analyze_content(note: Note) -> dict[str, object]:
    payload = {
        "note_id": str(note.id),
        "title": note.title,
        "content": note.content,
        "source_type": note.source_type,
    }
    result = analyze_note(payload)
    if result is None:
        return analyze_locally(note.content)

    return {
        "summary": str(result.get("summary") or build_summary(note.content)),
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

    try:
        note = db.get(Note, note_id)
        if note is None:
            raise RuntimeError("Note disappeared after claim")

        analysis = analyze_content(note)
        db.merge(
            NoteAnalysis(
                note_id=note_id,
                summary=str(analysis["summary"]),
                action_items=list(analysis["action_items"]),
                keywords=list(analysis["keywords"]),
                category=str(analysis["category"]),
                model_version=str(analysis["model_version"]),
            )
        )
        db.commit()

        changed = transition_note_status(
            db,
            note_id,
            NoteStatus.processing,
            NoteStatus.completed,
            cache,
        )
        if not changed:
            _publish_dlq(broker, message, "Note was no longer processing")
            return "conflict"
        return "processed"
    except Exception as exc:  # noqa: BLE001 - processing failures go to the DLQ
        db.rollback()
        try:
            transition_note_status(
                db,
                note_id,
                NoteStatus.processing,
                NoteStatus.failed,
                cache,
            )
        except Exception:  # noqa: BLE001 - best effort failure transition
            db.rollback()
        _publish_dlq(broker, message, str(exc))
        return "failed"
