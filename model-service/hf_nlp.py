from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from config import settings

ROOT = Path(__file__).resolve().parents[1]


def _resolve_model_path(path_str: str) -> Path:
    path = Path(path_str)
    if not path.is_absolute():
        path = (Path(__file__).resolve().parent / path).resolve()
    return path


@lru_cache(maxsize=1)
def get_finetuned_summarizer() -> tuple[Any, Any] | None:
    """Load local fine-tuned seq2seq summarizer (Track B artifact) when available."""
    if not settings.use_finetuned_summarizer:
        return None
    model_path = _resolve_model_path(settings.finetuned_summarizer_path)
    if not model_path.exists():
        return None
    try:
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer  # type: ignore

        tokenizer = AutoTokenizer.from_pretrained(str(model_path))
        model = AutoModelForSeq2SeqLM.from_pretrained(str(model_path))
        return tokenizer, model
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None


@lru_cache(maxsize=1)
def get_hf_summarizer() -> Any:
    """Lazy-load HF summarization pipeline. Returns None when unavailable."""
    if settings.analyzer_engine.lower() != "hf":
        return None
    try:
        from transformers import pipeline  # type: ignore

        return pipeline(
            "summarization",
            model=settings.hf_summarization_model,
            tokenizer=settings.hf_summarization_model,
        )
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None


def _clean_text(text: str) -> str:
    return " ".join(text.split()).strip()


def summarize_with_finetuned(text: str) -> str | None:
    loaded = get_finetuned_summarizer()
    if loaded is None:
        return None
    tokenizer, model = loaded
    cleaned = _clean_text(text)
    if not cleaned:
        return None
    cleaned = cleaned[: settings.hf_max_input_chars]
    # Short notes do not benefit from seq2seq generation; the extractive fallback
    # is both faster and more faithful for them.
    if len(cleaned.split()) < 25:
        return None
    try:
        inp = tokenizer(
            "summarize: " + cleaned,
            return_tensors="pt",
            truncation=True,
            max_length=256,
        )
        out = model.generate(
            **inp,
            max_new_tokens=min(settings.hf_max_length, 64),
            min_length=max(5, min(settings.hf_min_length, 20)),
            do_sample=False,
            num_beams=2,
        )
        summary = tokenizer.decode(out[0], skip_special_tokens=True).strip()
        return summary or None
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None


def summarize_with_hf(text: str) -> str | None:
    summarizer = get_hf_summarizer()
    if summarizer is None:
        return None

    cleaned = _clean_text(text)
    if not cleaned:
        return None

    # HF models have token limits; keep input bounded.
    cleaned = cleaned[: settings.hf_max_input_chars]
    word_count = len(cleaned.split())
    if word_count < 25:
        return None

    max_length = min(settings.hf_max_length, max(30, word_count // 2))
    min_length = min(settings.hf_min_length, max(10, max_length - 10))
    if min_length >= max_length:
        min_length = max(5, max_length - 5)

    try:
        result = summarizer(
            cleaned,
            min_length=min_length,
            max_length=max_length,
            do_sample=False,
            truncation=True,
        )
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None

    if not result:
        return None
    summary = str(result[0].get("summary_text", "")).strip()
    return summary or None
