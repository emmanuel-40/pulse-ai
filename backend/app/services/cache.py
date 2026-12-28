from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Protocol
from uuid import UUID

import redis

from app.core.config import settings

LIST_VERSION_KEY = "notes:list:version"
LIST_TTL_SECONDS = 60
ITEM_TTL_SECONDS = 120


class Cache(Protocol):
    def ping(self) -> bool: ...

    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str, ttl: int) -> None: ...

    def delete(self, key: str) -> None: ...

    def incr(self, key: str) -> int: ...

    def incr_with_ttl(self, key: str, ttl: int) -> int: ...

    def consume(self, key: str, limit: int, ttl: int) -> tuple[bool, int]: ...

    def decr(self, key: str) -> int: ...


class InMemoryCache:
    """Small cache used by tests and as a safe fallback."""

    def ping(self) -> bool:
        return True

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float | None]] = {}
        self._lock = __import__("threading").Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at is not None and expires_at < __import__("time").monotonic():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            expires_at = __import__("time").monotonic() + ttl if ttl and ttl > 0 else None
            self._data[key] = (value, expires_at)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def incr(self, key: str) -> int:
        with self._lock:
            # Treat missing as version 1 (default used by readers) so first bump returns 2.
            current = 1
            entry = self._data.get(key)
            if entry is not None:
                value, expires_at = entry
                if expires_at is None or expires_at >= __import__("time").monotonic():
                    try:
                        current = int(value)
                    except Exception:
                        current = 1
                else:
                    self._data.pop(key, None)
            new_value = current + 1
            self._data[key] = (str(new_value), None)
            return new_value

    def incr_with_ttl(self, key: str, ttl: int) -> int:
        """Atomic increment that keeps the TTL from the first hit (fixed window)."""
        with self._lock:
            now = __import__("time").monotonic()
            entry = self._data.get(key)
            if entry is None or (entry[1] is not None and entry[1] < now):
                self._data[key] = ("1", now + ttl if ttl > 0 else None)
                return 1
            value, expires_at = entry
            try:
                new_value = int(value) + 1
            except (TypeError, ValueError):
                new_value = 1
            self._data[key] = (str(new_value), expires_at)
            return new_value

    def consume(self, key: str, limit: int, ttl: int) -> tuple[bool, int]:
        """Atomically reserve one slot if under limit. Prevents overage under concurrency."""
        with self._lock:
            now = __import__("time").monotonic()
            entry = self._data.get(key)
            if entry is None or (entry[1] is not None and entry[1] < now):
                if limit <= 0:
                    return True, 0
                self._data[key] = ("1", now + ttl if ttl > 0 else None)
                return True, 1
            value, expires_at = entry
            try:
                current = int(value)
            except (TypeError, ValueError):
                current = 0
            if current >= limit:
                self._data[key] = (str(current), expires_at)
                return False, current
            new_value = current + 1
            self._data[key] = (str(new_value), expires_at)
            return True, new_value

    def decr(self, key: str) -> int:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return 0
            value, expires_at = entry
            try:
                current = int(value)
            except (TypeError, ValueError):
                current = 0
            new_value = max(0, current - 1)
            self._data[key] = (str(new_value), expires_at)
            return new_value


class RedisCache:
    def __init__(self, client: redis.Redis) -> None:
        self.client = client

    def ping(self) -> bool:
        return bool(self.client.ping())

    def get(self, key: str) -> str | None:
        return self.client.get(key)

    def set(self, key: str, value: str, ttl: int) -> None:
        self.client.setex(key, ttl, value)

    def delete(self, key: str) -> None:
        self.client.delete(key)

    def incr(self, key: str) -> int:
        # Make first bump return 2 when key missing (readers default to 1).
        val = self.client.incr(key)
        if int(val) == 1:
            val = self.client.incr(key)
        return int(val)

    def incr_with_ttl(self, key: str, ttl: int) -> int:
        """Atomic increment with a TTL set only on the first hit (fixed window)."""
        pipe = self.client.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, ttl, nx=True)
        count, _ = pipe.execute()
        return int(count)

    def consume(self, key: str, limit: int, ttl: int) -> tuple[bool, int]:
        """Atomically reserve one slot if under limit (Redis Lua)."""
        script = """
        local current = redis.call('GET', KEYS[1])
        if not current then
          redis.call('SET', KEYS[1], 1, 'EX', ARGV[2])
          return {1, 1}
        end
        current = tonumber(current)
        local limit = tonumber(ARGV[1])
        if current >= limit then
          return {0, current}
        end
        local nextv = redis.call('INCR', KEYS[1])
        local ttl = redis.call('TTL', KEYS[1])
        if ttl < 0 then redis.call('EXPIRE', KEYS[1], ARGV[2]) end
        return {1, nextv}
        """
        allowed, count = self.client.eval(script, 1, key, int(limit), int(ttl))
        return bool(int(allowed)), int(count)

    def decr(self, key: str) -> int:
        val = self.client.decr(key)
        if int(val) < 0:
            self.client.set(key, 0, keepttl=True)
            return 0
        return int(val)


