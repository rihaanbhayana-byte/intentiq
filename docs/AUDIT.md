# IntentIQ technical audit (Phase 0)

Audited: the working tree on the developer machine (v5 redesign), which is ahead of GitHub `main` (`984dc96`, Step 8).
Date: 2026-11-24. Scope: every file in `src/`, `app/`, `configs/`, `eval/`.

Status key: **Implemented** (works, tested by hand or script) · **Partial** (exists with known gaps) · **Missing** · **Proposed** (planned in this document).

## 1. Capability inventory

| Area | Status | What exists, precisely | Gaps |
|---|---|---|---|
| Frontend | Implemented | Vanilla ES modules, no build step. Pages: Discover, Search, Assistant, Compare, (public) Insights. Shared `core.js` (cards, quick view, compare tray in `localStorage`). | No saved products. Insights is public. Compare tray shown on every page. |
| Backend | Implemented | FastAPI single process (`api.py` + `discovery.py` router). In-memory `lru_cache` on legacy `/search`. | No auth, no rate limits, no request IDs, no structured logs, no health metrics. |
| Database | Partial | SQLite `data/events.db`, one table `events(ts, session_id, ranker, event, query, category, product_id, position)`. Catalog is a Parquet file loaded into pandas. | No users, sessions, audit log or feature flags. No migrations. |
| Ingestion | Implemented | `ingest.py` → `features.py` → `finalize.py`: Amazon Reviews 2023 Electronics shard 0, filtered to laptops and headphones, ≥5 ratings, price floors, renewed items and accessories removed, specs parsed by regex. ≈2,050 products (722 laptops, 1,331 headphones). | Only 1 of 10 shards. Spec fill rates vary (weight, battery often missing). Accessory filter both over- and under-drops (documented earlier). |
| BM25 | Implemented | `rank_bm25.BM25Okapi` (k1=1.5, b=0.75 defaults) per category over `search_text`; tokens `[a-z0-9]+`; only items with score > 0 enter the list. | No stemming, no typo tolerance, no query expansion. |
| Embeddings / vector index | Implemented | `all-MiniLM-L6-v2` (384-d), normalized, FAISS `IndexFlatIP` (exact cosine) per category. | Exact search is fine at this size; no ANN needed. |
| Hybrid retrieval | Implemented | Reciprocal rank fusion, `1/(60+rank)`, top-100 of each list; budget applied as a **hard pre-filter**. Since v5 budget phrases are stripped from the retrieval text. | RRF k and pool size never tuned or ablated. |
| Ranker A / B | Implemented | Hand-weighted linear score: relevance 0.30, spec fit 0.25, priority fit 0.15, quality 0.20 (A) / 0.30 (B), popularity 0.10 (A) / 0 (B). Bayesian rating (m=50). Brand cap 3. Step 8 added CPU tiers, named-brand exemption, exact-model boost; v5 added kids/bulk mismatch penalties. | Weights set by hand. Several rules were added after inspecting the test queries (see §3). |
| Intent extraction | Implemented (rules) | Regex + YAML configs: price patterns, use cases → requirements, priorities, explicit specs. LLM path: tool arguments to `search_products`. | Inferred requirements (video editing → 16 GB) are treated the same as stated ones. LLM arguments are not schema-validated beyond JSON parsing. No typo handling. |
| Assistant | Partial | Groq → Gemini → rules fallback, max 4 tool steps, 8 s timeout, one-question limit, deterministic answers for compare/why/battery from results on screen, output check that blocks refs, ASINs and prices not returned by tools. | No execution trace stored, no per-tool timing, product text passed to the LLM without untrusted-data framing, no rate limit on the public chat endpoint (LLM cost exposure). |
| Evaluation | Partial | `evaluate.py`: 30 golden queries, criteria labels or LLM-judge labels; P@5/10, Recall@10, NDCG@5/10, MRR, requirement satisfaction, latency, bias. `judge.py` + 20-item human check. `evaluate_agent.py`: 11 scripted conversations. | Single dataset used for development and reporting (§3). Pool bias. No confidence intervals. |
| Event tracking | Partial | search, impression, click, up/down, compare, chat_*, clarify, guard_triggered, llm_fallback. Deterministic 50/50 ranker split by `md5(session_id)`. | No save, reformulation or feedback-text events. No experiment versioning. |
| Authentication / authorization | **Missing** | None. `/stats`, `/api/insights/*` and `/compare_legacy` are public. | Phase 1. |
| Testing | **Missing** | No automated tests; only manual scripts. | Phase 1 adds pytest + CI. |
| Security | **Missing controls** | Keys in `.env` (git-ignored, good). | See §4. |
| Deployment | **Missing** | `uvicorn --reload` on localhost. | Later phase. |
| Learned ranking (Ranker C) | Proposed | — | Needs more labelled queries first (§5). |
| Personalization | Proposed | — | Phase 6. |

## 2. How every reported metric is calculated

Code: `src/evaluate.py`, `src/criteria.py`, `src/judge.py`, `src/evaluate_agent.py`.

- **Systems.** Keyword = BM25 top 10; Semantic = vector top 10; Hybrid = RRF top 10; Ranker A/B = re-rank of the hybrid top 100, then top 10 with a brand cap of 3. The budget pre-filter applies to all systems.
- **Grades.** Per query and product, 0/1/2.
  - *Criteria labels*: 0 if any `must` criterion fails, 2 if every `must` and `nice` criterion is met, otherwise 1. A missing spec counts as failing. Every catalog product in the category is graded, so the label pool is complete.
  - *LLM-judge labels*: `openai/gpt-oss-120b` on Groq grades the union of the raw/A/B top 10s as they were before Step 8 (470 pairs, 12–20 per query; grades 0: 179, 1: 103, 2: 188). Unlabelled products count as 0.
