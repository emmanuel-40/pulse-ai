from __future__ import annotations

import os
import re
from pathlib import Path

from category_model import predict_category
from config import settings
from hf_nlp import summarize_with_finetuned, summarize_with_hf
from schemas import AnalyzeRequest, AnalyzeResponse

STOP_WORDS = {
    "about", "after", "again", "also", "and", "are", "because", "been", "before",
    "being", "between", "could", "did", "does", "doing", "from", "had", "has",
    "have", "into", "its", "just", "more", "most", "much", "not", "now", "only",
    "other", "our", "out", "over", "really", "same", "should", "some", "such",
    "than", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "those", "through", "too", "under", "very", "was", "were", "what",
    "when", "where", "which", "while", "who", "will", "with", "your", "you",
}

ACTION_MARKERS = (
    "action:",
    "todo:",
    "to do:",
    "follow up",
    "need to",
    "needs to",
    "should",
    "must",
    "please",
    "will ",
    "let's ",
)

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("meeting", ("meeting", "agenda", "minutes", "standup", "sync", "call", "transcript")),
    ("support", ("bug", "error", "issue", "customer", "support", "broken", "fix")),
    ("planning", ("plan", "roadmap", "deadline", "launch", "milestone", "goal", "ship")),
    ("personal", ("remind", "buy", "appointment", "personal", "family")),
]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [part.strip(" -\t") for part in parts if part.strip(" -\t")]


def build_summary(content: str) -> str:
    sentences = _sentences(content)
    if not sentences:
        words = content.split()
        if not words:
            return "Empty note"
        snippet = " ".join(words[:80])
        return snippet if len(words) <= 80 else f"{snippet}..."

    # Prefer real content sentences over short headings/titles.
    meaningful = [
        s for s in sentences
        if len(s.split()) >= 8 and not (s.isupper() and len(s.split()) <= 8)
    ]
    picked = meaningful[:3] if meaningful else sentences[:3]
    summary = " ".join(picked)
    words = summary.split()
    if len(words) > 90:
        return " ".join(words[:90]) + "..."
    return summary


def extract_action_items(content: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()

    for raw in _sentences(content):
        line = raw.strip()
        lowered = line.lower()
        is_bullet = bool(re.match(r"^[-*]\s+", line)) or bool(re.match(r"^\d+[.)]\s+", line))
        cleaned = re.sub(r"^[-*\d.)\s]+", "", line).strip()
        if not cleaned:
            continue

        looks_like_action = is_bullet or any(marker in lowered for marker in ACTION_MARKERS)
        if not looks_like_action:
            continue

        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        items.append(cleaned[:180])
        if len(items) == 5:
            break

    return items


def extract_keywords(content: str) -> list[str]:
    """Pick a small set of useful keywords (frequency-based, not every unique word)."""
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9'-]{2,}", content.lower())
    counts: dict[str, int] = {}
    for token in tokens:
        if token in STOP_WORDS or token.isdigit():
            continue
        counts[token] = counts.get(token, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    return [word for word, _ in ranked[:8]]


def detect_category(content: str) -> str:
    lowered = content.lower()
    for category, markers in CATEGORY_RULES:
        if any(marker in lowered for marker in markers):
            return category
    return "general"


def _load_env_file(path: Path) -> None:
    import os
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def summarize_with_groq(content: str) -> str | None:
    import os
    import httpx
    # allow model-service to reuse backend env locally
    _load_env_file(Path(__file__).resolve().parents[1] / "backend" / ".env")
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant").strip()
    if not api_key or len(content.split()) < 20:
        return None
    prompt = (
        "Summarize the note in 2-4 clear sentences. "
        "Keep only the main point and key details. Do not repeat the text verbatim. "
        "Use plain ASCII punctuation.\n\n"
        f"Note:\n{content[:6000]}"
    )
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You write concise, factual summaries in plain ASCII text."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.2,
                    "max_tokens": 220,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        if text:
            text = (
                text.replace("\u2019", "'").replace("\u2018", "'")
                .replace("\u201c", '"').replace("\u201d", '"')
                .replace("\u2013", "-").replace("\u2014", "-")
                .replace("\u00a0", " ")
            )
            text = re.sub(r"[^\x09\x0A\x0D\x20-\x7E]", "", text)
            text = re.sub(r"\s+", " ", text).strip()
        return text or None
    except Exception:
        return None


def analyze_text(request: AnalyzeRequest) -> AnalyzeResponse:
    content = request.content.strip()

    summary = None
    summary_model = "rules-sum"
    is_production = os.getenv("APP_ENV", "development").lower() == "production"

    def _try_groq() -> bool:
        nonlocal summary, summary_model
        if summary:
            return True
        summary = summarize_with_groq(content)
        if summary:
            summary_model = "groq-sum"
            return True
        return False

    def _try_finetuned() -> bool:
        nonlocal summary, summary_model
        if summary:
            return True
        summary = summarize_with_finetuned(content)
        if summary:
            summary_model = "ft-sum:t5-small"
            return True
        return False

    def _try_hf() -> bool:
        nonlocal summary, summary_model
        if summary:
            return True
        summary = summarize_with_hf(content)
        if summary:
            summary_model = f"hf-sum:{settings.hf_summarization_model}"
            return True
        return False

    if is_production:
        # Production: Groq is the only summarizer. There is no finetuned/HF
        # or extractive fallback in production.
        _try_groq()
    else:
        # Local/dev: prefer our fine-tuned summarizer first, then Groq.
        _try_finetuned() or _try_hf() or _try_groq()

    if not summary:
        if is_production:
            # No extractive fallback in production: fail loudly instead of
            # inventing a rule-based summary.
            raise RuntimeError("No summarizer available for this note")
        # Local/dev only: deterministic rules for short notes.
        summary = build_summary(content)
        summary_model = "extractive-sum"

    predicted_category, category_model = predict_category(content)
    category = predicted_category or detect_category(content)
    category_model = category_model or "rules-category"

    return AnalyzeResponse(
        summary=summary,
        action_items=extract_action_items(content),
        keywords=extract_keywords(content),
        category=category,
        model_version=f"{summary_model}|{category_model}",
    )
