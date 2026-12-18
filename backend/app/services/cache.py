from __future__ import annotations

import json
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
        self._counters: dict[str, int] = {}
        self._lock = __import__("threading").Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at < __import__("time").monotonic():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._data[key] = (value, __import__("time").monotonic() + ttl)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def incr(self, key: str) -> int:
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + 1
            return self._counters[key]


class RedisCache:
    def __init__(self, client: redis.Redis) -> None:
        self.client = client

    def get(self, key: str) -> str | None:
        return self.client.get(key)

    def set(self, key: str, value: str, ttl: int) -> None:
        self.client.setex(key, ttl, value)

    def delete(self, key: str) -> None:
        self.client.delete(key)

    def incr(self, key: str) -> int:
        return int(self.client.incr(key))


_cache: Cache | None = None


def get_cache() -> Cache:
    global _cache
    if _cache is not None:
        return _cache

    try:
        client = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=0.2,
            socket_timeout=0.2,
        )
        client.ping()
        _cache = RedisCache(client)
    except Exception:
        _cache = InMemoryCache()

    return _cache


def _owner_part(owner_id: UUID | None) -> str:
    return str(owner_id) if owner_id else "anon"


def list_cache_key(owner_id: UUID, version: int, limit: int, offset: int) -> str:
    return f"notes:list:{_owner_part(owner_id)}:v{version}:limit={limit}:offset={offset}"


def item_cache_key(owner_id: UUID, note_id: UUID) -> str:
    return f"notes:item:{_owner_part(owner_id)}:{note_id}"


def get_list_version(cache: Cache, owner_id: UUID) -> int:
    raw = cache.get(f"{LIST_VERSION_KEY}:{owner_id}")
    if raw is None:
        return 1
    try:
        return int(raw)
    except ValueError:
        return 1


def bump_list_version(cache: Cache, owner_id: UUID) -> int:
    # incr is atomic in Redis; InMemoryCache is process-local (fine for dev/tests).
    try:
        return int(cache.incr(f"{LIST_VERSION_KEY}:{owner_id}"))
    except Exception:
        current = get_list_version(cache, owner_id)
        new_value = current + 1
        cache.set(f"{LIST_VERSION_KEY}:{owner_id}", str(new_value), LIST_TTL_SECONDS)
        return new_value


def dumps(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


def loads(raw: str) -> object:
    return json.loads(raw)


def safe_get(cache: Cache | None, key: str) -> str | None:
    if cache is None:
        return None
    try:
        return cache.get(key)
    except Exception:
        return None


def safe_set(cache: Cache | None, key: str, value: str, ttl: int) -> None:
    if cache is None:
        return
    try:
        cache.set(key, value, ttl)
    except Exception:
        return


def safe_delete(cache: Cache | None, key: str) -> None:
    if cache is None:
        return
    try:
        cache.delete(key)
    except Exception:
        return


def safe_invalidate(cache: Cache | None, *, note_id: UUID | None = None, owner_id: UUID | None = None) -> None:
    if cache is None:
        return
    try:
        if owner_id is not None:
            bump_list_version(cache, owner_id)
        if note_id is not None and owner_id is not None:
            safe_delete(cache, item_cache_key(owner_id, note_id))
    except Exception:
        return
