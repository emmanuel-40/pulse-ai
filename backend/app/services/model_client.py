from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings


def analyze_note(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Call the model service. Returns None on any failure so the worker can fall back."""
    url = f"{settings.model_service_url.rstrip('/')}/analyze"
    try:
        response = httpx.post(url, json=payload, timeout=10.0)
        response.raise_for_status()
        data = response.json()
    except Exception:  # noqa: BLE001 - model service is optional; worker must continue
        return None

    if not isinstance(data, dict):
        return None

    required = {"summary", "action_items", "keywords", "category", "model_version"}
    if not required.issubset(data.keys()):
        return None
    return data
