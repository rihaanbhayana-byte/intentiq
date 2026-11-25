"""Benchmark v2 evaluation: intent extraction + end-to-end ranking on the frozen held-out set.

    python src/evaluate_v2.py --systems old --split test --name baseline     # before Intent v2
    python src/evaluate_v2.py --systems old rules llm --split test --name intent_v2
    python src/evaluate_v2.py ... --labels eval/benchmark_v2/labels_judge.csv  # NDCG with LLM-judge labels

Intent metrics (per system, against the gold intents in eval/benchmark_v2/queries.yaml):
  category_acc    predicted category == gold (null == null)
  action_acc      search / clarify / out_of_scope chosen correctly
  budget_acc      max_price equal within $1 (null == null)
  constraints     micro precision / recall / F1 over stated hard constraints (each brand counts once)
  needs           micro precision / recall / F1 over needs (anc: true implies noise_cancelling)
Ranking metrics (queries with a gold category and relevance criteria):
  NDCG@10 end-to-end: the system detects the category itself; a wrong or missing category scores 0.
  NDCG@10 oracle: the gold category is supplied (comparable with the v1 evaluation).
  Labels: criteria grades (complete pool) or LLM-judge grades (pooled; unlabelled = 0).

Writes eval/benchmark_v2/results/<name>.json and .md, and appends a summary row to eval/history.jsonl
(the console's "eval over time" chart).
"""
import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))

BENCH = ROOT / "eval" / "benchmark_v2"
RESULTS = BENCH / "results"
HISTORY = ROOT / "eval" / "history.jsonl"
K = 10
BRAND_ALIASES = {"anker": "soundcore", "audiotechnica": "audiotechnica", "macbook": "apple"}


# ---------------- benchmark loading ----------------
def frozen_hashes():
    text = (BENCH / "FROZEN.md").read_text()
    return dict(re.findall(r"\| (queries\.yaml|splits\.json) \| `([0-9a-f]{64})` \|", text))


def load_benchmark(allow_modified=False):
    want = frozen_hashes()
    modified = []
    for name, h in want.items():
        if hashlib.sha256((BENCH / name).read_bytes()).hexdigest() != h:
            modified.append(name)
    if modified and not allow_modified:
        raise SystemExit(f"Benchmark files changed since freezing: {modified}. Re-run with --allow-modified to report anyway.")
    cases = yaml.safe_load((BENCH / "queries.yaml").read_text())
    splits = json.loads((BENCH / "splits.json").read_text())
    for c in cases:
        c["split"] = splits[c["id"]]
        g = c["gold"]
        g.setdefault("category", None)
        g.setdefault("out_of_scope", False)
        g.setdefault("should_clarify", False)
        g.setdefault("max_price", None)
        g.setdefault("constraints", {})
        g.setdefault("needs", [])
    return cases, modified


# ---------------- normalisation and scoring ----------------
def _brand(b):
    b = re.sub(r"[^a-z0-9]", "", str(b).lower())
    return BRAND_ALIASES.get(b, b)


def constraint_pairs(cons):
    """{key: value} -> set of comparable (key, value) pairs. Lists become one pair per item."""
    out = set()
    for k, v in (cons or {}).items():
        if v is None or v == [] or v == "":
            continue
        if k in ("brands", "exclude_brands"):
            out |= {(k, _brand(x)) for x in (v if isinstance(v, (list, tuple, set)) else [v])}
        elif isinstance(v, bool):
            out.add((k, v))
        elif isinstance(v, (int, float)):
            out.add((k, round(float(v), 1)))
        else:
            out.add((k, str(v).lower()))
    return out


def _num_close(a, b):
    return isinstance(a, float) and isinstance(b, float) and abs(a - b) <= max(0.06 * abs(b), 0.15)


