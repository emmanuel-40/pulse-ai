from __future__ import annotations

import threading
import time
from typing import Protocol
from uuid import UUID

import redis

from app.core.config import settings

LIST_VERSION_KEY = "notes:list:version"
LIST_TTL_SECONDS = 60
ITEM_TTL_SECONDS = 120


class Cache(Protocol):
    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str, ttl: int) -> None: ...

    def delete(self, key: str) -> None: ...

    def incr(self, key: str) -> int: ...


class InMemoryCache:
    """Small cache used by tests and as a safe fallback."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at < time.monotonic():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._data[key] = (value, time.monotonic() + ttl)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def incr(self, key: str) -> int:
        with self._lock:
            entry = self._data.get(key)
            current = int(entry[0]) if entry else 0
            updated = current + 1
            self._data[key] = (str(updated), float("inf"))
            return updated


class RedisCache:
    """Redis-backed cache with short timeouts and graceful degradation."""

    def __init__(self, url: str) -> None:
        self.client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry_on_timeout=True,
            health_check_interval=30,
        )

    def get(self, key: str) -> str | None:
        try:
            return self.client.get(key)
        except redis.RedisError:
            return None

    def set(self, key: str, value: str, ttl: int) -> None:
        try:
            self.client.setex(key, ttl, value)
        except redis.RedisError:
            return

    def delete(self, key: str) -> None:
        try:
            self.client.delete(key)
        except redis.RedisError:
            return

    def incr(self, key: str) -> int:
        try:
            return int(self.client.incr(key))
        except (redis.RedisError, ValueError):
            return 1


_cache: Cache = RedisCache(settings.redis_url)


def get_cache() -> Cache:
    return _cache


def current_list_version(cache: Cache) -> str:
    try:
        value = cache.get(LIST_VERSION_KEY)
    except Exception:  # noqa: BLE001 - cache failures must not break the API
        return "0"
    return value if value else "0"


def list_cache_key(cache: Cache, limit: int, offset: int) -> str:
    return f"notes:list:{current_list_version(cache)}:{limit}:{offset}"


def item_cache_key(note_id: UUID) -> str:
    return f"notes:item:{note_id}"


def invalidate_notes(cache: Cache, note_id: UUID | None = None) -> None:
    cache.incr(LIST_VERSION_KEY)
    if note_id is not None:
        cache.delete(item_cache_key(note_id))


def safe_get(cache: Cache, key: str) -> str | None:
    try:
        return cache.get(key)
    except Exception:  # noqa: BLE001 - cache failures must not break the API
        return None


def safe_set(cache: Cache, key: str, value: str, ttl: int) -> None:
    try:
        cache.set(key, value, ttl)
    except Exception:  # noqa: BLE001 - cache failures must not break the API
        return


def safe_invalidate(cache: Cache, note_id: UUID | None = None) -> None:
    try:
        invalidate_notes(cache, note_id)
    except Exception:  # noqa: BLE001 - cache failures must not break the API
        return
