"""TEST ONLY stand-in for src/search.py: same interface and modes (bm25, vector, hybrid with RRF), no model download.
Keyword score = shared tokens; "semantic" score = character-trigram Jaccard. Used by tests/conftest.py."""
import re
import numpy as np, pandas as pd
TOKEN = re.compile(r"[a-z0-9]+")
def tokenize(t): return TOKEN.findall(t.lower())
def tri(t):
    t = t.lower(); return {t[i:i+3] for i in range(len(t)-2)}
class Searcher:
    def __init__(self):
        self.df = pd.read_parquet("data/catalog.parquet")
        self.tris = [tri(t) for t in self.df["search_text"]]
    def search(self, query, category, max_price=None, k=10, mode="hybrid", pool=100):
        idx = np.where(self.df["category"].values == category)[0]
        ok = np.ones(len(idx), bool) if max_price is None else self.df["price"].values[idx] <= max_price
        q = set(tokenize(query)); qt = tri(query)
        bm = np.array([len(q & set(tokenize(self.df["search_text"].values[i]))) for i in idx], float)
        vec = np.array([len(qt & self.tris[i]) / (len(qt | self.tris[i]) or 1) for i in idx])
        vec_order = [i for i in np.argsort(-vec) if ok[i]]
        bm_order = [i for i in np.argsort(-bm) if ok[i] and bm[i] > 0]
        fused = {}
        if mode in ("vector", "hybrid"):
            for r, i in enumerate(vec_order[:pool]): fused[i] = fused.get(i, 0) + 1/(61+r)
        if mode in ("bm25", "hybrid"):
            for r, i in enumerate(bm_order[:pool]): fused[i] = fused.get(i, 0) + 1/(61+r)
        top = sorted(fused, key=fused.get, reverse=True)[:k]
        out = self.df.iloc[idx[top]].copy(); out["score"] = [fused[i] for i in top]
        return out
