from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from app.services.cache import InMemoryCache

logger = logging.getLogger(__name__)

# Used when the shared cache is unreachable (see _incr).
_local_backstop = InMemoryCache()
_warned_backstop = False


class DailyLimitExceeded(Exception):
    def __init__(self, action: str, limit: int, *, scope: str = "user") -> None:
        self.action = action
        self.limit = limit
        self.scope = scope
        if scope == "global":
            message = f"PulseAI demo daily limit for {action} has been reached. Please try again tomorrow."
        else:
            message = f"You reached your daily {action} limit ({limit}/day). Please try again tomorrow."
        super().__init__(message)


def _seconds_until_utc_midnight() -> int:
    # Simple 24-hour rolling window. Good enough for demo protection.
    return 60 * 60 * 24


def _day() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _usage_key(*, action: str, user_id: UUID | None = None, identity: str | None = None, scope: str = "user") -> str:
    if scope == "global":
        return f"usage:global:{action}:{_day()}"
    if user_id is not None:
        return f"usage:user:{user_id}:{action}:{_day()}"
    assert identity
    return f"usage:identity:{identity}:{action}:{_day()}"


def _incr(cache, key: str) -> int:
    """Increment a usage counter, falling back to an in-process one."""
    global _warned_backstop
    try:
        return int(cache.incr_with_ttl(key, _seconds_until_utc_midnight()))
    except Exception:
        if not _warned_backstop:
            _warned_backstop = True
            logger.warning(
                "usage cache unavailable; enforcing limits with in-process counters",
                exc_info=True,
            )
        return int(_local_backstop.incr_with_ttl(key, _seconds_until_utc_midnight()))


def _consume(cache, key: str, limit: int) -> tuple[bool, int]:
    """Atomically reserve one slot. Falls back to in-process counter when Redis is unavailable."""
    global _warned_backstop
    ttl = _seconds_until_utc_midnight()
    try:
        return cache.consume(key, limit, ttl)
    except Exception:
        if not _warned_backstop:
            _warned_backstop = True
            logger.warning(
                "usage cache unavailable; enforcing limits with in-process counters",
                exc_info=True,
            )
        return _local_backstop.consume(key, limit, ttl)


def _refund(cache, key: str) -> None:
    try:
        cache.decr(key)
    except Exception:
        try:
            _local_backstop.decr(key)
        except Exception:
            return


def enforce_daily_limit(
    cache,
    *,
    action: str,
    limit: int,
    user_id: UUID | None = None,
    identity: str | None = None,
    scope: str = "user",
) -> None:
    if limit <= 0:
        return
    try:
        key = _usage_key(action=action, user_id=user_id, identity=identity, scope=scope)
        allowed, _count = _consume(cache, key, limit)
    except Exception:
        return
    if not allowed:
        raise DailyLimitExceeded(action, limit, scope=scope)


def enforce_usage_limit(
    cache,
    *,
    action: str,
    user_limit: int,
    global_limit: int,
    user_id: UUID | None = None,
    identity: str | None = None,
) -> None:
    """Enforce per-user and global daily limits atomically.

    Each counter is consumed with an atomic check-and-increment (Redis Lua /
    in-memory lock), so concurrent requests cannot slip past the limit.
    If a later limit rejects the request, previously consumed counters in this
    call are refunded.
    """
    from app.core.config import settings

    total_user_limit = int(getattr(settings, "daily_total_limit", 0) or 0)
    total_global_limit = int(getattr(settings, "daily_total_global_limit", 0) or 0)

    reserved: list[str] = []
    scoped = (user_id is not None or identity is not None)

    def _reserve(key: str, limit: int, label: str, scope: str) -> None:
        if limit <= 0:
            return
        allowed, _ = _consume(cache, key, limit)
        if not allowed:
            for k in reversed(reserved):
                _refund(cache, k)
            raise DailyLimitExceeded(label, limit, scope=scope)
        reserved.append(key)

    if scoped and user_limit > 0:
        _reserve(_usage_key(action=action, user_id=user_id, identity=identity, scope="user"), user_limit, action, "user")
    if scoped and total_user_limit > 0:
        _reserve(_usage_key(action="total_actions", user_id=user_id, identity=identity, scope="user"), total_user_limit, "daily actions", "user")
    if global_limit > 0:
        _reserve(_usage_key(action=action, scope="global"), global_limit, action, "global")
    if total_global_limit > 0:
        _reserve(_usage_key(action="total_actions", scope="global"), total_global_limit, "daily actions", "global")


def raise_limit_http(exc: DailyLimitExceeded) -> None:
    from fastapi import HTTPException, status

    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=str(exc),
    )


def is_daily_limit_error(exc: Exception) -> bool:
    return isinstance(exc, DailyLimitExceeded)

