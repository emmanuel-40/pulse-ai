from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.services.broker import Broker


def publish_note_created(broker: Broker, note_id: str) -> dict:
    event = {
        "id": str(uuid4()),
        "type": "note.created",
        "source": "pulseai-api",
        "version": 1,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "data": {"note_id": str(note_id)},
    }
    broker.publish("pulseai.notes", event, key=str(note_id))
    return event
