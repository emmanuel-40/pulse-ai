from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Note
from app.models.outbox import OutboxEvent, OutboxStatus
from app.services.broker import Broker

MAX_ATTEMPTS = 5


def enqueue_note_created(db: Session, note: Note) -> uuid.UUID:
    event_id = uuid.uuid4()
    created_at = note.created_at or datetime.now(timezone.utc)

    db.add(
        OutboxEvent(
            id=event_id,
            event_type="note.created",
            aggregate_id=note.id,
            payload={
                "event_id": str(event_id),
                "event_type": "note.created",
                "note_id": str(note.id),
                "title": note.title,
                "created_at": created_at.isoformat(),
            },
            status=OutboxStatus.pending,
            attempts=0,
            next_attempt_at=datetime.now(timezone.utc),
        )
    )
    return event_id


def _retry_at(attempts: int) -> datetime:
    # Exponential backoff with jitter to avoid retry storms.
    base_delay = min(2 ** max(attempts - 1, 0), 60)
    jitter = random.uniform(0, base_delay * 0.25)
    delay = min(base_delay + jitter, 90)
    return datetime.now(timezone.utc) + timedelta(seconds=delay)


def publish_pending(db: Session, broker: Broker, limit: int = 50) -> int:
    """Publish pending outbox events, claiming each row for this worker only.

    Without SKIP LOCKED, two workers (the standalone one and the free-tier
    in-process poller) select the same pending events and both publish them.
    Locked rows are skipped until the other worker commits, so each event is
    claimed by exactly one publisher. The clause is a no-op on SQLite and
    honoured by PostgreSQL.
    """
    now = datetime.now(timezone.utc)
    events = db.scalars(
        select(OutboxEvent)
        .where(
            OutboxEvent.status == OutboxStatus.pending,
            OutboxEvent.next_attempt_at <= now,
        )
        .order_by(OutboxEvent.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()

    published = 0
    for event in events:
        try:
            broker.publish(
                settings.kafka_notes_topic,
                event.payload,
                key=str(event.aggregate_id),
            )
            event.attempts += 1
            event.status = OutboxStatus.published
            event.published_at = datetime.now(timezone.utc)
            event.last_error = None
            published += 1
        except Exception as exc:  # noqa: BLE001 - broker errors must not stop the worker
            event.attempts += 1
            event.last_error = str(exc)[:500]
            event.next_attempt_at = _retry_at(event.attempts)
            if event.attempts >= MAX_ATTEMPTS:
                event.status = OutboxStatus.failed

    db.commit()
    return published
