# Benchmark v2 · split **dev** · labels: criteria
Run 2026-11-25T17:50:07 · git 64500c4

## Intent extraction

| Metric | old |
|---|---|
| Queries | 32 |
| Category accuracy | 0.9375 |
| Action (search/clarify/out-of-scope) | 0.9062 |
| Budget exact | 1.0 |
| Constraints precision | 0.5641 |
| Constraints recall | 0.7586 |
| Constraints F1 | 0.6471 |
| Needs precision | 0.8462 |
| Needs recall | 0.4583 |
| Needs F1 | 0.5946 |
| Intent latency p50 (ms) | 0.9 |
| Intent latency p95 (ms) | 18.7 |

## Ranking (NDCG@10)

| Variant | old |
|---|---|
| A_e2e (n=27) | 0.6177 |
| A_oracle (n=27) | 0.6485 |
| B_e2e (n=27) | 0.6465 |
| B_oracle (n=27) | 0.6764 |

Catalog gaps (no product meets `must`, excluded from criteria NDCG): none
