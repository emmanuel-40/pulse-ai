"""Small fixed-window rate limiter for auth endpoints.

Counters live in the same cache as the rest of the app (Redis in production,
in-memory for tests/fallback). We count by IP *and* by email so an attacker
cannot bypass the limit just by changing one of them.
"""

from __future__ import annotations

import hashlib
import logging

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.services.cache import Cache

logger = logging.getLogger(__name__)

_LIMITS: dict[str, tuple[str, str]] = {
    "register": ("auth_register_limit", "auth_register_window_seconds"),
    "login": ("auth_login_limit", "auth_login_window_seconds"),
    "verify-email": ("auth_verify_limit", "auth_verify_window_seconds"),
    "resend-verification": ("auth_resend_limit", "auth_resend_window_seconds"),
    "forgot-password": ("auth_forgot_limit", "auth_forgot_window_seconds"),
    "reset-password": ("auth_reset_limit", "auth_reset_window_seconds"),
    "refresh": ("auth_refresh_limit", "auth_refresh_window_seconds"),
}


def client_ip(request: Request) -> str:
    """Get the caller IP, trusting X-Forwarded-For only when configured to."""
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _hashed_part(identity: str) -> str:
    salted = f"{settings.jwt_secret_key}:{identity}".encode()
    return hashlib.sha256(salted).hexdigest()[:24]


def _count(cache: Cache, key: str, window: int) -> int:
    try:
        return cache.incr_with_ttl(key, window)
    except Exception:
        # Do not lock everyone out if the cache is briefly unavailable.
        logger.warning("rate limit cache unavailable; allowing request", exc_info=True)
        return 1


def enforce_auth_rate_limit(
    request: Request,
    cache: Cache,
    action: str,
    *,
    email: str | None = None,
) -> None:
    """Raise 429 when either the IP or the email bucket is exhausted."""
    limit_name, window_name = _LIMITS[action]
    limit = int(getattr(settings, limit_name))
    window = int(getattr(settings, window_name))
    if limit <= 0:
        return

    identities = [("ip", client_ip(request))]
    if email:
        identities.append(("email", email.lower().strip()))

    for dimension, identity in identities:
        key = f"ratelimit:{action}:{dimension}:{_hashed_part(identity)}"
        count = _count(cache, key, window)
        if count > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Please try again in a few minutes.",
                headers={"Retry-After": str(window)},
            )
