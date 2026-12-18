import httpx
import pytest

from app.services.resilience import backoff_delay, is_transient_http_error, retry_call


def test_backoff_delay_grows_and_caps() -> None:
    first = backoff_delay(1, base=1.0, cap=10.0, jitter_ratio=0)
    later = backoff_delay(3, base=1.0, cap=10.0, jitter_ratio=0)
    capped = backoff_delay(10, base=1.0, cap=10.0, jitter_ratio=0)

    assert first == 1.0
    assert later == 4.0
    assert capped == 10.0


def test_retry_call_retries_transient_error() -> None:
    calls = 0

    def flaky() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("temporary network failure")
        return "ok"

    result = retry_call(
        flaky,
        attempts=3,
        base_delay=0,
        max_delay=0,
        should_retry=is_transient_http_error,
    )

    assert result == "ok"
    assert calls == 2


def test_retry_call_stops_on_non_transient_error() -> None:
    calls = 0

    def broken() -> str:
        nonlocal calls
        calls += 1
        raise ValueError("bad input")

    with pytest.raises(ValueError):
        retry_call(
            broken,
            attempts=3,
            base_delay=0,
            max_delay=0,
            should_retry=is_transient_http_error,
        )

    assert calls == 1
