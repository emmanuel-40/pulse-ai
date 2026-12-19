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

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"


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


