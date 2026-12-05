"""Product discovery API for the redesigned frontend (pages + /api/*).

Built on the existing pieces: parse.py (intent), search.py (bm25 / vector / hybrid), rank.py (scoring),
agent.py (assistant). Nothing here invents products, specs or metrics: every value comes from the
catalog, the ranker, the event log or the saved evaluation files.
"""
import json
import os
import math
import re
import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from parse import CONFIGS, add, any_has, detect_category, explicit_headphones, explicit_laptop, merge, parse_price, retrieval_query
from rank import rank
from requirements import cpu_name, derived, report, satisfied, val
import intent as intent_v2
import security
import tracing

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
EVAL = ROOT / "eval"
router = APIRouter()
CTX = {}  # filled by setup(): searcher, agent, cat_mean, log_events, assign_ranker, db

DATA_NOTE = ("Products, prices and ratings come from the public Amazon Reviews 2023 dataset (McAuley Lab). "
             "Prices are historical 2023 listings, not current prices, and IntentIQ is not a store.")
CAT_LABEL = {"laptops": "Laptops", "headphones": "Headphones"}
SORTS = {"relevance": ("final", False), "price_asc": ("price", True), "price_desc": ("price", False),
         "rating": ("bayes", False), "reviews": ("num_ratings", False)}
CONSTRAINT_KEYS = ["min_ram_gb", "min_storage_gb", "max_weight_lb", "screen_in", "needs_gpu", "anc", "wireless", "wired", "form_factor"]

# Curated collections are rules over the catalog, not hand-picked products. Counts are computed live.
COLLECTIONS = [
    {"id": "ultralight", "prompt": "Find me an ultralight laptop I can carry all day", "category": "laptops", "title": "Ultralight laptops", "blurb": "Under 3.5 lb for carrying all day",
     "query": "lightweight laptop", "filters": {"max_weight": 3.5}},
    {"id": "creators", "prompt": "A laptop with room for video editing", "category": "laptops", "title": "16 GB+ for creators", "blurb": "Room for editing and multitasking",
     "query": "laptop for video editing", "filters": {"min_ram": 16}},
    {"id": "gaming", "prompt": "A gaming laptop with a real graphics card", "category": "laptops", "title": "Gaming laptops", "blurb": "Dedicated graphics cards",
     "query": "gaming laptop", "filters": {"gpu": True}},
    {"id": "budget", "prompt": "A dependable laptop for under $500", "category": "laptops", "title": "Laptops under $500", "blurb": "Everyday work on a budget",
     "query": "laptop under $500", "filters": {}},
    {"id": "anc", "prompt": "Headphones that block out a noisy commute", "category": "headphones", "title": "Noise cancelling", "blurb": "Quiet flights and commutes",
     "query": "noise cancelling headphones", "filters": {"anc": True}},
    {"id": "earbuds", "prompt": "Wireless earbuds for everyday listening", "category": "headphones", "title": "Wireless earbuds", "blurb": "Small, cable-free, everyday",
     "query": "wireless earbuds", "filters": {"form": ["in-ear"], "connection": ["wireless", "both"]}},
    {"id": "overear", "prompt": "Comfortable over-ear headphones for long sessions", "category": "headphones", "title": "Over-ear headphones", "blurb": "Comfort for long listening",
     "query": "over-ear headphones", "filters": {"form": ["over-ear"]}},
    {"id": "studio", "prompt": "Wired headphones for mixing and calls", "category": "headphones", "title": "Wired studio", "blurb": "For mixing, monitoring and calls",
     "query": "wired studio headphones", "filters": {"connection": ["wired", "both"]}},
]
EXAMPLES = [
    "Lightweight laptop for my MBA with some video editing, under $1,000",
    "Noise cancelling headphones for flights and commuting",
    "Wireless earbuds for the gym under $50",
    "Gaming laptop with 16GB RAM under $1,200",
    "Laptop for programming under $1,500",
    "Wired studio headphones under $200",
]


def setup(**kw):
    CTX.update(kw)
    df = CTX["searcher"].df
    CTX["prior"] = df.groupby("category")["avg_rating"].mean().to_dict()
    CTX["by_id"] = {str(pid): i for i, pid in enumerate(df["product_id"].astype(str))}


# ---------- serialization ----------
def bayes(r, prior):
    v = float(val(r.get("num_ratings")) or 0)
    a = float(val(r.get("avg_rating")) or prior)
    return (v / (v + 50)) * a + (50 / (v + 50)) * prior


def spec_list(r):
    """Specs for display. Missing values are returned as None and shown as 'Not listed'."""
    cat = r["category"]
    d = derived(r)
    if cat == "laptops":
        rows = [("processor", "Processor", d["cpu_name"], None), ("cpu_tier", "CPU class", d["cpu_tier"], None),
                ("ram_gb", "Memory", val(r.get("ram_gb")), "GB"), ("storage_gb", "Storage", val(r.get("storage_gb")), "GB"),
                ("screen_in", "Screen", val(r.get("screen_in")), "in"), ("weight_lb", "Weight", val(r.get("weight_lb")), "lb"),
                ("gpu", "Graphics", val(r.get("gpu")), None), ("os", "Operating system", val(r.get("os")), None),
                ("battery_hours", "Battery (listed)", d["battery_hours"], "hrs")]
    else:
        anc = val(r.get("has_anc"))
        rows = [("form_factor", "Type", val(r.get("form_factor")), None), ("connection", "Connection", val(r.get("connection")), None),
                ("has_anc", "Noise cancelling", None if anc is None else ("Yes" if anc else "No"), None),
                ("battery_hours", "Playtime (listed)", d["battery_hours"], "hrs"), ("weight_lb", "Weight", val(r.get("weight_lb")), "lb"),
                ("color", "Color", val(r.get("color")), None)]
    out = []
    for key, label, v, unit in rows:
        if isinstance(v, float):
            v = round(v, 2)
        out.append({"key": key, "label": label, "value": v, "unit": unit})
    return out


