"""One-click read-only demo sign-in: off by default; when on, it gives a read-only analyst session only."""
from conftest import ADMIN


def test_demo_login_is_off_by_default(client, monkeypatch):
    monkeypatch.delenv("IQ_DEMO_LOGIN", raising=False)
    assert client.get("/admin/api/demo").json() == {"enabled": False}
    assert client.post("/admin/api/demo-login").status_code == 404


def test_demo_login_gives_a_read_only_analyst(client, monkeypatch):
    monkeypatch.setenv("IQ_DEMO_LOGIN", "1")
    assert client.get("/admin/api/demo").json() == {"enabled": True}
    r = client.post("/admin/api/demo-login")
    assert r.status_code == 200 and r.json()["role"] == "analyst" and r.json()["username"] == "demo"
    csrf = r.json()["csrf"]
    assert client.get("/admin/api/overview").status_code == 200       # dashboards readable
    assert client.get("/admin/api/audit").status_code == 403          # admin-only stays closed
    put = client.put("/admin/api/settings/ranker_assignment", json={"value": "A"}, headers={"X-CSRF-Token": csrf})
    assert put.status_code == 403                                     # nothing editable


def test_demo_password_is_unusable(client, monkeypatch, app_module):
    monkeypatch.setenv("IQ_DEMO_LOGIN", "1")
    client.post("/admin/api/demo-login")
    client.cookies.clear()
    for pw in ["demo", "", "password", "Demo-Passw0rd!"]:
        assert client.post("/admin/api/login", json={"username": "demo", "password": pw}).status_code in (401, 429)


def test_demo_login_refuses_cross_origin(client, monkeypatch):
    monkeypatch.setenv("IQ_DEMO_LOGIN", "1")
    r = client.post("/admin/api/demo-login", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_demo_login_refuses_if_demo_is_not_an_analyst(client, monkeypatch, app_module):
    import security
    monkeypatch.setenv("IQ_DEMO_LOGIN", "1")
    with security.db() as con:
        con.execute("DELETE FROM users WHERE username='demo'")
    security.create_user("demo", "Long-enough-Passw0rd", role="admin")
    try:
        assert client.post("/admin/api/demo-login").status_code == 403
    finally:
        with security.db() as con:  # the app is shared across tests: don't leave a "demo" admin behind
            con.execute("DELETE FROM users WHERE username='demo'")
    assert ADMIN  # fixture accounts untouched


def test_demo_session_survives_a_fresh_instance(client, monkeypatch, app_module):
    """Serverless instances don't share storage: the demo cookie must verify on its own."""
    import security
    monkeypatch.setenv("IQ_DEMO_LOGIN", "1")
    assert client.post("/admin/api/demo-login").status_code == 200
    with security.db() as con:
        con.execute("DELETE FROM sessions")
        con.execute("DELETE FROM users WHERE username='demo'")
    me = client.get("/admin/api/me")
    assert me.status_code == 200 and me.json()["role"] == "analyst"


def test_tampered_or_disabled_demo_cookie_is_rejected(client, monkeypatch, app_module):
    import security
    monkeypatch.setenv("IQ_DEMO_LOGIN", "1")
    client.post("/admin/api/demo-login")
    token = client.cookies.get(security.COOKIE)
    payload, _, sig = token.rpartition(".")
    parts = payload.split(".")
    forged = f"demo.{int(parts[1]) + 10**6}.{parts[2]}.{sig}"           # extend the expiry, keep the old signature
    client.cookies.set(security.COOKIE, forged)
    assert client.get("/admin/api/me").status_code == 401
    client.cookies.set(security.COOKIE, token)
    monkeypatch.delenv("IQ_DEMO_LOGIN")                                 # switching the demo off ends demo sessions
    assert client.get("/admin/api/me").status_code == 401
