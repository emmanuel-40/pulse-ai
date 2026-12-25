def test_transcribe_requires_auth(client):
    r = client.post("/api/notes/transcribe", files={"file": ("a.webm", b"abc", "audio/webm")})
    assert r.status_code == 401


def test_transcribe_audio_success(auth_client, monkeypatch):
    from app.services.transcription import TranscriptResult

    monkeypatch.setattr(
        "app.api.notes.transcribe_audio",
        lambda **kwargs: TranscriptResult(text="hello from voice", model="whisper-large-v3-turbo", provider="groq"),
    )

    r = auth_client.post("/api/notes/transcribe", files={"file": ("note.webm", b"fake-audio", "audio/webm")})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in {"pending", "completed"}
    assert body["filename"] == "note.webm"
    job_id = body["job_id"]

    s = auth_client.get(f"/api/notes/transcribe/{job_id}")
    assert s.status_code == 200
    status_body = s.json()
    assert status_body["status"] == "completed"
    assert status_body["text"] == "hello from voice"


def test_transcribe_audio_handles_error(auth_client, monkeypatch):
    from app.services.transcription import TranscriptionError

    def boom(**kwargs):
        raise TranscriptionError("Could not transcribe that audio. Please try again.")

    monkeypatch.setattr("app.api.notes.transcribe_audio", boom)
    r = auth_client.post("/api/notes/transcribe", files={"file": ("note.webm", b"fake-audio", "audio/webm")})
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    s = auth_client.get(f"/api/notes/transcribe/{job_id}")
    assert s.status_code == 200
    body = s.json()
    assert body["status"] == "failed"
    assert "Could not transcribe" in (body["error"] or "")