# ---------- product imagery ----------
CUTOUT_DIR = Path(os.environ.get("IQ_DATA_DIR", ROOT / "data")) / "images" / "cutouts"


def cutout_url(pid):
    """URL of the transparent cut-out made by src/cutouts.py, or None (the UI then uses the original photo on a
    tinted tile). Checked on disk each time, so cut-outs appear as the offline job produces them."""
    pid = str(pid)
    return f"/media/cutouts/{pid}.webp" if re.fullmatch(r"[A-Z0-9]{10}", pid) and (CUTOUT_DIR / f"{pid}.webp").exists() else None


def product(r, intent=None, detail=False):
    cat = r["category"]
    prior = CTX["prior"].get(cat, 4.2)
    p = {
        "id": str(r["product_id"]), "category": cat, "title": str(r["title"]), "brand": val(r.get("brand")),
        "price": val(r.get("price")), "price_note": "2023 listed price",
        "rating": val(r.get("avg_rating")), "reviews": int(val(r.get("num_ratings")) or 0),
        "image": val(r.get("image_url")), "cutout": cutout_url(r["product_id"]), "url": f"https://www.amazon.com/dp/{r['product_id']}",
        "specs": spec_list(r), "adjusted_rating": round(bayes(r, prior), 2),
    }
    if "final" in r.index:
        p["score"] = round(float(r["final"]), 4)
        p["why"] = [x for x in str(r.get("why") or "").split(" | ") if x]
        bd = r.get("breakdown")
        p["breakdown"] = bd if isinstance(bd, dict) else None
    if intent is not None:
        p["requirements"] = report(r, intent, cat)
    if detail:
        feats = val(r.get("features"))
        p["features"] = [str(f)[:300] for f in (list(feats) if feats is not None else [])][:8]
        desc = val(r.get("description"))
        p["description"] = str(desc)[:900] if desc else None
    return p


# ---------- intent with editable preferences ----------
def build_intent(text, cat, prefs=None):
    """Rule-based Intent v2 for a known category, plus shopper edits from the chips (no LLM call)."""
    return intent_v2.apply_prefs(intent_v2.extract(text, use_llm=False, category=cat).to_legacy(), prefs)


def build_intent_v1(text, cat, prefs=None):
    """Pre-v2 logic, kept only for reference. Same as parse_query/agent.intent_for, plus chip edits."""
    prefs = prefs or {}
    t = text.lower()
    cfg = CONFIGS[cat]
    skip = set(prefs.get("drop_use_cases") or [])
    out = {"category": cat, "max_price": parse_price(t), "use_cases": [], "priorities": [], "constraints": {}, "text": t}
    c = out["constraints"]
    for name, uc in cfg["use_cases"].items():
        if name in skip or not any_has(t, uc["triggers"]):
            continue
        out["use_cases"].append(name)
        add(out["priorities"], uc.get("priorities", []))
        for k, v in uc.get("requires", {}).items():
            merge(c, k, v)
    for name, words in cfg["priorities"].items():
        if any_has(t, words):
            add(out["priorities"], [name])
    if cat == "laptops":
        explicit_laptop(t, c)
    else:
        explicit_headphones(t, c, out["priorities"])
    for k in prefs.get("remove") or []:
        if k == "max_price":
            out["max_price"] = None
        c.pop(k, None)
        if k in out["priorities"]:
            out["priorities"].remove(k)
    for k, v in (prefs.get("set") or {}).items():
        if v in (None, "", False):
            continue
        if k == "max_price":
            out["max_price"] = float(v)
        elif k in CONSTRAINT_KEYS:
            c[k] = float(v) if k in ("min_ram_gb", "min_storage_gb", "max_weight_lb", "screen_in") else v
            if k == "wireless":
                c.pop("wired", None)
            if k == "wired":
                c.pop("wireless", None)
    out["exclude_brands"] = sorted({str(b).lower() for b in prefs.get("exclude_brands") or []})
    return out


USE_LABEL = {"student": "Student", "video_editing": "Video editing", "gaming": "Gaming", "office": "Office work",
             "travel": "Travel", "programming": "Programming", "workout": "Workouts", "studio": "Studio",
             "calls": "Calls", "sleep": "Sleep"}


def chips(intent):
    """Editable preference chips shown under the search bar."""
    out = []
    if intent.get("max_price"):
        out.append({"kind": "budget", "key": "max_price", "label": f"Under ${intent['max_price']:,.0f}", "value": intent["max_price"]})
    for u in intent.get("use_cases", []):
        out.append({"kind": "use_case", "key": u, "label": USE_LABEL.get(u, u.replace("_", " ").title())})
    for r in report({"price": None, "category": intent["category"]}, {**intent, "max_price": None, "exclude_brands": []}, intent["category"]):
        out.append({"kind": "requirement", "key": r["key"], "label": r["label"], "value": intent["constraints"].get(r["key"]),
                    "source": r.get("source", "stated")})
    for p in intent.get("priorities", []):
        if p == "noise_cancelling" and intent["constraints"].get("anc"):
            continue
        out.append({"kind": "priority", "key": p, "label": "Prefers " + p.replace("_", " "),
                    "source": (intent.get("needs_source") or {}).get(p, "stated")})
    for b in intent.get("exclude_brands", []):
        out.append({"kind": "exclude_brand", "key": b, "label": f"Not {b.upper() if len(b) <= 3 else b.title()}"})
    return out


