from __future__ import annotations

import re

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
        snippet = " ".join(words[:40])
        return snippet if len(words) <= 40 else f"{snippet}..."

    summary = " ".join(sentences[:2])
    words = summary.split()
    if len(words) > 45:
        return " ".join(words[:45]) + "..."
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


def analyze_text(request: AnalyzeRequest) -> AnalyzeResponse:
    content = request.content.strip()

    summary = None
    summary_model = "rules-sum"
    wc = len(content.split())

    # Long notes: extractive is currently more reliable than the small fine-tuned
    # summarizer (see ml/artifacts/evaluation.json: ROUGE-L 0.31 vs 0.41 baseline).
    # Short notes: prefer the fine-tuned summarizer (Track B) when available.
    if wc > 120:
        summary = build_summary(content)
        summary_model = "extractive-sum"
    else:
        summary = summarize_with_finetuned(content)
        if summary:
            summary_model = "ft-sum:t5-small"

    # Optional HF pretrained summarizer fallback/engine path.
    if not summary and settings.analyzer_engine.lower() == "hf":
        summary = summarize_with_hf(content)
        if summary:
            summary_model = f"hf-sum:{settings.hf_summarization_model}"

    if not summary:
        summary = build_summary(content)
        if summary_model == "rules-sum":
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
