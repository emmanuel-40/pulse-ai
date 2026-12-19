from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Protocol


class Embedder(Protocol):
    model_name: str
    dimensions: int

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        return vector
    return [v / norm for v in vector]


@dataclass
class HashEmbedder:
    """Deterministic offline embedder (fallback).

    This is NOT semantic like a transformer model, but it keeps the pipeline usable
    when ML deps/models are unavailable. Useful for local dev/tests.
    """

    model_name: str = "hash-embedder-v1"
    dimensions: int = 384

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dimensions
            tokens = re.findall(r"[a-zA-Z0-9']+", text.lower())
            if not tokens:
                vectors.append(vec)
                continue
            for token in tokens:
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dimensions
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                weight = 1.0 + (digest[5] / 255.0)
                vec[idx] += sign * weight
            vectors.append(_normalize(vec))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vectors = self.embed_texts([text])
        return vectors[0] if vectors else [0.0] * self.dimensions


class SentenceTransformerEmbedder:
    """Local sentence-transformer embedder (lazy import to keep base API light)."""

    def __init__(self, model_name: str, dimensions: int) -> None:
        self.model_name = model_name
        self.dimensions = dimensions
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # type: ignore

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load()
        vectors = model.encode(
            texts,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result = [list(map(float, row)) for row in vectors]
        for row in result:
            if len(row) != self.dimensions:
                raise ValueError(
                    f"Embedding dimension mismatch: expected {self.dimensions}, got {len(row)}"
                )
        return result

    def embed_query(self, text: str) -> list[float]:
        vectors = self.embed_texts([text])
        return vectors[0] if vectors else [0.0] * self.dimensions


_EMBEDDER_CACHE: dict[tuple[str, int, bool], Embedder] = {}


def get_embedder(*, model_name: str | None = None, dimensions: int | None = None, prefer_local: bool = True) -> Embedder:
    """Return a process-wide embedder so model weights load once, not per request."""
    from app.core.config import settings

    model_name = model_name or settings.embedding_model
    dimensions = dimensions or settings.embedding_dimensions
    key = (model_name, dimensions, prefer_local)
    cached = _EMBEDDER_CACHE.get(key)
    if cached is not None:
        return cached

    embedder: Embedder
    if prefer_local:
        try:
            embedder = SentenceTransformerEmbedder(model_name=model_name, dimensions=dimensions)
        except Exception:
            embedder = HashEmbedder(dimensions=dimensions)
    else:
        embedder = HashEmbedder(dimensions=dimensions)

    _EMBEDDER_CACHE[key] = embedder
    return embedder