# ---------- filters, facets, sorting ----------
def apply_filters(df, f, cat):
    m = pd.Series(True, index=df.index)
    if f.get("brands"):
        m &= df["brand"].astype(str).isin(f["brands"])
    if f.get("price_min") is not None:
        m &= df["price"] >= float(f["price_min"])
    if f.get("price_max") is not None:
        m &= df["price"] <= float(f["price_max"])
    if f.get("min_rating"):
        m &= df["avg_rating"] >= float(f["min_rating"])
    if cat == "laptops":
        if f.get("min_ram"):
            m &= df["ram_gb"].fillna(0) >= float(f["min_ram"])
        if f.get("min_storage"):
            m &= df["storage_gb"].fillna(0) >= float(f["min_storage"])
        if f.get("max_weight"):
            m &= df["weight_lb"].notna() & (df["weight_lb"] <= float(f["max_weight"]))
        if f.get("screens"):
            sizes = [float(s) for s in f["screens"]]
            m &= df["screen_in"].apply(lambda v: v is not None and not pd.isna(v) and any(abs(v - s) <= 0.7 for s in sizes))
        if f.get("gpu"):
            from rank import GPU
            m &= (df["gpu"].fillna("").astype(str) + " " + df["title"].astype(str)).str.contains(GPU)
    else:
        if f.get("form"):
            m &= df["form_factor"].isin(f["form"])
        if f.get("connection"):
            m &= df["connection"].isin(f["connection"])
        if f.get("anc"):
            m &= df["has_anc"].fillna(False).astype(bool)
    return df[m]


def facets(df, cat):
    out = {"brands": [{"value": b, "count": int(n)} for b, n in df["brand"].astype(str).value_counts().head(14).items()]}
    if len(df):
        out["price"] = {"min": float(df["price"].min()), "max": float(df["price"].max())}
    out["rating"] = [{"value": v, "count": int((df["avg_rating"] >= v).sum())} for v in (4.5, 4.0, 3.5)]
    if cat == "laptops":
        out["ram"] = [{"value": v, "count": int((df["ram_gb"].fillna(0) >= v).sum())} for v in (8, 16, 32)]
        out["storage"] = [{"value": v, "count": int((df["storage_gb"].fillna(0) >= v).sum())} for v in (256, 512, 1000)]
        out["weight"] = [{"value": v, "count": int((df["weight_lb"].notna() & (df["weight_lb"] <= v)).sum())} for v in (3.0, 3.5, 4.0)]
        out["screens"] = [{"value": s, "count": int(df["screen_in"].apply(lambda x: not pd.isna(x) and abs(x - s) <= 0.7).sum())} for s in (13.3, 14.0, 15.6, 17.3)]
        from rank import GPU
        out["gpu"] = int((df["gpu"].fillna("").astype(str) + " " + df["title"].astype(str)).str.contains(GPU).sum())
    else:
        out["form"] = [{"value": v, "count": int(n)} for v, n in df["form_factor"].dropna().value_counts().items()]
        out["connection"] = [{"value": v, "count": int(n)} for v, n in df["connection"].dropna().value_counts().items()]
        out["anc"] = int(df["has_anc"].fillna(False).astype(bool).sum())
    return out


def ranked_candidates(query, cat, intent, ranker, pool=150):
    """Retrieve + rank, with stage timings. Returns (ranked DataFrame, stages)."""
    s = CTX["searcher"]
    stages = []
    t = time.perf_counter()
    cand = s.search(retrieval_query(query), cat, intent["max_price"], k=pool, mode="hybrid")
    stages.append({"stage": "Hybrid retrieval", "ms": round((time.perf_counter() - t) * 1000, 1),
                   "detail": f"{len(cand)} candidates from keyword + semantic search" + (f", under ${intent['max_price']:,.0f}" if intent["max_price"] else "")})
    if intent.get("exclude_brands") and len(cand):
        cand = cand[~cand["brand"].astype(str).str.lower().isin(intent["exclude_brands"])]
    if cand.empty:
        return cand, stages
    t = time.perf_counter()
    out = rank(cand, intent, cat, CTX["cat_mean"][cat], ranker, k=len(cand), brand_cap=3)
    out = out.assign(bayes=[bayes(r, CTX["prior"][cat]) for _, r in out.iterrows()])
    stages.append({"stage": f"Ranking (ranker {ranker})", "ms": round((time.perf_counter() - t) * 1000, 1),
                   "detail": "spec fit, priorities, quality, relevance" + (", popularity" if ranker == "A" else "")})
    return out, stages


# ---------- pages ----------
PAGES = {"/": "home.html", "/search": "search.html", "/assistant": "assistant.html", "/compare": "compare.html", "/saved": "saved.html"}
for _path, _file in PAGES.items():
    def _page(_file=_file):
        return FileResponse(APP / _file)
    router.add_api_route(_path, _page, methods=["GET"], include_in_schema=False)


