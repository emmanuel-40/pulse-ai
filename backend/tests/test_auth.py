from app.services.auth import create_access_token


def test_register_login_me_logout(client):
    reg = client.post("/api/auth/register", json={"email": "a@example.com", "password": "password123"})
    assert reg.status_code == 201
    assert reg.json()["email"] == "a@example.com"

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"

    out = client.post("/api/auth/logout")
    assert out.status_code == 204

    me2 = client.get("/api/auth/me")
    assert me2.status_code == 401

    bad = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrongpass"})
    assert bad.status_code == 401

    ok = client.post("/api/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert ok.status_code == 200
    assert ok.json()["email"] == "a@example.com"
