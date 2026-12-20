from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings
from app.services.resilience import is_transient_http_error, retry_call


def analyze_note(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Call the model service. Returns None on any failure so the worker can fall back."""
    url = f"{settings.model_service_url.rstrip('/')}/analyze"

    def request() -> dict[str, Any]:
        # Trained summarization/category inference can be slower than a rule-only call.
        # Keep a generous timeout so a warm model request does not fall back to rules.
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

    if not isinstance(data, dict):
        return None

    required = {"summary", "action_items", "keywords", "category", "model_version"}
    if not required.issubset(data.keys()):
        return None
    return data
