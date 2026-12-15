import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.note import Note, NoteStatus
from app.models.note_analysis import NoteAnalysis
from app.models.outbox import OutboxEvent, OutboxStatus
from app.models.processed_event import ProcessedEvent
from app.schemas.note import NoteCreate
from app.services.broker import BrokerMessage, InMemoryBroker
from app.services.cache import InMemoryCache
from app.services.outbox import publish_pending
from app.services.processing import process_event


def _create(db: Session, cache: InMemoryCache, key: str = "idem-events-0001"):
    return NoteCreate(title="Event note", content="Kafka worker summary keywords", source_type="text")


def test_create_writes_outbox_event(db_session: Session, cache: InMemoryCache) -> None:
    from app.services.notes import create_note

    note = create_note(db_session, _create(db_session, cache), "idem-events-0001", cache)

    events = db_session.scalars(select(OutboxEvent)).all()
    assert len(events) == 1
    assert events[0].event_type == "note.created"
    assert events[0].status == OutboxStatus.pending
    assert events[0].payload["note_id"] == str(note.id)


def test_publish_pending_marks_event_published(
    db_session: Session,
    cache: InMemoryCache,
    broker: InMemoryBroker,
) -> None:
    from app.services.notes import create_note

    create_note(db_session, _create(db_session, cache), "idem-events-0002", cache)

    published = publish_pending(db_session, broker)
    event = db_session.scalar(select(OutboxEvent))

    assert published == 1
    assert event is not None
    assert event.status == OutboxStatus.published
    assert event.published_at is not None
    assert len(broker.published[settings.kafka_notes_topic]) == 1


def test_processing_completes_note_and_exposes_analysis(
    db_session: Session,
    cache: InMemoryCache,
    broker: InMemoryBroker,
    monkeypatch,
) -> None:
    from app.services.notes import create_note
    from app.services import processing

    monkeypatch.setattr(processing, "analyze_note", lambda payload: None)

    note = create_note(db_session, _create(db_session, cache), "idem-events-0003", cache)
    publish_pending(db_session, broker)
    message = broker.consume(settings.kafka_notes_topic, settings.kafka_consumer_group)[0]

    result = process_event(db_session, message, broker, cache)
    db_session.expire_all()

    assert result == "processed"
    assert db_session.get(Note, note.id).status == NoteStatus.completed

    analysis = db_session.get(NoteAnalysis, note.id)
    assert analysis is not None
    assert "Kafka" in analysis.summary
    assert "kafka" in analysis.keywords
    assert analysis.category == "general"
    assert analysis.model_version == "local-rules-v1"


def test_duplicate_event_is_ignored(
    db_session: Session,
    cache: InMemoryCache,
    broker: InMemoryBroker,
) -> None:
    from app.services.notes import create_note

    note = create_note(db_session, _create(db_session, cache), "idem-events-0004", cache)
    publish_pending(db_session, broker)
    message = broker.consume(settings.kafka_notes_topic, settings.kafka_consumer_group)[0]

    first = process_event(db_session, message, broker, cache)
    second = process_event(db_session, message, broker, cache)

    assert first == "processed"
    assert second == "duplicate"
    assert len(db_session.scalars(select(ProcessedEvent)).all()) == 1
    assert len(db_session.scalars(select(NoteAnalysis).where(NoteAnalysis.note_id == note.id)).all()) == 1


def test_missing_note_goes_to_dead_letter(
    db_session: Session,
    broker: InMemoryBroker,
) -> None:
    message = BrokerMessage(
        topic=settings.kafka_notes_topic,
        partition=0,
        offset=1,
        value={"event_id": str(uuid.uuid4()), "note_id": str(uuid.uuid4())},
    )

    result = process_event(db_session, message, broker)

    assert result == "missing"
    assert len(broker.published[settings.kafka_dlq_topic]) == 1
    assert broker.published[settings.kafka_dlq_topic][0]["original_topic"] == settings.kafka_notes_topic


def test_broker_failure_schedules_retry(
    db_session: Session,
    cache: InMemoryCache,
) -> None:
    from app.services.notes import create_note

    class BrokenBroker:
        def publish(self, topic, payload, key=None):
            raise RuntimeError("broker down")

    create_note(db_session, _create(db_session, cache), "idem-events-0005", cache)

    published = publish_pending(db_session, BrokenBroker())  # type: ignore[arg-type]
    event = db_session.scalar(select(OutboxEvent))

    assert published == 0
    assert event is not None
    assert event.status == OutboxStatus.pending
    assert event.attempts == 1
    assert event.last_error == "broker down"
    assert event.next_attempt_at > datetime.now(timezone.utc).replace(tzinfo=None)
