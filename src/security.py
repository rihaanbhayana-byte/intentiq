"""Authentication, sessions, CSRF, rate limiting, audit logging and feature flags for the IntentIQ Console.

Design (see docs/SECURITY.md):
- Passwords: Argon2id (argon2-cffi defaults: m=64 MiB, t=3, p=4). Only the hash is stored.
- Sessions: random 256-bit token in an HttpOnly cookie; only its SHA-256 is stored server-side, so a
  leaked database can't be replayed as cookies. Absolute lifetime (IQ_SESSION_HOURS, default 8) and
  idle timeout (IQ_SESSION_IDLE_MIN, default 60). Logout deletes the server-side row.
- Cookie: HttpOnly, SameSite=Strict, Path=/admin; Secure and the __Host- prefix when IQ_ENV=production.
- CSRF: per-session token, required in the X-CSRF-Token header on every state-changing admin request,
  plus an Origin/Referer check. SameSite=Strict is a second layer.
- Rate limits: login 5 failures per username and 20 attempts per IP per 15 minutes; public chat per IP.
  In-memory, so per process (documented limitation).
- Every login, logout, denied request and settings change is written to the audit log.
No passwords or secrets live in code; accounts are created with `python src/admin_cli.py create-user`.
"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import urlparse

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException, Request

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("IQ_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "app.db"
PRODUCTION = os.environ.get("IQ_ENV", "development").lower() == "production"
COOKIE = "__Host-iq_admin" if PRODUCTION else "iq_admin"
SESSION_HOURS = float(os.environ.get("IQ_SESSION_HOURS", "8"))
IDLE_MIN = float(os.environ.get("IQ_SESSION_IDLE_MIN", "60"))
ROLES = {"admin": 2, "analyst": 1}  # analyst = read-only
FLAG_DEFAULTS = {
    "assistant_llm_enabled": {"value": True, "type": "bool", "help": "Let the assistant call the LLM. Off = rules only (no AI cost)."},
    "intent_llm_enabled": {"value": True, "type": "bool", "help": "Read search queries with the LLM (Intent v2). Off = rule-based intent only."},
    "ranker_assignment": {"value": "ab", "type": "choice", "choices": ["ab", "A", "B"],
                          "help": "ab = 50/50 split by session (A/B test). A or B = everyone gets that ranker."},
    "chat_rate_limit_per_min": {"value": 20, "type": "int", "min": 1, "max": 300, "help": "Assistant messages per IP per minute."},
}
_ph = PasswordHasher()
_lock = threading.Lock()
_flags_cache = {}
DUMMY_HASH = _ph.hash(secrets.token_hex(16))  # so unknown usernames take as long as wrong passwords


def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('admin','analyst')), active INTEGER NOT NULL DEFAULT 1,
        created_at REAL NOT NULL, last_login REAL);
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), csrf TEXT NOT NULL,
        created_at REAL NOT NULL, last_seen REAL NOT NULL, expires_at REAL NOT NULL, ip TEXT, user_agent TEXT);
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, username TEXT, action TEXT NOT NULL,
        target TEXT, outcome TEXT NOT NULL, ip TEXT, request_id TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS feature_flags (
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL, updated_by TEXT);
    CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
    """)
    return con


# ---------- users ----------
def validate_password(pw):
    """Minimum policy: 12+ characters, not all one character class. Returns an error string or None."""
    if len(pw) < 12:
        return "Use at least 12 characters."
    classes = sum(bool(any(f(c) for c in pw)) for f in (str.islower, str.isupper, str.isdigit, lambda c: not c.isalnum()))
    if classes < 3:
        return "Use at least three of: lowercase, uppercase, digits, symbols."
    return None


def create_user(username, password, role="admin"):
    username = username.strip().lower()
    if not username or len(username) > 64 or not username.replace("_", "").replace(".", "").replace("-", "").isalnum():
        raise ValueError("Username: letters, digits, dot, dash or underscore, up to 64 characters.")
    if role not in ROLES:
        raise ValueError(f"Role must be one of {sorted(ROLES)}.")
    err = validate_password(password)
    if err:
        raise ValueError(err)
    with db() as con:
        con.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)",
                    (username, _ph.hash(password), role, time.time()))
    audit(None, "user.create", username, "ok", detail=f"role={role} (via CLI)")


