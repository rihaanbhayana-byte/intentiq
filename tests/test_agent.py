"""Shopping assistant: context across turns, the output safety check, the LLM switch and rate limiting."""
import pytest


def chat(client, sid, msg, reset=False):
    r = client.post("/api/assistant/chat", json={"message": msg, "session_id": sid, "reset": reset})
    assert r.status_code == 200, r.text
    return r.json()


def test_context_is_kept_across_turns(client):
    sid = "t-ctx"
    d1 = chat(client, sid, "laptop for programming under $900", reset=True)
    assert d1["category"] == "laptops" and d1["products"]
    assert all(p["price"] <= 900 for p in d1["products"])
    d2 = chat(client, sid, "no HP")
    assert d2["category"] == "laptops", "category must carry over to the follow-up"
    assert all((p["brand"] or "").lower() != "hp" for p in d2["products"])
    assert all(p["price"] <= 900 for p in d2["products"]), "the budget must carry over too"


def test_cheaper_lowers_the_budget(client):
    sid = "t-cheap"
    d1 = chat(client, sid, "wireless headphones under $300", reset=True)
    d2 = chat(client, sid, "cheaper")
    assert max(p["price"] for p in d2["products"]) <= max(p["price"] for p in d1["products"])


def test_question_about_results_is_answered_from_results(client):
    sid = "t-res"
    chat(client, sid, "noise cancelling headphones under $250", reset=True)
    d = chat(client, sid, "which is cheapest?")
    assert d["mode"] == "results" and d["updated"] is False


def test_unclear_first_message_gets_a_question_not_products(client):
    d = chat(client, "t-unclear", "I need something good for my dad", reset=True)
    assert d["clarify"] is True and not d["products"]


def test_safety_check_flags_invented_refs_ids_and_prices(app_module):
    import pandas as pd
    agent = app_module.agent
    sess = {"results": pd.DataFrame({"product_id": ["B0H0000001", "B0H0000002"]}), "intent": {"max_price": 200},
            "known_prices": {99.99, 149.0}}
    assert agent.verify("Option [1] at $99.99 and [2] at $149 are both under $200.", sess) == []
    problems = agent.verify("Try [3], or B0ZZZZZZZZ for $59.", sess)
    assert len(problems) == 3


def test_llm_switch_off_means_no_llm_calls(app_module, client, monkeypatch):
    import llm
    import security
    calls = []
    monkeypatch.setattr(llm, "available", lambda: [{"name": "fake"}])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(llm.LLMUnavailable("fake")))
    security.set_flag("assistant_llm_enabled", False, "test")
    d = chat(client, "t-flag", "gaming laptop under $1200", reset=True)
    assert calls == [] and d["mode"] == "rules"
    security.set_flag("assistant_llm_enabled", True, "test")
    security._flags_cache.clear()
    d = chat(client, "t-flag2", "gaming laptop under $1200", reset=True)
    assert calls, "with the switch on, the LLM is tried"
    assert d["mode"] == "rules" and d["fallback"] is True, "an LLM failure falls back to rules"


def test_assistant_is_rate_limited_per_ip(client):
    import security
    security.set_flag("chat_rate_limit_per_min", 3, "test")
    codes = [client.post("/api/assistant/chat", json={"message": "headphones", "session_id": "t-rl"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


@pytest.mark.parametrize("msg", ["", "x" * 501])
def test_message_length_is_validated(client, msg):
    assert client.post("/api/assistant/chat", json={"message": msg, "session_id": "t-len"}).status_code == 400


def test_safety_check_also_reads_ref_n_style_references(app_module):
    """The LLM sometimes writes "(ref 3)" instead of "[3]"; invented refs in that style must be caught too."""
    import pandas as pd
    agent = app_module.agent
    sess = {"results": pd.DataFrame({"product_id": ["B0H0000001", "B0H0000002"]}), "intent": {}, "known_prices": {99.99}}
    assert agent.verify("The first one (ref 1) and ref #2 both work.", sess) == []
    assert len(agent.verify("Try (ref 9), or #7.", sess)) == 2
