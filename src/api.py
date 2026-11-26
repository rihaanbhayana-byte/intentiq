"""Step 5: FastAPI backend. Run from anywhere:  uvicorn api:app --app-dir src --reload"""
import hashlib
import os
import sqlite3
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)  # the data paths in search.py are relative to the project root

from parse import parse_query, retrieval_query  # noqa: E402
from rank import rank  # noqa: E402
from search import Searcher  # noqa: E402
import observability  # noqa: E402
import security  # noqa: E402
import tracing  # noqa: E402

DB = ROOT / "data" / "events.db"
app = FastAPI(title="IntentIQ", docs_url=None, redoc_url=None, openapi_url=None)  # no public API explorer
observability.install(app)
searcher = Searcher()
tracing.configure(lambda: db())
CAT_MEAN = searcher.df.groupby("category")["avg_rating"].mean().to_dict()

SPEC_FIELDS = {
    "laptops": [("ram_gb", "RAM (GB)"), ("storage_gb", "Storage (GB)"), ("screen_in", "Screen (in)"),
                ("weight_lb", "Weight (lb)"), ("processor", "Processor"), ("os", "OS")],
    "headphones": [("form_factor", "Type"), ("connection", "Connection"), ("has_anc", "Noise cancelling"),
                   ("weight_lb", "Weight (lb)"), ("color", "Color")],
}


# ---------- helpers ----------
def py(v):
    """Convert numpy/pandas values to plain JSON-safe Python (NaN -> None)."""
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, np.floating):
        v = float(v)
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def card(r):
    cat = r["category"]
    return {
        "product_id": r["product_id"], "category": cat, "title": r["title"], "brand": py(r["brand"]),
        "price": py(r["price"]), "avg_rating": py(r["avg_rating"]), "num_ratings": py(r["num_ratings"]),
        "image_url": py(r["image_url"]),
        "specs": {label: py(r[col]) for col, label in SPEC_FIELDS[cat]},
        "why": py(r.get("why")), "score": py(r.get("final")),
    }


def assign_ranker(session_id):
    """Deterministic 50/50 split: the same visitor always sees the same ranker.
    An admin can force one ranker for everyone with the ranker_assignment setting."""
    forced = security.get_flag("ranker_assignment")
    if forced in ("A", "B"):
        return forced
    return "A" if int(hashlib.md5(session_id.encode()).hexdigest(), 16) % 2 == 0 else "B"


def db():
    con = sqlite3.connect(DB)
    con.execute(
        """CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, session_id TEXT, ranker TEXT, event TEXT,
        query TEXT, category TEXT, product_id TEXT, position INTEGER, detail TEXT)"""
    )
    if "detail" not in {r[1] for r in con.execute("PRAGMA table_info(events)")}:  # migrate older event logs
        con.execute("ALTER TABLE events ADD COLUMN detail TEXT")
    return con


def log_events(rows):
    """Rows are (ts, session_id, ranker, event, query, category, product_id, position[, detail])."""
    rows = [tuple(r) + (None,) * (9 - len(r)) for r in rows]
    con = db()
    con.executemany(
        "INSERT INTO events (ts, session_id, ranker, event, query, category, product_id, position, detail) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        rows,
    )
    con.commit()
    con.close()


@lru_cache(maxsize=512)
def run_search(query, category, ranker):
    """Cached: the same query + category + ranker returns instantly the second time."""
    intent = parse_query(query, default_category=category)
    cat = category or intent["category"]
    if cat is None:
        return {"needs_category": True, "category": None, "intent": intent, "results": []}
    cand = searcher.search(retrieval_query(query), cat, intent["max_price"], k=100, mode="hybrid")
    if cand.empty:
        return {"needs_category": False, "category": cat, "intent": intent, "results": []}
    out = rank(cand, intent, cat, CAT_MEAN[cat], ranker, k=8, brand_cap=3)
    return {"needs_category": False, "category": cat, "intent": intent,
            "results": [card(r) for _, r in out.iterrows()]}


# ---------- endpoints ----------
class SearchReq(BaseModel):
    query: str
    session_id: str
    category: str | None = None


class FeedbackReq(BaseModel):
    session_id: str
    event: str  # click | up | down | compare | save | unsave
    product_id: str
    query: str = ""
    category: str = ""
    position: int | None = None


@app.post("/search")
def search(req: SearchReq):
    q = req.query.strip()
    if not 1 <= len(q) <= 300:
        raise HTTPException(400, "Query must be 1-300 characters.")
    if req.category not in (None, "laptops", "headphones"):
        raise HTTPException(400, "Unknown category.")
    ranker = assign_ranker(req.session_id)

    t0 = time.perf_counter()
    hits_before = run_search.cache_info().hits
    res = run_search(q, req.category, ranker)
    cached = run_search.cache_info().hits > hits_before
    ms = round((time.perf_counter() - t0) * 1000, 1)

    now, cat, sid = time.time(), res.get("category") or "", req.session_id
    rows = [(now, sid, ranker, "search", q, cat, "", None)]
    if res["needs_category"]:
        rows.append((now, sid, ranker, "needs_category", q, cat, "", None))
    elif not res["results"]:
        rows.append((now, sid, ranker, "zero_result", q, cat, "", None))
    for pos, r in enumerate(res["results"], 1):
        rows.append((now, sid, ranker, "impression", q, cat, r["product_id"], pos))
    log_events(rows)
    return {**res, "ranker": ranker, "latency_ms": ms, "cached": cached}


