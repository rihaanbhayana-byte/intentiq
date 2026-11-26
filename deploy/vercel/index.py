"""Vercel entry point for IntentIQ (the public demo).

Vercel's Python functions have a size limit that PyTorch and FAISS don't fit in, so this file swaps in
lighter equivalents before the app is imported. The app code in src/ is unchanged.

- sentence_transformers -> the same all-MiniLM-L6-v2 weights exported to ONNX (deploy/vercel/export_model.py),
  run with onnxruntime. Checked on the 120 benchmark queries: cosine 1.0000, identical top-100 results.
- faiss.IndexFlatIP -> an exact inner-product search in NumPy (the catalog is ~2k products).
- pd.read_parquet -> pandas pickles written by build.py, so pyarrow isn't needed.
- Writable files (event log, LLM cache, console accounts) live in /tmp, which is per instance and temporary.
  No console accounts are shipped; visitors use the one-click read-only demo (analyst role).
"""
import os
import shutil
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
TMP = Path("/tmp/iq")
(TMP / "images" / "cutouts").mkdir(parents=True, exist_ok=True)

os.environ.setdefault("IQ_DATA_DIR", str(TMP))
os.environ.setdefault("IQ_ENV", "production")
os.environ.setdefault("IQ_TRUST_PROXY", "1")
os.environ["IQ_ADMIN_AUTOLOGIN"] = "0"
# One-click read-only demo on the console sign-in page (analyst role; see security.py).
os.environ.setdefault("IQ_DEMO_LOGIN", "1")
# Store pages may be embedded by the portfolio site (the console never can; see observability.py).
os.environ.setdefault("IQ_FRAME_ANCESTORS", "'self' https://romankb.com https://www.romankb.com http://localhost:*")

seed = ROOT / "data" / "llm_cache.db"
if seed.exists() and not (TMP / "llm_cache.db").exists():
    shutil.copy(seed, TMP / "llm_cache.db")

sys.path.insert(0, str(ROOT / "src"))


# ---- pandas: read the pickled catalog instead of parquet ----
def _read_parquet(path, columns=None, **_):
    p = Path(path)
    p = (p if p.is_absolute() else ROOT / p).with_suffix(".pkl")
    df = pd.read_pickle(p)
    return df[list(columns)] if columns else df


pd.read_parquet = _read_parquet


# ---- faiss: exact inner-product index in NumPy ----
class IndexFlatIP:
    def __init__(self, dim):
        self.x = np.zeros((0, dim), dtype=np.float32)

    def add(self, x):
        self.x = np.vstack([self.x, np.asarray(x, dtype=np.float32)])

    def search(self, q, k):
        scores = np.asarray(q, dtype=np.float32) @ self.x.T
        order = np.argsort(-scores, axis=1, kind="stable")[:, :k]
        return np.take_along_axis(scores, order, axis=1), order


_faiss = types.ModuleType("faiss")
_faiss.IndexFlatIP = IndexFlatIP
sys.modules["faiss"] = _faiss


# ---- sentence_transformers: MiniLM in onnxruntime (mean pooling, as the original) ----
class SentenceTransformer:
    def __init__(self, _name=None, **_):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_dir = ROOT / "model"
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self.sess = ort.InferenceSession(str(model_dir / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(256)
        self.tok.no_padding()

    def encode(self, texts, normalize_embeddings=False, **_):
        if isinstance(texts, str):
            texts = [texts]
        out = []
        for t in texts:
            e = self.tok.encode(t)
            ids = np.array([e.ids], dtype=np.int64)
            mask = np.array([e.attention_mask], dtype=np.int64)
            h = self.sess.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})[0]
            v = (h * mask[..., None]).sum(1)[0] / mask.sum()
            if normalize_embeddings:
                v = v / np.linalg.norm(v)
            out.append(v)
        return np.array(out, dtype=np.float32)


_st = types.ModuleType("sentence_transformers")
_st.SentenceTransformer = SentenceTransformer
sys.modules["sentence_transformers"] = _st

import api as _api  # noqa: E402  (imports the real app with the swaps above in place)

_api.DB = TMP / "events.db"
app = _api.app