def match_pairs(pred, gold):
    """TP / FP / FN with numeric tolerance (6%, so 13 vs 13.3 inch or 15.6 vs 15.5 match)."""
    gold, pred = set(gold), set(pred)
    tp = 0
    unmatched_pred = set(pred)
    for g in gold:
        hit = next((p for p in unmatched_pred if p[0] == g[0] and (p[1] == g[1] or _num_close(p[1], g[1]))), None)
        if hit is not None:
            tp += 1
            unmatched_pred.discard(hit)
    return tp, len(unmatched_pred), len(gold) - tp


def needs_set(needs, cons):
    s = set(needs or [])
    if (cons or {}).get("anc") is True:
        s.add("noise_cancelling")
    return s


def action(i):
    if i.get("out_of_scope"):
        return "out_of_scope"
    if i.get("should_clarify") or not i.get("category"):
        return "clarify"
    return "search"


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return round(p, 4), round(r, 4), round(f, 4)


def score_intent(pred, gold):
    """Per-query comparison. pred/gold use the benchmark schema."""
    c = match_pairs(constraint_pairs(pred.get("constraints")), constraint_pairs(gold.get("constraints")))
    pn, gn = needs_set(pred.get("needs"), pred.get("constraints")), needs_set(gold.get("needs"), gold.get("constraints"))
    gp, pp = gold.get("max_price"), pred.get("max_price")
    return {
        "category": (pred.get("category") or None) == (gold.get("category") or None),
        "action": action(pred) == action(gold),
        "budget": (gp is None and pp is None) or (gp is not None and pp is not None and abs(float(gp) - float(pp)) <= 1),
        "cons": c, "needs": (len(pn & gn), len(pn - gn), len(gn - pn)),
    }


def aggregate(rows):
    n = len(rows) or 1
    ct = [sum(r["cons"][i] for r in rows) for i in range(3)]
    nt = [sum(r["needs"][i] for r in rows) for i in range(3)]
    cp, cr, cf = prf(*ct)
    np_, nr, nf = prf(*nt)
    return {"n": len(rows), "category_acc": round(sum(r["category"] for r in rows) / n, 4),
            "action_acc": round(sum(r["action"] for r in rows) / n, 4),
            "budget_acc": round(sum(r["budget"] for r in rows) / n, 4),
            "constraints_p": cp, "constraints_r": cr, "constraints_f1": cf,
            "needs_p": np_, "needs_r": nr, "needs_f1": nf}


# ---------------- systems ----------------
def old_intent(q, brands_by_cat):
    """The pre-v2 rule parser (parse.py), mapped to the benchmark schema. Generous: brands are read with
    rank.named() even though the old parser didn't return them."""
    from parse import parse_query
    from rank import named
    it = parse_query(q)
    cat = it["category"]
    cons = dict(it["constraints"])
    if cat:
        from parse import CONFIGS
        generic = {w for cfg in CONFIGS.values() for w in cfg["keywords"]}  # a "Headphones" brand exists in the data
        b, _ = named(q.lower(), brands_by_cat[cat] - generic)
        if b:
            cons["brands"] = sorted(b)
    pred = {"category": cat, "out_of_scope": False, "should_clarify": cat is None, "max_price": it["max_price"],
            "constraints": cons, "needs": list(it["priorities"])}
    return pred, it


def make_systems(names, searcher):
    brands_by_cat = {c: set(searcher.df.loc[searcher.df["category"] == c, "brand"].dropna().astype(str).str.lower())
                     for c in searcher.df["category"].unique()}
    systems = {}
    for name in names:
        if name == "old":
            systems[name] = lambda q, _b=brands_by_cat: old_intent(q, _b)
        else:
            import intent as I  # Intent v2 (src/intent.py)
            use_llm = name == "llm"

            def run(q, _u=use_llm):
                it = I.extract(q, use_llm=_u, cache=True, deadline=60, retries=4)
                if _u and it.llm_error:
                    print(f"  LLM fell back to rules for {q!r}: {it.llm_error[:100]}")
                return it.to_benchmark(), it.to_legacy()
            systems[name] = run
    return systems


