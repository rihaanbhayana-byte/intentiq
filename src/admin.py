"""IntentIQ Console: the internal admin app at /admin.

Every page and API here is checked on the server. Pages redirect to /admin/login without a valid
session; APIs return 401 (not signed in) or 403 (role too low or failed CSRF check). Analysts can read
everything except the audit log and users; only admins can change settings.
All numbers come from real sources: the event log, the evaluation files in eval/, the loaded catalog
and in-process request metrics. Where a source is empty the API says so instead of inventing values.
"""
import csv
import json
import math
import os
import re
import platform
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

import llm
import observability
import security
import tracing
from rank import WEIGHTS

ROOT = Path(__file__).resolve().parent.parent
ADMIN_APP = ROOT / "app" / "admin"
EVAL = ROOT / "eval"
router = APIRouter()
CTX = {}  # setup(): discovery module (for searcher, db, insights helpers)
SECTIONS = ["overview", "search", "evaluation", "experiments", "queries", "agent", "traces", "models", "catalog",
            "analytics", "health", "audit", "settings"]
LOGIN_FAILS_PER_USER, LOGIN_ATTEMPTS_PER_IP, LOGIN_WINDOW = 5, 20, 900
analyst, admin_only = Depends(security.require("analyst")), Depends(security.require("admin"))

# Shown next to every offline metric so the numbers are not over-claimed (see docs/AUDIT.md §3).
EVAL_CAVEATS = [
    "Development-set results: ranking rules added in Step 8 and v5 were designed after reading these same 30 queries, so the numbers are likely optimistic. A frozen held-out test set comes in the next phase.",
    "Rule-based labels check the same specs the rankers reward, so gains under those labels are partly circular. Treat the LLM-judge labels as the main number.",
    "LLM-judge labels were pooled from rankings made before Step 8. Products only the newer rankers show are unlabelled and count as not relevant, and Recall@10 is pooled recall.",
    "The judge was spot-checked on 20 items by one person (75% exact, 100% within one grade). That is too small to establish reliability.",
    "Queries are given their category, so mistakes in category detection are not measured here.",
]


def setup(discovery):
    CTX["d"] = discovery


def _d():
    return CTX["d"]


def _events(sql, args=()):
    try:
        con = _d().CTX["db"]()
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []


def _since(days):
    return time.time() - max(1, min(int(days), 365)) * 86400


def _read_json(name):
    p = EVAL / name
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, ValueError):
        return None