def set_active(username, active):
    with db() as con:
        n = con.execute("UPDATE users SET active=? WHERE username=?", (1 if active else 0, username.lower())).rowcount
        if not active:
            con.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE username=?)", (username.lower(),))
    return n


def set_password(username, password):
    err = validate_password(password)
    if err:
        raise ValueError(err)
    with db() as con:
        n = con.execute("UPDATE users SET password_hash=? WHERE username=?", (_ph.hash(password), username.lower())).rowcount
        con.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE username=?)", (username.lower(),))
    return n


def list_users():
    with db() as con:
        return [dict(r) for r in con.execute("SELECT username, role, active, created_at, last_login FROM users ORDER BY username")]


def verify_login(username, password):
    """Returns the user row on success, None otherwise. Constant-ish time for unknown users."""
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
    try:
        _ph.verify(row["password_hash"] if row else DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return None
    if not row or not row["active"]:
        return None
    if _ph.check_needs_rehash(row["password_hash"]):
        with db() as con:
            con.execute("UPDATE users SET password_hash=? WHERE id=?", (_ph.hash(password), row["id"]))
    return row


# ---------- sessions ----------
def _h(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user, ip, ua):
    token, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), time.time()
    with db() as con:
        con.execute("DELETE FROM sessions WHERE expires_at < ? OR last_seen < ?", (now, now - IDLE_MIN * 60))
        con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?)",
                    (_h(token), user["id"], csrf, now, now, now + SESSION_HOURS * 3600, ip, (ua or "")[:200]))
        con.execute("UPDATE users SET last_login=? WHERE id=?", (now, user["id"]))
    return token, csrf


def get_session(token):
    if not token:
        return None
    now = time.time()
    with db() as con:
        row = con.execute("""SELECT s.*, u.username, u.role, u.active FROM sessions s JOIN users u ON u.id = s.user_id
                             WHERE s.token_hash=?""", (_h(token),)).fetchone()
        if not row or not row["active"] or row["expires_at"] < now or row["last_seen"] < now - IDLE_MIN * 60:
            if row:
                con.execute("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
            return None
        con.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, row["token_hash"]))
    return dict(row)


def delete_session(token):
    with db() as con:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (_h(token or ""),))


def active_sessions():
    now = time.time()
    with db() as con:
        return [dict(r) for r in con.execute("""SELECT u.username, u.role, s.created_at, s.last_seen, s.expires_at, s.ip
            FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.expires_at > ? AND s.last_seen > ? ORDER BY s.last_seen DESC""",
            (now, now - IDLE_MIN * 60))]


def set_cookie(response, token):
    response.set_cookie(COOKIE, token, max_age=int(SESSION_HOURS * 3600), httponly=True, samesite="strict",
                        secure=PRODUCTION, path="/" if PRODUCTION else "/admin")


def clear_cookie(response):
    response.delete_cookie(COOKIE, path="/" if PRODUCTION else "/admin", samesite="strict", secure=PRODUCTION, httponly=True)


# ---------- audit ----------
def client_ip(request):
    # Only trust X-Forwarded-For when explicitly deployed behind a proxy.
    if os.environ.get("IQ_TRUST_PROXY") == "1":
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def audit(request, action, target=None, outcome="ok", username=None, detail=None):
    try:
        with db() as con:
            con.execute("INSERT INTO audit_log (ts, username, action, target, outcome, ip, request_id, detail) VALUES (?,?,?,?,?,?,?,?)",
                        (time.time(), username, action, target, outcome, client_ip(request) if request else "cli",
                         getattr(getattr(request, "state", None), "request_id", None) if request else None, (detail or "")[:500]))
    except sqlite3.Error:
        pass


def audit_rows(limit=200, action=None):
    with db() as con:
        q, args = "SELECT * FROM audit_log", []
        if action:
            q, args = q + " WHERE action LIKE ?", [action + "%"]
        return [dict(r) for r in con.execute(q + " ORDER BY id DESC LIMIT ?", args + [limit])]


# ---------- rate limiting (sliding window, in memory) ----------
_hits = defaultdict(deque)