# ---------------- ranking ----------------
def dcg(grades):
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def rank_for(searcher, q, legacy, cat, prior, ranker):
    from parse import retrieval_query
    from rank import rank
    cand = searcher.search(retrieval_query(q), cat, legacy.get("max_price"), k=100, mode="hybrid")
    ex = [b.lower() for b in legacy.get("exclude_brands") or []]
    if ex and len(cand):
        cand = cand[~cand["brand"].astype(str).str.lower().isin(ex)]
    if cand.empty:
        return []
    out = rank(cand, legacy, cat, prior[cat], ranker, k=K, brand_cap=3)
    return [str(x) for x in out["product_id"]]


def load_judge(path):
    labels = {}
    if path and Path(path).exists():
        with open(path) as f:
            for row in csv.DictReader(f):
                labels.setdefault(row["query_id"], {})[row["product_id"]] = int(row["grade"])
    return labels


def git_sha():
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet"], cwd=ROOT) != 0
        return sha + ("-dirty" if dirty else "")
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--systems", nargs="+", default=["old", "rules", "llm"])
    ap.add_argument("--split", default="test", choices=["dev", "test", "all"])
    ap.add_argument("--rankers", nargs="+", default=["A", "B"])
    ap.add_argument("--name", default=None)
    ap.add_argument("--labels", default=None, help="LLM-judge labels CSV (query_id, product_id, grade)")
    ap.add_argument("--allow-modified", action="store_true")
    ap.add_argument("--no-history", action="store_true")
    a = ap.parse_args()

    from criteria import grade
    from search import Searcher

    cases, modified = load_benchmark(a.allow_modified)
    cases = [c for c in cases if a.split == "all" or c["split"] == a.split]
    s = Searcher()
    cat_df = {c: s.df[s.df["category"] == c] for c in s.df["category"].unique()}
    prior = {c: float(d["avg_rating"].mean()) for c, d in cat_df.items()}
    judge = load_judge(a.labels)
    systems = make_systems(a.systems, s)

    # complete criteria labels per query (every product in the gold category)
    crit = {}
    gaps = []
    for c in cases:
        cat = c["gold"]["category"]
        if not cat or not c.get("relevance"):
            continue
        grades = {str(r["product_id"]): grade(r, c["relevance"]) for _, r in cat_df[cat].iterrows()}
        if max(grades.values()) == 0:
            gaps.append(c["id"])
        crit[c["id"]] = grades

    per_query, summary = [], {}
    for name, fn in systems.items():
        rows, lat = [], []
        for c in cases:
            t = time.perf_counter()
            pred, legacy = fn(c["query"])
            lat.append((time.perf_counter() - t) * 1000)
            sc = score_intent(pred, c["gold"])
            rec = {"system": name, "id": c["id"], "split": c["split"], "query": c["query"], "pred": pred,
                   "intent_ms": round(lat[-1], 1), **{k: sc[k] for k in ("category", "action", "budget")},
                   "cons": sc["cons"], "needs": sc["needs"], "ndcg": {}, "top10": {}}
            if c["id"] in crit:
                gold_cat = c["gold"]["category"]
                for ranker in a.rankers:
                    for mode in ("e2e", "oracle"):
                        if mode == "e2e":
                            cat = pred.get("category") if action(pred) == "search" else None
                            leg = legacy
                        else:
                            cat = gold_cat
                            leg = legacy if (legacy and legacy.get("category") == gold_cat) else fn_oracle(name, c["query"], gold_cat)
                        ids = rank_for(s, c["query"], leg, cat, prior, ranker) if cat == gold_cat else []
                        rec["top10"][f"{ranker}_{mode}"] = ids
                        g = judge.get(c["id"]) if judge else crit[c["id"]]
                        if judge and c["id"] not in judge:
                            continue
                        pool = sorted(g.values(), reverse=True)[:K]
                        idcg = dcg(pool)
                        if c["id"] in gaps and not judge:
                            continue
                        rec["ndcg"][f"{ranker}_{mode}"] = round(dcg([g.get(i, 0) for i in ids]) / idcg, 4) if idcg else None
            rows.append(rec)
        per_query += rows
        agg = aggregate(rows)
        for key in {k for r in rows for k in r["ndcg"]}:
            vals = [r["ndcg"][key] for r in rows if r["ndcg"].get(key) is not None]
            agg[f"ndcg10_{key}"] = round(sum(vals) / len(vals), 4) if vals else None
            agg[f"ndcg10_{key}_n"] = len(vals)
        agg["intent_ms_p50"] = round(sorted(lat)[len(lat) // 2], 1)
        agg["intent_ms_p95"] = round(sorted(lat)[min(len(lat) - 1, int(len(lat) * 0.95))], 1)
        by_type = {}
        for p in "LHVO":
            sub = [r for r in rows if r["id"].startswith(p)]
            if sub:
                by_type[p] = aggregate(sub)
        agg["by_type"] = by_type
        summary[name] = agg

    name = a.name or "_".join(a.systems)
    out = {"run_at": datetime.now().isoformat(timespec="seconds"), "git": git_sha(), "split": a.split,
           "labels": "llm-judge" if judge else "criteria", "benchmark_modified": modified, "catalog_gaps": gaps,
           "summary": summary, "queries": per_query}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(out, indent=1, default=str))
    write_md(out, RESULTS / f"{name}.md")
    if not a.no_history:
        with open(HISTORY, "a") as f:
            for sysname, agg in summary.items():
                f.write(json.dumps({"run_at": out["run_at"], "git": out["git"], "name": name, "split": a.split,
                                    "labels": out["labels"], "system": sysname,
                                    **{k: v for k, v in agg.items() if k != "by_type"}}) + "\n")
    print((RESULTS / f"{name}.md").read_text())


_ORACLE_CACHE = {}


def fn_oracle(name, q, cat):
    """Legacy intent with the category forced (for the oracle-category ranking variant)."""
    key = (name, q, cat)
    if key not in _ORACLE_CACHE:
        if name == "old":
            from agent import intent_for
            _ORACLE_CACHE[key] = intent_for(q, cat)
        else:
            import intent as I
            _ORACLE_CACHE[key] = I.extract(q, use_llm=name == "llm", category=cat, cache=True, deadline=60, retries=4).to_legacy()
    return _ORACLE_CACHE[key]


def write_md(out, path):
    S = out["summary"]
    names = list(S)
    lines = [f"# Benchmark v2 · split **{out['split']}** · labels: {out['labels']}",
             f"Run {out['run_at']} · git {out['git']}" + (f" · **benchmark modified: {out['benchmark_modified']}**" if out["benchmark_modified"] else ""),
             "", "## Intent extraction", "",
             "| Metric | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for key, label in [("n", "Queries"), ("category_acc", "Category accuracy"), ("action_acc", "Action (search/clarify/out-of-scope)"),
                       ("budget_acc", "Budget exact"), ("constraints_p", "Constraints precision"), ("constraints_r", "Constraints recall"),
                       ("constraints_f1", "Constraints F1"), ("needs_p", "Needs precision"), ("needs_r", "Needs recall"),
                       ("needs_f1", "Needs F1"), ("intent_ms_p50", "Intent latency p50 (ms)"), ("intent_ms_p95", "Intent latency p95 (ms)")]:
        lines.append(f"| {label} | " + " | ".join(str(S[n].get(key)) for n in names) + " |")
    keys = sorted({k for n in names for k in S[n] if k.startswith("ndcg10_") and not k.endswith("_n")})
    if keys:
        lines += ["", "## Ranking (NDCG@10)", "", "| Variant | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
        for k in keys:
            lines.append(f"| {k[7:]} (n={S[names[0]].get(k + '_n')}) | " + " | ".join(str(S[n].get(k)) for n in names) + " |")
    lines += ["", f"Catalog gaps (no product meets `must`, excluded from criteria NDCG): {', '.join(out['catalog_gaps']) or 'none'}"]
    path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
