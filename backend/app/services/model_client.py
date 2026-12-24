from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.config import settings
from app.services.limits import DailyLimitExceeded, enforce_usage_limit
from app.services.resilience import is_transient_http_error, retry_call

SYSTEM_PROMPT = (
    "You are PulseAI's note analysis engine. You receive a saved note described by "
    "title, content and source_type. Produce a JSON object with exactly these keys: "
    '"summary" (string, 1-3 sentences), '
    '"action_items" (list of strings, at most 5), '
    '"keywords" (list of strings, at most 8), '
    '"category" (string, one of: meeting, support, planning, personal, general), '
    '"model_version" (string, e.g. "groq-analyze"). '
    "Return only the JSON object, no markdown fences."
)


def _user_prompt(payload: dict[str, Any]) -> str:
    title = str(payload.get("title") or "Untitled note")
    content = str(payload.get("content") or "").strip()
    source = str(payload.get("source_type") or "text")
    return f"Analyze the note below.\nTitle: {title}\nSource: {source}\nContent:\n{content}"


def _parse_analysis(data: Any) -> dict[str, Any] | None:
    """Validate that the payload has the required analysis fields."""
    if not isinstance(data, dict):
        return None
    required = {"summary", "action_items", "keywords", "category", "model_version"}
    if not required.issubset(data.keys()):
        return None
    if not isinstance(data.get("action_items"), list):
        data["action_items"] = []
    if not isinstance(data.get("keywords"), list):
        data["keywords"] = []
    return data


def _call_model_service(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Call the model service /analyze endpoint."""
    url = f"{settings.model_service_url.rstrip('/')}/analyze"

    def request() -> dict[str, Any]:
        response = httpx.post(url, json=payload, timeout=60.0)
        response.raise_for_status()
        return response.json()

    try:
        data = retry_call(
            request,
            attempts=2,
            base_delay=0.2,
            max_delay=1.0,
            should_retry=is_transient_http_error,
        )
    except Exception:  # noqa: BLE001 - model service is optional; worker must continue
        return None
    return _parse_analysis(data)


def _call_groq(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Call the Groq chat API to analyze the note (JSON mode)."""
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        return None

    def request() -> dict[str, Any]:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": settings.groq_model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": _user_prompt(payload)},
                ],
            },
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()

    try:
        data = retry_call(
            request,
            attempts=2,
            base_delay=0.2,
            max_delay=1.0,
            should_retry=is_transient_http_error,
        )
    except Exception:  # noqa: BLE001 - Groq is a fallback; fall back to local rules
        return None

    try:
        choices = data.get("choices") or []
        content = str((choices[0].get("message") or {}).get("content") or "").strip()
        parsed = json.loads(content)
    except Exception:  # noqa: BLE001 - malformed model output must not crash the worker
        return None
    return _parse_analysis(parsed)


def analyze_note(payload: dict[str, Any], cache=None, user_id=None) -> dict[str, Any] | None:
    """Analyze a note using the model service first, then the Groq chat fallback.

    The Groq fallback is guarded by the shared daily AI quota (Ask + Assistant
    + note analysis). Returns None on any failure so the worker can fall back
    to the rule-based analysis.
    """
    # Primary: the model service (locally trained/pretrained summarizer).
    if (settings.model_service_url or "").strip():
        result = _call_model_service(payload)
        if result is not None:
            return result

    # Fallback: Groq chat, subject to the daily AI quota.
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        return None
    if cache is not None and user_id is not None:
        try:
            enforce_usage_limit(
                cache,
                action="AI answers",
                user_limit=settings.daily_ai_limit,
                global_limit=settings.daily_ai_global_limit,
                user_id=user_id,
            )
        except DailyLimitExceeded:
            return None
    return _call_groq(payload)