- **NDCG@k** = DCG@k / IDCG@k with gain `2^g − 1` and discount `log2(i+2)`. IDCG uses the best k grades in the label pool. Queries with IDCG = 0 are excluded (H04 "airpods pro" with criteria labels).
- **P@k** = share of the top k with grade ≥ 1. **MRR** = 1 / rank of the first grade ≥ 1 (0 if none in the top 10).
- **Recall@10** = (grade ≥ 1 in the top 10) / (all grade ≥ 1 items in the pool). With criteria labels the pool is the whole category, so the value is small by construction; with LLM labels it is pooled recall and overstates true recall.
- **Requirement satisfaction@10** = share of the top 10 that meet every parsed requirement (`requirements.report`, unknown = not met).
- **Latency** = wall-clock per query per system on the developer machine; p50 and p95 over 30 queries (p95 of 30 values is close to the maximum).
- **Judge agreement** = exact match and within-one on 20 random pairs graded blind by one person. No kappa is computed; the per-item grades were not saved.

## 3. Leakage and circularity findings

1. **Test-set tuning (most serious).** The Step 8 fixes (CPU tiers, named-brand exemption, exact-model boost, `programming` use case) and the v5 kids/bulk penalties were designed after reading the worst queries of the same 30-query set that reports the results. The "after Step 8" numbers (e.g. NDCG@10 0.811 → 0.862, LLM labels) are therefore **development-set results, not held-out results**, and are likely optimistic. *Fix:* freeze a new held-out test set before any further tuning, report on it only, and stop tuning against the current 30.
2. **Circular criteria labels.** Criteria labels check RAM, storage, weight, price and ANC, the same fields ranker A/B reward. Criteria-label gains partly measure agreement with our own rules. *Mitigation already in place:* LLM-judge labels; must be kept as the primary number.
3. **Pool bias.** LLM labels were pooled from pre-Step 8 rankings. Products that post-Step 8 rankers surface for the first time are unlabelled and count as 0, which biases *against* new rankers and makes Recall@10 a pooled recall. *Fix:* re-pool from all systems being compared before each report.
4. **Judge independence.** The judge is the same model family the assistant uses (Groq `gpt-oss-120b`). It judges retrieval, not the assistant's own text, so self-grading is limited, but the human check is small (n=20, single annotator, no kappa). *Fix:* a second judge model plus 100+ human-graded pairs with saved per-item grades.
5. **Category given to the systems.** Golden queries pass the category explicitly, so category-detection errors are not measured. *Fix:* separate intent-extraction accuracy evaluation.
6. **Agent tests are development tests.** The 11 conversations were written alongside the code they test. *Fix:* a held-out conversation set written before further agent changes.
7. **No overlap between ranker weights and data.** Weights are hand-set, not fitted, so there is no train/test leakage in the ML sense yet; the issue is human tuning (item 1).

## 4. Security findings

| # | Finding | Severity | Phase 1 fix |
|---|---|---|---|
| S1 | No authentication; evaluation, event stats and traces are public | High | `/admin` console with server-side sessions and RBAC; public Insights removed |
| S2 | No rate limiting on `/api/assistant/chat` (each call can spend LLM quota) | Medium | Per-IP limit on chat; login rate limiting |
| S3 | API keys appeared in screenshots | High (operational) | Rotate keys; keys stay server-side in `.env`, never sent to the browser |
| S4 | Retrieved product text reaches the LLM without untrusted-data framing | Medium | Phase 5: delimit tool results as data, strip instruction-like text, keep output validation |
| S5 | `/feedback` accepts unauthenticated writes | Low (by design) | Validate event names and lengths (already), add rate limit |
| S6 | No security headers | Low | `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, a restrictive CSP for admin |
| S7 | Free-text user messages stored in the event log | Low | Truncated to 300 chars (already); retention setting later |

## 5. Ranker C feasibility

30 query groups and 470 labelled pairs are not enough for LambdaMART. With query-grouped splits, the test fold would hold 6–9 queries, too few to measure a difference. The plan is:
1. Expand to 150–200 queries with pooled labels (Phase 7 work, brought forward).
2. First add a **pretrained cross-encoder** (`cross-encoder/ms-marco-MiniLM-L-6-v2`, free, CPU) as Ranker C on the hybrid top 30. It needs no training data, so it can be evaluated honestly on a held-out set straight away.
3. Train LightGBM LambdaMART only once the expanded set allows query-grouped train/validation/test splits; report on the held-out test split only.

## 6. Implementation plan

| Phase | Deliverable | Order and reason |
|---|---|---|
| 1 (this round) | `/admin` IntentIQ Console, Argon2id auth, sessions, CSRF, rate limits, RBAC, audit log, feature flags, request IDs, health metrics, Insights removed from the public site, saved products, tests + CI | Security first: S1–S3, S5, S6 |
| 1b (this round) | This audit, plus leakage flags shown in the console next to every offline metric | Stops the current numbers being over-claimed |
| 7a (next) | Benchmark v2: 150–200 queries, dev/test split frozen before tuning, re-pooled labels, second judge, saved human grades, bootstrap confidence intervals | Every later phase needs it to prove anything |
| 2 | Typed intent schema (pydantic), stated vs inferred requirements, typo tolerance, query expansion | Fixes the hard/soft distinction |
| 3 | Ranker C: cross-encoder first, LambdaMART when data allows | Only meaningful after 7a |
| 4–5 | Tool-based agent with execution traces, untrusted-data framing, grounding checks | Builds on 2 |
| 6 | Optional profiles and content-based personalization | Customer value, low risk |
| 8–10 | Experiment framework, monitoring dashboards, remaining docs and deployment | Ongoing |
