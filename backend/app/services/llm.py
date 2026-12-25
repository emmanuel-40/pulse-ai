from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.services.resilience import is_transient_http_error, retry_call


@dataclass(frozen=True)
class LLMResult:
    answer: str
    model: str
    provider: str


def _chat(
    *,
    api_key: str,
    system: str,
    user: str,
    temperature: float = 0.2,
    json_mode: bool = False,
) -> dict[str, Any] | None:
    """Call the chat-completions API. Returns parsed JSON or None on failure.

    JSON mode is opt-in because Groq requires the word "json" in the prompt
    when it is enabled, and plain answers should not be forced into JSON.
    """

    def request() -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": settings.groq_model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=12.0,
        )
        response.raise_for_status()
        return response.json()

    try:
        return retry_call(
            request,
            attempts=2,
            base_delay=0.25,
            max_delay=1.0,
            should_retry=is_transient_http_error,
        )
    except Exception:  # noqa: BLE001 - LLM is optional; callers fall back safely
        return None


def _contents(data: dict[str, Any] | None) -> list[str]:
    if not data:
        return []
    try:
        choices = data.get("choices") or []
        contents = [str((c.get("message") or {}).get("content") or "").strip() for c in choices]
        return [c for c in contents if c]
    except Exception:  # noqa: BLE001 - malformed provider response
        return []


def _json_object(text: str) -> dict[str, Any] | None:
    """Best-effort JSON object parse (handles fenced or noisy model output)."""
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            value = json.loads(match.group(0))
            return value if isinstance(value, dict) else None
        except Exception:
            return None
    return None


def _strip_excerpt_labels(text: str) -> str:
    """Remove internal excerpt-number references from model answers.

    The prompt provides unlabeled note excerpts, but models may still invent
    labels like "Excerpt 4". Those labels confuse users because they do not map
    to the note list shown in the UI.
    """
    cleaned = text.replace("\u202f", " ")
    cleaned = re.sub(r"\s*\((?:note\s+)?excerpt\s*\d+\)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:note\s+)?excerpt\s*\d+\s*[:,-]?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:note\s+)?excerpt\s*\d+\b", "the note", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"\b(?:the\s+)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))\s+note\s+excerpt\b",
        "one of your notes",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\bnote\s+excerpt\b",
        "note",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def generate_grounded_answer(
    *,
    question: str,
    context_blocks: list[str],
    history: list[dict[str, str]] | None = None,
) -> LLMResult | None:
    """Generate an answer using Groq when configured.

    Returns None when LLM is unavailable/misconfigured so caller can fall back safely.
    `history` is short conversation context for follow-ups; facts must still come
    from the note excerpts, not from the chat history.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        return None

    context = "\n\n".join(
        f"[Note excerpt]\n{block}" for i, block in enumerate(context_blocks)
    )
    system = (
        "You are PulseAI, a helpful assistant. Answer ONLY using the provided note context. "
        "The context is excerpts from the user's saved notes; multiple excerpts may come from the same note. "
        "Do not confuse excerpts with separate notes, and do not guess how many notes exist unless the context makes it clear. "
        "Do not compare notes by length, size, or which one is longest/shortest unless the user gave you that information directly. "
        "Excerpts carry no dates or ordering, so never call one the most recent, latest, or first note. "
        "When the context is ordered (newest first), keep that order in your answer. "
        "Do not mention excerpt numbers, positions, or internal labels like 'the second note excerpt'. Answer in plain language and quote the note's exact wording when helpful; do not add details it does not state (for example am/pm, dates, or names). "
        "If the context is insufficient, say you don't have enough information in your notes to answer that. "
        "Use recent conversation only to understand follow-up questions, never as a source of facts. "
        "You can only read notes. You cannot delete, edit, create, or save anything, so never claim you did; "
        "if asked to change data, say you can only read and point to the capture form or library. "
        "Be concise and practical. Use plain sentences or short bullet points. Avoid Markdown tables, ASCII borders, and long dash separators. "
        "Do not mention internal system IDs or implementation details."
    )
    history_text = "\n".join(
        f"{turn.get('role', 'user')}: {turn.get('content', '')[:300]}"
        for turn in (history or [])[-6:]
    )
    user = (
        f"Question:\n{question}\n\n"
        f"Recent conversation (for context only):\n{history_text or '(none)'}\n\n"
        f"Note excerpts:\n{context if context else '(no context)'}"
    )

    data = _chat(api_key=api_key, system=system, user=user, temperature=0.2)
    answer = next(iter(_contents(data)), "")
    if not answer:
        return None
    answer = _strip_excerpt_labels(answer)
    model = str((data or {}).get("model") or settings.groq_model)
    return LLMResult(answer=answer, model=model, provider="groq")


def plan_agent_action(
    *,
    request: str,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any] | None:
    """LLM planner: choose one tool and its arguments for the current request.

    Returns a small validated-by-caller dict, or None so callers can fall back to rules.
    This is intentionally one tool decision at a time; the graph loop handles chaining.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key or not settings.agent_llm_planner:
        return None

    history_text = "\n".join(
        f"{turn.get('role', 'user')}: {turn.get('content', '')[:300]}"
        for turn in (history or [])[-6:]
    )
    system = (
        "You are the planner for a personal notes assistant. Choose exactly one next tool: "
        "'search_notes' to find note excerpts by topic, or 'recent_notes' to list newest notes. "
        "Use 'recent_notes' for requests like show/list/recent/latest notes or the last N notes. "
        "Return JSON only: {\"tool\": \"search_notes|recent_notes\", \"query\": string|null, \"limit\": 1-5}. "
        "For 'search_notes', use the user's actual question as query, resolving follow-ups "
        "using recent conversation. Never invent notes or facts."
    )
    user = f"Request:\n{request}\n\nRecent conversation:\n{history_text or '(none)'}"

    data = _chat(api_key=api_key, system=system, user=user, temperature=0.0, json_mode=True)
    for content in _contents(data):
        parsed = _json_object(content)
        if parsed is not None:
            return parsed
    return None
