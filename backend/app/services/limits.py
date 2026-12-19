from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID


class DailyLimitExceeded(Exception):
    def __init__(self, action: str, limit: int) -> None:
        self.action = action
        self.limit = limit
        super().__init__(f"Daily {action} limit reached ({limit}/day). Try again tomorrow.")


def _seconds_until_utc_midnight() -> int:
    # 24h rolling window is simple and good enough for demo quota.
    return 60 * 60 * 24


def _usage_key(user_id: UUID, action: str) -> str:
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"usage:{user_id}:{action}:{day}"


def enforce_daily_limit(cache, *, user_id: UUID, action: str, limit: int) -> None:
    try:
        key = _usage_key(user_id, action)
        count = cache.incr(key)
        # If this is a new counter, expire after 24h.
        if count == 1:
            try:
                client = getattr(cache, "client", None)
                if client is not None:
                    client.expire(key, _seconds_until_utc_midnight())
            except Exception:
                pass
        if count > limit:
            raise DailyLimitExceeded(action, limit)
    except DailyLimitExceeded:
        raise
    except Exception:
        # Cache/Redis issues should not take the API down.
        return


def raise_limit_http(exc: DailyLimitExceeded) -> None:
    from fastapi import HTTPException, status

    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=str(exc),
    )
