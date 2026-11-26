# Benchmark v2 · split **dev** · labels: criteria
Run 2026-11-25T18:33:50 · git ab763f2-dirty

## Intent extraction

| Metric | rules | llm |
|---|---|---|
| Queries | 32 | 32 |
| Category accuracy | 0.9688 | 1.0 |
| Action (search/clarify/out-of-scope) | 0.9688 | 1.0 |
| Budget exact | 1.0 | 1.0 |
| Constraints precision | 1.0 | 1.0 |
| Constraints recall | 1.0 | 1.0 |
| Constraints F1 | 1.0 | 1.0 |
| Needs precision | 0.913 | 0.7419 |
| Needs recall | 0.875 | 0.9583 |
| Needs F1 | 0.8936 | 0.8364 |
| Intent latency p50 (ms) | 1.3 | 2.1 |
| Intent latency p95 (ms) | 18.9 | 7.5 |

## Ranking (NDCG@10)

| Variant | rules | llm |
|---|---|---|
| B_e2e (n=27) | 0.774 | 0.7873 |
| B_oracle (n=27) | 0.7934 | 0.7873 |

Catalog gaps (no product meets `must`, excluded from criteria NDCG): none
