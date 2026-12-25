from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.core.config import settings
from app.models.refresh_token import RefreshToken


def _register(client, email="a@example.com", password="password123"):
    return client.post("/api/auth/register", json={"email": email, "password": password})


def test_register_requires_verification_then_verify_logs_in(client, monkeypatch):
    codes = {}

    def fake_send(email, code):
        codes[email] = code

    monkeypatch.setattr("app.api.auth.send_verification_code", fake_send)

    reg = _register(client)
    assert reg.status_code == 201
    assert "Verification code sent" in reg.json()["message"]

    # cannot login before verification
    login = client.post("/api/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert login.status_code == 403

    bad = client.post("/api/auth/verify-email", json={"email": "a@example.com", "code": "000000"})
    assert bad.status_code == 400

    ok = client.post("/api/auth/verify-email", json={"email": "a@example.com", "code": codes["a@example.com"]})
    assert ok.status_code == 200
    assert ok.json()["email"] == "a@example.com"
    assert ok.json()["is_email_verified"] is True
    assert client.cookies.get("pulseai_access")
    assert client.cookies.get("pulseai_refresh")

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"


def test_refresh_rotates_and_logout_revokes(client, monkeypatch):
    codes = {}
    monkeypatch.setattr("app.api.auth.send_verification_code", lambda e, c: codes.setdefault(e, c))
    _register(client, email="refresh@example.com")
    client.post("/api/auth/verify-email", json={"email": "refresh@example.com", "code": codes["refresh@example.com"]})

    old_refresh = client.cookies.get("pulseai_refresh")
    assert old_refresh
    client.cookies.clear()  # simulate access token expiry / new browser session
    client.cookies.set("pulseai_refresh", old_refresh)

    refreshed = client.post("/api/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.cookies.get("pulseai_access")
    new_refresh = refreshed.cookies.get("pulseai_refresh")
    assert new_refresh and new_refresh != old_refresh

    me = client.get("/api/auth/me")
    assert me.status_code == 200

    logout = client.post("/api/auth/logout")
    assert logout.status_code == 204

    # cleared cookies + revoked refresh means session is gone
    client.cookies.clear()
    client.cookies.set("pulseai_refresh", new_refresh)
    denied = client.post("/api/auth/refresh")
    assert denied.status_code == 401


def test_forgot_and_reset_password_code_flow(client, monkeypatch):
    verify_codes = {}
    reset_codes = {}

    monkeypatch.setattr("app.api.auth.send_verification_code", lambda e, c: verify_codes.setdefault(e, c))
    monkeypatch.setattr("app.api.auth.send_password_reset_code", lambda e, c: reset_codes.setdefault(e, c))

    reg = _register(client, email="reset@example.com", password="password123")
    assert reg.status_code == 201
    v = client.post("/api/auth/verify-email", json={"email": "reset@example.com", "code": verify_codes["reset@example.com"]})
    assert v.status_code == 200
    client.post("/api/auth/logout")

    forgot = client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    assert forgot.status_code == 200
    assert "reset@example.com" in reset_codes

    bad = client.post("/api/auth/reset-password", json={"email": "reset@example.com", "code": "000000", "new_password": "newpassword123"})
    assert bad.status_code == 400

    ok = client.post("/api/auth/reset-password", json={"email": "reset@example.com", "code": reset_codes["reset@example.com"], "new_password": "newpassword123"})
    assert ok.status_code == 200

    old = client.post("/api/auth/login", json={"email": "reset@example.com", "password": "password123"})
    assert old.status_code == 401
    new = client.post("/api/auth/login", json={"email": "reset@example.com", "password": "newpassword123"})
    assert new.status_code == 200


def test_refresh_reuse_revokes_session_family(client, db_session, monkeypatch):
    codes = {}
    monkeypatch.setattr("app.api.auth.send_verification_code", lambda e, c: codes.setdefault(e, c))
    _register(client, email="reuse@example.com")
    client.post("/api/auth/verify-email", json={"email": "reuse@example.com", "code": codes["reuse@example.com"]})
    old_refresh = client.cookies.get("pulseai_refresh")
    assert old_refresh

    rotated = client.post("/api/auth/refresh")
    assert rotated.status_code == 200
    new_refresh = rotated.cookies.get("pulseai_refresh")
    assert new_refresh and new_refresh != old_refresh

    # A replay moments after the rotation is a second tab losing the race, not
    # theft: the loser is rejected, but the family stays alive for the winner.
    client.cookies.clear()
    client.cookies.set("pulseai_refresh", old_refresh)
    replay = client.post("/api/auth/refresh")
    assert replay.status_code == 401

    client.cookies.clear()
    client.cookies.set("pulseai_refresh", new_refresh)
    winner = client.post("/api/auth/refresh")
    assert winner.status_code == 200
    live_refresh = winner.cookies.get("pulseai_refresh")
    assert live_refresh and live_refresh != new_refresh

    # Replaying long after the rotation signals theft: revoke the whole family.
    db_session.execute(
        update(RefreshToken)
        .where(RefreshToken.revoked_at.is_not(None))
        .values(revoked_at=datetime.now(timezone.utc) - timedelta(seconds=60))
    )
    db_session.commit()

    client.cookies.clear()
    client.cookies.set("pulseai_refresh", old_refresh)
    assert client.post("/api/auth/refresh").status_code == 401

    client.cookies.clear()
    client.cookies.set("pulseai_refresh", live_refresh)
    assert client.post("/api/auth/refresh").status_code == 401


def test_password_reset_revokes_refresh_sessions(client, monkeypatch):
    verify_codes = {}
    reset_codes = {}
    monkeypatch.setattr("app.api.auth.send_verification_code", lambda e, c: verify_codes.setdefault(e, c))
    monkeypatch.setattr("app.api.auth.send_password_reset_code", lambda e, c: reset_codes.setdefault(e, c))
    _register(client, email="revoked@example.com")
    client.post("/api/auth/verify-email", json={"email": "revoked@example.com", "code": verify_codes["revoked@example.com"]})
    refresh = client.cookies.get("pulseai_refresh")
    assert refresh

    assert client.post("/api/auth/forgot-password", json={"email": "revoked@example.com"}).status_code == 200
    assert client.post(
        "/api/auth/reset-password",
        json={"email": "revoked@example.com", "code": reset_codes["revoked@example.com"], "new_password": "newpassword123"},
    ).status_code == 200

    client.cookies.clear()
    client.cookies.set("pulseai_refresh", refresh)
    denied = client.post("/api/auth/refresh")
    assert denied.status_code == 401


def test_refresh_endpoint_is_rate_limited(client, monkeypatch):
    codes = {}
    monkeypatch.setattr("app.api.auth.send_verification_code", lambda e, c: codes.setdefault(e, c))
    monkeypatch.setattr(settings, "auth_refresh_limit", 2)
    _register(client, email="limit@example.com")
    client.post("/api/auth/verify-email", json={"email": "limit@example.com", "code": codes["limit@example.com"]})

    assert client.post("/api/auth/refresh").status_code == 200
    assert client.post("/api/auth/refresh").status_code == 200
    limited = client.post("/api/auth/refresh")
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers