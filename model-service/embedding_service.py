from __future__ import annotations

from functools import lru_cache
from typing import Any

from config import settings
from schemas import EmbedResponse


@lru_cache(maxsize=2)
def _get_model(model_name: str) -> Any:
    from sentence_transformers import SentenceTransformer  # type: ignore

    return SentenceTransformer(model_name)


def embed_texts(texts: list[str], model_name: str | None = None) -> EmbedResponse:
    """Embed texts with a local sentence-transformer.

    The model is loaded once per process. Callers fall back to hashes when this
    service is unavailable, so an embedding failure never blocks the API.
    """
    name = model_name or settings.embedding_model
    model = _get_model(name)
    vectors = model.encode(
        texts,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    rows = [[float(value) for value in row] for row in vectors]
    for row in rows:
        if len(row) != settings.embedding_dimensions:
            raise ValueError(
                f"Embedding dimension mismatch: expected {settings.embedding_dimensions}, got {len(row)}"
            )
    return EmbedResponse(
        vectors=rows,
        model=name,
        dimensions=settings.embedding_dimensions,
    )
