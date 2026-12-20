from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "ml" / "artifacts" / "category_baseline" / "model.joblib"
TRANSFORMER_DIR = ROOT / "ml" / "artifacts" / "category_transformer" / "model"


@lru_cache(maxsize=1)
def get_baseline_model() -> Any:
    if not BASELINE_PATH.exists():
        return None
    try:
        import joblib

        return joblib.load(BASELINE_PATH)
    except Exception:  # noqa: BLE001 - optional baseline artifact
        return None


@lru_cache(maxsize=1)
def get_transformer_classifier() -> Any:
    if not TRANSFORMER_DIR.exists():
        return None
    try:
        from transformers import pipeline  # type: ignore

        return pipeline("text-classification", model=str(TRANSFORMER_DIR), tokenizer=str(TRANSFORMER_DIR))
    except Exception:  # noqa: BLE001 - optional transformer artifact
        return None


def predict_category(text: str) -> tuple[str | None, str | None]:
    """Return (category, model_version) or (None, None) when no trained model is available."""
    cleaned = " ".join(text.split()).strip()
    if not cleaned:
        return None, None

    # Prefer fine-tuned transformer when available (better learned context), else baseline.
    transformer = get_transformer_classifier()
    if transformer is not None:
        try:
            result = transformer(cleaned[:512], truncation=True)[0]
            label = str(result.get("label", "")).strip().lower()
            if label:
                return label, f"ft-transformer:{TRANSFORMER_DIR.name}"
        except Exception:
            logger.warning("Transformer category prediction failed", exc_info=True)

    baseline = get_baseline_model()
    if baseline is not None:
        try:
            label = str(baseline.predict([cleaned])[0]).strip().lower()
            if label:
                return label, "sklearn-baseline:tfidf-logreg"
        except Exception:
            logger.warning("Transformer category prediction failed", exc_info=True)

    return None, None
