# Benchmark v2: frozen

Frozen on 2026-11-25, **before** any Intent v2 code was written. This commit is the proof: the benchmark
commit comes before every Intent v2 commit in `git log`.

| File | SHA-256 |
|---|---|
| queries.yaml | `77ddd08ca2f210cf02360b73065b63ab1d716da7ec771a9308c0b0dd37c46f62` |
| splits.json | `e9351a3084dce4190a2be590dbcb38df99d8a7dcede531c3915ea4e3d0ecfe91` |

Rules:
- **dev** (32 queries) may be inspected and used for tuning.
- **test** (88 queries) is only run for reporting. Failures on test are not used to change code or configs.
- Any change to queries.yaml or splits.json changes the hash above, and `src/evaluate_v2.py` refuses to report
  on a modified benchmark unless run with `--allow-modified` (and then it says so in the report).
- Honest caveat: the queries and gold labels were written by the same developer/AI pair that builds the system.
  Freezing them first removes tuning leakage, not author bias. A second human labeller is still a next step.
