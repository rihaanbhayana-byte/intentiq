"""Request tracing: one record per search or assistant turn, stored in SQLite (data/events.db, table `traces`).

A trace holds what an AI-ops console needs to answer "what happened on this request, how long did it take and
what did it cost":
- the request (kind, query, session, request id),
- the interpreted intent (extractor, category, confidence, unresolved terms, stated/inferred requirements),
- timed spans for each pipeline stage (intent, retrieval, ranking, agent steps...),
- every LLM call attempt, reported by llm.py's listener hook (provider, model, purpose, latency, tokens,
  list-price cost, error), so fallbacks have a recorded cause,
- the outcome (result count, top product ids, fallback reason, status).

Usage:
    with trace.start("search", query, session_id, request_id) as t:
        with t.span("intent"):
            ...
        t.set(category=..., n_results=...)
Tracing never breaks a request: storage errors are swallowed and counted.
"""
import contextvars
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager

import llm

_current = contextvars.ContextVar("intentiq_trace", default=None)
_DB = {"fn": None}
KEEP = 20000  # newest traces kept
STATS = {"stored": 0, "errors": 0}
SCHEMA = """CREATE TABLE IF NOT EXISTS traces (
    id TEXT PRIMARY KEY, ts REAL, kind TEXT, session_id TEXT, request_id TEXT, query TEXT, category TEXT,
    extractor TEXT, confidence REAL, unresolved INTEGER, out_of_scope INTEGER, clarify INTEGER, n_results INTEGER,
    fallback TEXT, status TEXT, total_ms REAL, llm_calls INTEGER, llm_errors INTEGER, prompt_tokens INTEGER,
    completion_tokens INTEGER, cost_usd REAL, data TEXT)"""


def configure(db_fn):
    """db_fn() returns a sqlite3 connection to the event database."""
    _DB["fn"] = db_fn


def _con():
    con = _DB["fn"]()
    con.execute(SCHEMA)
    con.execute("CREATE INDEX IF NOT EXISTS traces_ts ON traces(ts)")
    return con


class Trace:
    def __init__(self, kind, query, session_id=None, request_id=None):
        self.id = secrets.token_hex(8)
        self.ts = time.time()
        self.kind, self.query = kind, (query or "")[:300]
        self.session_id, self.request_id = (session_id or "")[:64], request_id
        self.spans, self.llm, self.fields = [], [], {}
        self._t0 = time.perf_counter()

    @contextmanager
    def span(self, name, **detail):
        t = time.perf_counter()
        rec = {"name": name, "start_ms": round((t - self._t0) * 1000, 1), **detail}
        try:
            yield rec
        finally:
            rec["ms"] = round((time.perf_counter() - t) * 1000, 1)
            self.spans.append(rec)

    def set(self, **kw):
        self.fields.update(kw)

    def on_llm(self, info):
        self.llm.append({k: info.get(k) for k in ("provider", "model", "purpose", "ok", "cached", "ms",
                                                  "prompt_tokens", "completion_tokens", "cost_usd", "error")})

    def record(self, status="ok"):
        f = self.fields
        intent = f.get("intent") or {}
        total = round((time.perf_counter() - self._t0) * 1000, 1)
        calls = [c for c in self.llm if not c.get("cached")]
        row = {
            "id": self.id, "ts": self.ts, "kind": self.kind, "session_id": self.session_id, "request_id": self.request_id,
            "query": self.query, "category": f.get("category") or intent.get("category"),
            "extractor": intent.get("extractor") or f.get("extractor"), "confidence": intent.get("confidence"),
            "unresolved": len(intent.get("unresolved") or []), "out_of_scope": int(bool(intent.get("out_of_scope"))),
            "clarify": int(bool(f.get("clarify") or intent.get("should_clarify"))), "n_results": f.get("n_results"),
            "fallback": f.get("fallback"), "status": status, "total_ms": total,
            "llm_calls": len(calls), "llm_errors": sum(1 for c in calls if not c.get("ok")),
            "prompt_tokens": sum(c.get("prompt_tokens") or 0 for c in calls),
            "completion_tokens": sum(c.get("completion_tokens") or 0 for c in calls),
            "cost_usd": round(sum(c.get("cost_usd") or 0 for c in calls), 6),
        }
        data = {"spans": self.spans, "llm": self.llm, **{k: v for k, v in f.items()}}
        if _DB["fn"] is None:
            return row
        try:
            con = _con()
            try:
                con.execute(f"INSERT INTO traces ({', '.join(row)}, data) VALUES ({', '.join('?' * (len(row) + 1))})",
                            (*row.values(), json.dumps(data, default=str)[:60000]))
                STATS["stored"] += 1
                if STATS["stored"] % 500 == 0:
                    con.execute("DELETE FROM traces WHERE id NOT IN (SELECT id FROM traces ORDER BY ts DESC LIMIT ?)", (KEEP,))
                con.commit()
            finally:
                con.close()
        except sqlite3.Error:
            STATS["errors"] += 1
        return row


