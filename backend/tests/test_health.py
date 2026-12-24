from fastapi.testclient import TestClient

from app.main import app


def test_healthz() -> None:
    client = TestClient(app)
    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "PulseAI"


def test_healthz_supports_head_for_uptime_monitors() -> None:
    response = TestClient(app).head("/healthz")
    assert response.status_code == 200


def test_healthz_pings_cache_without_failing_liveness(monkeypatch) -> None:
    from app.api import health

    calls = {"count": 0}

    class _FlakyCache:
        def ping(self) -> bool:
            calls["count"] += 1
            raise RuntimeError("redis down")

    monkeypatch.setattr(health, "get_cache", lambda: _FlakyCache())
    response = TestClient(app).get("/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert calls["count"] == 1
