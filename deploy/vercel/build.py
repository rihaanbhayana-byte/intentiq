"""Assemble the Vercel bundle in .vercel-build/ (git-ignored), then deploy that folder.

    python deploy/vercel/export_model.py   # once: writes deploy/vercel/model/ (needs torch + onnx locally)
    python deploy/vercel/build.py
    cd .vercel-build && npx vercel deploy --prod

The bundle holds only what the running app needs: src/, app/, configs/, eval/ (for the console and
methodology pages), the catalog as pandas pickles, the embeddings, the ONNX model and a slim requirements file.
"""
import pickle
import shutil
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = ROOT / ".vercel-build"

if OUT.exists():
    for p in OUT.iterdir():
        if p.name != ".vercel":  # keep the Vercel project link
            shutil.rmtree(p) if p.is_dir() else p.unlink()
OUT.mkdir(exist_ok=True)

ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
shutil.copytree(ROOT / "src", OUT / "src", ignore=ignore)
shutil.copytree(ROOT / "app", OUT / "app", ignore=ignore)
shutil.copytree(ROOT / "configs", OUT / "configs", ignore=ignore)
shutil.copytree(ROOT / "eval", OUT / "eval", ignore=ignore)
shutil.copytree(HERE / "model", OUT / "model", ignore=ignore)

(OUT / "data").mkdir()
for name in ["catalog", "products"]:
    src = ROOT / "data" / f"{name}.parquet"
    if src.exists():
        df = pd.read_parquet(src)
        # pandas 3 backs text (values and column names) with pyarrow; the bundle has no pyarrow,
        # so store text as plain Python objects and check that nothing pyarrow is left in the pickle.
        for col in df.columns:
            if "str" in str(df[col].dtype).lower() or "pyarrow" in str(df[col].dtype):
                df[col] = df[col].astype(object)
        df.columns = pd.Index(list(df.columns), dtype=object)
        assert b"pyarrow" not in pickle.dumps(df), f"{name}: pyarrow still referenced"
        df.to_pickle(OUT / "data" / f"{name}.pkl")
shutil.copy(ROOT / "data" / "embeddings.npy", OUT / "data" / "embeddings.npy")
if (ROOT / "data" / "llm_cache.db").exists():
    shutil.copy(ROOT / "data" / "llm_cache.db", OUT / "data" / "llm_cache.db")  # cached LLM replies only

(OUT / "api").mkdir()
shutil.copy(HERE / "index.py", OUT / "api" / "index.py")
for f in ["requirements.txt", "vercel.json", ".python-version", ".vercelignore"]:
    shutil.copy(HERE / f, OUT / f)

size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file() and ".vercel/" not in str(p))
print(f"Built {OUT} ({size / 1e6:.1f} MB before dependencies)")
