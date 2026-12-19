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
    assert body["text"] == "hello from voice"
    assert body["filename"] == "note.webm"


def test_transcribe_audio_handles_error(auth_client, monkeypatch):
    from app.services.transcription import TranscriptionError

    def boom(**kwargs):
        raise TranscriptionError("Could not transcribe that audio. Please try again.")

    monkeypatch.setattr("app.api.notes.transcribe_audio", boom)
    r = auth_client.post("/api/notes/transcribe", files={"file": ("note.webm", b"fake-audio", "audio/webm")})
    assert r.status_code == 400
    assert "Could not transcribe" in r.json()["detail"]
