"""Free LLM client: Groq first, Gemini second, and an error if neither works
(callers then fall back to rules, so the app keeps working at $0).

Keys go in a .env file in the project folder (never commit it):
    GROQ_API_KEY=gsk_...
    GEMINI_API_KEY=AIza...
Optional model overrides:
    GROQ_MODEL=openai/gpt-oss-120b
    GEMINI_MODEL=gemini-3.5-flash-lite   (gemini-flash-latest timed out in Nov 2026)

Reliability (free tiers rate-limit and have bad minutes):
- `deadline` caps the total time across providers and retries, so an interactive request never hangs.
- `retries` retries 429 / 5xx / timeouts with exponential backoff, honouring Retry-After. Interactive
  calls use 0-1 retries; batch jobs (judge, benchmark) use more, so they never fail halfway.
- `cache=True` stores responses on disk (data/llm_cache.db), keyed by the request. Batch jobs can be
  stopped and re-run without paying for, or waiting on, calls that already succeeded.
- Every call attempt is reported to LISTENERS (provider, latency, tokens, error) for request tracing.

Uses only the Python standard library.
"""
import hashlib
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env():
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

PROVIDERS = [
    {"name": "groq", "key": "GROQ_API_KEY", "model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
     "url": "https://api.groq.com/openai/v1/chat/completions"},
    {"name": "gemini", "key": "GEMINI_API_KEY", "model": os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
     "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"},
]
# Published list prices per million tokens (input, output), used only to show what a call WOULD cost on a
# paid tier. IntentIQ runs on free tiers, so the real cost is $0.
LIST_PRICE_PER_M = {"groq": (0.15, 0.60), "gemini": (0.30, 2.50)}

_cooldown = {}  # provider name -> time until which we skip it (after a rate-limit error)
STATS = {"calls": 0, "errors": 0, "rate_limited": 0, "retries": 0, "cache_hits": 0}
LISTENERS = []  # callables receiving one dict per call attempt (see _report)
CACHE_DB = Path(os.environ.get("IQ_DATA_DIR", ROOT / "data")) / "llm_cache.db"
_cache_lock = threading.Lock()
RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504}


class LLMUnavailable(Exception):
    pass


def available():
    return [p for p in PROVIDERS if os.environ.get(p["key"])]


def est_cost(provider, prompt_tokens, completion_tokens):
    pin, pout = LIST_PRICE_PER_M.get(provider, (0, 0))
    return round(((prompt_tokens or 0) * pin + (completion_tokens or 0) * pout) / 1e6, 6)


def _report(**info):
    for fn in list(LISTENERS):
        try:
            fn(info)
        except Exception:  # tracing must never break a request
            pass


# ---------- disk cache ----------
def _cache_con():
    CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(CACHE_DB, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, provider TEXT, response TEXT, ts REAL)")
    return con


def _cache_key(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _cache_get(key):
    with _cache_lock:
        con = _cache_con()
        try:
            row = con.execute("SELECT provider, response FROM cache WHERE key = ?", (key,)).fetchone()
        finally:
            con.close()
    return (json.loads(row[1]), row[0]) if row else None


def _cache_put(key, provider, message):
    with _cache_lock:
        con = _cache_con()
        try:
            con.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?,?)", (key, provider, json.dumps(message), time.time()))
            con.commit()
        finally:
            con.close()


def _retry_after(err, attempt):
    try:
        ra = float(err.headers.get("retry-after"))
        return min(max(ra, 0.5), 60.0)
    except (TypeError, ValueError, AttributeError):
        return min(2 ** attempt, 30.0)