@router.get("/insights", include_in_schema=False)
def old_insights():
    return RedirectResponse("/admin/evaluation")  # moved into the signed-in IntentIQ Console


@router.get("/agent", include_in_schema=False)
def old_agent():
    return RedirectResponse("/assistant")


@router.get("/classic", include_in_schema=False)
def classic():
    return RedirectResponse("/")  # the pre-v5 single page was retired in the Aurora redesign


# ---------- catalog endpoints ----------
@router.get("/api/meta")
def meta():
    df = CTX["searcher"].df
    cats = []
    for c, g in df.groupby("category"):
        cats.append({"id": c, "label": CAT_LABEL.get(c, c.title()), "count": int(len(g)),
                     "price_min": float(g["price"].min()), "price_median": float(g["price"].median()), "price_max": float(g["price"].max()),
                     "brands": int(g["brand"].nunique())})
    return {"categories": cats, "total": int(len(df)), "examples": EXAMPLES, "data_note": DATA_NOTE,
            "llm": bool(CTX["agent"] and __import__("llm").available() and security.get_flag("assistant_llm_enabled"))}


def _top(df, n=8, min_reviews=100):
    g = df[df["num_ratings"] >= min_reviews]
    if len(g) < n:
        g = df
    prior = CTX["prior"].get(df["category"].iloc[0], 4.2) if len(df) else 4.2
    # bayes() on whole columns (same formula; row-by-row iterrows took seconds on the full catalog)
    v = pd.to_numeric(g["num_ratings"], errors="coerce").fillna(0)
    v = v.where(v != 0, 0.0).astype(float)
    a = pd.to_numeric(g["avg_rating"], errors="coerce").fillna(0).astype(float)
    a = a.where(a != 0, prior)
    g = g.assign(_b=(v / (v + 50)) * a + (50 / (v + 50)) * prior).sort_values("_b", ascending=False, kind="stable")
    # at most 2 per brand so a section isn't one brand
    rows, counts = [], {}
    for _, r in g.iterrows():
        b = str(r["brand"]).lower()
        if counts.get(b, 0) >= 2:
            continue
        counts[b] = counts.get(b, 0) + 1
        rows.append(r)
        if len(rows) == n:
            break
    return rows


_FEATURED: dict | None = None


@router.get("/api/featured")
def featured():
    """Home-page collections and rails. The catalog only changes on deploy, so this is computed
    once per process; with _top() vectorized it takes well under a second, so the "Start from
    an intent" cards no longer sit as skeletons for several seconds."""
    global _FEATURED
    if _FEATURED is None:
        _FEATURED = compute_featured()
    return _FEATURED


def compute_featured():
    df = CTX["searcher"].df
    out = {"collections": [], "sections": []}
    used = set()
    for col in COLLECTIONS:
        sub = df[df["category"] == col["category"]]
        if col["id"] == "budget":
            sub = sub[sub["price"] <= 500]
        sub = apply_filters(sub, col["filters"], col["category"])
        if sub.empty:
            continue
        cover = next((r for r in _top(sub, 12) if val(r.get("image_url")) and val(r.get("image_url")) not in used), None)
        image = val(cover.get("image_url")) if cover is not None else None
        used.add(image)
        out["collections"].append({**col, "count": int(len(sub)), "image": image,
                                   "cutout": cutout_url(cover["product_id"]) if cover is not None else None})
    plan = [("Highly rated laptops", "Adjusted for number of reviews", "laptops", {}),
            ("Highly rated noise cancelling", "Real ratings from 2023 buyers", "headphones", {"anc": True}),
            ("Light laptops under $800", "Under 3.5 lb and $800", "laptops", {"max_weight": 3.5, "price_max": 800}),
            ("Wireless earbuds under $50", "Best-reviewed budget picks", "headphones", {"form": ["in-ear"], "connection": ["wireless", "both"], "price_max": 50})]
    for title, sub_t, cat, f in plan:
        sub = apply_filters(df[df["category"] == cat], f, cat)
        if len(sub):
            out["sections"].append({"title": title, "subtitle": sub_t, "category": cat, "filters": f,
                                    "products": [product(r) for r in _top(sub)]})
    return out


@router.get("/api/products")
def products_by_id(ids: str = ""):
    """Several products at once, in the order asked (used by Saved products)."""
    out = []
    for pid in [i for i in ids.split(",") if i][:48]:
        i = CTX["by_id"].get(pid)
        if i is not None:
            out.append(product(CTX["searcher"].df.iloc[i], None))
    return {"products": out}


@router.get("/api/product/{pid}")
def product_detail(pid: str, q: str = ""):
    i = CTX["by_id"].get(pid)
    if i is None:
        raise HTTPException(404, "Product not found.")
    s = CTX["searcher"]
    r = s.df.iloc[i]
    intent = build_intent(q, r["category"]) if q else None
    similar = s.search(str(r["title"])[:120], r["category"], None, k=7, mode="vector")
    similar = [product(x) for _, x in similar.iterrows() if str(x["product_id"]) != pid][:6]
    return {"product": product(r, intent, detail=True), "similar": similar, "data_note": DATA_NOTE}


# ---------- search ----------
class Prefs(BaseModel):
    set: dict = {}
    remove: list = []
    drop_use_cases: list = []
    exclude_brands: list = []


class SearchV2(BaseModel):
    query: str
    session_id: str
    category: str | None = None
    prefs: Prefs = Prefs()
    filters: dict = {}
    sort: str = "relevance"
    limit: int = 24


