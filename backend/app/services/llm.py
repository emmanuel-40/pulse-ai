from __future__ import annotations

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


def generate_grounded_answer(*, question: str, context_blocks: list[str]) -> LLMResult | None:
    """Generate an answer using Groq when configured.

    Returns None when LLM is unavailable/misconfigured so caller can fall back safely.
    """
    api_key = (settings.groq_api_key or "").strip()
    if not api_key:
        return None

    context = "\n\n".join(
        f"[Excerpt {i+1} from a saved note]\n{block}" for i, block in enumerate(context_blocks)
    )
    system = (
        "You are PulseAI, a helpful assistant. Answer ONLY using the provided note context. "
        "The context is excerpts from the user's saved notes; multiple excerpts may come from the same note. "
        "Do not confuse excerpts with separate notes, and do not guess how many notes exist unless the context makes it clear. "
        "If the context is insufficient, say you don't have enough information in the notes. "
        "Be concise and practical. Use plain sentences or short bullet points; avoid Markdown tables and ASCII borders. "
        "Do not mention internal system IDs or implementation details."
    )
    user = f"Question:\n{question}\n\nNote excerpts:\n{context if context else '(no context)'}"

    def request() -> dict[str, Any]:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": settings.groq_model,
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=12.0,
        )
        response.raise_for_status()
        return response.json()

    try:
        data = retry_call(
            request,
            attempts=2,
            base_delay=0.25,
            max_delay=1.0,
            should_retry=is_transient_http_error,
        )
    except Exception:  # noqa: BLE001 - LLM is optional; RAG should still respond
        return None

    try:
        choices = data.get("choices") or []
        message = choices[0].get("message") or {}
        answer = str(message.get("content") or "").strip()
        model = str(data.get("model") or settings.groq_model)
    except Exception:  # noqa: BLE001 - malformed provider response
        return None

    if not answer:
        return None
    return LLMResult(answer=answer, model=model, provider="groq")