def chat(messages, tools=None, temperature=0.2, timeout=8, retries=0, deadline=None, cache=False,
         response_format=None, tool_choice=None, purpose="chat", models=None, extra=None):
    """Send an OpenAI-style chat request. Returns (assistant_message_dict, provider_name).

    timeout: per HTTP request. deadline: total seconds across all providers and retries (default: timeout
    + a little, so interactive callers keep their old behaviour). retries: extra attempts per provider on
    retryable errors. cache: reuse a stored response for an identical request.
    models / extra: per-provider model override and extra body fields, e.g.
    models={"groq": "openai/gpt-oss-20b"}, extra={"groq": {"reasoning_effort": "low"}}.
    """
    models, extra = models or {}, extra or {}
    start = time.time()
    budget = deadline if deadline is not None else (timeout + 2 if retries == 0 else timeout * (retries + 1) * 2 + 60)
    body_base = {"messages": messages, "temperature": temperature}
    if tools:
        body_base["tools"] = tools
        body_base["tool_choice"] = tool_choice or "auto"
    if response_format:
        body_base["response_format"] = response_format
    key = _cache_key({**body_base, "ns": purpose, "models": models, "extra": extra}) if cache else None
    if key:
        hit = _cache_get(key)
        if hit:
            STATS["cache_hits"] += 1
            _report(provider=hit[1], purpose=purpose, ok=True, cached=True, ms=0.0, prompt_tokens=0,
                    completion_tokens=0, cost_usd=0.0, error=None)
            return hit

    errors = []
    for p in available():
        model = models.get(p["name"], p["model"])
        ck = f"{p['name']}:{model}"  # free-tier limits are per model
        if _cooldown.get(ck, 0) > time.time() and not retries:
            errors.append(f"{p['name']}: rate-limited, cooling down")
            continue
        body = {"model": model, **body_base, **extra.get(p["name"], {})}
        for attempt in range(retries + 1):
            left = budget - (time.time() - start)
            if left <= 0.5:
                errors.append(f"{p['name']}: out of time budget")
                break
            req = urllib.request.Request(
                p["url"], data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ[p['key']]}",
                         "User-Agent": "IntentIQ/1.0"})
            STATS["calls"] += 1
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=min(timeout, left)) as r:
                    data = json.loads(r.read())
                msg = data["choices"][0]["message"]
                usage = data.get("usage") or {}
                pt, ct = usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
                _report(provider=p["name"], model=model, purpose=purpose, ok=True, cached=False,
                        ms=round((time.perf_counter() - t0) * 1000, 1), prompt_tokens=pt, completion_tokens=ct,
                        cost_usd=est_cost(p["name"], pt, ct), error=None)
                if key:
                    _cache_put(key, p["name"], msg)
                return msg, p["name"]
            except urllib.error.HTTPError as e:
                STATS["errors"] += 1
                detail = e.read()[:300].decode("utf-8", "replace")
                err = f"{p['name']}: HTTP {e.code} {detail}"
                _report(provider=p["name"], model=model, purpose=purpose, ok=False, cached=False,
                        ms=round((time.perf_counter() - t0) * 1000, 1), prompt_tokens=0, completion_tokens=0,
                        cost_usd=0.0, error=err[:200])
                if e.code == 429:
                    STATS["rate_limited"] += 1
                    _cooldown[ck] = time.time() + _retry_after(e, 3)
                if e.code in RETRYABLE and attempt < retries:
                    STATS["retries"] += 1
                    time.sleep(min(_retry_after(e, attempt), max(0.0, budget - (time.time() - start) - 1)))
                    continue
                errors.append(err)
                break
            except Exception as e:  # network error, timeout, bad JSON
                STATS["errors"] += 1
                err = f"{p['name']}: {type(e).__name__}: {e}"
                _report(provider=p["name"], model=model, purpose=purpose, ok=False, cached=False,
                        ms=round((time.perf_counter() - t0) * 1000, 1), prompt_tokens=0, completion_tokens=0,
                        cost_usd=0.0, error=err[:200])
                if attempt < retries:
                    STATS["retries"] += 1
                    time.sleep(min(2 ** attempt, max(0.0, budget - (time.time() - start) - 1)))
                    continue
                errors.append(err)
                break
    raise LLMUnavailable("; ".join(errors) or "no API key in .env")


if __name__ == "__main__":
    print("Keys found:", [p["name"] for p in available()] or "none")
    msg, who = chat([{"role": "user", "content": "Reply with exactly: IntentIQ connected"}], retries=2)
    print(f"{who}: {msg.get('content')}")