@router.post("/api/search")
def search_v2(req: SearchV2, request: Request):
    q = req.query.strip()
    if not 1 <= len(q) <= 300:
        raise HTTPException(400, "Please enter 1 to 300 characters.")
    if req.category not in (None, "", "laptops", "headphones"):
        raise HTTPException(400, "Unknown category.")
    if req.sort not in SORTS:
        raise HTTPException(400, "Unknown sort option.")
    if len(req.session_id) > 64:
        raise HTTPException(400, "Bad request.")
    ranker = CTX["assign_ranker"](req.session_id)
    rid = getattr(request.state, "request_id", None)
    with tracing.start("search", q, req.session_id, rid) as tr:
        return _search(req, q, ranker, tr)


def _search(req, q, ranker, tr):
    t0 = time.perf_counter()
    stages = []
    with tr.span("intent") as sp:
        it = intent_v2.extract(q, use_llm=security.get_flag("intent_llm_enabled"), category=req.category or None)
        sp.update(extractor=it.extractor, confidence=it.confidence)
    understanding = it.to_public()
    tr.set(intent={**understanding, "query": q}, fallback=it.llm_error)
    stages.append({"stage": "Intent extraction", "ms": round(it.ms, 1),
                   "detail": ("LLM" if it.extractor == "llm" else "Rules" + (" (LLM unavailable)" if it.llm_error else ""))
                   + f", confidence {it.confidence_label}"})
    now = time.time()
    if it.out_of_scope:
        CTX["log_events"]([(now, req.session_id, ranker, "out_of_scope", q, "", "", None, it.wanted_item)])
        tr.set(n_results=0)
        cats = ", ".join(c["label"] for c in _category_list())
        return {"query": q, "out_of_scope": True, "needs_category": False, "understanding": understanding,
                "message": f"IntentIQ doesn't carry {it.wanted_item or 'that'} yet. Right now it covers {cats}.",
                "categories": _category_list()}
    if it.category is None:
        CTX["log_events"]([(now, req.session_id, ranker, "needs_category", q, "", "", None)])
        tr.set(n_results=0, clarify=True)
        return {"query": q, "needs_category": True, "understanding": understanding,
                "question": it.clarify_question, "categories": _category_list()}
    cat = it.category
    intent = intent_v2.apply_prefs(it.to_legacy(), req.prefs.model_dump())
    with tr.span("retrieve_rank"):
        ranked, st = ranked_candidates(q, cat, intent, ranker)
    stages += st
    t = time.perf_counter()
    total = len(ranked)
    fac = facets(ranked, cat) if total else {}
    shown = apply_filters(ranked, req.filters, cat) if total else ranked
    col, asc = SORTS[req.sort]
    if total and req.sort != "relevance":
        shown = shown.sort_values(col, ascending=asc, kind="stable")
    shown = shown.head(max(1, min(req.limit, 48)))
    results = [dict(product(r, intent), position=n) for n, (_, r) in enumerate(shown.iterrows(), 1)]
    stages.append({"stage": "Filters and sorting", "ms": round((time.perf_counter() - t) * 1000, 1),
                   "detail": f"{len(results)} shown, sorted by {req.sort.replace('_', ' ')}"})
    ms = round((time.perf_counter() - t0) * 1000, 1)
    rows = [(now, req.session_id, ranker, "search", q, cat, "", None, it.extractor)]
    if not results:
        rows.append((now, req.session_id, ranker, "zero_result", q, cat, "", None))
    if it.llm_error:
        rows.append((now, req.session_id, ranker, "intent_fallback", q, cat, "", None, it.llm_error[:500]))
    rows += [(now, req.session_id, ranker, "impression", q, cat, p["id"], p["position"]) for p in results]
    CTX["log_events"](rows)
    top = results[:10]
    stated_met = sum(satisfied(p["requirements"], "stated") for p in top)
    all_met = sum(satisfied(p["requirements"]) for p in top)
    n_stated = sum(1 for k in (intent["constraints"] or {}) if k not in intent.get("inferred", [])) + bool(intent.get("max_price")) + bool(intent.get("exclude_brands"))
    tr.set(category=cat, n_results=len(results), top=[p["id"] for p in top], ranker=ranker)
    return {"query": q, "needs_category": False, "out_of_scope": False, "category": cat,
            "intent": {k: v for k, v in intent.items() if k != "text"}, "understanding": understanding,
            "chips": chips(intent), "ranker": ranker, "stages": stages, "latency_ms": ms, "total_candidates": total,
            "total_matches": int(len(apply_filters(ranked, req.filters, cat))) if total else 0, "facets": fac,
            "results": results, "sort": req.sort,
            "match_summary": {"shown": len(top), "stated_requirements": n_stated, "stated_met": stated_met,
                              "all_met": all_met, "inferred": len(intent.get("inferred") or []),
                              "unresolved": it.unresolved},
            "top10_all_met": stated_met, "data_note": DATA_NOTE}


def _category_list():
    return [{"id": c, "label": l} for c, l in CAT_LABEL.items()]


# ---------- comparison ----------
class CompareReq(BaseModel):
    ids: list[str]
    query: str = ""
    session_id: str = ""


