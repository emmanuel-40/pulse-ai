from __future__ import annotations

import random
import time
from collections.abc import Callable

import httpx


def backoff_delay(
    attempt: int,
    *,
    base: float = 1.0,
    cap: float = 90.0,
    jitter_ratio: float = 0.25,
) -> float:
    """Exponential delay with jitter. `attempt` starts at 1."""
    bounded_attempt = max(attempt, 1)
    bounded_base = min(base * (2 ** (bounded_attempt - 1)), cap)
    jitter = random.uniform(0, bounded_base * max(0.0, jitter_ratio))
    return min(bounded_base + jitter, cap)


def retry_call[T](
    fn: Callable[[], T],
    *,
    attempts: int = 2,
    base_delay: float = 0.25,
    max_delay: float = 2.0,
    jitter_ratio: float = 0.25,
    should_retry: Callable[[Exception], bool] | None = None,
) -> T:
    """Run a sync callable with bounded retries.

    Retries only happen when `should_retry` approves the exception. Use this for
    transient external calls, not for long-running request handlers.
    """
    attempts = max(attempts, 1)
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt >= attempts or (should_retry is not None and not should_retry(exc)):
                raise
            time.sleep(
                backoff_delay(
                    attempt,
                    base=base_delay,
                    cap=max_delay,
                    jitter_ratio=jitter_ratio,
                )
            )
    raise RuntimeError("retry_call exhausted without a result")


def is_transient_http_error(exc: Exception) -> bool:
    """Retry transport failures, 429s, and 5xx responses; never auth/validation errors."""
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status == 429 or 500 <= status <= 599
    return False