def wilson(k, n, z=1.96):
    """95% Wilson score interval for a proportion; None when n == 0."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0, c - h), 4), round(min(1, c + h), 4)]


def two_prop_p(k1, n1, k2, n2):
    """Two-sided p-value of a two-proportion z-test; None when not computable."""
    if not n1 or not n2:
        return None
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return None
    z = abs(k1 / n1 - k2 / n2) / se
    return round(math.erfc(z / math.sqrt(2)), 4)


# ---------- pages ----------
def _page(request, name):
    if not security.current_session(request):
        nxt = request.url.path if request.url.path.startswith("/admin") else "/admin"
        return RedirectResponse(f"/admin/login?next={quote(nxt)}", status_code=303)
    return FileResponse(ADMIN_APP / name)


@router.get("/admin/login", include_in_schema=False)
def login_page(request: Request):
    if security.current_session(request):
        return RedirectResponse("/admin", status_code=303)
    return FileResponse(ADMIN_APP / "login.html")


@router.get("/admin", include_in_schema=False)
def console(request: Request):
    return _page(request, "console.html")


@router.get("/admin/{section}", include_in_schema=False)
def console_section(section: str, request: Request):
    if section not in SECTIONS:
        raise HTTPException(404, "Not found.")
    return _page(request, "console.html")


# ---------- auth API ----------
class LoginReq(BaseModel):
    username: str
    password: str


@router.post("/admin/api/login")
def login(req: LoginReq, request: Request):
    if not security.same_origin(request):
        security.audit(request, "login", req.username[:64], "denied", detail="cross-origin")
        raise HTTPException(403, "Security check failed.")
    if "application/json" not in request.headers.get("content-type", ""):
        raise HTTPException(415, "Send JSON.")
    ip, user = security.client_ip(request), req.username.strip().lower()[:64]
    if (security.rate_limited(f"login-ip:{ip}", LOGIN_ATTEMPTS_PER_IP, LOGIN_WINDOW)
            or security.count_hits(f"login-fail:{user}", LOGIN_WINDOW) >= LOGIN_FAILS_PER_USER):
        security.audit(request, "login", user, "rate_limited")
        raise HTTPException(429, "Too many attempts. Wait 15 minutes and try again.")
    row = security.verify_login(user, req.password[:1024]) if user and req.password else None
    if not row:
        security.rate_limited(f"login-fail:{user}", 10 ** 6, LOGIN_WINDOW)  # record the failure
        security.audit(request, "login", user, "failed")
        raise HTTPException(401, "Wrong username or password.")
    security.reset_hits(f"login-fail:{user}")
    token, csrf = security.create_session(row, ip, request.headers.get("user-agent"))
    security.audit(request, "login", user, "ok", user)
    resp = JSONResponse({"username": row["username"], "role": row["role"], "csrf": csrf})
    security.set_cookie(resp, token)
    return resp


@router.get("/admin/api/demo")
def demo_available():
    return {"enabled": security.demo_login_enabled()}


@router.post("/admin/api/demo-login")
def demo_login(request: Request):
    """One-click read-only sign-in for the public demo (off unless IQ_DEMO_LOGIN=1)."""
    if not security.demo_login_enabled():
        raise HTTPException(404, "Not found.")
    if not security.same_origin(request):
        security.audit(request, "login", security.DEMO_USER, "denied", detail="demo, cross-origin")
        raise HTTPException(403, "Security check failed.")
    ip = security.client_ip(request)
    if security.rate_limited(f"demo-ip:{ip}", LOGIN_ATTEMPTS_PER_IP, LOGIN_WINDOW):
        security.audit(request, "login", security.DEMO_USER, "rate_limited", detail="demo")
        raise HTTPException(429, "Too many attempts. Wait 15 minutes and try again.")
    row = security.demo_user()
    if not row:
        security.audit(request, "login", security.DEMO_USER, "denied", detail="demo account is not a read-only analyst")
        raise HTTPException(403, "The demo sign-in isn't available.")
    token, csrf = security.create_demo_token()
    security.audit(request, "login", security.DEMO_USER, "ok", security.DEMO_USER, detail="one-click read-only demo")
    resp = JSONResponse({"username": row["username"], "role": row["role"], "csrf": csrf})
    security.set_cookie(resp, token)
    return resp


@router.post("/admin/api/logout")
def logout(request: Request, sess=analyst):
    security.delete_session(request.cookies.get(security.COOKIE))
    security.audit(request, "logout", sess["username"], "ok", sess["username"])
    resp = JSONResponse({"ok": True})
    security.clear_cookie(resp)
    return resp


@router.get("/admin/api/me")
def me(sess=analyst):
    return {"username": sess["username"], "role": sess["role"], "csrf": sess["csrf"], "autologin": bool(sess.get("autologin")),
            "expires_at": sess.get("expires_at"), "idle_minutes": security.IDLE_MIN}


# ---------- 1. Overview ----------
def _online(days):
    since = _since(days)
    rows = _events("SELECT ranker, event, COUNT(*) FROM events WHERE ts >= ? GROUP BY ranker, event", (since,))
    tot, by = {}, {}
    for r, e, n in rows:
        tot[e] = tot.get(e, 0) + n
        by.setdefault(r or "-", {})[e] = n
    sess = _events("SELECT COUNT(DISTINCT session_id) FROM events WHERE ts >= ?", (since,))
    return tot, by, (sess[0][0] if sess else 0)


@router.get("/admin/api/overview")
def overview(days: int = 7, sess=analyst):
    tot, _, sessions = _online(days)
    df = _d().CTX["searcher"].df
    off = _read_json("results_llm.json") or _read_json("results_criteria.json")
    searches = tot.get("search", 0)
    chats = sum(v for k, v in tot.items() if k.startswith("chat_"))
    h = observability.summary(3600)
    return {
        "days": days, "sessions": sessions, "searches": searches, "assistant_messages": chats,
        "clicks": tot.get("click", 0), "impressions": tot.get("impression", 0), "saves": tot.get("save", 0),
        "compares": tot.get("compare", 0),
        "ctr": round(tot.get("click", 0) / tot["impression"], 4) if tot.get("impression") else None,
        "zero_result_rate": round(tot.get("zero_result", 0) / searches, 4) if searches else None,
        "llm_fallback_rate": round(tot.get("llm_fallback", 0) / chats, 4) if chats else None,
        "catalog": {c: int(n) for c, n in df["category"].value_counts().items()},
        "offline": off, "offline_labels": "llm" if _read_json("results_llm.json") else ("criteria" if off else None),
        "health": {"requests_last_hour": h["requests"], "server_error_rate": h["server_error_rate"], "uptime_s": h["uptime_s"]},
        "llm_configured": [p["name"] for p in llm.available()], "flags": {f["key"]: f["value"] for f in security.all_flags()},
        "data_note": "Online numbers are real events logged by this app. On a local machine they are your own test sessions, not real customers.",
        "ai_ops": tracing.summary(_since(days)),
        "benchmark": benchmark_summary(),
    }


def benchmark_summary():
    """Held-out benchmark v2 (test split): the frozen baseline vs the current systems, plus eval history over time."""
    base = ROOT / "eval" / "benchmark_v2" / "results"
    out = {"runs": {}, "history": []}
    for name in ("baseline_test", "intent_v2_test"):
        p = base / f"{name}.json"
        try:
            j = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out["runs"][name] = {"run_at": j["run_at"], "git": j["git"], "labels": j["labels"],
                             "systems": {k: {m: v.get(m) for m in ("n", "category_acc", "action_acc", "constraints_f1", "needs_f1",
                                                                  "ndcg10_B_e2e", "ndcg10_B_oracle", "intent_ms_p50")}
                                         for k, v in j["summary"].items()}}
    try:
        for line in (ROOT / "eval" / "history.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r.get("split") == "test":
                out["history"].append({k: r.get(k) for k in ("run_at", "git", "name", "system", "ndcg10_B_e2e", "category_acc", "constraints_f1")})
    except (OSError, ValueError):
        pass
    return out


# ---------- 2. Search Intelligence ----------
@router.get("/admin/api/search-intel")
def search_intel(days: int = 30, sess=analyst):
    since = _since(days)
    top = _events("""SELECT query, category, COUNT(*) n FROM events WHERE event='search' AND ts >= ?
                     GROUP BY lower(query), category ORDER BY n DESC LIMIT 25""", (since,))
    clicks = {(q.lower(), c): n for q, c, n in _events(
        "SELECT query, category, COUNT(*) FROM events WHERE event='click' AND ts >= ? GROUP BY lower(query), category", (since,))}
    imps = {(q.lower(), c): n for q, c, n in _events(
        "SELECT query, category, COUNT(*) FROM events WHERE event='impression' AND ts >= ? GROUP BY lower(query), category", (since,))}
    zero = _events("""SELECT query, category, COUNT(*) n, MAX(ts) FROM events WHERE event='zero_result' AND ts >= ?
                      GROUP BY lower(query) ORDER BY n DESC LIMIT 25""", (since,))
    nocat = _events("""SELECT query, COUNT(*) n FROM events WHERE event='needs_category' AND ts >= ?
                       GROUP BY lower(query) ORDER BY n DESC LIMIT 25""", (since,))
    pos = _events("""SELECT position, SUM(event='impression'), SUM(event='click') FROM events
                     WHERE ts >= ? AND position BETWEEN 1 AND 12 AND event IN ('impression','click') GROUP BY position ORDER BY position""", (since,))
    daily = _events("""SELECT date(ts, 'unixepoch') d, SUM(event='search'), SUM(event='zero_result') FROM events
                       WHERE ts >= ? GROUP BY d ORDER BY d""", (since,))
    cats = _events("SELECT category, COUNT(*) FROM events WHERE event='search' AND ts >= ? GROUP BY category", (since,))
    return {
        "days": days,
        "top_queries": [{"query": q, "category": c, "searches": n, "clicks": clicks.get((q.lower(), c), 0),
                         "ctr": round(clicks.get((q.lower(), c), 0) / imps[(q.lower(), c)], 4) if imps.get((q.lower(), c)) else None}
                        for q, c, n in top],
        "zero_result": [{"query": q, "category": c, "count": n, "last": t} for q, c, n, t in zero],
        "needs_category": [{"query": q, "count": n} for q, n in nocat],
        "ctr_by_position": [{"position": p, "impressions": i, "clicks": k, "ctr": round(k / i, 4) if i else None} for p, i, k in pos],
        "daily": [{"date": d, "searches": s, "zero_results": z} for d, s, z in daily],
        "categories": {c or "unknown": n for c, n in cats},
        "not_tracked": ["query reformulation", "time to first click", "dwell time"],
    }


# ---------- 3. AI Evaluation ----------
@router.get("/admin/api/evaluation")
def evaluation(sess=analyst):
    out = _d().insights_summary()
    per = EVAL / "results_per_query.csv"
    worst = []
    if per.exists():
        with per.open() as f:
            rows = [r for r in csv.DictReader(f) if r.get("system") == "A"]
        rows.sort(key=lambda r: float(r.get("ndcg10") or 0))
        worst = [{"id": r["query_id"], "query": r["query"], "labels": r["labels"], "ndcg10": float(r["ndcg10"] or 0),
                  "p5": float(r["p5"] or 0), "mrr": float(r["mrr"] or 0)} for r in rows[:10]]
    out["worst_queries"] = worst
    out["caveats"] = EVAL_CAVEATS
    out["formulas"] = {
        "NDCG@k": "DCG@k / IDCG@k, gain 2^grade - 1, discount log2(position + 1); ideal order taken from the label pool.",
        "P@k": "Share of the top k with grade >= 1.",
        "MRR": "1 / rank of the first result with grade >= 1 (0 if none in the top 10).",
        "Recall@10": "Relevant items in the top 10 / relevant items in the label pool.",
        "Requirement satisfaction@10": "Share of the top 10 meeting every parsed requirement; unknown specs count as not met.",
    }
    return out


# ---------- 4. Ranking Experiments ----------
@router.get("/admin/api/experiments")
def experiments(days: int = 30, sess=analyst):
    _, by, _ = _online(days)
    sessions = dict(_events("SELECT ranker, COUNT(DISTINCT session_id) FROM events WHERE ts >= ? GROUP BY ranker", (_since(days),)))
    arms = {}
    for r in ("A", "B"):
        ev = by.get(r, {})
        imp, clk, up, down = ev.get("impression", 0), ev.get("click", 0), ev.get("up", 0), ev.get("down", 0)
        arms[r] = {"sessions": sessions.get(r, 0), "searches": ev.get("search", 0), "impressions": imp, "clicks": clk,
                   "ctr": round(clk / imp, 4) if imp else None, "ctr_ci95": wilson(clk, imp),
                   "saves": ev.get("save", 0), "compares": ev.get("compare", 0), "helpful_up": up, "helpful_down": down}
    a, b = arms["A"], arms["B"]
    p = two_prop_p(a["clicks"], a["impressions"], b["clicks"], b["impressions"])
    small = min(a["sessions"], b["sessions"]) < 100
    off = {k: _read_json(f"results_{k}.json") for k in ("llm", "criteria")}
    return {
        "days": days, "assignment": security.get_flag("ranker_assignment"),
        "design": {"unit": "browser session", "split": "md5(session_id) mod 2 (deterministic 50/50)",
                   "primary_metric": "click-through rate per impression", "guardrails": ["zero-result rate", "assistant fallback rate"]},
        "arms": arms, "ctr_p_value": p,
        "verdict": ("Not enough traffic to conclude anything (fewer than 100 sessions in an arm)." if small else
                    ("Difference is statistically significant at the 5% level." if p is not None and p < 0.05 else
                     "No statistically significant difference.")),
        "caveat": "Impressions within a session are not independent, so this z-test overstates confidence. A session-level bootstrap is planned with the experiment framework.",
        "weights": WEIGHTS,
        "offline": {k: v for k, v in off.items() if v},
    }


# ---------- 5. Query Explorer ----------
class TraceReq(BaseModel):
    query: str
    category: str | None = None


@router.post("/admin/api/trace")
def trace(req: TraceReq, sess=analyst):
    if req.category not in (None, "", "laptops", "headphones"):
        raise HTTPException(400, "Unknown category.")
    return _d().insights_trace(_d().TraceReq(query=req.query, category=req.category or None))


# ---------- 6. Agent Monitoring ----------
def reason_kind(detail):
    """Group raw provider errors into a few readable causes."""
    d = (detail or "").lower()
    if "no api key" in d:
        return "No API key configured"
    if "429" in d or "rate-limit" in d or "rate limit" in d:
        return "Rate limited"
    if "tool call validation" in d or "did not match schema" in d:
        return "Tool-call schema rejected"
    if "timeout" in d or "timed out" in d:
        return "Timed out"
    if "http 5" in d or "unavailable" in d:
        return "Provider unavailable (5xx)"
    if "agent error" in d:
        return "Agent error"
    return "Other"


def fallback_reason_counts(details):
    out = {}
    for d in details:
        k = reason_kind(d)
        out[k] = out.get(k, 0) + 1
    return [{"reason": k, "count": v} for k, v in sorted(out.items(), key=lambda x: -x[1])]



@router.get("/admin/api/agent")
def agent_monitor(days: int = 7, sess=analyst):
    since = _since(days)
    ev = dict(_events("SELECT event, COUNT(*) FROM events WHERE ts >= ? AND (event LIKE 'chat_%' OR event IN ('clarify','guard_triggered','llm_fallback')) GROUP BY event", (since,)))
    turns = sum(v for k, v in ev.items() if k.startswith("chat_"))
    recent = _events("""SELECT ts, session_id, event, query, category, detail FROM events WHERE ts >= ? AND
                        (event LIKE 'chat_%' OR event IN ('guard_triggered','llm_fallback')) ORDER BY id DESC LIMIT 60""", (since,))
    reasons = _events("""SELECT detail FROM events WHERE ts >= ? AND event = 'llm_fallback' AND detail IS NOT NULL""", (since,))
    rate = lambda k: round(ev.get(k, 0) / turns, 4) if turns else None  # noqa: E731
    return {
        "days": days, "turns": turns,
        "by_mode": {k[5:]: v for k, v in ev.items() if k.startswith("chat_")},
        "clarify_rate": rate("clarify"), "guard_rate": rate("guard_triggered"), "fallback_rate": rate("llm_fallback"),
        "llm_enabled": security.get_flag("assistant_llm_enabled"),
        "providers": [{"name": p["name"], "model": p["model"], "configured": bool(os.environ.get(p["key"]))} for p in llm.PROVIDERS],
        "llm_calls_since_start": dict(llm.STATS),
        "recent": [{"ts": t, "session": s[:8], "event": e, "message": q, "category": c, "detail": d} for t, s, e, q, c, d in recent],
        "fallback_reasons": fallback_reason_counts([r[0] for r in reasons]),
        "tests": _d().insights_summary().get("agent"),
        "modes_help": {"llm": "answered by the LLM with tool calls", "rules": "rule-based fallback (no LLM)",
                       "results": "answered from the products already on screen, no new search"},
        "not_tracked": ["per-tool latency"],
    }


# ---------- 6b. Request traces (AI ops) ----------
@router.get("/admin/api/traces")
def traces(days: int = 7, kind: str = "", flag: str = "", q: str = "", limit: int = 100, sess=analyst):
    if kind not in ("", "search", "assistant") or flag not in ("", "low_confidence", "fallback", "unresolved", "out_of_scope", "zero_results", "error"):
        raise HTTPException(400, "Unknown filter.")
    since = _since(days)
    return {"days": days, "summary": tracing.summary(since),
            "traces": tracing.recent(since, kind or None, flag or None, q or None, limit),
            "cost_note": "LLM calls run on free tiers, so real cost is $0. cost_usd is what the same tokens would cost "
                         "at the providers' published paid prices.",
            "storage": dict(tracing.STATS)}


@router.get("/admin/api/traces/{trace_id}")
def trace_detail(trace_id: str, sess=analyst):
    if not re.fullmatch(r"[0-9a-f]{16}", trace_id):
        raise HTTPException(400, "Bad trace id.")
    t = tracing.get(trace_id)
    if not t:
        raise HTTPException(404, "Trace not found.")
    return t


# ---------- 7. Model Registry ----------
@router.get("/admin/api/models")
def models(sess=analyst):
    s = _d().CTX["searcher"]
    off = _read_json("results_llm.json") or {}
    return {"models": [
        {"name": "Keyword retrieval", "type": "BM25 (rank_bm25 BM25Okapi, k1 1.5, b 0.75)", "stage": "retrieval", "status": "production",
         "trained_on": "not trained; per-category index over product text"},
        {"name": "Semantic retrieval", "type": "sentence-transformers/all-MiniLM-L6-v2, 384-d, FAISS exact inner product",
         "stage": "retrieval", "status": "production", "trained_on": "pretrained, not fine-tuned",
         "index_size": int(len(s.df))},
        {"name": "Hybrid fusion", "type": "Reciprocal rank fusion, k = 60, 100 candidates per list", "stage": "retrieval", "status": "production",
         "trained_on": "not tuned"},
        *[{"name": f"Ranker {r}", "type": "hand-weighted linear score", "stage": "ranking",
           "status": "A/B arm", "weights": w, "trained_on": "weights set by hand, not fitted",
           "offline": (off.get("overall") or {}).get(r)}
          for r, w in WEIGHTS.items()],
        {"name": "Ranker C", "type": "cross-encoder (ms-marco-MiniLM-L-6-v2), then LambdaMART", "stage": "ranking", "status": "planned",
         "trained_on": "needs the 150-200 query benchmark first (docs/AUDIT.md section 5)"},
        *[{"name": f"Assistant LLM ({p['name']})", "type": p["model"], "stage": "assistant",
           "status": "configured" if os.environ.get(p["key"]) else "no API key", "trained_on": "third-party hosted model"}
          for p in llm.PROVIDERS],
        {"name": "Evaluation judge", "type": "openai/gpt-oss-120b on Groq", "stage": "evaluation", "status": "offline only",
         "trained_on": "third-party hosted model; 20-item human spot check"},
    ]}


# ---------- 8. Catalog Management ----------
SPEC_COLS = {"laptops": ["price", "brand", "ram_gb", "storage_gb", "screen_in", "weight_lb", "processor", "gpu", "os", "image_url"],
             "headphones": ["price", "brand", "form_factor", "is_wireless", "has_anc", "connectivity", "color", "image_url"]}


@router.get("/admin/api/catalog")
def catalog(category: str = "laptops", q: str = "", page: int = 1, sess=analyst):
    if category not in SPEC_COLS:
        raise HTTPException(400, "Unknown category.")
    df = _d().CTX["searcher"].df
    g = df[df["category"] == category]
    fill = [{"field": c, "filled": round(float(g[c].notna().mean()), 3) if c in g else None} for c in SPEC_COLS[category]]
    view = g
    if q.strip():
        view = g[g["title"].str.contains(q.strip()[:80], case=False, regex=False, na=False)]
    page = max(1, page)
    rows = view.iloc[(page - 1) * 25: page * 25]
    val = _d().val
    return {
        "category": category, "count": int(len(g)), "brands": int(g["brand"].nunique()),
        "price": {"min": float(g["price"].min()), "median": float(g["price"].median()), "max": float(g["price"].max())},
        "rating_median": float(g["avg_rating"].median()), "ratings_total": int(g["num_ratings"].sum()),
        "top_brands": [{"brand": b, "count": int(n)} for b, n in g["brand"].value_counts().head(12).items()],
        "fill_rates": fill, "matches": int(len(view)), "page": page, "pages": max(1, math.ceil(len(view) / 25)),
        "products": [{"id": str(r["product_id"]), "title": str(r["title"])[:120], "brand": val(r["brand"]), "price": val(r["price"]),
                      "rating": val(r["avg_rating"]), "ratings": val(r["num_ratings"]),
                      "missing": [c for c in SPEC_COLS[category] if val(r.get(c)) in (None, "")]} for _, r in rows.iterrows()],
        "note": "Read-only. The catalog is rebuilt from the dataset by the pipeline (ingest, features, finalize, embed), not edited by hand.",
    }


# ---------- 9. User Analytics ----------
@router.get("/admin/api/analytics")
def analytics(days: int = 30, sess=analyst):
    since = _since(days)
    daily = _events("""SELECT date(ts,'unixepoch') d, COUNT(DISTINCT session_id), SUM(event='search'), SUM(event LIKE 'chat_%'),
                       SUM(event='click'), SUM(event='save'), SUM(event='compare') FROM events WHERE ts >= ? GROUP BY d ORDER BY d""", (since,))
    funnel_rows = _events("""SELECT session_id, MAX(event IN ('search') OR event LIKE 'chat_%'), MAX(event='click'),
                             MAX(event IN ('save','compare','up')) FROM events WHERE ts >= ? GROUP BY session_id""", (since,))
    surface = _events("""SELECT CASE WHEN event LIKE 'chat_%' THEN 'assistant' WHEN event='search' THEN 'search' END s, COUNT(DISTINCT session_id)
                         FROM events WHERE ts >= ? AND (event='search' OR event LIKE 'chat_%') GROUP BY s""", (since,))
    n = len(funnel_rows)
    return {
        "days": days,
        "daily": [{"date": d, "sessions": s, "searches": se, "assistant": ch, "clicks": c, "saves": sv, "compares": cp}
                  for d, s, se, ch, c, sv, cp in daily],
        "funnel": [{"step": "Sessions", "count": n},
                   {"step": "Searched or asked", "count": sum(1 for r in funnel_rows if r[1])},
                   {"step": "Opened a product", "count": sum(1 for r in funnel_rows if r[2])},
                   {"step": "Saved, compared or rated", "count": sum(1 for r in funnel_rows if r[3])}],
        "surfaces": {s: c for s, c in surface if s},
        "privacy": "Sessions are random browser IDs. No accounts, names or emails are collected on the public site.",
    }


# ---------- 10. System Health ----------
def _size(p):
    try:
        return p.stat().st_size
    except OSError:
        return None


@router.get("/admin/api/health")
def health(sess=analyst):
    s = _d().CTX["searcher"]
    data = ROOT / "data"
    return {
        "requests": observability.summary(3600), "requests_24h": observability.summary(86400),
        "catalog": {"products": int(len(s.df)), "loaded": True},
        "files": {"catalog.parquet": _size(data / "catalog.parquet"), "embeddings.npy": _size(data / "embeddings.npy"),
                  "events.db": _size(data / "events.db"), "app.db": _size(security.DB_PATH)},
        "llm": {"providers": [p["name"] for p in llm.available()], "calls": dict(llm.STATS),
                "enabled": security.get_flag("assistant_llm_enabled")},
        "runtime": {"python": platform.python_version(), "environment": "production" if security.PRODUCTION else "development",
                    "secure_cookies": security.PRODUCTION, "session_hours": security.SESSION_HOURS, "idle_minutes": security.IDLE_MIN},
    }


# ---------- 11. Security and Audit Logs (admin only) ----------
@router.get("/admin/api/audit")
def audit(action: str = "", sess=admin_only):
    return {"events": security.audit_rows(200, action or None), "sessions": security.active_sessions(),
            "users": security.list_users(),
            "controls": ["Argon2id password hashing", "Server-side sessions, hashed tokens", "HttpOnly SameSite=Strict cookie (Secure in production)",
                         f"{security.SESSION_HOURS:g} h absolute and {security.IDLE_MIN:g} min idle expiry", "CSRF token + Origin check",
                         f"Login limit: {LOGIN_FAILS_PER_USER} failures per user, {LOGIN_ATTEMPTS_PER_IP} attempts per IP per 15 min",
                         "Role checks on every admin API", "Strict Content-Security-Policy on /admin"]}


# ---------- 12. Settings ----------
@router.get("/admin/api/settings")
def settings(sess=analyst):
    return {"flags": security.all_flags(), "can_edit": sess["role"] == "admin"}


class FlagReq(BaseModel):
    value: bool | int | str


@router.put("/admin/api/settings/{key}")
def set_setting(key: str, req: FlagReq, request: Request, sess=admin_only):
    old = security.get_flag(key) if key in security.FLAG_DEFAULTS else None
    try:
        v = security.set_flag(key, req.value, sess["username"])
    except ValueError as e:
        security.audit(request, "settings.change", key, "rejected", sess["username"], str(e))
        raise HTTPException(400, str(e))
    security.audit(request, "settings.change", key, "ok", sess["username"], f"{old!r} -> {v!r}")
    return {"key": key, "value": v}
