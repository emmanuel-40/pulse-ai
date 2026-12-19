from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import notes as notes_api
from app.core.config import settings
from app.db.session import get_db
from app.main import create_app
from app.schemas.note import NoteCreate
from app.services.cache import InMemoryCache, get_cache, get_list_version, list_cache_key
from app.services.notes import create_note, mark_note_processing


def _payload(content: str = "Cached note") -> NoteCreate:
    return NoteCreate(title="Cache test", content=content, source_type="text")


def test_incr_with_ttl_counts_a_fixed_window() -> None:
    cache = InMemoryCache()
    assert cache.incr_with_ttl("ratelimit:test", 60) == 1
    assert cache.incr_with_ttl("ratelimit:test", 60) == 2
    assert cache.get("ratelimit:test") == "2"


def test_list_uses_cache_and_invalidates_on_create(
    auth_client: TestClient,
    cache: InMemoryCache,
    user,
    monkeypatch,
) -> None:
    calls = []
    original = notes_api.list_notes

    def counting_list_notes(db, limit=20, offset=0, *, owner_id):
        calls.append(1)
        return original(db, limit=limit, offset=offset, owner_id=owner_id)

    monkeypatch.setattr(notes_api, "list_notes", counting_list_notes)

    first = auth_client.get("/api/notes")
    second = auth_client.get("/api/notes")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert len(calls) == 1
    version = get_list_version(cache, user.id)
    assert cache.get(list_cache_key(user.id, version, 20, 0)) is not None

    created = auth_client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-cache-0001"},
        json=_payload().model_dump(),
    )
    assert created.status_code == 201

    third = auth_client.get("/api/notes")

    assert third.status_code == 200
    assert len(third.json()) == 1
    assert len(calls) == 2


def test_get_note_uses_item_cache(auth_client: TestClient, user, monkeypatch) -> None:
    created = auth_client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-item-cache-001"},
        json=_payload().model_dump(),
    )
    note_id = created.json()["id"]

    calls = []
    original = notes_api.get_note

    def counting_get_note(db, note_id, *, owner_id):
        calls.append(1)
        return original(db, note_id, owner_id=owner_id)

    monkeypatch.setattr(notes_api, "get_note", counting_get_note)

    first = auth_client.get(f"/api/notes/{note_id}")
    second = auth_client.get(f"/api/notes/{note_id}")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert len(calls) == 1


def test_status_transition_invalidates_list_cache(
    auth_client: TestClient,
    db_session: Session,
    cache: InMemoryCache,
    user,
) -> None:
    note = create_note(db_session, _payload(), "idem-transition-cache-001", owner_id=user.id, cache=cache)

    first = auth_client.get("/api/notes")
    assert first.json()[0]["status"] == "pending"

    changed = mark_note_processing(db_session, note.id)
    assert changed is not None
    # simulate worker-side invalidation
    from app.services.cache import safe_invalidate
    safe_invalidate(cache, note_id=note.id, owner_id=user.id)

    second = auth_client.get("/api/notes")
    assert second.json()[0]["status"] == "processing"


def test_broken_cache_does_not_break_api(db_session: Session, user) -> None:
    class BrokenCache:
        def get(self, key: str) -> str | None:
            raise RuntimeError("cache down")

        def set(self, key: str, value: str, ttl: int) -> None:
            raise RuntimeError("cache down")

        def delete(self, key: str) -> None:
            raise RuntimeError("cache down")

        def incr(self, key: str) -> int:
            raise RuntimeError("cache down")

        def incr_with_ttl(self, key: str, ttl: int) -> int:
            raise RuntimeError("cache down")

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_cache] = lambda: BrokenCache()
    client = TestClient(app)

    # login
    from app.services.auth import create_access_token
    client.cookies.set(settings.auth_cookie_name, create_access_token(user.id))

    created = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-broken-cache-001"},
        json=_payload().model_dump(),
    )
    listed = client.get("/api/notes")

    assert created.status_code == 201
    assert listed.status_code == 200
    assert len(listed.json()) == 1
