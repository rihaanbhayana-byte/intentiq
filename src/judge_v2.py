"""LLM-as-judge labels for benchmark v2, pooled from every system being compared (fixes v1's pool bias).

    python src/judge_v2.py --results baseline_test intent_v2_test          # grade the pooled top 10s
    python src/judge_v2.py --results baseline_test intent_v2_test --report # NDCG@10 with judge labels

The pool for each query is the union of the top 10 from every system and variant in the given result files, so
a new system is never penalised for surfacing products nobody graded. The judge (gpt-oss-120b on Groq) sees the
query and product specs, not which system returned the product. Resumable: graded queries are skipped. LLM calls
use retries with backoff and an on-disk cache, so a rate limit never loses work.
"""
import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))

import llm  # noqa: E402
from judge import PROMPT, describe, parse  # noqa: E402

BENCH = ROOT / "eval" / "benchmark_v2"
OUT = BENCH / "labels_judge.csv"
K = 10


def load_results(names):
    return {n: json.loads((BENCH / "results" / f"{n}.json").read_text()) for n in names}


def pools(results):
    pool, meta = {}, {}
    for res in results.values():
        for r in res["queries"]:
            for ids in (r.get("top10") or {}).values():
                pool.setdefault(r["id"], [])
                for pid in ids[:K]:
                    if pid not in pool[r["id"]]:
                        pool[r["id"]].append(pid)
            meta[r["id"]] = r["query"]
    return pool, meta


def grade_all(results):
    import pandas as pd
    import yaml
    df = pd.read_parquet("data/catalog.parquet").set_index("product_id", drop=False)
    gold = {c["id"]: c["gold"] for c in yaml.safe_load((BENCH / "queries.yaml").read_text())}
    pool, meta = pools(results)
    done = set()
    if OUT.exists():
        with open(OUT) as f:
            done = {row["query_id"] for row in csv.DictReader(f)}
    new = not OUT.exists()
    with open(OUT, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["query_id", "product_id", "grade", "reason"])
        for qid, ids in pool.items():
            if qid in done or not ids:
                continue
            rows = [df.loc[i] for i in ids if i in df.index]
            lines = "\n".join(f"{n}. {describe(r)}" for n, r in enumerate(rows, 1))
            msg = [{"role": "user", "content": PROMPT.format(query=meta[qid], category=gold[qid]["category"], products=lines)}]
            for attempt in range(3):
                try:
                    reply, _ = llm.chat(msg, temperature=0, timeout=90, retries=5, deadline=600, cache=True, purpose="judge_v2")
                    grades = parse(reply.get("content"), len(rows))
                    break
                except (llm.LLMUnavailable, ValueError, json.JSONDecodeError) as e:
                    print(f"  {qid}: {str(e)[:120]} (attempt {attempt + 1})")
                    grades = None
            if grades is None:
                print(f"  {qid}: skipped, run again later")
                continue
            for n, r in enumerate(rows, 1):
                if n in grades:
                    w.writerow([qid, r["product_id"], grades[n][0], grades[n][1]])
            f.flush()
            print(f"{qid}: graded {len(grades)} of {len(rows)}")


def dcg(g):
    return sum((2 ** x - 1) / math.log2(i + 2) for i, x in enumerate(g))


def report(results):
    labels = {}
    with open(OUT) as f:
        for row in csv.DictReader(f):
            labels.setdefault(row["query_id"], {})[row["product_id"]] = int(row["grade"])
    out = {}
    for name, res in results.items():
        systems = sorted({r["system"] for r in res["queries"]})
        for s in systems:
            rows = [r for r in res["queries"] if r["system"] == s and r["id"] in labels]
            for key in sorted({k for r in rows for k in r["top10"]}):
                vals = []
                for r in rows:
                    g = labels[r["id"]]
                    idcg = dcg(sorted(g.values(), reverse=True)[:K])
                    if idcg:
                        vals.append(dcg([g.get(i, 0) for i in r["top10"].get(key, [])[:K]]) / idcg)
                out[f"{name}/{s}/{key}"] = (round(sum(vals) / len(vals), 4) if vals else None, len(vals))
    lines = ["| Run / system / variant | NDCG@10 (LLM judge) | n |", "|---|---|---|"]
    lines += [f"| {k} | {v[0]} | {v[1]} |" for k, v in out.items()]
    (BENCH / "results" / "judge_report.md").write_text("# Benchmark v2: NDCG@10 with pooled LLM-judge labels\n\n" + "\n".join(lines) + "\n")
    (BENCH / "results" / "judge_report.json").write_text(json.dumps(out, indent=1))
    print("\n".join(lines))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", nargs="+", required=True)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    res = load_results(a.results)
    if not a.report:
        grade_all(res)
    report(res)