def rate_limited(key, limit, window_s):
    """Record a hit and return True if `key` exceeded `limit` hits within `window_s` seconds."""
    now = time.time()
    with _lock:
        q = _hits[key]
        while q and q[0] < now - window_s:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        return False


def count_hits(key, window_s):
    now = time.time()
    with _lock:
        q = _hits[key]
        while q and q[0] < now - window_s:
            q.popleft()
        return len(q)


def reset_hits(key):
    with _lock:
        _hits.pop(key, None)


# ---------- request guards ----------
def same_origin(request):
    """Reject cross-site state-changing requests (CSRF layer 1)."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        return True  # non-browser clients (curl, tests) send neither; the CSRF token still applies
    o = urlparse(origin)
    host = request.headers.get("host", "")
    return o.netloc == host


# ---------- one-click read-only demo (public portfolio demo) ----------
# Off unless IQ_DEMO_LOGIN=1. Signs the visitor in as the built-in "demo" analyst: read-only, so admin-only
# pages and actions (audit log, accounts, settings changes) stay closed. The account's password is random and
# never shown, so the only way in is this button. If a "demo" account exists with any other role, it refuses.
DEMO_USER = "demo"


def demo_login_enabled():
    return os.environ.get("IQ_DEMO_LOGIN") == "1"


# Demo sessions are stateless (a signed, expiring cookie), so they work when the app runs as several instances
# without shared storage (e.g. serverless). That is safe only because a demo session grants exactly what the
# public button grants anyone: read-only analyst access. Real accounts keep server-side sessions.
_DEMO_KEY = hashlib.sha256(("iq-demo:" + (os.environ.get("IQ_DEMO_SECRET") or os.environ.get("VERCEL_DEPLOYMENT_ID")
                                          or secrets.token_hex(32))).encode()).digest()


def _demo_sig(payload):
    return hmac.new(_DEMO_KEY, payload.encode(), hashlib.sha256).hexdigest()


def create_demo_token():
    expires = int(time.time() + SESSION_HOURS * 3600)
    payload = f"demo.{expires}.{secrets.token_hex(8)}"
    token = f"{payload}.{_demo_sig(payload)}"
    return token, _demo_sig("csrf:" + token)


def demo_session(token):
    if not (token and token.startswith("demo.") and demo_login_enabled()):
        return None
    payload, _, sig = token.rpartition(".")
    parts = payload.split(".")
    if len(parts) != 3 or not hmac.compare_digest(sig, _demo_sig(payload)) or not parts[1].isdigit():
        return None
    expires = int(parts[1])
    if expires < time.time():
        return None
    row = demo_user()
    if not row:
        return None
    return {"user_id": row["id"], "username": row["username"], "role": row["role"], "csrf": _demo_sig("csrf:" + token),
            "expires_at": expires, "demo": True}


def demo_user():
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (DEMO_USER,)).fetchone()
        if row is None:
            con.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)",
                        (DEMO_USER, _ph.hash(secrets.token_urlsafe(32)), "analyst", time.time()))
            row = con.execute("SELECT * FROM users WHERE username=?", (DEMO_USER,)).fetchone()
    return row if row["role"] == "analyst" and row["active"] else None


# ---------- local auto sign-in (development convenience) ----------
# The console opens already signed in as an admin, but ONLY when all of these hold:
#   - IQ_ENV is not "production" and IQ_ADMIN_AUTOLOGIN is not "0" (it is on by default in development),
#   - the request comes from this machine (127.0.0.1 / ::1) and is addressed to localhost (blocks DNS rebinding),
#   - the app is not configured behind a proxy (IQ_TRUST_PROXY), where the client address could be spoofed.
# Anyone reaching the server from another machine still gets the sign-in page. State-changing requests still need
# the CSRF token and a same-origin Origin header. Which account: IQ_ADMIN_AUTOLOGIN_USER, else the first active admin.
AUTOLOGIN_CSRF = secrets.token_urlsafe(32)
_LOCAL_IPS = {"127.0.0.1", "::1"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
_autologin_audited = set()


def autologin_enabled():
    return (not PRODUCTION and os.environ.get("IQ_ADMIN_AUTOLOGIN", "1") != "0"
            and os.environ.get("IQ_TRUST_PROXY") != "1")


def _is_local(request):
    if not request.client or request.client.host not in _LOCAL_IPS:
        return False
    host = request.headers.get("host", "").lower()
    host = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    return host in _LOCAL_HOSTS


def _autologin_session(request):
    if not autologin_enabled() or not _is_local(request):
        return None
    want = os.environ.get("IQ_ADMIN_AUTOLOGIN_USER", "").strip().lower()
    with db() as con:
        if want:
            row = con.execute("SELECT * FROM users WHERE username=? AND active=1", (want,)).fetchone()
        else:
            row = con.execute("SELECT * FROM users WHERE role='admin' AND active=1 ORDER BY id LIMIT 1").fetchone()
    if not row:
        return None
    if row["username"] not in _autologin_audited:
        _autologin_audited.add(row["username"])
        audit(request, "login.autologin", row["username"], "ok", row["username"], "local development auto sign-in")
    return {"user_id": row["id"], "username": row["username"], "role": row["role"], "csrf": AUTOLOGIN_CSRF,
            "active": 1, "autologin": True}


def current_session(request):
    token = request.cookies.get(COOKIE)
    if token and token.startswith("demo."):
        return demo_session(token)
    return get_session(token) or _autologin_session(request)


def require(role="analyst"):
    """FastAPI dependency: 401 without a valid session, 403 if the role is too low or CSRF fails."""
    def dep(request: Request):
        sess = current_session(request)
        if not sess:
            raise HTTPException(401, "Sign in required.")
        if ROLES.get(sess["role"], 0) < ROLES[role]:
            audit(request, "authz.denied", request.url.path, "denied", sess["username"], f"needs {role}")
            raise HTTPException(403, "Your role can't do this.")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            sent = request.headers.get("x-csrf-token", "")
            if not same_origin(request) or not hmac.compare_digest(sent, sess["csrf"]):
                audit(request, "csrf.failed", request.url.path, "denied", sess["username"])
                raise HTTPException(403, "Security check failed. Reload the page and try again.")
        request.state.admin = sess
        return sess
    return dep


# ---------- feature flags ----------
def _coerce(key, raw):
    spec = FLAG_DEFAULTS[key]
    if spec["type"] == "bool":
        if isinstance(raw, bool):
            return raw
        if str(raw).lower() in ("true", "1", "on"):
            return True
        if str(raw).lower() in ("false", "0", "off"):
            return False
        raise ValueError(f"{key} must be true or false.")
    if spec["type"] == "choice":
        if raw not in spec["choices"]:
            raise ValueError(f"{key} must be one of {spec['choices']}.")
        return raw
    if spec["type"] == "int":
        v = int(raw)
        if not spec["min"] <= v <= spec["max"]:
            raise ValueError(f"{key} must be between {spec['min']} and {spec['max']}.")
        return v
    raise ValueError("Unknown flag type.")


def get_flag(key):
    if key in _flags_cache and _flags_cache[key][1] > time.time():
        return _flags_cache[key][0]
    try:
        with db() as con:
            row = con.execute("SELECT value FROM feature_flags WHERE key=?", (key,)).fetchone()
        v = _coerce(key, json.loads(row["value"])) if row else FLAG_DEFAULTS[key]["value"]
    except (sqlite3.Error, ValueError):
        v = FLAG_DEFAULTS[key]["value"]
    _flags_cache[key] = (v, time.time() + 5)
    return v


def set_flag(key, raw, username):
    if key not in FLAG_DEFAULTS:
        raise ValueError("Unknown setting.")
    v = _coerce(key, raw)
    with db() as con:
        con.execute("INSERT INTO feature_flags (key, value, updated_at, updated_by) VALUES (?,?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                    (key, json.dumps(v), time.time(), username))
    _flags_cache.pop(key, None)
    return v


def all_flags():
    with db() as con:
        rows = {r["key"]: dict(r) for r in con.execute("SELECT * FROM feature_flags")}
    return [{"key": k, **{x: y for x, y in spec.items() if x != "value"}, "default": spec["value"], "value": get_flag(k),
             "updated_at": rows.get(k, {}).get("updated_at"), "updated_by": rows.get(k, {}).get("updated_by")}
            for k, spec in FLAG_DEFAULTS.items()]
