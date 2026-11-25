"""Assign dev/test by hash of the query id (not by hand), validate the file, and write splits.json.

    python eval/benchmark_v2/split.py
About 1/3 of queries land in dev (used for tuning), 2/3 in test (reported only).
"""
import hashlib
import json
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "src"))

GOLD_KEYS = {"category", "out_of_scope", "should_clarify", "max_price", "constraints", "needs"}
CONSTRAINT_KEYS = {"min_ram_gb", "min_storage_gb", "max_weight_lb", "screen_in", "needs_gpu", "os", "anc", "wireless",
                   "wired", "form_factor", "brands", "exclude_brands"}
NEEDS = {"laptops": {"performance", "portability", "battery", "display", "value", "quiet", "durability"},
         "headphones": {"noise_cancelling", "battery", "comfort", "bass", "sound_quality", "microphone", "durability", "value"}}


def split_of(qid):
    return "dev" if int(hashlib.sha256(qid.encode()).hexdigest(), 16) % 3 == 0 else "test"


def load():
    return yaml.safe_load((HERE / "queries.yaml").read_text())


def validate(cases):
    from criteria import CHECKS
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate ids"
    for c in cases:
        g = c["gold"]
        assert set(g) <= GOLD_KEYS, (c["id"], set(g) - GOLD_KEYS)
        assert set(g.get("constraints") or {}) <= CONSTRAINT_KEYS, c["id"]
        if g.get("category"):
            assert set(g.get("needs") or []) <= NEEDS[g["category"]], (c["id"], g.get("needs"))
            assert c.get("relevance", {}).get("must") is not None, f"{c['id']} needs relevance criteria"
        for part in ("must", "nice"):
            for k in (c.get("relevance") or {}).get(part) or {}:
                assert k in CHECKS, (c["id"], k)


if __name__ == "__main__":
    cases = load()
    validate(cases)
    splits = {c["id"]: split_of(c["id"]) for c in cases}
    (HERE / "splits.json").write_text(json.dumps(splits, indent=1) + "\n")
    for s in ("dev", "test"):
        ids = [i for i, v in splits.items() if v == s]
        print(s, len(ids), {p: sum(i.startswith(p) for i in ids) for p in "LHVO"})
