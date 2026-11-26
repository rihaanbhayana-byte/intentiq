"""Local auto sign-in: the console opens signed in, but only from this machine, only in development."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def local(app_module):
    """A browser on this machine talking to http://localhost."""
    with TestClient(app_module.app, base_url="http://localhost:8000", client=("127.0.0.1", 50123)) as c:
        yield c


def test_local_request_is_signed_in_as_admin(local, monkeypatch):
    monkeypatch.delenv("IQ_ADMIN_AUTOLOGIN", raising=False)
    d = local.get("/admin/api/me")
    assert d.status_code == 200 and d.json()["autologin"] is True and d.json()["role"] == "admin"
    assert local.get("/admin", follow_redirects=False).status_code == 200, "console page opens without the sign-in page"


def test_remote_request_still_needs_sign_in(app_module):
    with TestClient(app_module.app, base_url="http://localhost:8000", client=("203.0.113.7", 50123)) as c:
        assert c.get("/admin/api/me").status_code == 401


def test_spoofed_host_is_refused(app_module):
    """DNS rebinding: a page on another site resolving to 127.0.0.1 sends its own Host header."""
    with TestClient(app_module.app, base_url="http://evil.example:8000", client=("127.0.0.1", 50123)) as c:
        assert c.get("/admin/api/me").status_code == 401


def test_can_be_switched_off(local, monkeypatch):
    monkeypatch.setenv("IQ_ADMIN_AUTOLOGIN", "0")
    assert local.get("/admin/api/me").status_code == 401


def test_never_in_production(local, monkeypatch):
    import security
    monkeypatch.setattr(security, "PRODUCTION", True)
    assert local.get("/admin/api/me").status_code == 401


def test_off_behind_a_proxy(local, monkeypatch):
    monkeypatch.setenv("IQ_TRUST_PROXY", "1")
    assert local.get("/admin/api/me").status_code == 401


def test_writes_still_need_csrf(local):
    assert local.put("/admin/api/settings/chat_rate_limit_per_min", json={"value": 25}).status_code == 403
    csrf = local.get("/admin/api/me").json()["csrf"]
    r = local.put("/admin/api/settings/chat_rate_limit_per_min", json={"value": 25},
                  headers={"X-CSRF-Token": csrf, "Origin": "http://localhost:8000"})
    assert r.status_code == 200
