"""Intent v2: typed extraction, provenance, LLM output validation, honest search responses and request tracing."""
import json

import pytest


@pytest.fixture
def I(app_module):
    import intent
    intent._CACHE.clear()
    return intent


# ---------- rule extractor ----------
def test_flagship_query_keeps_every_need(I):
    it = I.extract("quiet laptop for coding on flights", use_llm=False)
    assert it.category == "laptops"
    needs = {n.name: n.source for n in it.needs}
    assert needs.get("quiet") == "stated", "'quiet' must not be dropped"
    assert {"portability", "battery"} <= set(needs), "flights imply portability and battery"
    ram = it.req("min_ram_gb")
    assert ram and ram.source == "inferred" and ram.because == "coding", "16 GB comes from the use case, not the shopper"
    assert it.unresolved == []


def test_stated_specs_brands_and_exclusions(I):
    it = I.extract("wireless over-ear headphones but not sony or bose under 120", use_llm=False)
    assert it.constraints("stated") == {"wireless": True, "form_factor": "over-ear", "exclude_brands": ["bose", "sony"]}
    assert it.max_price == 120
    it = I.extract("asus laptop with ryzen 7 and 16gb", use_llm=False)
    assert it.constraints("stated") == {"min_ram_gb": 16.0, "brands": ["asus"]}


def test_negation_and_alternatives(I):
    it = I.extract("headphones without noise cancelling for walking", use_llm=False)
    assert it.req("anc").value is False and "noise_cancelling" not in [n.name for n in it.needs]
    it = I.extract("airpods pro alternative under $100", use_llm=False)
    assert not it.req("brands"), "an alternative to AirPods is not a request for Apple"


def test_out_of_scope_and_clarify(I):
    for q in ["gaming monitor 144hz", "best camera for travel vlogging", "laptop bag that fits a 15 inch laptop"]:
        it = I.extract(q, use_llm=False)
        assert it.out_of_scope and it.category is None, q
    it = I.extract("what's good?", use_llm=False)
    assert it.should_clarify and it.clarify_question and it.confidence < 0.5



def test_watching_tv_is_context_not_the_item(I):
    it = I.extract("dad watches TV at night, doesn't want to wake mom, $150", use_llm=False)
    assert not it.out_of_scope and it.category == "headphones"
    assert "tv" in it.use_cases and it.max_price == 150
    assert it.constraints().get("wireless") is True
    for q in ["I want a new TV under $500", "something for my tv"]:
        assert I.extract(q, use_llm=False).out_of_scope, q
    assert I.extract("laptop over $800", use_llm=False).max_price is None, "a floor is not a budget cap"


def test_sleep_gear_ranks_lower_unless_asked():
    import rank
    title = "Sleep Headphones Bluetooth Sleep Mask Wireless Headband"
    assert rank.mismatch(title, "dad watches tv at night, doesn't want to wake mom")[0] < 1
    assert rank.mismatch(title, "headphones for sleeping")[0] == 1

def test_typos_and_implied_category(I):
    it = I.extract("lapotp for colege studnet", use_llm=False)
    assert it.category == "laptops" and it.corrected == {"lapotp": "laptop", "colege": "college", "studnet": "student"}
    it = I.extract("gaming monitor", use_llm=False)
    assert it.corrected == {}, "real words are never 'corrected'"
    assert I.extract("something for my dad who listens to podcasts", use_llm=False).category == "headphones"


def test_unresolved_terms_are_reported(I):
    it = I.extract("15.6 inch laptop with numeric keypad and 512gb", use_llm=False)
    assert "numeric keypad" in it.unresolved
    assert it.confidence < I.extract("15.6 inch laptop with 512gb", use_llm=False).confidence


# ---------- LLM output is validated, not trusted ----------
def test_llm_output_is_grounded(I):
    q = "light laptop for photoshop under $900"
    rules = I.rules_extract(q)
    raw = {"category": "laptops", "max_price": 1200,  # not in the query: must be replaced by the stated $900
           "requirements": [{"key": "min_ram_gb", "value": 32, "source": "stated"},  # 32 never typed -> inferred
                            {"key": "flux_capacitor", "value": True, "source": "stated"},  # unknown key -> dropped
                            {"key": "brands", "value": ["dell"], "source": "stated"}],  # brand never named -> dropped
           "needs": [{"name": "portability", "source": "stated"}, {"name": "teleportation", "source": "stated"}],
           "use_cases": ["video_editing"], "unresolved": ["made up phrase"]}
    it = I.validate_llm(q, raw, rules)
    assert it.max_price == 900
    assert it.req("min_ram_gb").source == "inferred"
    assert it.req("flux_capacitor") is None and it.req("brands") is None
    assert [n.name for n in it.needs] == ["portability"]
    assert it.req("min_storage_gb").source == "inferred", "use-case policy (video editing -> 512 GB) comes from config"
    assert it.unresolved == [], "unresolved phrases must be copied from the query"


