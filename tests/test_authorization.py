"""Authorization: every admin page and API is protected on the server, roles are enforced, CSRF is required."""
import pytest

ADMIN_GETS = ["me", "overview", "search-intel", "evaluation", "experiments", "agent", "traces", "models", "catalog", "analytics",
              "health", "audit", "settings"]
SECTIONS = ["", "/search", "/evaluation", "/experiments", "/queries", "/agent", "/traces", "/models", "/catalog", "/analytics",
            "/health", "/audit", "/settings"]


@pytest.mark.parametrize("path", ADMIN_GETS)
def test_admin_apis_return_401_without_a_session(client, path):
    assert client.get(f"/admin/api/{path}").status_code == 401


@pytest.mark.parametrize("method, path", [("post", "trace"), ("post", "logout"), ("put", "settings/ranker_assignment")])
def test_admin_writes_return_401_without_a_session(client, method, path):
    assert getattr(client, method)(f"/admin/api/{path}", json={"query": "x", "value": "A"}).status_code == 401


@pytest.mark.parametrize("section", SECTIONS)
def test_admin_pages_redirect_to_login(client, section):
    r = client.get(f"/admin{section}", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/admin/login?next=")


def test_unknown_admin_section_is_404(admin_client):
    assert admin_client.get("/admin/not-a-section", follow_redirects=False).status_code == 404


@pytest.mark.parametrize("path", ADMIN_GETS)
def test_admin_can_read_every_section(admin_client, path):
    assert admin_client.get(f"/admin/api/{path}").status_code == 200


@pytest.mark.parametrize("path", [p for p in ADMIN_GETS if p != "audit"])
def test_analyst_can_read_everything_but_the_audit_log(analyst_client, path):
    assert analyst_client.get(f"/admin/api/{path}").status_code == 200


def test_analyst_is_forbidden_from_audit_and_settings_changes(analyst_client):
    assert analyst_client.get("/admin/api/audit").status_code == 403
    r = analyst_client.put("/admin/api/settings/ranker_assignment", json={"value": "A"}, headers={"X-CSRF-Token": analyst_client.csrf})
    assert r.status_code == 403
    assert analyst_client.get("/admin/api/settings").json()["can_edit"] is False


def test_state_changes_need_the_csrf_token(admin_client):
    url = "/admin/api/settings/ranker_assignment"
    assert admin_client.put(url, json={"value": "A"}).status_code == 403
    assert admin_client.put(url, json={"value": "A"}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    r = admin_client.put(url, json={"value": "A"}, headers={"X-CSRF-Token": admin_client.csrf, "Origin": "https://evil.example"})
    assert r.status_code == 403
    assert admin_client.put(url, json={"value": "A"}, headers={"X-CSRF-Token": admin_client.csrf}).status_code == 200


def test_settings_validate_values_and_are_audited(admin_client):
    import security
    h = {"X-CSRF-Token": admin_client.csrf}
    assert admin_client.put("/admin/api/settings/ranker_assignment", json={"value": "Z"}, headers=h).status_code == 400
    assert admin_client.put("/admin/api/settings/not_a_flag", json={"value": 1}, headers=h).status_code == 400
    assert admin_client.put("/admin/api/settings/chat_rate_limit_per_min", json={"value": 5000}, headers=h).status_code == 400
    assert admin_client.put("/admin/api/settings/assistant_llm_enabled", json={"value": False}, headers=h).status_code == 200
    last = security.audit_rows(1, "settings")[0]
    assert last["target"] == "assistant_llm_enabled" and last["outcome"] == "ok" and last["username"] == "admin_test"


def test_old_public_analytics_endpoints_are_gone(client):
    assert client.get("/stats").status_code == 404
    assert client.get("/api/insights/summary").status_code in (404, 405)
    assert client.post("/api/insights/trace", json={"query": "laptop"}).status_code in (404, 405)
    r = client.get("/insights", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"].startswith("/admin")
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_admin_responses_carry_security_headers(client):
    r = client.get("/admin/login")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff" and len(r.headers["x-request-id"]) >= 8


def test_no_credentials_in_frontend_files(project):
    for f in (project / "app").rglob("*"):
        if f.suffix in (".js", ".html"):
            t = f.read_text(errors="ignore")
            for needle in ("Passw0rd", "GROQ_API_KEY", "GEMINI_API_KEY", "gsk_", "AIza"):
                assert needle not in t, f"{needle} found in {f.name}"
