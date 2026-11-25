# Benchmark v2 · split **test** · labels: criteria
Run 2026-11-25T17:50:38 · git ababb58-dirty

## Intent extraction

| Metric | old |
|---|---|
| Queries | 88 |
| Category accuracy | 0.7727 |
| Action (search/clarify/out-of-scope) | 0.6818 |
| Budget exact | 0.9773 |
| Constraints precision | 0.5517 |
| Constraints recall | 0.5714 |
| Constraints F1 | 0.5614 |
| Needs precision | 0.8 |
| Needs recall | 0.4651 |
| Needs F1 | 0.5882 |
| Intent latency p50 (ms) | 0.2 |
| Intent latency p95 (ms) | 14.3 |

## Ranking (NDCG@10)

| Variant | old |
|---|---|
| A_e2e (n=77) | 0.4958 |
| A_oracle (n=77) | 0.6612 |
| B_e2e (n=77) | 0.5048 |
| B_oracle (n=77) | 0.6647 |

Catalog gaps (no product meets `must`, excluded from criteria NDCG): H29