@app.post("/feedback")
def feedback(req: FeedbackReq, request: Request):
    if req.event not in ("click", "up", "down", "compare", "save", "unsave"):
        raise HTTPException(400, "Unknown event.")
    if len(req.session_id) > 64 or len(req.product_id) > 32 or len(req.category) > 20:
        raise HTTPException(400, "Bad request.")
    if security.rate_limited(f"feedback:{security.client_ip(request)}", 240, 60):
        raise HTTPException(429, "Too many requests.")
    log_events([(time.time(), req.session_id, assign_ranker(req.session_id), req.event,
                 req.query[:300], req.category, req.product_id, req.position)])
    return {"ok": True}


def highlights(cards, cat):
    out = []

    def pick(label, key, best, fmt):
        vals = [(key(c), c) for c in cards]
        if any(v is None for v, _ in vals):
            return
        v, c = best(vals, key=lambda t: t[0])
        out.append(f"{label}: {c['brand']} ({fmt(v)})")

    pick("Lowest price", lambda c: c["price"], min, lambda v: f"${v:,.0f}")
    pick("Highest rated", lambda c: c["avg_rating"], max, lambda v: f"{v:.1f} stars")
    if cat == "laptops":
        pick("Most RAM", lambda c: c["specs"]["RAM (GB)"], max, lambda v: f"{v:g} GB")
        pick("Lightest", lambda c: c["specs"]["Weight (lb)"], min, lambda v: f"{v:g} lb")
    return out


@app.get("/compare_legacy")
def compare(ids: str = Query(...)):
    id_list = [i for i in ids.split(",") if i][:3]
    df = searcher.df[searcher.df["product_id"].isin(id_list)]
    if len(df) < 2:
        raise HTTPException(400, "Pick at least 2 products to compare.")
    if df["category"].nunique() > 1:
        raise HTTPException(400, "You can only compare products in the same category.")
    cat = df["category"].iloc[0]
    cards = sorted((card(r) for _, r in df.iterrows()), key=lambda c: id_list.index(c["product_id"]))
    return {"category": cat, "products": cards, "labels": [l for _, l in SPEC_FIELDS[cat]],
            "highlights": highlights(cards, cat)}


# /stats moved behind sign-in: see /admin/api/experiments (Ranking Experiments in the console).


# ---------- Step 7: the chat agent ----------
from agent import Agent  # noqa: E402

agent = Agent(searcher, CAT_MEAN)


class ChatReq(BaseModel):
    message: str
    session_id: str
    reset: bool = False


@app.post("/chat")
def chat(req: ChatReq, request: Request):
    msg = req.message.strip()
    if not 1 <= len(msg) <= 500:
        raise HTTPException(400, "Message must be 1-500 characters.")
    if security.rate_limited(f"chat:{security.client_ip(request)}", security.get_flag("chat_rate_limit_per_min"), 60):
        raise HTTPException(429, "You're sending messages quickly. Please wait a minute.")
    ranker = assign_ranker(req.session_id)
    out = agent.respond(req.session_id, msg, ranker=ranker, reset=req.reset,
                        mode="auto" if security.get_flag("assistant_llm_enabled") else "rules")
    df = out.pop("results")
    cards = [card(r) for _, r in df.iterrows()] if df is not None else []
    now, sid, cat = time.time(), req.session_id, out.get("category") or ""
    rows = [(now, sid, ranker, "chat_" + out["mode"], msg[:300], cat, "", None)]
    if out["clarify"]:
        rows.append((now, sid, ranker, "clarify", msg[:300], cat, "", None))
    if out["guard"]:
        rows.append((now, sid, ranker, "guard_triggered", msg[:300], cat, "", None, "; ".join(out["guard_problems"])[:500]))
    if out["fallback_reason"]:
        rows.append((now, sid, ranker, "llm_fallback", msg[:300], cat, "", None, out["fallback_reason"][:500]))
    for pos, c in enumerate(cards, 1):
        rows.append((now, sid, ranker, "impression", msg[:300], cat, c["product_id"], pos))
    log_events(rows)
    intent = out.get("intent") or None
    if intent:
        intent = {k: v for k, v in intent.items() if v not in (None, [], {})}
    return {"reply": out["reply"], "clarify": out["clarify"], "mode": out["mode"], "provider": out["provider"],
            "fallback_reason": bool(out["fallback_reason"]), "guard": out["guard"], "category": out["category"],
            "intent": intent, "results": cards, "ranker": ranker, "latency_ms": out["latency_ms"]}


# ---------- Redesign: discovery pages and /api/* (see discovery.py) ----------
import discovery  # noqa: E402

discovery.setup(searcher=searcher, agent=agent, cat_mean=CAT_MEAN, log_events=log_events,
                assign_ranker=assign_ranker, db=db)
app.include_router(discovery.router)

# ---------- IntentIQ Console (internal, signed-in only; see admin.py and security.py) ----------
import admin  # noqa: E402

admin.setup(discovery)
security.db().close()  # create the auth tables at startup
app.include_router(admin.router)
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")
# Product cut-outs from src/cutouts.py (git-ignored; regenerate with `python src/cutouts.py`).
_media = Path(os.environ.get("IQ_DATA_DIR", ROOT / "data")) / "images" / "cutouts"
_media.mkdir(parents=True, exist_ok=True)
app.mount("/media/cutouts", StaticFiles(directory=_media), name="cutouts")