def _strengths(products, rows, cat):
    """Strengths and weaknesses grounded only in values the catalog lists."""
    out = {p["id"]: {"strengths": [], "weaknesses": []} for p in products}

    def best(key, label, fmt, higher=True, weak_label=None):
        vals = [(p["id"], v) for p, v in zip(products, (key(r) for r in rows)) if v is not None]
        if len(vals) < 2 or len({v for _, v in vals}) < 2:
            return
        top = max(vals, key=lambda x: x[1]) if higher else min(vals, key=lambda x: x[1])
        low = min(vals, key=lambda x: x[1]) if higher else max(vals, key=lambda x: x[1])
        out[top[0]]["strengths"].append(f"{label} of the {len(products)} ({fmt(top[1])})")
        if weak_label:
            out[low[0]]["weaknesses"].append(f"{weak_label} ({fmt(low[1])})")

    best(lambda r: val(r.get("price")), "Lowest 2023 price", lambda v: f"${v:,.0f}", higher=False, weak_label="Highest price")
    best(lambda r: bayes(r, CTX["prior"][cat]), "Best review-adjusted rating", lambda v: f"{v:.2f}", weak_label="Lowest review-adjusted rating")
    best(lambda r: val(r.get("num_ratings")), "Most reviews", lambda v: f"{int(v):,}")
    if cat == "laptops":
        best(lambda r: val(r.get("ram_gb")), "Most memory", lambda v: f"{v:g} GB", weak_label="Least memory")
        best(lambda r: val(r.get("storage_gb")), "Most storage", lambda v: f"{v:g} GB", weak_label="Least storage")
        best(lambda r: val(r.get("weight_lb")), "Lightest", lambda v: f"{v:.1f} lb", higher=False, weak_label="Heaviest")
        best(lambda r: derived(r)["cpu_tier_score"], "Fastest CPU class", lambda v: {1.0: "top tier", .85: "fast", .65: "mid-range", .35: "entry-level", .1: "basic"}.get(v, f"{v}"), weak_label="Slowest CPU class")
    best(lambda r: derived(r)["battery_hours"], "Longest listed battery", lambda v: f"{v:g} hrs")
    for p, r in zip(products, rows):
        w = out[p["id"]]["weaknesses"]
        if int(val(r.get("num_ratings")) or 0) < 30:
            w.append(f"Only {int(val(r.get('num_ratings')) or 0)} ratings, so the score is less certain")
        missing = [s["label"] for s in p["specs"] if s["value"] in (None, "") and s["key"] not in ("battery_hours", "cpu_tier")]
        if missing:
            w.append("Not listed: " + ", ".join(missing[:3]))
        tier = derived(r)["cpu_tier"] if cat == "laptops" else None
        if tier and derived(r)["cpu_tier_score"] <= 0.35 and not any(x.startswith("Slowest CPU") for x in w):
            w.append(f"{tier.replace(' CPU', '').capitalize()} processor")
        if cat == "headphones" and val(r.get("has_anc")) is False:
            w.append("No noise cancelling listed")
    return out


@router.post("/api/compare")
def compare_v2(req: CompareReq):
    ids = [i for i in dict.fromkeys(req.ids) if i][:4]
    rows = [CTX["searcher"].df.iloc[CTX["by_id"][i]] for i in ids if i in CTX["by_id"]]
    if len(rows) < 2:
        raise HTTPException(400, "Choose at least 2 products to compare.")
    cats = {r["category"] for r in rows}
    if len(cats) > 1:
        raise HTTPException(400, "You can only compare products from the same category.")
    cat = cats.pop()
    intent = build_intent(req.query, cat) if req.query.strip() else build_intent("", cat)
    cand = pd.DataFrame(rows).assign(score=1.0)
    ranker = CTX["assign_ranker"](req.session_id or "compare")
    ranked = rank(cand, intent, cat, CTX["cat_mean"][cat], ranker, k=len(cand), brand_cap=0)
    order = [str(x) for x in ranked["product_id"]]
    by = {str(r["product_id"]): r for _, r in ranked.iterrows()}
    products = [product(by[i], intent, detail=True) for i in ids if i in by]
    sw = _strengths(products, [by[p["id"]] for p in products], cat)
    for p in products:
        p.update(sw[p["id"]])
        p["rank_in_set"] = order.index(p["id"]) + 1
    pick, runner = by[order[0]], by[order[1]]
    pp = next(p for p in products if p["id"] == order[0])
    met = sum(x["status"] == "met" for x in pp.get("requirements", []))
    reasons = []
    if pp.get("requirements"):
        reasons.append(f"meets {met} of {len(pp['requirements'])} of your requirements")
    reasons += [s[0].lower() + s[1:] for s in pp["strengths"][:2]]
    trade = []
    dp = float(val(pick["price"]) or 0) - float(val(runner["price"]) or 0)
    if abs(dp) >= 1:
        trade.append(f"costs ${abs(dp):,.0f} {'more' if dp > 0 else 'less'} than {str(runner['brand'])}'s option")
    if cat == "laptops":
        for col, unit, lab in (("ram_gb", "GB", "memory"), ("weight_lb", "lb", "weight")):
            a, b = val(pick.get(col)), val(runner.get(col))
            if a is not None and b is not None and a != b:
                trade.append(f"{'more' if a > b else 'less'} {lab} ({a:g} vs {b:g} {unit})" if col == "ram_gb" else
                             f"{'heavier' if a > b else 'lighter'} ({a:.1f} vs {b:.1f} lb)")
    rec = {"id": order[0], "title": pp["title"], "reasons": reasons,
           "tradeoffs": trade, "based_on": ("your request: " + req.query.strip()) if req.query.strip() else "overall specs and ratings",
           "method": f"IntentIQ ranker {ranker} applied to these products only"}
    return {"category": cat, "products": products, "recommendation": rec, "chips": chips(intent) if req.query.strip() else [],
            "data_note": DATA_NOTE}


