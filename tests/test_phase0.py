"""Phase 0: null-safe tool arguments, fallback reasons persisted, LLM retries and cache."""
import io
import json
import sqlite3
import urllib.error


def test_tool_schema_allows_null_for_optional_params():
    import agent
    props = agent.TOOLS[0]["function"]["parameters"]["properties"]
    assert props["min_ram_gb"]["type"] == ["number", "null"]
    assert props["request"]["type"] == "string", "required params stay strict"
    assert agent.clean_args({"a": None, "b": 0, "c": [], "d": "", "e": False}) == {"b": 0, "e": False}


def test_llm_null_arguments_still_search(app_module, monkeypatch):
    """The model sends null for unused filters (the bug that made Groq reject the call); search still runs."""
    import llm
    agent = app_module.agent
    args = {"request": "quiet laptop for coding on flights", "category": "laptops", "min_ram_gb": None,
            "max_weight_lb": None, "max_price": None, "exclude_brands": None, "priorities": None}
    replies = iter([
        {"content": "", "tool_calls": [{"id": "1", "function": {"name": "search_products", "arguments": json.dumps(args)}}]},
        {"content": "Here are some picks: [1] looks good."},
    ])
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: (next(replies), "fake"))
    out = agent.respond("p0-null", "quiet laptop for coding on flights", reset=True, mode="llm")
    assert out["mode"] == "llm" and out["fallback_reason"] is None
    assert out["results"] is not None and len(out["results"]) > 0


def test_fallback_reason_is_stored_and_grouped(app_module, client, admin_client, monkeypatch):
    import llm
    import security
    security.set_flag("assistant_llm_enabled", True, "test")
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: (_ for _ in ()).throw(
        llm.LLMUnavailable("groq: HTTP 429 rate limit reached")))
    r = client.post("/api/assistant/chat", json={"message": "gaming laptop under $1000", "session_id": "p0-fb", "reset": True})
    assert r.status_code == 200 and r.json()["fallback"] is True
    con = sqlite3.connect(app_module.DB)
    detail = con.execute("SELECT detail FROM events WHERE event='llm_fallback' AND session_id='p0-fb'").fetchone()[0]
    con.close()
    assert "429" in detail
    d = admin_client.get("/admin/api/agent").json()
    assert any(x["reason"] == "Rate limited" for x in d["fallback_reasons"])


def test_old_event_log_is_migrated(app_module, tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, session_id TEXT, ranker TEXT, event TEXT,"
                " query TEXT, category TEXT, product_id TEXT, position INTEGER)")
    con.commit()
    con.close()
    monkeypatch.setattr(app_module, "DB", db)
    app_module.log_events([(1.0, "s", "A", "search", "q", "laptops", "", None)])
    cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(events)")}
    assert "detail" in cols


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _ok(text="hi"):
    return _Resp(json.dumps({"choices": [{"message": {"content": text}}],
                             "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode())


def test_llm_retries_rate_limits_then_succeeds(monkeypatch, tmp_path):
    import llm
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_cooldown", {})
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    calls = []

    def fake_open(req, timeout=None):
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.HTTPError(req.full_url, 429, "slow down", {"retry-after": "1"}, io.BytesIO(b"limit"))
        return _ok("done")

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_open)
    seen = []
    llm.LISTENERS.append(seen.append)
    try:
        msg, who = llm.chat([{"role": "user", "content": "x"}], retries=3, deadline=60)
    finally:
        llm.LISTENERS.remove(seen.append)
    assert msg["content"] == "done" and who == "groq" and len(calls) == 3
    assert [s["ok"] for s in seen] == [False, False, True]
    assert seen[-1]["prompt_tokens"] == 10 and seen[-1]["cost_usd"] > 0


def test_llm_cache_avoids_repeat_calls(monkeypatch, tmp_path):
    import llm
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(llm, "CACHE_DB", tmp_path / "cache.db")
    monkeypatch.setattr(llm, "_cooldown", {})
    calls = []
    monkeypatch.setattr(llm.urllib.request, "urlopen", lambda req, timeout=None: calls.append(1) or _ok("cached"))
    m = [{"role": "user", "content": "same"}]
    a = llm.chat(m, cache=True, purpose="t")
    b = llm.chat(m, cache=True, purpose="t")
    assert a == b and len(calls) == 1