def test_llm_failure_falls_back_to_rules(I, monkeypatch):
    import llm
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: (_ for _ in ()).throw(llm.LLMUnavailable("groq: HTTP 429")))
    it = I.extract("quiet laptop for coding", use_llm=True, cache=False)
    assert it.extractor == "rules" and "429" in it.llm_error and it.category == "laptops"


def test_llm_success_path(I, monkeypatch):
    import llm
    reply = {"category": "laptops", "max_price": None, "requirements": [], "use_cases": ["programming"],
             "needs": [{"name": "quiet", "source": "stated", "because": "quiet"}], "unresolved": []}
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: ({"content": json.dumps(reply)}, "fake"))
    it = I.extract("quiet laptop for coding", use_llm=True, cache=False)
    assert it.extractor == "llm" and it.req("min_ram_gb").source == "inferred"


# ---------- search API: honest responses ----------
def search(client, q, **kw):
    r = client.post("/api/search", json={"query": q, "session_id": "t-intent", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_search_reports_provenance_and_stated_counts(client):
    d = search(client, "laptop for programming under $900")
    u = d["understanding"]
    assert u["category"] == "laptops" and u["confidence_label"] in ("high", "medium", "low")
    assert {"key": "min_ram_gb", "source": "inferred"}.items() <= next(r for r in u["requirements"] if r["key"] == "min_ram_gb").items()
    reqs = d["results"][0]["requirements"]
    assert {x["key"]: x["source"] for x in reqs}["min_ram_gb"] == "inferred"
    ms = d["match_summary"]
    assert ms["stated_requirements"] == 1 and ms["inferred"] >= 1
    assert ms["stated_met"] >= ms["all_met"]
    chip = next(c for c in d["chips"] if c.get("key") == "min_ram_gb")
    assert chip["source"] == "inferred"


def test_search_out_of_scope_and_clarify(client):
    d = search(client, "4k tv for the living room")
    assert d["out_of_scope"] is True and "TV" in d["message"] and not d.get("results")
    d = search(client, "what's good?")
    assert d["needs_category"] is True and d["question"]


def test_intent_llm_flag_off_means_no_llm_call(client, monkeypatch):
    import intent
    import llm
    import security
    intent._CACHE.clear()
    calls = []
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(llm.LLMUnavailable("x")))
    security.set_flag("intent_llm_enabled", False, "test")
    search(client, "laptop for coding under $700")
    assert calls == []
    security.set_flag("intent_llm_enabled", True, "test")
    security._flags_cache.clear()
    search(client, "laptop for gaming under $1100")
    assert calls, "with the flag on, the LLM is tried"


# ---------- tracing ----------
def test_search_is_traced_with_spans_and_llm_calls(client, admin_client, monkeypatch):
    import intent
    import llm
    import security
    intent._CACHE.clear()
    security.set_flag("intent_llm_enabled", True, "test")
    reply = {"category": "headphones", "requirements": [{"key": "anc", "value": True, "source": "stated"}],
             "needs": [], "use_cases": [], "unresolved": []}

    def fake_chat(*a, **k):
        llm._report(provider="fake", model="m", purpose=k.get("purpose"), ok=True, cached=False, ms=12.0,
                    prompt_tokens=100, completion_tokens=20, cost_usd=0.00003, error=None)
        return {"content": json.dumps(reply)}, "fake"
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", fake_chat)
    search(client, "noise cancelling headphones for the tracing test")
    d = admin_client.get("/admin/api/traces?kind=search").json()
    t = next(x for x in d["traces"] if "tracing test" in x["query"])
    assert t["extractor"] == "llm" and t["llm_calls"] == 1 and t["prompt_tokens"] == 100
    full = admin_client.get(f"/admin/api/traces/{t['id']}").json()
    assert [s["name"] for s in full["data"]["spans"]][:2] == ["intent", "retrieve_rank"]
    assert full["data"]["llm"][0]["purpose"] == "intent"
    assert admin_client.get("/admin/api/traces?flag=bogus").status_code == 400
    assert admin_client.get("/admin/api/traces/not-an-id").status_code == 400


def test_assistant_turns_are_traced(client, admin_client):
    client.post("/api/assistant/chat", json={"message": "wireless earbuds for the traced gym session", "session_id": "t-tr", "reset": True})
    d = admin_client.get("/admin/api/traces?kind=assistant").json()
    assert any("traced gym" in t["query"] for t in d["traces"])