def _listener(info):
    t = _current.get()
    if t is not None:
        t.on_llm(info)


if _listener not in llm.LISTENERS:
    llm.LISTENERS.append(_listener)


@contextmanager
def start(kind, query, session_id=None, request_id=None):
    t = Trace(kind, query, session_id, request_id)
    token = _current.set(t)
    status = "ok"
    try:
        yield t
    except Exception:
        status = "error"
        raise
    finally:
        _current.reset(token)
        t.record(status)


def current():
    return _current.get()


def span(name, **detail):
    """A span on the current trace, or a no-op outside one."""
    t = _current.get()
    if t is None:
        @contextmanager
        def _noop():
            yield {}
        return _noop()
    return t.span(name, **detail)


# ---------------- queries for the console ----------------
def _rows(sql, args=()):
    if _DB["fn"] is None:
        return []
    try:
        con = _con()
        try:
            con.row_factory = sqlite3.Row
            return [dict(r) for r in con.execute(sql, args).fetchall()]
        finally:
            con.close()
    except sqlite3.Error:
        return []


def recent(since, kind=None, flag=None, q=None, limit=100):
    where, args = ["ts >= ?"], [since]
    if kind:
        where.append("kind = ?")
        args.append(kind)
    if flag == "low_confidence":
        where.append("confidence IS NOT NULL AND confidence < 0.5")
    elif flag == "fallback":
        where.append("fallback IS NOT NULL")
    elif flag == "unresolved":
        where.append("unresolved > 0")
    elif flag == "out_of_scope":
        where.append("out_of_scope = 1")
    elif flag == "zero_results":
        where.append("n_results = 0 AND out_of_scope = 0 AND clarify = 0")
    elif flag == "error":
        where.append("status != 'ok'")
    if q:
        where.append("lower(query) LIKE ?")
        args.append(f"%{q.lower()[:100]}%")
    cols = "id, ts, kind, session_id, query, category, extractor, confidence, unresolved, out_of_scope, clarify, " \
           "n_results, fallback, status, total_ms, llm_calls, llm_errors, prompt_tokens, completion_tokens, cost_usd"
    return _rows(f"SELECT {cols} FROM traces WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT ?", (*args, min(limit, 500)))


def get(trace_id):
    rows = _rows("SELECT * FROM traces WHERE id = ?", (trace_id,))
    if not rows:
        return None
    r = rows[0]
    r["data"] = json.loads(r["data"] or "{}")
    return r


def summary(since):
    rows = _rows("""SELECT kind, COUNT(*) n, AVG(total_ms) avg_ms, SUM(llm_calls) calls, SUM(llm_errors) errors,
                    SUM(prompt_tokens) pt, SUM(completion_tokens) ct, SUM(cost_usd) cost,
                    SUM(CASE WHEN confidence < 0.5 THEN 1 ELSE 0 END) low_conf, SUM(CASE WHEN unresolved > 0 THEN 1 ELSE 0 END) unres,
                    SUM(CASE WHEN fallback IS NOT NULL THEN 1 ELSE 0 END) fallbacks,
                    SUM(CASE WHEN extractor = 'llm' THEN 1 ELSE 0 END) by_llm
                    FROM traces WHERE ts >= ? GROUP BY kind""", (since,))
    lat = _rows("SELECT kind, total_ms FROM traces WHERE ts >= ? ORDER BY total_ms", (since,))
    out = {}
    for r in rows:
        ms = [x["total_ms"] for x in lat if x["kind"] == r["kind"]]

        def p(q, ms=ms):
            return round(ms[min(len(ms) - 1, int(len(ms) * q))], 1) if ms else None
        out[r["kind"]] = {**{k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items() if k != "kind"},
                          "p50_ms": p(0.5), "p95_ms": p(0.95)}
    return out
