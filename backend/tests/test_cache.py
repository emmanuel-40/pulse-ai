from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import notes as notes_api
from app.db.session import get_db
from app.main import create_app
from app.models.note import NoteStatus
from app.schemas.note import NoteCreate
from app.services.cache import InMemoryCache, get_cache, list_cache_key
from app.services.notes import create_note, transition_note_status


def _payload(content: str = "Cached note") -> NoteCreate:
    return NoteCreate(title="Cache test", content=content, source_type="text")


def test_list_uses_cache_and_invalidates_on_create(
    client: TestClient,
    cache: InMemoryCache,
    monkeypatch,
) -> None:
    calls = []
    original = notes_api.list_notes

    def counting_list_notes(db, limit, offset):
        calls.append(1)
        return original(db, limit, offset)

    monkeypatch.setattr(notes_api, "list_notes", counting_list_notes)

    first = client.get("/api/notes")
    second = client.get("/api/notes")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert len(calls) == 1
    assert cache.get(list_cache_key(cache, 20, 0)) is not None

    created = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-cache-0001"},
        json=_payload().model_dump(),
    )
    assert created.status_code == 201

    third = client.get("/api/notes")

    assert third.status_code == 200
    assert len(third.json()) == 1
    assert len(calls) == 2


def test_get_note_uses_item_cache(client: TestClient, monkeypatch) -> None:
    created = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-item-cache-001"},
        json=_payload().model_dump(),
    )
    note_id = created.json()["id"]

    calls = []
    original = notes_api.get_note

    def counting_get_note(db, note_id):
        calls.append(1)
        return original(db, note_id)

    monkeypatch.setattr(notes_api, "get_note", counting_get_note)

    first = client.get(f"/api/notes/{note_id}")
    second = client.get(f"/api/notes/{note_id}")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert len(calls) == 1


def test_status_transition_invalidates_list_cache(
    client: TestClient,
    db_session: Session,
    cache: InMemoryCache,
) -> None:
    note = create_note(db_session, _payload(), "idem-transition-cache-001", cache)

    first = client.get("/api/notes")
    assert first.json()[0]["status"] == "pending"

    changed = transition_note_status(
        db_session,
        note.id,
        NoteStatus.pending,
        NoteStatus.processing,
        cache,
    )
    assert changed is True

    second = client.get("/api/notes")
    assert second.json()[0]["status"] == "processing"


def test_broken_cache_does_not_break_api(db_session: Session) -> None:
    class BrokenCache:
        def get(self, key: str) -> str | None:
            raise RuntimeError("cache down")

        def set(self, key: str, value: str, ttl: int) -> None:
            raise RuntimeError("cache down")

        def delete(self, key: str) -> None:
            raise RuntimeError("cache down")

        def incr(self, key: str) -> int:
            raise RuntimeError("cache down")

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_cache] = lambda: BrokenCache()
    client = TestClient(app)

    created = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-broken-cache-001"},
        json=_payload().model_dump(),
    )
    listed = client.get("/api/notes")

    assert created.status_code == 201
    assert listed.status_code == 200
    assert len(listed.json()) == 1
