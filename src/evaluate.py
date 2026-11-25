"""Offline evaluation: keyword vs. semantic vs. hybrid retrieval vs. ranker A vs. ranker B.

Run from the project folder:
    python src/evaluate.py                                  # labels from the criteria in eval/golden.yaml
    python src/evaluate.py --labels eval/labels_llm.csv     # LLM-judge labels (from src/judge.py)

Writes eval/results.md, eval/results_per_query.csv and eval/results_<criteria|llm|hand>.json (read by the
Insights dashboard). Every number on the dashboard comes from these files.
"""
import argparse
import csv
import json
import math
import os
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)  # data paths in search.py are relative to the project root
sys.path.insert(0, str(ROOT / "src"))

from criteria import grade  # noqa: E402
from parse import parse_query, retrieval_query  # noqa: E402
from rank import rank  # noqa: E402
from requirements import report, satisfied  # noqa: E402
from search import Searcher  # noqa: E402

K = 10
SYSTEMS = ["bm25", "vector", "raw", "A", "B"]
NAMES = {"bm25": "Keyword (BM25)", "vector": "Semantic (embeddings)", "raw": "Hybrid retrieval (RRF)",
         "A": "Hybrid + ranker A", "B": "Hybrid + ranker B"}


def dcg(grades):
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def load_labels(path):
    labels = {}
    if path and Path(path).exists():
        with open(path) as f:
            for row in csv.DictReader(f):
                labels.setdefault(row["query_id"], {})[row["product_id"]] = int(row["grade"])
    return labels


def run_systems(s, case, prior):
    """Hybrid retrieval, ranker A and ranker B (used by judge.py and label.py to pool results)."""
    out, ms, _ = run_all(s, case, prior)
    return {k: out[k] for k in ("raw", "A", "B")}, {k: ms[k] for k in ("raw", "A", "B")}