# ---------- assistant ----------
class ChatV2(BaseModel):
    message: str
    session_id: str
    reset: bool = False


def _assistant_payload(sess, out=None):
    intent = sess.get("intent") or None
    df = sess.get("results")
    cat = sess.get("category")
    prods = [dict(product(r, intent), position=n) for n, (_, r) in enumerate(df.iterrows(), 1)] if df is not None and len(df) else []
    return {"category": cat, "intent": {k: v for k, v in (intent or {}).items() if k != "text"} if intent else None,
            "chips": chips(intent) if intent else [], "products": prods}


@router.post("/api/assistant/chat")
def assistant_chat(req: ChatV2, request: Request):
    msg = req.message.strip()
    if not 1 <= len(msg) <= 500:
        raise HTTPException(400, "Please enter 1 to 500 characters.")
    if len(req.session_id) > 64:
        raise HTTPException(400, "Bad request.")
    if security.rate_limited(f"chat:{security.client_ip(request)}", security.get_flag("chat_rate_limit_per_min"), 60):
        raise HTTPException(429, "You're sending messages quickly. Please wait a minute and try again.")
    agent = CTX["agent"]
    ranker = CTX["assign_ranker"](req.session_id)
    with tracing.start("assistant", msg, req.session_id, getattr(request.state, "request_id", None)) as tr:
        out = agent.respond(req.session_id, msg, ranker=ranker, reset=req.reset,
                            mode="auto" if security.get_flag("assistant_llm_enabled") else "rules")
        sess = agent.sessions[req.session_id]
        res = sess.get("results")
        tr.set(category=out.get("category"), extractor=out["mode"], clarify=out["clarify"], fallback=out["fallback_reason"],
               n_results=None if out["results"] is None else len(out["results"]), tools=out["tools"],
               guard_problems=out["guard_problems"], reply=(out["reply"] or "")[:600],
               top=[str(x) for x in res["product_id"].head(10)] if res is not None and len(res) else [])
    pay = _assistant_payload(sess)
    now, cat = time.time(), out.get("category") or ""
    rows = [(now, req.session_id, ranker, "chat_" + out["mode"], msg[:300], cat, "", None)]
    if out["clarify"]:
        rows.append((now, req.session_id, ranker, "clarify", msg[:300], cat, "", None))
    if out["guard"]:
        rows.append((now, req.session_id, ranker, "guard_triggered", msg[:300], cat, "", None, "; ".join(out["guard_problems"])[:500]))
    if out["fallback_reason"]:
        rows.append((now, req.session_id, ranker, "llm_fallback", msg[:300], cat, "", None, out["fallback_reason"][:500]))
    if out["results"] is not None:
        rows += [(now, req.session_id, ranker, "impression", msg[:300], cat, p["id"], p["position"]) for p in pay["products"]]
    CTX["log_events"](rows)
    refs = out.get("compare_refs") or []
    compare_ids = [pay["products"][i - 1]["id"] for i in refs if 1 <= i <= len(pay["products"])]
    return {"reply": out["reply"], "clarify": out["clarify"], "mode": out["mode"], "provider": out["provider"],
            "fallback": bool(out["fallback_reason"]), "guard": out["guard"], "latency_ms": out["latency_ms"],
            "updated": out["results"] is not None, "focus_ref": out.get("focus_ref"), "compare_ids": compare_ids,
            "ranker": ranker, **pay}


class AssistantPrefs(BaseModel):
    session_id: str
    set: dict = {}
    remove: list = []


@router.post("/api/assistant/prefs")
def assistant_prefs(req: AssistantPrefs):
    """Edit the assistant's remembered preferences from the chips, then search again."""
    agent = CTX["agent"]
    sess = agent.sessions.get(req.session_id)
    if not sess or not sess.get("category"):
        raise HTTPException(400, "Start a conversation first.")
    ov = {**sess["overrides"], "exclude_brands": list(sess["overrides"].get("exclude_brands", [])),
          "remove": list(sess["overrides"].get("remove", []))}
    for k in req.remove:
        if k.startswith("brand:"):
            b = k.split(":", 1)[1].lower()
            ov["exclude_brands"] = [x for x in ov["exclude_brands"] if x.lower() != b]
            continue
        ov.pop(k, None)
        if k not in ov["remove"]:
            ov["remove"].append(k)
    for k, v in req.set.items():
        if k == "exclude_brand":
            if str(v).lower() not in [x.lower() for x in ov["exclude_brands"]]:
                ov["exclude_brands"].append(str(v).lower())
            continue
        ov[k] = v
        ov["remove"] = [x for x in ov["remove"] if x != k]
    agent._search(sess, sess["request"], sess["category"], ov, CTX["assign_ranker"](req.session_id))
    return _assistant_payload(sess)


# ---------- insights (evaluation dashboard) ----------
def _read_json(name):
    p = EVAL / name
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, ValueError):
        return None


def _md_table(path):
    """Parse the first markdown table in a file into a list of dicts."""
    if not path.exists():
        return None
    lines = [l for l in path.read_text().splitlines() if l.startswith("|")]
    if len(lines) < 3:
        return None
    head = [h.strip() for h in lines[0].strip("|").split("|")]
    return [dict(zip(head, [c.strip() for c in l.strip("|").split("|")])) for l in lines[2:]]


