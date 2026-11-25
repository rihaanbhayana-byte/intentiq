# Testing

Run: `python -m pytest` (after `pip install -r requirements-dev.txt`). GitHub Actions runs the same command on every push and pull request (`.github/workflows/tests.yml`).

## How the tests run
`tests/conftest.py` copies `src/`, `app/`, `configs/` and `eval/` to a temporary folder, swaps `src/search.py` for `tests/fixtures/fake_search.py` (same interface and modes, keyword overlap plus character-trigram similarity, fused with RRF) and writes a deterministic synthetic catalog of 900 products with the real schema. Real data, events and accounts are never touched, no model is downloaded and no LLM is called. Everything else (parser, rankers, requirement checks, agent rules, API, auth) is the real code.

Because retrieval is faked, these tests check **behaviour and safety** (constraints, auth, state), not **relevance quality**. Relevance is measured separately by `src/evaluate.py` on the real catalog.

## Results

Recorded 2026-11-25, Python 3.13, clean virtual environment with `requirements-dev.txt`:

```
108 passed in about 10 s
```

| File | Tests | Covers |
|---|---|---|
| `test_auth.py` | 19 | Argon2id hashes, password policy, cookie flags, hashed session tokens, generic login errors, per-user and per-IP rate limits, cross-origin and non-JSON login rejected, logout invalidates the server session, absolute and idle expiry, forged cookies, disabled accounts, audit entries |
| `test_authorization.py` | 57 | Every console API returns 401 without a session; every console page redirects to sign-in; admin can read all 12 sections; analyst gets 403 on the audit log and settings changes; CSRF token and Origin are enforced; settings validation and audit; old public endpoints removed; security headers; no keys or passwords in frontend files |
| `test_search_and_ranking.py` | 23 | Budget and category parsing, budget words removed from retrieval text, results never over budget, excluded brands never shown, ambiguous queries ask for a category, input validation, missing specs reported as unknown (never met), deterministic ranking and brand cap, forced-ranker flag, feedback events, saved-products lookup, no Insights links on public pages |
| `test_agent.py` | 9 | Category, budget and exclusions kept across turns; "cheaper" lowers prices; questions about shown results answered without a new search; unclear first message gets a question; safety check flags invented refs, product IDs and prices; LLM switch off means zero LLM calls; LLM failure falls back to rules; per-IP rate limit; message length |

**Mutation check.** To confirm the tests can fail, the role check in `security.require` and the brand-exclusion filter in `discovery.ranked_candidates` were each disabled. The suite caught both (`test_analyst_is_forbidden_from_audit_and_settings_changes`, `test_excluded_brand_never_appears`). Code coverage has not been measured.

## Not covered yet
- Browser end-to-end tests in CI (the console and store pages were checked by hand with Playwright: sign-in, redirects, all 12 sections, analyst restrictions, saved products, no `null` text, no console errors).
- Relevance regression thresholds on the real catalog.
- Prompt-injection tests with a live LLM (Phase 5).
