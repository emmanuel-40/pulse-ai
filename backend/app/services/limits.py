from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID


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
    count = cache.incr_with_ttl(key, _seconds_until_utc_midnight())
    # incr_with_ttl is implemented by both InMemoryCache and RedisCache.
    return int(count)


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
        if count > limit:
            raise DailyLimitExceeded(action, limit, scope=scope)
    except DailyLimitExceeded:
        raise
    except Exception:
        # Cache/Redis issues should not take the API down.
        return


def enforce_usage_limit(
    cache,
    *,
    action: str,
    user_limit: int,
    global_limit: int,
    user_id: UUID | None = None,
    identity: str | None = None,
) -> None:
    """Enforce global then per-user/identity limits for a shared resource."""
    if global_limit > 0:
        enforce_daily_limit(cache, action=action, limit=global_limit, scope="global")
    if (user_id is not None or identity is not None) and user_limit > 0:
        enforce_daily_limit(
            cache,
            action=action,
            limit=user_limit,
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