def run_all(s, case, prior):
    """Top-K results and latency (ms) for every system on one golden query, plus the parsed intent."""
    q, cat = case["query"], case["category"]
    intent = parse_query(q, default_category=cat)
    if intent["category"] != cat:  # the golden set fixes the category; parse with it
        from agent import intent_for
        intent = intent_for(q, cat)
    out, ms = {}, {}
    for mode in ("bm25", "vector"):
        t = time.perf_counter()
        out[mode] = s.search(retrieval_query(q), cat, intent["max_price"], k=K, mode=mode)
        ms[mode] = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    cand = s.search(retrieval_query(q), cat, intent["max_price"], k=100, mode="hybrid")
    t_ret = (time.perf_counter() - t) * 1000
    out["raw"], ms["raw"] = cand.head(K), t_ret
    for name in ("A", "B"):
        t1 = time.perf_counter()
        out[name] = rank(cand, intent, cat, prior, name, k=K, brand_cap=3) if len(cand) else cand
        ms[name] = t_ret + (time.perf_counter() - t1) * 1000
    return out, ms, intent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="eval/golden.yaml")
    ap.add_argument("--labels", default="eval/labels.csv")
    ap.add_argument("--out", default="eval/results.md")
    a = ap.parse_args()

    cases = yaml.safe_load(open(a.golden))
    human = load_labels(a.labels)
    source = ("llm" if "llm" in Path(a.labels).name else "hand") if human else "criteria"
    s = Searcher()
    cat_df = {c: s.df[s.df["category"] == c] for c in s.df["category"].unique()}
    prior = {c: float(d["avg_rating"].mean()) for c, d in cat_df.items()}

    per_query, exposure, pop, unanswerable = [], {n: Counter() for n in SYSTEMS}, {n: [] for n in SYSTEMS}, []
    for case in cases:
        cat = case["category"]
        hl = human.get(case["id"])
        if hl:  # labelled items only; unlabelled products count as 0
            all_grades = list(hl.values())
            gfun = lambda r, hl=hl: hl.get(str(r["product_id"]), 0)  # noqa: E731
        else:
            all_grades = [grade(r, case) for _, r in cat_df[cat].iterrows()]
            gfun = lambda r, case=case: grade(r, case)  # noqa: E731
        ideal = sorted(all_grades, reverse=True)
        n_rel = sum(g >= 1 for g in all_grades)
        idcg10, idcg5 = dcg(ideal[:K]), dcg(ideal[:5])
        if idcg10 == 0:
            unanswerable.append(case["id"])
        results, ms, intent = run_all(s, case, prior[cat])
        for name in SYSTEMS:
            df = results[name]
            g = [gfun(r) for _, r in df.iterrows()]
            first = next((i for i, x in enumerate(g) if x >= 1), None)
            brands = [str(b).lower() for b in df["brand"]] if len(df) else []
            exposure[name].update(brands)
            pop[name] += [float(x) for x in df["num_ratings"]] if len(df) else []
            reps = [report(r, intent, cat) for _, r in df.iterrows()]
            has_req = bool(intent["constraints"] or intent["max_price"])
            per_query.append({
                "query_id": case["id"], "category": cat, "system": name, "labels": source if hl else "criteria",
                "ndcg5": round(dcg(g[:5]) / idcg5, 4) if idcg5 else None,
                "ndcg10": round(dcg(g) / idcg10, 4) if idcg10 else None,
                "p5": round(sum(x >= 1 for x in g[:5]) / 5, 4),
                "p10": round(sum(x >= 1 for x in g[:K]) / K, 4),
                "recall10": round(sum(x >= 1 for x in g[:K]) / n_rel, 4) if n_rel else None,
                "mrr": round(1 / (first + 1), 4) if first is not None else 0.0,
                "req_sat10": round(sum(satisfied(x) for x in reps) / len(reps), 4) if reps and has_req else None,
                "n_results": len(df), "unique_brands": len(set(brands)),
                "top_brand_share": round(Counter(brands).most_common(1)[0][1] / len(brands), 3) if brands else None,
                "latency_ms": round(ms[name], 1), "n_relevant": n_rel, "query": case["query"],
            })
        per_query[-1]["intent"] = {"use_cases": intent["use_cases"], "max_price": intent["max_price"],
                                   "constraints": intent["constraints"], "priorities": intent["priorities"]}

    pq = pd.DataFrame([{k: v for k, v in r.items() if k != "intent"} for r in per_query])
    Path("eval").mkdir(exist_ok=True)
    pq.to_csv("eval/results_per_query.csv", index=False)
    ans = pq[pq["ndcg10"].notna()]
    metrics = ["ndcg10", "ndcg5", "p10", "p5", "recall10", "mrr", "req_sat10"]

    def summary(df):
        rows = {}
        for name in SYSTEMS:
            d = df[df["system"] == name]
            lat = pq[(pq["system"] == name) & pq["query_id"].isin(d["query_id"])]["latency_ms"]
            rows[name] = {m: (round(float(d[m].dropna().mean()), 4) if d[m].notna().any() else None) for m in metrics}
            rows[name].update(latency_p50=round(float(lat.median()), 1) if len(lat) else None,
                              latency_p95=round(float(lat.quantile(0.95)), 1) if len(lat) else None,
                              zero_result_rate=round(float((pq[(pq["system"] == name) & pq["query_id"].isin(d["query_id"])]["n_results"] == 0).mean()), 4) if len(d) else None,
                              queries=int(d["query_id"].nunique()))
        return rows

    overall = summary(ans)
    by_cat = {c: summary(ans[ans["category"] == c]) for c in sorted(ans["category"].unique())}
    piv = ans.pivot(index="query_id", columns="system", values="ndcg10")
    h2h = {}
    for x, y in [("A", "raw"), ("B", "raw"), ("A", "B"), ("raw", "bm25"), ("raw", "vector")]:
        d = piv[x] - piv[y]
        h2h[f"{x}_vs_{y}"] = {"wins": int((d > 0.001).sum()), "ties": int((d.abs() <= 0.001).sum()), "losses": int((d < -0.001).sum())}
    cat_counts = Counter(s.df["brand"].astype(str).str.lower())
    total = sum(cat_counts.values())
    bias = {}
    for name in SYSTEMS:
        d = pq[pq["system"] == name]
        tot = sum(exposure[name].values()) or 1
        v = np.array(pop[name]) if pop[name] else np.array([0.0])
        bias[name] = {"unique_brands": round(float(d["unique_brands"].mean()), 2),
                      "top_brand_share": round(float(d["top_brand_share"].mean()), 3),
                      "top3": [{"brand": b, "exposure": round(n / tot, 3), "catalog": round(cat_counts[b] / total, 3)} for b, n in exposure[name].most_common(3)],
                      "median_reviews": float(np.median(v)), "share_under_20_reviews": round(float((v < 20).mean()), 3)}
    queries = []
    for case in cases:
        d = pq[pq["query_id"] == case["id"]].set_index("system")
        intent = next(r.get("intent") for r in per_query if r["query_id"] == case["id"] and "intent" in r)
        queries.append({"id": case["id"], "query": case["query"], "category": case["category"], "intent": intent,
                        "n_relevant": int(d["n_relevant"].iloc[0]),
                        "systems": {n: {m: (None if pd.isna(d.loc[n, m]) else float(d.loc[n, m])) for m in metrics + ["latency_ms"]} for n in SYSTEMS}})
    result = {"run_at": datetime.now().isoformat(timespec="seconds"), "labels": source, "k": K,
              "n_queries": len(cases), "n_scored": int(ans["query_id"].nunique()), "unanswerable": unanswerable,
              "system_names": NAMES, "overall": overall, "by_category": by_cat, "head_to_head": h2h, "bias": bias,
              "queries": queries, "definitions": {
                  "ndcg10": "Graded ranking quality of the top 10 (2 = great, 1 = acceptable, 0 = wrong), 1.0 = ideal order.",
                  "p10": "Share of the top 10 graded acceptable or better.",
                  "recall10": ("Share of all relevant catalog products found in the top 10." if source == "criteria" else
                               "Share of the judged-relevant products (pooled from earlier runs) found in the top 10."),
                  "mrr": "1 / position of the first relevant result.",
                  "req_sat10": "Share of the top 10 meeting every parsed requirement (missing specs count as not met)."}}
    Path(f"eval/results_{source}.json").write_text(json.dumps(result, indent=1))

    lines = ["# IntentIQ offline evaluation", "",
             f"Run {datetime.now():%Y-%m-%d %H:%M} · {len(cases)} queries · top {K} · labels: "
             f"{a.labels + ' for ' + str(len(human)) + ' queries, criteria for the rest' if human else 'criteria from golden.yaml'}", ""]

    def table(rows, title):
        lines.extend([f"## {title}", "", "| System | NDCG@10 | NDCG@5 | P@10 | P@5 | Recall@10 | MRR | Requirements met (top 10) | p50 ms | p95 ms |",
                      "|---|---|---|---|---|---|---|---|---|---|"])
        f = lambda v: "-" if v is None else f"{v:.3f}"  # noqa: E731
        pct = lambda v: "-" if v is None else f"{v:.0%}"  # noqa: E731
        for name in SYSTEMS:
            r = rows[name]
            lines.append(f"| {NAMES[name]} | {f(r['ndcg10'])} | {f(r['ndcg5'])} | {f(r['p10'])} | {f(r['p5'])} | {f(r['recall10'])} | "
                         f"{f(r['mrr'])} | {pct(r['req_sat10'])} | {r['latency_p50']} | {r['latency_p95']} |")
        lines.append("")

    table(overall, "Overall")
    for c, rows in by_cat.items():
        table(rows, c.capitalize())
    lines.extend(["## Head to head (NDCG@10 per query)", "", "| Comparison | Wins | Ties | Losses |", "|---|---|---|---|"])
    for k_, v in h2h.items():
        x, y = k_.split("_vs_")
        lines.append(f"| {NAMES[x]} vs {NAMES[y]} | {v['wins']} | {v['ties']} | {v['losses']} |")
    lines.extend(["", "## Brand concentration and popularity", "",
                  "| System | Avg unique brands | Avg top-brand share | Median reviews shown | Shown with < 20 reviews |", "|---|---|---|---|---|"])
    for name in SYSTEMS:
        b = bias[name]
        lines.append(f"| {NAMES[name]} | {b['unique_brands']:.1f} | {b['top_brand_share']:.0%} | {b['median_reviews']:,.0f} | {b['share_under_20_reviews']:.0%} |")
    if unanswerable:
        lines.extend(["", "## Queries with no relevant product in the catalog", "",
                      "Excluded from NDCG. Each is a catalog gap: " + ", ".join(unanswerable)])
    lines.extend(["", "## Worst queries for ranker A", "", "| Query | NDCG@10 | Hybrid retrieval NDCG@10 |", "|---|---|---|"])
    for qid, row in piv.sort_values("A").head(5).iterrows():
        q = pq[(pq["query_id"] == qid)]["query"].iloc[0]
        lines.append(f"| {qid}: {q} | {row['A']:.3f} | {row['raw']:.3f} |")
    lines.extend(["", "## Caveats", "",
                  "- Criteria labels reward the same specs ranker A scores, so they can flatter it. LLM-judge labels "
                  "(src/judge.py, spot-checked by hand) reduce that bias.",
                  "- Recall@10 with criteria labels is low by design: dozens of catalog products can meet a broad query.",
                  "- Missing specs count as not meeting a requirement.",
                  "- 30 queries is a small set: treat differences under about 0.03 NDCG as noise."])
    Path(a.out).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nSaved {a.out}, eval/results_per_query.csv and eval/results_{source}.json")


if __name__ == "__main__":
    main()
