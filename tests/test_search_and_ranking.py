"""Intent parsing, retrieval, ranking and the customer APIs: budgets and exclusions are never violated."""
import pytest


@pytest.fixture(autouse=True)
def _parse(app_module):
    """parse.py lives in the isolated project copy, importable once the app is set up."""
    global parse_query, retrieval_query
    from parse import parse_query, retrieval_query


@pytest.mark.parametrize("q, price", [("laptop under $800", 800), ("headphones below 150 dollars", 150),
                                      ("budget of $1,200 for a laptop", 1200), ("gaming laptop", None)])
def test_budget_is_parsed(q, price):
    assert parse_query(q)["max_price"] == price


@pytest.mark.parametrize("q, cat", [("lightweight laptop for school", "laptops"), ("noise cancelling earbuds", "headphones"),
                                    ("something nice", None)])
def test_category_detection(q, cat):
    assert parse_query(q)["category"] == cat


def test_budget_words_are_removed_from_retrieval_text():
    """'under $100' is a filter. Leaving '100' in the search text matched '100-pack' products before."""
    rq = retrieval_query("wired earbuds under $100")
    assert "100" not in rq and "earbuds" in rq


@pytest.mark.parametrize("q", ["laptop for video editing under $700", "wireless headphones under $60", "16gb ram laptop below $900"])
def test_search_never_shows_products_over_budget(client, q):
    d = client.post("/api/search", json={"query": q, "session_id": "t-budget"}).json()
    budget = parse_query(q)["max_price"]
    assert d["results"], "expected some results"
    assert all(p["price"] <= budget for p in d["results"])


def test_excluded_brand_never_appears(client):
    d = client.post("/api/search", json={"query": "noise cancelling headphones", "session_id": "t-excl",
                                         "prefs": {"exclude_brands": ["sony"]}}).json()
    assert d["results"] and all((p["brand"] or "").lower() != "sony" for p in d["results"])


def test_ambiguous_query_asks_for_a_category(client):
    d = client.post("/api/search", json={"query": "a good gift for my dad", "session_id": "t-amb"}).json()
    assert d["needs_category"] is True


@pytest.mark.parametrize("body, code", [({"query": "", "session_id": "x"}, 400), ({"query": "x" * 301, "session_id": "x"}, 400),
                                        ({"query": "laptop", "session_id": "x", "category": "phones"}, 400),
                                        ({"query": "laptop", "session_id": "x", "sort": "random"}, 400)])
def test_search_input_validation(client, body, code):
    assert client.post("/api/search", json=body).status_code == code


def test_requirements_report_is_honest_about_missing_specs(client):
    d = client.post("/api/search", json={"query": "laptop with 16gb ram under 3 pounds", "session_id": "t-req", "category": "laptops"}).json()
    statuses = {r["status"] for p in d["results"] for r in p["requirements"]}
    assert statuses <= {"met", "missed", "unknown"}
    for p in d["results"]:
        w = next((s["value"] for s in p["specs"] if s["key"] == "weight_lb"), None)
        req = next((r for r in p["requirements"] if r["key"] == "max_weight_lb"), None)
        if req and w is None:
            assert req["status"] == "unknown"  # a missing spec is never reported as met


def test_ranking_is_deterministic_and_respects_brand_cap(client):
    body = {"query": "gaming laptop", "session_id": "t-det", "category": "laptops"}
    a = [p["id"] for p in client.post("/api/search", json=body).json()["results"]]
    b = [p["id"] for p in client.post("/api/search", json=body).json()["results"]]
    assert a == b
    brands = [p["brand"] for p in client.post("/api/search", json=body).json()["results"][:10]]
    assert max(brands.count(x) for x in set(brands)) <= 3


def test_forced_ranker_flag_overrides_the_ab_split(app_module, client):
    import security
    security.set_flag("ranker_assignment", "B", "test")
    ids = [f"s{i}" for i in range(6)]
    assert {client.post("/api/search", json={"query": "headphones", "session_id": s}).json()["ranker"] for s in ids} == {"B"}
    security.set_flag("ranker_assignment", "ab", "test")
    security._flags_cache.clear()
    assert len({app_module.assign_ranker(s) for s in ids + [f"x{i}" for i in range(20)]}) == 2


def test_feedback_accepts_save_and_rejects_unknown_events(client):
    base = {"session_id": "t-fb", "product_id": "B0H0000001", "category": "headphones"}
    assert client.post("/feedback", json={**base, "event": "save"}).status_code == 200
    assert client.post("/feedback", json={**base, "event": "purchase"}).status_code == 400
    assert client.post("/feedback", json={**base, "event": "click", "session_id": "x" * 65}).status_code == 400


def test_saved_products_lookup_keeps_order_and_skips_unknown_ids(client):
    d = client.get("/api/products?ids=B0H0000002,NOPE,B0L0000001").json()
    assert [p["id"] for p in d["products"]] == ["B0H0000002", "B0L0000001"]


def test_public_pages_do_not_link_to_insights(client):
    for path in ["/", "/search", "/assistant", "/compare", "/saved"]:
        r = client.get(path)
        assert r.status_code == 200 and "/insights" not in r.text
