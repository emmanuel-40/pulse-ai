from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import InvalidStatusTransition
from app.models.note import NoteStatus
from app.models.note_chunk import NoteChunk
from app.schemas.note import NoteCreate
from app.services.notes import create_note, transition_note_status


def _payload(content: str = "Meeting notes about the release plan") -> NoteCreate:
    return NoteCreate(title="Release sync", content=content, source_type="text")


def test_create_note_returns_201(client: TestClient) -> None:
    response = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-create-001"},
        json=_payload().model_dump(),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Release sync"
    assert body["status"] == "pending"
    assert UUID(body["id"])


def test_same_idempotency_key_returns_same_note(client: TestClient) -> None:
    headers = {"Idempotency-Key": "idem-same-001"}
    payload = _payload().model_dump()

    first = client.post("/api/notes", headers=headers, json=payload)
    second = client.post("/api/notes", headers=headers, json=payload)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    listed = client.get("/api/notes")
    assert len(listed.json()) == 1


def test_same_key_with_different_payload_conflicts(client: TestClient) -> None:
    headers = {"Idempotency-Key": "idem-conflict-001"}

    first = client.post("/api/notes", headers=headers, json=_payload("Original text").model_dump())
    second = client.post("/api/notes", headers=headers, json=_payload("Different text").model_dump())

    assert first.status_code == 201
    assert second.status_code == 409
    assert "different request" in second.json()["detail"]


def test_short_idempotency_key_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "short"},
        json=_payload().model_dump(),
    )

    assert response.status_code == 400


def test_list_notes_supports_pagination(client: TestClient) -> None:
    for i in range(3):
        response = client.post(
            "/api/notes",
            headers={"Idempotency-Key": f"idem-page-{i:03d}"},
            json=_payload(f"Note number {i}").model_dump(),
        )
        assert response.status_code == 201

    page = client.get("/api/notes", params={"limit": 2, "offset": 1})

    assert page.status_code == 200
    assert len(page.json()) == 2


def test_get_note_not_found(client: TestClient) -> None:
    response = client.get("/api/notes/00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404


def test_atomic_status_transition_guard(db_session: Session) -> None:
    note = create_note(db_session, _payload(), "idem-transition-001")

    assert transition_note_status(db_session, note.id, NoteStatus.pending, NoteStatus.processing) is True

    # A second worker trying the same transition cannot win.
    assert transition_note_status(db_session, note.id, NoteStatus.pending, NoteStatus.processing) is False

    assert transition_note_status(db_session, note.id, NoteStatus.processing, NoteStatus.completed) is True


def test_invalid_status_transition_is_rejected(db_session: Session) -> None:
    note = create_note(db_session, _payload(), "idem-invalid-001")

    try:
        transition_note_status(db_session, note.id, NoteStatus.pending, NoteStatus.completed)
    except InvalidStatusTransition:
        pass
    else:
        raise AssertionError("Expected InvalidStatusTransition")


def test_delete_note_removes_note_and_rag_chunks(client: TestClient, db_session: Session) -> None:
    created = client.post(
        "/api/notes",
        headers={"Idempotency-Key": "idem-delete-001"},
        json=_payload("Launch plan. Action: delete this note later.").model_dump(),
    )
    assert created.status_code == 201
    note_id = created.json()["id"]
    note_uuid = UUID(note_id)

    chunks_before = list(db_session.scalars(select(NoteChunk).where(NoteChunk.note_id == note_uuid)))
    assert chunks_before, "note creation should have produced searchable chunks"

    deleted = client.delete(f"/api/notes/{note_id}")
    assert deleted.status_code == 204

    assert client.get(f"/api/notes/{note_id}").status_code == 404
    assert all(item["id"] != note_id for item in client.get("/api/notes").json())
    assert list(db_session.scalars(select(NoteChunk).where(NoteChunk.note_id == note_uuid))) == []


def test_delete_missing_note_returns_404(client: TestClient) -> None:
    response = client.delete("/api/notes/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
