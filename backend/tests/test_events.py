from app.services.analysis import get_note_analysis
from app.services.notes import mark_note_completed, mark_note_failed, mark_note_processing
from app.services.queue import publish_note_created


def test_publish_and_worker_processes_note(client, db_session, broker, user):
    # create note as user
    from app.services.auth import create_access_token
    token = create_access_token(user.id)
    client.cookies.set("pulseai_access", token)
    created = client.post("/api/notes", json={"content": "process me"}).json()
    note_id = created["id"]

    event = publish_note_created(broker, note_id)
    assert event["type"] == "note.created"

    claimed = mark_note_processing(db_session, note_id)
    assert claimed is not None

    analysis = {
        "summary": "summary",
        "action_items": ["do x"],
        "keywords": ["k1"],
        "urgency": "low",
        "category": "general",
    }
    done = mark_note_completed(db_session, note_id, analysis=analysis)
    assert done.status == "completed"

    row = get_note_analysis(db_session, note_id)
    assert row is not None
    assert row.summary == "summary"


def test_publish_invalid_payload_rejected(broker):
    bad = {
        "id": "evt-1",
        "type": "note.created",
        "source": "pulseai-api",
        "version": 1,
        "occurred_at": "2026-01-01T00:00:00Z",
        "data": {},  # missing note_id
    }
    try:
        broker.publish("pulseai.notes", bad)
        assert False, "expected ValueError"
    except ValueError:
        assert True
