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
    """Increment a usage counter, falling back to an in-process one.

    While the shared cache is unreachable, limits keep being enforced at
    process granularity instead of failing open (which would mean unlimited
    AI/transcribe usage for as long as Redis is down). `incr_with_ttl` is
    atomic in both implementations - Redis INCR in a transaction, a lock in
    memory - so concurrent requests can never both read the same count.
    """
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


def _peek(cache, key: str) -> int:
    """Read a counter without moving it (0 when it cannot be read)."""
    try:
        raw = cache.get(key)
        return int(raw) if raw is not None else 0
    except Exception:
        return 0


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
        count = _incr(cache, key)
    except Exception:
        # Caller mistake (no identity for a user scope); cache errors never
        # reach here because _incr handles them.
        return
    if count > limit:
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
    """Enforce global then per-user/identity limits for a shared resource.

    Callers who are already at their own limit are refused BEFORE the shared
    counter moves: otherwise a retry loop over its personal limit would
    silently burn the whole demo's daily budget while being rejected.
    """
    from app.core.config import settings

    total_user_limit = int(getattr(settings, "daily_total_limit", 0) or 0)
    total_global_limit = int(getattr(settings, "daily_total_global_limit", 0) or 0)

    scoped = (user_id is not None or identity is not None) and user_limit > 0
    if scoped:
        user_key = _usage_key(action=action, user_id=user_id, identity=identity, scope="user")
        if _peek(cache, user_key) >= user_limit:
            raise DailyLimitExceeded(action, user_limit, scope="user")
        if total_user_limit > 0:
            total_key = _usage_key(action="total_actions", user_id=user_id, identity=identity, scope="user")
            if _peek(cache, total_key) >= total_user_limit:
                raise DailyLimitExceeded("daily actions", total_user_limit, scope="user")

    if global_limit > 0:
        enforce_daily_limit(cache, action=action, limit=global_limit, scope="global")
    if total_global_limit > 0:
        enforce_daily_limit(cache, action="total_actions", limit=total_global_limit, scope="global")

    if scoped:
        enforce_daily_limit(
            cache,
            action=action,
            limit=user_limit,
            user_id=user_id,
            identity=identity,
            scope="user",
        )
        if total_user_limit > 0:
            enforce_daily_limit(
                cache,
                action="total_actions",
                limit=total_user_limit,
                user_id=user_id,
                identity=identity,
                scope="user",
            )


def raise_limit_http(exc: DailyLimitExceeded) -> None:
    from fastapi import HTTPException, status

    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=str(exc),
    )


def is_daily_limit_error(exc: Exception) -> bool:
    return isinstance(exc, DailyLimitExceeded)

