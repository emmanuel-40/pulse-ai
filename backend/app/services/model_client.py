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
        response = httpx.post(url, json=payload, timeout=180.0)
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

    Returns None on any failure so the worker can fall back to the rule-based
    analysis. Note creation/transcription are already quota-limited.
    """
    import os

    service_url = (settings.model_service_url or "").strip()
    is_local_service = any(h in service_url for h in ("localhost", "127.0.0.1", "0.0.0.0"))
    is_production = os.getenv("APP_ENV", settings.app_env).lower() == "production"

    # Primary: local/self-hosted model service (skip localhost default in production).
    if service_url and not (is_production and is_local_service):
        result = _call_model_service(payload)
        if result is not None:
            return result

    # Fallback: Groq chat (preferred in production when model service is not hosted).
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        return None
    return _call_groq(payload)
