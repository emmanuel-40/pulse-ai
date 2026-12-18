from app.services.auth import create_access_token


def test_create_note(auth_client):
    response = auth_client.post(
        "/api/notes",
        json={"title": "First", "content": "hello world", "source_type": "text"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "First"
    assert body["content"] == "hello world"
    assert body["status"] == "pending"
    assert "id" in body


def test_list_notes(auth_client):
    auth_client.post("/api/notes", json={"content": "note one"})
    auth_client.post("/api/notes", json={"content": "note two"})

    response = auth_client.get("/api/notes")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0]["content"] == "note two"


def test_get_note(auth_client):
    created = auth_client.post("/api/notes", json={"content": "single note"}).json()

    response = auth_client.get(f"/api/notes/{created['id']}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == created["id"]
    assert body["content"] == "single note"


def test_create_note_rejects_empty_content(auth_client):
    response = auth_client.post("/api/notes", json={"content": ""})
    assert response.status_code == 422


def test_create_note_rejects_invalid_source_type(auth_client):
    response = auth_client.post(
        "/api/notes",
        json={"content": "ok", "source_type": "video"},
    )
    assert response.status_code == 422


def test_get_missing_note_returns_404(auth_client):
    response = auth_client.get("/api/notes/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["detail"] == "Note not found"


def test_delete_note_removes_it(auth_client):
    created = auth_client.post("/api/notes", json={"content": "delete me"}).json()

    deleted = auth_client.delete(f"/api/notes/{created['id']}")
    assert deleted.status_code == 204

    missing = auth_client.get(f"/api/notes/{created['id']}")
    assert missing.status_code == 404


def test_delete_missing_note_returns_404(auth_client):
    response = auth_client.delete("/api/notes/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["detail"] == "Note not found"


def test_notes_are_scoped_to_owner(client, user, other_user):
    token_a = create_access_token(user.id)
    token_b = create_access_token(other_user.id)

    client.cookies.set("pulseai_access", token_a)
    created = client.post("/api/notes", json={"content": "private note"}).json()

    client.cookies.set("pulseai_access", token_b)
    res = client.get("/api/notes")
    assert res.status_code == 200
    assert res.json() == []

    res2 = client.get(f"/api/notes/{created['id']}")
    assert res2.status_code == 404


def test_auth_required_for_notes(client):
    client.cookies.clear()
    res = client.get("/api/notes")
    assert res.status_code == 401
