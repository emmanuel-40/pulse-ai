"""Fixed-window rate limiting for auth endpoints and all /api requests.

Counters live in the same cache as the rest of the app (Redis in production,
in-memory for tests/fallback). Auth actions count by IP *and* by email; the
general throttle counts every /api request by IP so a stranger repeatedly
pressing buttons cannot overwhelm the process.
"""

from __future__ import annotations

import hashlib
import logging

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.services.cache import Cache, InMemoryCache

logger = logging.getLogger(__name__)

# Used when the shared cache is unreachable (see _count).
_local_backstop = InMemoryCache()
_warned_backstop = False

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
    """Get the caller IP, trusting X-Forwarded-For only when configured to.

    Use the last hop appended by the edge proxy so a client cannot spoof the
    first entry to get a fresh rate-limit bucket on every request.
    """
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            hops = forwarded.split(",")
            return hops[-1].strip()
    return request.client.host if request.client else "unknown"


def _hashed_part(identity: str) -> str:
    salted = f"{settings.jwt_secret_key}:{identity}".encode()
    return hashlib.sha256(salted).hexdigest()[:24]


def _count(cache: Cache, key: str, window: int) -> int:
    """Increment a rate-limit bucket, falling back to an in-process one.

    The shared cache is tried first on every call, so limits return to the
    shared counter as soon as it is reachable again; while it is down they are
    still enforced per process instead of failing open.
    """
    global _warned_backstop
    try:
        return cache.incr_with_ttl(key, window)
    except Exception:
        if not _warned_backstop:
            _warned_backstop = True
            logger.warning(
                "rate limit cache unavailable; enforcing limits with in-process counters",
                exc_info=True,
            )
        return _local_backstop.incr_with_ttl(key, window)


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


def enforce_general_rate_limit(request: Request, cache: Cache) -> None:
    """Broad per-IP throttle across every /api endpoint.

    Stops a stranger (or a buggy loop) from hammering buttons repeatedly and
    overwhelming the free-tier process. Health probes and CORS preflight are
    handled by the caller and never counted.
    """
    limit = int(settings.general_rate_limit)
    window = int(settings.general_rate_window_seconds)
    if limit <= 0:
        return

    key = f"ratelimit:general:ip:{_hashed_part(client_ip(request))}"
    count = _count(cache, key, window)
    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests in a short time. Please slow down and try again in a few seconds.",
            headers={"Retry-After": str(window)},
        )
