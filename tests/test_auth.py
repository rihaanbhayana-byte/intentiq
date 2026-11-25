"""Authentication: password hashing, sessions, cookies, expiry, rate limiting, logout."""
import time

import pytest

from conftest import ADMIN, ANALYST, sign_in


def test_passwords_are_argon2id_hashes_never_plaintext(app_module):
    import security
    with security.db() as con:
        row = con.execute("SELECT password_hash FROM users WHERE username=?", (ADMIN[0],)).fetchone()
    assert row["password_hash"].startswith("$argon2id$")
    assert ADMIN[1] not in row["password_hash"]


@pytest.mark.parametrize("pw, ok", [("short1A!", False), ("alllowercaseletters", False), ("Long-enough-Passw0rd", True)])
def test_password_policy(app_module, pw, ok):
    import security
    assert (security.validate_password(pw) is None) is ok


def test_login_sets_httponly_samesite_strict_cookie(client):
    r = client.post("/admin/api/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/admin" in cookie
    body = r.json()
    assert body["role"] == "admin" and len(body["csrf"]) >= 32
    assert "password" not in r.text.lower()


def test_session_token_is_stored_hashed(client, app_module):
    import security
    client.post("/admin/api/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    token = client.cookies.get(security.COOKIE)
    with security.db() as con:
        hashes = [r[0] for r in con.execute("SELECT token_hash FROM sessions")]
    assert token not in hashes and security._h(token) in hashes


@pytest.mark.parametrize("user, pw", [(ADMIN[0], "wrong-password"), ("nobody", "whatever"), ("", ""), (ADMIN[0], "")])
def test_bad_credentials_get_401_with_one_generic_message(client, user, pw):
    r = client.post("/admin/api/login", json={"username": user, "password": pw})
    assert r.status_code == 401
    assert r.json()["detail"] == "Wrong username or password."


def test_login_rate_limited_after_five_failures_even_with_right_password(client):
    for _ in range(5):
        assert client.post("/admin/api/login", json={"username": ANALYST[0], "password": "nope"}).status_code == 401
    r = client.post("/admin/api/login", json={"username": ANALYST[0], "password": ANALYST[1]})
    assert r.status_code == 429


def test_login_rate_limited_per_ip(client):
    codes = [client.post("/admin/api/login", json={"username": f"user{i}", "password": "x"}).status_code for i in range(21)]
    assert codes[-1] == 429 and 401 in codes


def test_login_rejects_cross_origin_and_non_json(client):
    r = client.post("/admin/api/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/admin/api/login", data={"username": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code in (415, 422)


def test_logout_ends_the_server_side_session(admin_client):
    import security
    token = admin_client.cookies.get(security.COOKIE)
    assert admin_client.post("/admin/api/logout", headers={"X-CSRF-Token": admin_client.csrf}).status_code == 200
    assert security.get_session(token) is None
    admin_client.cookies.set(security.COOKIE, token, path="/admin")  # replaying the old cookie must not work
    assert admin_client.get("/admin/api/me").status_code == 401


@pytest.mark.parametrize("column, value", [("expires_at", -1), ("last_seen", -(61 * 60))])
def test_expired_or_idle_sessions_are_rejected(admin_client, column, value):
    import security
    with security.db() as con:
        con.execute(f"UPDATE sessions SET {column} = ?", (time.time() + value,))
    assert admin_client.get("/admin/api/me").status_code == 401


def test_forged_cookie_is_rejected(client, app_module):
    import security
    client.cookies.set(security.COOKIE, "forged-token-value", path="/admin")
    assert client.get("/admin/api/me").status_code == 401


def test_disabled_user_is_signed_out_and_cannot_sign_in(client, app_module):
    import security
    security.create_user("temp_user", "Temp-User-Passw0rd", "analyst")
    sign_in(client, "temp_user", "Temp-User-Passw0rd")
    security.set_active("temp_user", False)
    assert client.get("/admin/api/me").status_code == 401
    assert client.post("/admin/api/login", json={"username": "temp_user", "password": "Temp-User-Passw0rd"}).status_code == 401


def test_login_and_failures_are_audited(client, app_module):
    import security
    client.post("/admin/api/login", json={"username": ADMIN[0], "password": "wrong"})
    sign_in(client, *ADMIN)
    rows = security.audit_rows(5, "login")
    assert [r["outcome"] for r in rows[:2]] == ["ok", "failed"]
