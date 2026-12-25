import json

import httpx

from app.core.config import settings
from app.services.limits import DailyLimitExceeded
from app.services.model_client import analyze_note

PAYLOAD = {
    "note_id": "note-1",
    "title": "Team sync",
    "content": "Discuss the roadmap. Send the draft by Friday.",
    "source_type": "text",
}

ANALYSIS = {
    "summary": "Team sync about the roadmap; draft due Friday.",
    "action_items": ["Send the draft by Friday"],
    "keywords": ["roadmap", "draft"],
    "category": "meeting",
    "model_version": "groq-analyze",
}

ANALYSIS_CONTENT = json.dumps(ANALYSIS)


class FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://example.test/")
            raise httpx.HTTPStatusError(
                "error",
                request=request,
                response=httpx.Response(self.status_code, request=request),
            )

    def json(self) -> dict:
        return self.payload


def _no_model_service(monkeypatch) -> None:
    monkeypatch.setattr(settings, "model_service_url", "")


def test_returns_none_without_groq_key(monkeypatch) -> None:
    _no_model_service(monkeypatch)
    monkeypatch.setattr(settings, "groq_api_key", "")

    def boom(*args, **kwargs):
        raise AssertionError("no HTTP call expected")

    monkeypatch.setattr("app.services.model_client.httpx.post", boom)

    assert analyze_note(PAYLOAD) is None


def test_groq_fallback_returns_analysis_json(monkeypatch) -> None:
    _no_model_service(monkeypatch)
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    captured: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return FakeResponse({"choices": [{"message": {"content": ANALYSIS_CONTENT}}]})

    monkeypatch.setattr("app.services.model_client.httpx.post", fake_post)

    result = analyze_note(PAYLOAD)

    assert result == ANALYSIS
    assert captured["url"].endswith("/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["model"] == settings.groq_model
    assert captured["json"]["response_format"] == {"type": "json_object"}
    assert "Team sync" in captured["json"]["messages"][-1]["content"]


def test_model_service_is_primary(monkeypatch) -> None:
    monkeypatch.setattr(settings, "model_service_url", "http://model-service:8001/")
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    calls: list[str] = []

    def fake_post(url, **kwargs):
        calls.append(url)
        return FakeResponse(ANALYSIS)

    monkeypatch.setattr("app.services.model_client.httpx.post", fake_post)

    assert analyze_note(PAYLOAD) == ANALYSIS
    assert calls == ["http://model-service:8001/analyze"]


def test_model_service_error_falls_back_to_groq(monkeypatch) -> None:
    monkeypatch.setattr(settings, "model_service_url", "http://model-service:8001")
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    calls: list[str] = []

    def fake_post(url, **kwargs):
        calls.append(url)
        if url.endswith("/analyze"):
            return FakeResponse({"detail": "no model"}, status_code=400)
        return FakeResponse({"choices": [{"message": {"content": ANALYSIS_CONTENT}}]})

    monkeypatch.setattr("app.services.model_client.httpx.post", fake_post)

    assert analyze_note(PAYLOAD) == ANALYSIS
    assert len(calls) == 2


def test_groq_fallback_not_blocked_by_ai_answer_quota(monkeypatch, cache, user) -> None:
    """Note analysis should not fall back to bad local summary just because AI-answer quota was reached."""
    _no_model_service(monkeypatch)
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(settings, "daily_ai_limit", 1)
    monkeypatch.setattr(settings, "daily_ai_global_limit", 100)
    calls: list[str] = []

    def fake_post(url, **kwargs):
        calls.append(url)
        return FakeResponse({"choices": [{"message": {"content": ANALYSIS_CONTENT}}]})

    monkeypatch.setattr("app.services.model_client.httpx.post", fake_post)

    first = analyze_note(PAYLOAD, cache=cache, user_id=user.id)
    second = analyze_note(PAYLOAD, cache=cache, user_id=user.id)

    assert first == ANALYSIS
    assert second == ANALYSIS
    assert len(calls) == 2


def test_quota_check_does_not_block_groq_analysis_fallback(monkeypatch, cache, user) -> None:
    _no_model_service(monkeypatch)
    monkeypatch.setattr(settings, "groq_api_key", "test-key")

    def deny(*args, **kwargs):
        raise DailyLimitExceeded("AI answers", 15)

    def fake_post(url, **kwargs):
        return FakeResponse({"choices": [{"message": {"content": ANALYSIS_CONTENT}}]})

    monkeypatch.setattr("app.services.model_client.enforce_usage_limit", deny)
    monkeypatch.setattr("app.services.model_client.httpx.post", fake_post)

    assert analyze_note(PAYLOAD, cache=cache, user_id=user.id) == ANALYSIS


def test_invalid_groq_json_returns_none(monkeypatch) -> None:
    _no_model_service(monkeypatch)
    monkeypatch.setattr(settings, "groq_api_key", "test-key")

    def fake_post(url, **kwargs):
        return FakeResponse({"choices": [{"message": {"content": "not json"}}]})

    monkeypatch.setattr("app.services.model_client.httpx.post", fake_post)

    assert analyze_note(PAYLOAD) is None
