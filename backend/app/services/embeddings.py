from __future__ import annotations

import hashlib
import math
import re
import threading
from dataclasses import dataclass
from typing import Protocol

import httpx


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
        self._load_lock = threading.Lock()

    def _load(self):
        """Load the model once; a second copy would double the memory use.

        Double-checked locking: the first thread through builds it, everyone
        else waits on the lock and then re-checks.
        """
        if self._model is None:
            with self._load_lock:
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


class RemoteEmbedder:
    """Call the model-service `/embed` endpoint; fall back to hashes if it is down."""

    model_name: str
    dimensions: int

    def __init__(self, *, base_url: str, model_name: str, dimensions: int) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.dimensions = dimensions
        self._fallback = HashEmbedder(dimensions=dimensions)

    def _post(self, texts: list[str]) -> list[list[float]]:
        try:
            with httpx.Client(timeout=20.0) as client:
                response = client.post(
                    f"{self.base_url}/embed",
                    json={"texts": texts, "model": self.model_name},
                )
                response.raise_for_status()
                data = response.json()
            vectors = [[float(value) for value in row] for row in data["vectors"]]
            if len(vectors) != len(texts) or any(len(row) != self.dimensions for row in vectors):
                raise ValueError("invalid embedding response")
            return vectors
        except Exception:  # noqa: BLE001 - model-service is optional; RAG must keep working
            return self._fallback.embed_texts(texts)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._post(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._post([text])[0]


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
            import sentence_transformers  # noqa: F401

            embedder = SentenceTransformerEmbedder(model_name=model_name, dimensions=dimensions)
            embedder._load()  # fail fast here, not on the first request
        except Exception:  # noqa: BLE001 - try service, then hashes
            base_url = (settings.model_service_url or "").strip()
            if base_url:
                embedder = RemoteEmbedder(
                    base_url=base_url,
                    model_name=model_name,
                    dimensions=dimensions,
                )
            else:
                embedder = HashEmbedder(dimensions=dimensions)
    else:
        embedder = HashEmbedder(dimensions=dimensions)

    _EMBEDDER_CACHE[key] = embedder
    return embedder
