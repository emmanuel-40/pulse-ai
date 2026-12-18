def test_idempotent_create_returns_same_note(auth_client):
    headers = {"Idempotency-Key": "same-key-123"}
    payload = {"content": "same content", "title": "A"}

    first = auth_client.post("/api/notes", json=payload, headers=headers)
    second = auth_client.post("/api/notes", json=payload, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    listing = auth_client.get("/api/notes")
    assert listing.status_code == 200
    assert len(listing.json()) == 1


def test_same_idempotency_key_with_different_payload_returns_409(auth_client):
    headers = {"Idempotency-Key": "same-key-456"}

    first = auth_client.post("/api/notes", json={"content": "first payload"}, headers=headers)
    second = auth_client.post("/api/notes", json={"content": "different payload"}, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 409
    assert "Idempotency key" in second.json()["detail"]
