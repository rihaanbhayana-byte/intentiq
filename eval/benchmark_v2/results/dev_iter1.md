# Benchmark v2 · split **dev** · labels: criteria
Run 2026-11-25T18:02:10 · git d396245-dirty

## Intent extraction

| Metric | old | rules | llm |
|---|---|---|---|
| Queries | 32 | 32 | 32 |
| Category accuracy | 0.9375 | 0.9688 | 0.9688 |
| Action (search/clarify/out-of-scope) | 0.9062 | 0.9688 | 0.9688 |
| Budget exact | 1.0 | 1.0 | 1.0 |
| Constraints precision | 0.7586 | 0.9667 | 0.9231 |
| Constraints recall | 0.7586 | 1.0 | 0.8276 |
| Constraints F1 | 0.7586 | 0.9831 | 0.8727 |
| Needs precision | 0.9048 | 0.913 | 0.5333 |
| Needs recall | 0.7917 | 0.875 | 1.0 |
| Needs F1 | 0.8444 | 0.8936 | 0.6957 |
| Intent latency p50 (ms) | 0.9 | 1.3 | 10846.4 |
| Intent latency p95 (ms) | 16.2 | 8.0 | 15297.3 |

## Ranking (NDCG@10)

| Variant | old | rules | llm |
|---|---|---|---|
| A_e2e (n=27) | 0.6628 | 0.7509 | 0.7815 |
| A_oracle (n=27) | 0.6945 | 0.7715 | 0.7815 |
| B_e2e (n=27) | 0.6872 | 0.7703 | 0.7956 |
| B_oracle (n=27) | 0.718 | 0.7897 | 0.7956 |

Catalog gaps (no product meets `must`, excluded from criteria NDCG): none
