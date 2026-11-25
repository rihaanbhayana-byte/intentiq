# Benchmark v2 · split **dev** · labels: criteria
Run 2026-11-25T18:06:24 · git d396245-dirty

## Intent extraction

| Metric | llm |
|---|---|
| Queries | 32 |
| Category accuracy | 0.9375 |
| Action (search/clarify/out-of-scope) | 0.9375 |
| Budget exact | 1.0 |
| Constraints precision | 0.9231 |
| Constraints recall | 0.8276 |
| Constraints F1 | 0.8727 |
| Needs precision | 0.6 |
| Needs recall | 0.875 |
| Needs F1 | 0.7119 |
| Intent latency p50 (ms) | 8714.8 |
| Intent latency p95 (ms) | 10833.9 |

## Ranking (NDCG@10)

| Variant | llm |
|---|---|
| B_e2e (n=27) | 0.7954 |
| B_oracle (n=27) | 0.7954 |

Catalog gaps (no product meets `must`, excluded from criteria NDCG): none
