from __future__ import annotations

from pathlib import Path
from typing import Any

from config import settings

ROOT = Path(__file__).resolve().parents[1]


def _resolve_model_path(path_str: str) -> Path:
    path = Path(path_str)
    if not path.is_absolute():
        path = (Path(__file__).resolve().parent / path).resolve()
    return path


_finetuned_summarizer_cache: tuple[Any, Any] | None = None
_finetuned_summarizer_checked = False
_hf_summarizer_cache: tuple[Any, Any] | None = None
_hf_summarizer_failed = False


def get_finetuned_summarizer() -> tuple[Any, Any] | None:
    """Load local fine-tuned seq2seq summarizer (Track B artifact) when available."""
    global _finetuned_summarizer_cache, _finetuned_summarizer_checked
    if _finetuned_summarizer_cache is not None:
        return _finetuned_summarizer_cache
    if _finetuned_summarizer_checked:
        return None
    _finetuned_summarizer_checked = True
    if not settings.use_finetuned_summarizer:
        return None
    model_path = _resolve_model_path(settings.finetuned_summarizer_path)
    if not model_path.exists():
        return None
    try:
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer  # type: ignore

        tokenizer = AutoTokenizer.from_pretrained(str(model_path))
        model = AutoModelForSeq2SeqLM.from_pretrained(str(model_path))
        _finetuned_summarizer_cache = (tokenizer, model)
        return _finetuned_summarizer_cache
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None


def get_hf_summarizer() -> tuple[Any, Any] | None:
    """Lazy-load pretrained HF seq2seq summarizer. Returns None when unavailable."""
    global _hf_summarizer_cache, _hf_summarizer_failed
    if _hf_summarizer_cache is not None:
        return _hf_summarizer_cache
    if _hf_summarizer_failed:
        return None
    try:
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer  # type: ignore

        model_name = settings.hf_summarization_model
        tokenizer = AutoTokenizer.from_pretrained(model_name)
        model = AutoModelForSeq2SeqLM.from_pretrained(model_name)
        _hf_summarizer_cache = (tokenizer, model)
        return _hf_summarizer_cache
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        _hf_summarizer_failed = True
        return None


def _clean_text(text: str) -> str:
    return " ".join(text.split()).strip()


def _chunk_words(text: str, max_words: int = 220, overlap: int = 30) -> list[str]:
    words = text.split()
    if len(words) <= max_words:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + max_words)
        chunk = " ".join(words[start:end]).strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(words):
            break
        start = max(end - overlap, start + 1)
    return chunks or [text]


def _generate_summary(tokenizer: Any, model: Any, cleaned: str, *, max_new_tokens: int, min_length: int) -> str | None:
    model_name = str(getattr(getattr(model, "config", None), "_name_or_path", "") or settings.hf_summarization_model).lower()
    input_text = f"summarize note clearly and factually: {cleaned}" if "t5" in model_name or "flan" in model_name else cleaned
    max_input = 512 if "t5" in model_name or "flan" in model_name else 1024
    inp = tokenizer(
        input_text,
        return_tensors="pt",
        truncation=True,
        max_length=max_input,
    )
    out = model.generate(
        **inp,
        max_new_tokens=max_new_tokens,
        min_length=min(min_length, max_new_tokens - 5),
        do_sample=False,
        num_beams=2,
        no_repeat_ngram_size=3,
        length_penalty=1.0,
        early_stopping=True,
    )
    summary = tokenizer.decode(out[0], skip_special_tokens=True).strip()
    return summary or None


def summarize_with_finetuned(text: str) -> str | None:
    loaded = get_finetuned_summarizer()
    if loaded is None:
        return None
    tokenizer, model = loaded
    cleaned = _clean_text(text)
    if not cleaned:
        return None
    cleaned = cleaned[: settings.hf_max_input_chars]
    # Short notes do not benefit from seq2seq generation; the extractive/Groq fallback
    # is faster and usually more faithful for them.
    if len(cleaned.split()) < 60:
        return None
    try:
        chunks = _chunk_words(cleaned, max_words=220, overlap=30)
        partials: list[str] = []
        for chunk in chunks[:4]:  # cap work for very long notes
            part = _generate_summary(tokenizer, model, chunk, max_new_tokens=min(max(settings.hf_max_length, 120), 160), min_length=max(20, min(settings.hf_min_length, 35)))
            if part:
                partials.append(part)
        if not partials:
            return None
        if len(partials) == 1:
            return partials[0]
        combined = " ".join(partials)
        final = _generate_summary(tokenizer, model, combined, max_new_tokens=140, min_length=30)
        return final or " ".join(partials)
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None


def summarize_with_hf(text: str) -> str | None:
    loaded = get_hf_summarizer()
    if loaded is None:
        return None
    tokenizer, model = loaded

    cleaned = _clean_text(text)
    if not cleaned:
        return None

    # HF models have token limits; keep input bounded.
    cleaned = cleaned[: settings.hf_max_input_chars]
    word_count = len(cleaned.split())
    if word_count < 60:
        return None

    max_new_tokens = min(max(settings.hf_max_length, 120), 180)
    min_length = min(max(settings.hf_min_length, 30), max_new_tokens - 10)

    try:
        chunks = _chunk_words(cleaned, max_words=300, overlap=40)
        partials: list[str] = []
        for chunk in chunks[:4]:
            part = _generate_summary(tokenizer, model, chunk, max_new_tokens=max_new_tokens, min_length=min_length)
            if part:
                partials.append(part)
        if not partials:
            return None
        if len(partials) == 1:
            return partials[0]
        combined = " ".join(partials)
        final = _generate_summary(tokenizer, model, combined, max_new_tokens=max_new_tokens, min_length=30)
        return final or " ".join(partials)
    except Exception:  # noqa: BLE001 - optional HF path; callers use fallbacks
        return None
