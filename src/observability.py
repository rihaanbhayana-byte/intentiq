"""Request IDs, structured access logs, security headers and in-process metrics for System Health.

Metrics are kept in memory for the life of the process (a ring buffer of the last 5,000 requests),
so they reset on restart. That is enough for a single-process demo; a real deployment would export
them to Prometheus or OpenTelemetry instead.
"""
import json
import logging
import os
import re
import secrets
import time
from collections import deque

log = logging.getLogger("intentiq")
if not log.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(h)
    log.setLevel(os.environ.get("IQ_LOG_LEVEL", "INFO"))

STARTED = time.time()
REQUESTS = deque(maxlen=5000)  # (ts, method, group, status, ms)
_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
GROUPS = [  # first match wins; keeps metrics readable and stops arbitrary paths creating new keys
    ("/admin/api", "admin api"), ("/admin", "admin pages"), ("/api/search", "search"), ("/api/assistant", "assistant"),
    ("/api/compare", "compare"), ("/api/product", "product"), ("/api/", "other api"), ("/static", "static"),
    ("/feedback", "feedback"), ("/search", "legacy api"), ("/chat", "legacy api"),
]
SEC_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# IQ_FRAME_ANCESTORS (optional): sites allowed to embed the store pages in an iframe, as a CSP source list,
# e.g. "'self' https://example.com". Unset means no embedding anywhere (X-Frame-Options: DENY).
FRAME_ANCESTORS = os.environ.get("IQ_FRAME_ANCESTORS", "").strip()
# Strict policy for the console: only our own scripts and styles. Product images come from Amazon's CDN.
ADMIN_CSP = ("default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
             "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def group(path):
    for prefix, name in GROUPS:
        if path.startswith(prefix):
            return name
    return "pages"


def install(app):
    @app.middleware("http")
    async def observe(request, call_next):
        rid = request.headers.get("x-request-id", "")
        rid = rid if _ID.match(rid) else secrets.token_hex(8)
        request.state.request_id = rid
        t = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            ms = (time.perf_counter() - t) * 1000
            g = group(request.url.path)
            REQUESTS.append((time.time(), request.method, g, status, ms))
            if g != "static":
                log.info(json.dumps({"ts": round(time.time(), 3), "request_id": rid, "method": request.method,
                                     "path": request.url.path, "group": g, "status": status, "ms": round(ms, 1)}))
        response.headers["X-Request-ID"] = rid
        for k, v in SEC_HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith("/admin"):
            response.headers["Content-Security-Policy"] = ADMIN_CSP
            response.headers["Cache-Control"] = "no-store"
        elif FRAME_ANCESTORS:
            # Store pages only: let the listed sites embed the demo (e.g. a portfolio). The console never can.
            del response.headers["X-Frame-Options"]
            response.headers["Content-Security-Policy"] = f"frame-ancestors {FRAME_ANCESTORS}"
        if os.environ.get("IQ_ENV", "").lower() == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def summary(window_s=3600):
    now = time.time()
    rows = [r for r in REQUESTS if r[0] >= now - window_s and r[2] != "static"]
    by = {}
    for _, _, g, status, ms in rows:
        d = by.setdefault(g, {"ms": [], "errors": 0, "client_errors": 0})
        d["ms"].append(ms)
        if status >= 500:
            d["errors"] += 1
        elif status >= 400:
            d["client_errors"] += 1
    groups = [{"group": g, "requests": len(d["ms"]), "p50_ms": pct(d["ms"], 50), "p95_ms": pct(d["ms"], 95),
               "p99_ms": pct(d["ms"], 99), "server_errors": d["errors"], "client_errors": d["client_errors"]}
              for g, d in sorted(by.items(), key=lambda x: -len(x[1]["ms"]))]
    total = len(rows)
    errs = sum(1 for r in rows if r[3] >= 500)
    return {"uptime_s": round(now - STARTED), "window_s": window_s, "requests": total,
            "server_error_rate": round(errs / total, 4) if total else None, "groups": groups,
            "note": "In-memory metrics since the server started (last 5,000 requests). They reset on restart."}
