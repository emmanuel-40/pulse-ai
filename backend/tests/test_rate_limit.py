import pytest

from app.core.config import settings

CASES = [
    ("auth_register_limit", "/api/auth/register", {"email": "a@example.com", "password": "password123"}, 201),
    ("auth_login_limit", "/api/auth/login", {"email": "a@example.com", "password": "wrongpass"}, 401),
    ("auth_verify_limit", "/api/auth/verify-email", {"email": "a@example.com", "code": "123456"}, 400),
    (
        "auth_resend_limit",
        "/api/auth/resend-verification",
        {"email": "a@example.com"},
        200,
    ),
    ("auth_forgot_limit", "/api/auth/forgot-password", {"email": "a@example.com"}, 200),
    (
        "auth_reset_limit",
        "/api/auth/reset-password",
        {"email": "a@example.com", "code": "123456", "new_password": "newpassword123"},
        400,
    ),
]


@pytest.mark.parametrize("limit_name,path,payload,first_status", CASES)
def test_auth_endpoints_rate_limit(client, monkeypatch, limit_name, path, payload, first_status):
    monkeypatch.setattr(settings, limit_name, 1)
    monkeypatch.setattr(settings, limit_name.replace("_limit", "_window_seconds"), 60)

    first = client.post(path, json=payload)
    assert first.status_code == first_status

    second = client.post(path, json=payload)
    assert second.status_code == 429
    assert "Too many attempts" in second.json()["detail"]
    assert second.headers["retry-after"] == "60"


def test_rate_limit_is_per_ip_when_proxy_headers_are_trusted(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_login_limit", 1)
    monkeypatch.setattr(settings, "auth_login_window_seconds", 60)
    monkeypatch.setattr(settings, "trust_proxy_headers", True)

    first = client.post(
        "/api/auth/login",
        json={"email": "one@example.com", "password": "wrongpass"},
        headers={"X-Forwarded-For": "1.1.1.1"},
    )
    assert first.status_code == 401

    second = client.post(
        "/api/auth/login",
        json={"email": "one@example.com", "password": "wrongpass"},
        headers={"X-Forwarded-For": "1.1.1.1"},
    )
    assert second.status_code == 429

    other = client.post(
        "/api/auth/login",
        json={"email": "two@example.com", "password": "wrongpass"},
        headers={"X-Forwarded-For": "2.2.2.2"},
    )
    assert other.status_code == 401
