# Security design and threat model

Scope: the IntentIQ Console (`/admin`) and the public store APIs. Code: `src/security.py`, `src/admin.py`, `src/observability.py`.

## Assets
- Console accounts and sessions.
- Evaluation results, event logs (shopper queries and chat messages, tied to random browser IDs), feature flags.
- LLM API keys (`.env`, server only), which cost quota if abused.

## Controls

| Threat | Control | Where |
|---|---|---|
| Password database leak | Argon2id (argon2-cffi defaults: 64 MiB, t=3, p=4), rehash on parameter change, 12+ character policy with three character classes | `security.create_user`, `verify_login` |
| Username enumeration | Same error message for every failure; unknown users are verified against a dummy hash so timing matches | `verify_login`, `/admin/api/login` |
| Brute force | 5 failures per username and 20 attempts per IP per 15 minutes, then `429` | `admin.login` |
| Session theft or replay | 256-bit random token in an HttpOnly cookie; only its SHA-256 is stored; logout and account disable delete the server-side row | `create_session`, `delete_session` |
| Long-lived sessions | 8 h absolute and 60 min idle expiry, checked on every request | `get_session` |
| Cookie exposure | `HttpOnly`, `SameSite=Strict`, `Path=/admin`; with `IQ_ENV=production` also `Secure`, the `__Host-` prefix and HSTS | `set_cookie`, `observability` |
| CSRF | Per-session token required in `X-CSRF-Token` on every non-GET admin request, plus an Origin/Referer same-host check; login requires JSON and same origin | `require()`, `admin.login` |
| Privilege escalation | Roles checked on the server per endpoint: `analyst` reads, `admin` also reads the audit log and changes settings. Accounts are only created from the terminal | `require(role)`, `admin_cli.py` |
| Hiding instead of protecting | Pages redirect without a session; every API returns `401`/`403`; old public endpoints (`/stats`, `/api/insights/*`, `/docs`) are removed | `admin.py`, `api.py` |
| XSS in the console | DOM built with `textContent` only; CSP `script-src 'self'`, no inline scripts | `app/admin`, `ADMIN_CSP` |
| Clickjacking | `X-Frame-Options: DENY`, `frame-ancestors 'none'` | `observability` |
| LLM cost abuse | Per-IP assistant rate limit (admin-configurable), switch to turn the LLM off | `discovery.assistant_chat`, flags |
| Event-log spam | Event whitelist, field length limits, per-IP limit on `/feedback` | `api.feedback` |
| Secrets in code | Keys and settings only from environment / `.env` (git-ignored); tests assert no keys or passwords appear in frontend files | `llm.py`, `tests/test_authorization.py` |
| Accountability | Audit log of sign-ins (ok, failed, rate-limited), sign-outs, denied requests, CSRF failures, settings changes and CLI account changes, with request IDs | `security.audit` |

## Known limitations
- Rate-limit counters are in memory, so they reset on restart and are per process. Use a shared store (e.g. Redis) if running several workers.
- A per-username lockout lets someone deliberately lock an account for 15 minutes. Acceptable for an internal tool; add CAPTCHA or per-IP-and-user keys if it becomes a problem.
- No multi-factor authentication yet.
- Retrieved product text is passed to the LLM without untrusted-data framing. Output validation (`Agent.verify`) blocks invented products, references and prices, but prompt-injection hardening is planned (Phase 5).
- `IQ_TRUST_PROXY=1` must only be set behind a proxy that overwrites `X-Forwarded-For`, otherwise clients can spoof their IP for rate limiting.

## Local auto sign-in (development only)

So the console is one click away on a developer's machine, it opens already signed in as an admin
(`IQ_ADMIN_AUTOLOGIN_USER`, else the first active admin) when **all** of these hold:

- `IQ_ENV` is not `production` and `IQ_ADMIN_AUTOLOGIN` is not `0` (on by default in development);
- the request comes from this machine (`127.0.0.1` / `::1`) **and** is addressed to `localhost`, `127.0.0.1` or `[::1]`
  (a foreign Host header, as in a DNS-rebinding attack, gets the sign-in page);
- `IQ_TRUST_PROXY` is not set (behind a proxy the client address comes from a spoofable header).

Requests from any other machine still need a password. State-changing requests still need the CSRF token and a
same-origin Origin header. The first auto sign-in per server process is written to the audit log
(`login.autologin`), and the console shows a "Local auto sign-in" badge. Turn it off with `IQ_ADMIN_AUTOLOGIN=0`.
Covered by `tests/test_autologin.py`.