_cache: Cache | None = None
_cache_is_fallback = False
_cache_probed_at = 0.0
# How long to stay on the in-process fallback before probing Redis again.
_FALLBACK_RETRY_SECONDS = 30.0


def get_cache() -> Cache:
    """Return the shared cache, re-probing Redis after an outage.

    A Redis outage that ends must not leave this process on a private cache for
    its whole lifetime: invalidations and quota counters would otherwise stop
    propagating to the rest of the deployment for as long as it runs.
    """
    global _cache, _cache_is_fallback, _cache_probed_at

    now = time.monotonic()
    if _cache is not None and not (
        _cache_is_fallback and now - _cache_probed_at >= _FALLBACK_RETRY_SECONDS
    ):
        return _cache

    _cache_probed_at = now
    try:
        # 2s tolerates hosted Redis (Upstash over TLS) while still failing fast
        # when Redis is simply absent in local dev.
        client = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
        )
        client.ping()
        _cache = RedisCache(client)
        _cache_is_fallback = False
    except Exception:
        # Keep the existing fallback instance (its counters stay valid) instead
        # of starting over on every retry.
        if _cache is None or not _cache_is_fallback:
            _cache = InMemoryCache()
        _cache_is_fallback = True

    return _cache


def _owner_part(owner_id: UUID | None) -> str:
    return str(owner_id) if owner_id else "anon"


def list_cache_key(owner_id: UUID, version: int, limit: int, offset: int) -> str:
    return f"notes:list:{_owner_part(owner_id)}:v{version}:limit={limit}:offset={offset}"


def item_cache_key(owner_id: UUID, note_id: UUID, version: int) -> str:
    """Item entries carry the owner's list version at the time of the read.

    Every note mutation bumps that version, so a response assembled from a
    pre-mutation read and written *after* the invalidation lands under an old
    version that no future reader will ask for again.
    """
    return f"notes:item:{_owner_part(owner_id)}:{note_id}:v{version}"


def get_list_version(cache: Cache, owner_id: UUID) -> int:
    raw = safe_get(cache, f"{LIST_VERSION_KEY}:{owner_id}")
    if raw is None:
        return 1
    try:
        return int(raw)
    except Exception:
        return 1


def bump_list_version(cache: Cache, owner_id: UUID) -> int:
    """Invalidate every cached list (and item) entry for one owner.

    When Redis is unreachable there is no atomic increment to fall back on, so
    the version is derived from the clock instead of a read-modify-write:
    two concurrent bumps would otherwise compute the same value and one
    invalidation would be lost.
    """
    key = f"{LIST_VERSION_KEY}:{owner_id}"
    try:
        return int(cache.incr(key))
    except Exception:
        # No atomic increment available (Redis unreachable).
        new_value = int(datetime.now(timezone.utc).timestamp() * 1000)
        safe_set(cache, key, str(new_value), 60 * 60 * 24 * 7)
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
    """Drop every cached entry a note change could make stale.

    The version readers are using is captured *before* the bump: the bump
    orphans every entry written under the old version (including item entries
    written by a request that read the DB before this change), and the delete
    reclaims this note's entry without waiting for the TTL.
    """
    if cache is None:
        return
    if owner_id is not None:
        stale_version = get_list_version(cache, owner_id)
        bump_list_version(cache, owner_id)
        if note_id is not None:
            safe_delete(cache, item_cache_key(owner_id, note_id, stale_version))