def insights_summary():
    """Offline and online evaluation summary. Served only through the signed-in console (admin.py)."""
    out = {"offline": {}, "missing": []}
    for src in ("criteria", "llm"):
        j = _read_json(f"results_{src}.json")
        if j:
            out["offline"][src] = j
        else:
            out["missing"].append({"what": f"Offline evaluation ({'rule-based' if src == 'criteria' else 'LLM-judge'} labels)",
                                   "command": "python src/evaluate.py" + (" --labels eval/labels_llm.csv" if src == "llm" else "")})
    agent = _read_json("agent_results.json")
    if agent is None:
        tbl = _md_table(EVAL / "agent_results.md")
        agent = {"table": tbl, "source": "agent_results.md"} if tbl else None
    if agent is None:
        out["missing"].append({"what": "Agent conversation tests", "command": "python src/evaluate_agent.py --mode rules llm"})
    out["agent"] = agent
    jp = EVAL / "judge_agreement.md"
    if jp.exists():
        t = jp.read_text()
        ex = re.search(r"Exact agreement: (\d+)/(\d+)", t)
        w1 = re.search(r"Within one grade: (\d+)/(\d+)", t)
        out["judge"] = {"exact": [int(ex.group(1)), int(ex.group(2))] if ex else None,
                        "within_one": [int(w1.group(1)), int(w1.group(2))] if w1 else None}
    else:
        out["judge"] = None
        out["missing"].append({"what": "LLM judge spot check", "command": "python src/judge.py --check 20"})
    # online events per ranker (real usage of this app)
    online = {}
    try:
        con = CTX["db"]()
        for ranker, event, n in con.execute("SELECT ranker, event, COUNT(*) FROM events GROUP BY ranker, event").fetchall():
            online.setdefault(ranker, {})[event] = n
        sessions = dict(con.execute("SELECT ranker, COUNT(DISTINCT session_id) FROM events GROUP BY ranker").fetchall())
        con.close()
    except sqlite3.Error:
        sessions = {}
    out["online"] = {r: {**ev, "sessions": sessions.get(r, 0),
                         "ctr": round(ev.get("click", 0) / ev["impression"], 4) if ev.get("impression") else None,
                         "helpful_rate": round(ev.get("up", 0) / (ev.get("up", 0) + ev.get("down", 0)), 3) if ev.get("up", 0) + ev.get("down", 0) else None}
                     for r, ev in online.items()}
    golden = EVAL / "golden.yaml"
    if golden.exists():
        import yaml
        g = yaml.safe_load(golden.read_text())
        out["golden"] = [{"id": c["id"], "category": c["category"], "query": c["query"], "must": c.get("must", {}), "nice": c.get("nice", {})} for c in g]
    return out


class TraceReq(BaseModel):
    query: str
    category: str | None = None


def insights_trace(req: TraceReq):
    """Live query inspector. Served only through the signed-in console (admin.py)."""
    """Run one query through every stage with timings: the live query inspector."""
    q = req.query.strip()
    if not 1 <= len(q) <= 300:
        raise HTTPException(400, "Please enter 1 to 300 characters.")
    s = CTX["searcher"]
    stages = []
    t = time.perf_counter()
    cat = req.category or detect_category(q.lower())
    if cat is None:
        return {"query": q, "needs_category": True}
    intent = build_intent(q, cat)
    stages.append({"stage": "Intent extraction", "ms": round((time.perf_counter() - t) * 1000, 2)})
    modes = {}
    for mode, label in (("bm25", "Keyword (BM25)"), ("vector", "Semantic (embeddings)"), ("hybrid", "Hybrid (RRF fusion)")):
        t = time.perf_counter()
        res = s.search(retrieval_query(q), cat, intent["max_price"], k=100 if mode == "hybrid" else 10, mode=mode)
        ms = round((time.perf_counter() - t) * 1000, 2)
        stages.append({"stage": label, "ms": ms})
        top = res.head(10)
        reps = [report(r, intent, cat) for _, r in top.iterrows()]
        modes[mode] = {"label": label, "ms": ms, "count": int(len(res)),
                       "all_met_top10": sum(satisfied(x) for x in reps) if reps else 0,
                       "top": [{"id": str(r["product_id"]), "title": str(r["title"])[:90], "brand": val(r["brand"]), "price": val(r["price"]),
                                "all_met": satisfied(rep)} for (_, r), rep in zip(top.head(5).iterrows(), reps)]}
        if mode == "hybrid":
            hybrid = res
    out = {"query": q, "category": cat, "needs_category": False, "intent": {k: v for k, v in intent.items() if k != "text"},
           "chips": chips(intent), "modes": modes, "stages": stages}
    for ranker in ("A", "B"):
        t = time.perf_counter()
        ranked = rank(hybrid, intent, cat, CTX["cat_mean"][cat], ranker, k=10, brand_cap=3) if len(hybrid) else hybrid
        ms = round((time.perf_counter() - t) * 1000, 2)
        stages.append({"stage": f"Ranker {ranker}", "ms": ms})
        prods = [product(r, intent) for _, r in ranked.iterrows()]
        out[f"ranked_{ranker}"] = {"ms": ms, "all_met_top10": sum(satisfied(p["requirements"]) for p in prods),
                                  "top": prods[:5]}
    out["total_ms"] = round(sum(x["ms"] for x in stages), 1)
    return out
