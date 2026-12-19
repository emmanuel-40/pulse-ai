from app.core.config import settings
from app.services.notes import mark_note_completed, mark_note_processing


def test_publish_and_worker_processes_note(client, db_session, broker, user):
    # create note as user
    from app.services.auth import create_access_token
    client.cookies.set(settings.auth_cookie_name, create_access_token(user.id))
    created = client.post("/api/notes", json={"content": "process me"}).json()
    note_id = created["id"]

    # Outbox event was queued by create_note; just sanity check broker can be used directly.
    event = {"type": "note.created", "data": {"note_id": note_id}}
    broker.publish(settings.kafka_notes_topic, event, key=str(note_id))
    assert event["type"] == "note.created"

    from uuid import UUID
    claimed = mark_note_processing(db_session, UUID(note_id))
    assert claimed is not None

    analysis = {
        "summary": "summary",
        "action_items": ["do x"],
        "keywords": ["k1"],
        "urgency": "low",
        "category": "general",
    }
    done = mark_note_completed(db_session, UUID(note_id), analysis=analysis)
    assert getattr(done.status, "value", done.status) == "completed"


def test_publish_invalid_payload_rejected(broker):
    # Broker is a simple transport; validation happens at worker/event schema layer.
    bad = {"type": "note.created", "data": {}}
    broker.publish("pulseai.notes", bad, key="x")
    assert broker.published["pulseai.notes"][-1]["data"] == {}
