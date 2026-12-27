from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.services.resilience import is_transient_http_error, retry_call

# Reuse one pooled connection so each transcription skips the TLS handshake.
_http = httpx.Client(timeout=180.0)


class TranscriptionError(RuntimeError):
    pass


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    model: str
    provider: str


ALLOWED_AUDIO_TYPES = {
    "audio/webm",
    "audio/mp4",
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/ogg",
    "audio/m4a",
    "audio/x-m4a",
    "video/webm",  # some browsers report webm this way
}


def _filename_for_content_type(content_type: str | None) -> str:
    ct = (content_type or "").split(";")[0].strip().lower()
    if "mp4" in ct or "m4a" in ct:
        return "voice-note.m4a"
    if "wav" in ct:
        return "voice-note.wav"
    if "ogg" in ct:
        return "voice-note.ogg"
    if "mpeg" in ct or "mp3" in ct:
        return "voice-note.mp3"
    return "voice-note.webm"


def transcribe_audio(*, data: bytes, content_type: str | None, filename: str | None = None, language: str | None = None) -> TranscriptResult:
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        raise TranscriptionError("Voice transcription is not configured right now. Please try again later.")

    if not data:
        raise TranscriptionError("Audio file is empty.")
    max_bytes = settings.max_audio_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise TranscriptionError(f"Audio file is too large. Max size is {settings.max_audio_upload_mb} MB.")

    ct = (content_type or "audio/webm").split(";")[0].strip().lower()
    if ct and ct not in ALLOWED_AUDIO_TYPES and not ct.startswith("audio/"):
        raise TranscriptionError("Unsupported audio format.")

    name = filename or _filename_for_content_type(ct)
    model = settings.groq_whisper_model
    selected_language = (language or "").strip().lower() or None

    def request(selected_lang: str | None = selected_language) -> dict:
        payload = {"model": model, "response_format": "json", "temperature": "0"}
        if selected_lang:
            payload["language"] = selected_lang
        response = _http.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data=payload,
            files={"file": (name, data, ct or "audio/webm")},
        )
        if response.status_code >= 400:
            detail = ""
            try:
                body = response.json()
                detail = str((body.get("error") or {}).get("message") or body.get("message") or "")
            except Exception:
                detail = (response.text or "")[:200]
            # If the chosen language isn't supported by the provider, retry with auto-detect.
            if selected_lang and response.status_code == 400 and "language" in detail.lower():
                return request(None)
            if detail:
                raise TranscriptionError("Could not transcribe that audio. Please try a different language or use Auto-detect.")
            raise TranscriptionError("Could not transcribe that audio. Please try again.")
        return response.json()

    try:
        payload = retry_call(
            request,
            attempts=2,
            base_delay=0.4,
            max_delay=1.5,
            should_retry=is_transient_http_error,
        )
    except TranscriptionError:
        raise
    except Exception as exc:
        raise TranscriptionError("Could not transcribe that audio. Please try again.") from exc

    text = str(payload.get("text") or "").strip()
    if not text:
        raise TranscriptionError("No speech was detected in that recording.")
    return TranscriptResult(text=text, model=model, provider="groq")
