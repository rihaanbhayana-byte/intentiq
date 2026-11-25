# Benchmark v2 · split **test** · labels: criteria
Run 2026-11-25T18:22:51 · git 72fffc8

## Intent extraction

| Metric | old | rules | llm |
|---|---|---|---|
| Queries | 88 | 88 | 88 |
| Category accuracy | 0.7841 | 0.9545 | 0.9886 |
| Action (search/clarify/out-of-scope) | 0.6932 | 0.9545 | 0.9886 |
| Budget exact | 0.9773 | 1.0 | 0.9886 |
| Constraints precision | 0.5333 | 1.0 | 1.0 |
| Constraints recall | 0.5714 | 0.9286 | 0.9286 |
| Constraints F1 | 0.5517 | 0.963 | 0.963 |
| Needs precision | 0.8413 | 0.8657 | 0.6882 |
| Needs recall | 0.6163 | 0.6744 | 0.7442 |
| Needs F1 | 0.7114 | 0.7582 | 0.7151 |
| Intent latency p50 (ms) | 0.3 | 1.1 | 1745.4 |
| Intent latency p95 (ms) | 14.9 | 3.4 | 11562.2 |

## Ranking (NDCG@10)

| Variant | old | rules | llm |
|---|---|---|---|
| A_e2e (n=77) | 0.5079 | 0.7156 | 0.7525 |
| A_oracle (n=77) | 0.6801 | 0.742 | 0.7655 |
| B_e2e (n=77) | 0.5152 | 0.718 | 0.7646 |
| B_oracle (n=77) | 0.6849 | 0.7446 | 0.7776 |

Catalog gaps (no product meets `must`, excluded from criteria NDCG): H29
