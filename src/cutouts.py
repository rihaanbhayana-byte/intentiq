"""Offline step: cut product photos out of their white Amazon backgrounds, for the dark UI.

    python src/cutouts.py                  # all catalog products (resumable: done items are skipped)
    python src/cutouts.py --limit 20       # try a few first
    python src/cutouts.py --retry-failed   # re-attempt items that failed or were rejected

Output (git-ignored, regenerate any time with the command above):
    data/images/raw/<id>.jpg          downloaded originals (cache, so re-runs never re-download)
    data/images/cutouts/<id>.webp     transparent cut-out, trimmed and centred on a 640x640 canvas
    data/images/manifest.json         per product: ok / rejected (with the reason) / failed (with the error)

Model: rembg "isnet-general-use" (free, runs on CPU, downloaded once to ~/.u2net). A cut-out is rejected and the
UI falls back to the original photo on a tinted tile when the mask looks wrong: almost nothing kept (the model
lost the product) or almost everything kept (the background wasn't removed, e.g. a lifestyle photo).

Batch-safe: each image is written to a temp file and renamed, the manifest is saved every 20 items and on exit,
downloads retry with backoff, and one bad image never stops the run.
"""
import argparse
import io
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("IQ_DATA_DIR", ROOT / "data"))
IMG = DATA / "images"
RAW, OUT, MANIFEST = IMG / "raw", IMG / "cutouts", IMG / "manifest.json"
CANVAS, FILL = 640, 0.86  # product occupies at most 86% of the canvas: consistent padding everywhere


def load_manifest():
    try:
        return json.loads(MANIFEST.read_text())
    except (OSError, ValueError):
        return {}


def save_manifest(m):
    tmp = MANIFEST.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=0, sort_keys=True))
    tmp.replace(MANIFEST)


def download(pid, url, tries=4):
    path = RAW / f"{pid}.jpg"
    if path.exists() and path.stat().st_size > 0:
        return path
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "IntentIQ-image-cache/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read()
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(path)
            return path
        except Exception:
            time.sleep(1.5 * (2 ** i))
    raise RuntimeError("download failed")


def white_bg_product_mask(rgb):
    """Product pixels of a white-background studio photo: everything except the near-white region that touches
    the image border. Robust for Amazon main images; meaningless for lifestyle photos (then it's ~everything)."""
    import numpy as np
    from scipy.ndimage import label
    near_white = rgb.min(axis=2) >= 236
    lab, _ = label(near_white, structure=np.ones((3, 3)))
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    return ~np.isin(lab, list(border))


def cut(session, raw_path, fill_holes=False):
    """Cut the product out with rembg, then cross-check the mask against a white-background flood fill.
    If rembg threw away a big part of a laptop (classic failure: a bright screen), the laptop gets the union of
    both masks plus hole filling."""
    import numpy as np
    from PIL import Image
    from rembg import remove
    from scipy.ndimage import binary_fill_holes
    src = Image.open(raw_path).convert("RGB")
    rgb = np.array(src)
    rgba = remove(src, session=session, post_process_mask=True)
    a = np.array(rgba.getchannel("A"))
    r = a > 128
    ff = white_bg_product_mask(rgb)
    lost = float((ff & ~r).sum()) / max(1, int(ff.sum()))
    # Only laptops: headphone photos often carry badges, text and shadows that the flood fill counts as "product",
    # so there the cross-check rejected good cut-outs (15 of 36 in a trial). rembg alone is right for those.
    if lost > 0.12 and fill_holes:
        r = r | ff
        a = np.where(ff & (a <= 128), 255, a)
    if fill_holes:
        a[binary_fill_holes(r) & (a <= 128)] = 255
    rgba = Image.fromarray(np.dstack([rgb, a.astype(np.uint8)]), "RGBA")
    alpha = rgba.getchannel("A")
    hist = alpha.histogram()
    kept = sum(hist[128:]) / (alpha.width * alpha.height)
    if kept < 0.03:
        return None, f"mask kept {kept:.0%} of the image (product lost)"
    if kept > 0.97:
        return None, f"mask kept {kept:.0%} of the image (background not removed)"
    bbox = alpha.point(lambda v: 255 if v > 16 else 0).getbbox()
    if not bbox:
        return None, "empty mask"
    obj = rgba.crop(bbox)
    scale = min(CANVAS * FILL / obj.width, CANVAS * FILL / obj.height)
    obj = obj.resize((max(1, round(obj.width * scale)), max(1, round(obj.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    canvas.paste(obj, ((CANVAS - obj.width) // 2, (CANVAS - obj.height) // 2), obj)
    buf = io.BytesIO()
    canvas.save(buf, "WEBP", quality=84, method=5)
    return buf.getvalue(), round(kept, 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--model", default="isnet-general-use")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--ids", nargs="*")
    a = ap.parse_args()

    import pandas as pd
    from rembg import new_session
    for d in (RAW, OUT):
        d.mkdir(parents=True, exist_ok=True)
    df = pd.read_parquet(DATA / "catalog.parquet", columns=["product_id", "image_url", "category"]).dropna()
    cat_of = dict(zip(df["product_id"].astype(str), df["category"]))
    m = load_manifest()
    todo = []
    for pid, url in zip(df["product_id"].astype(str), df["image_url"]):
        if a.ids and pid not in a.ids:
            continue
        st = m.get(pid, {}).get("status")
        if st == "ok" and (OUT / f"{pid}.webp").exists():
            continue
        if st in ("failed", "rejected") and not a.retry_failed:
            continue
        todo.append((pid, url))
    if a.limit:
        todo = todo[: a.limit]
    print(f"{len(todo)} to process ({sum(1 for v in m.values() if v.get('status') == 'ok')} already done)")
    if not todo:
        return
    session = new_session(a.model)
    t0, done = time.time(), 0
    with ThreadPoolExecutor(6) as pool:  # downloads run ahead of the (CPU-bound) model
        futures = [(pid, pool.submit(download, pid, url)) for pid, url in todo]
        try:
            for pid, fut in futures:
                try:
                    raw = fut.result()
                    data, info = cut(session, raw, fill_holes=cat_of.get(pid) == "laptops")
                    if data is None:
                        m[pid] = {"status": "rejected", "reason": info}
                    else:
                        tmp = OUT / f"{pid}.webp.part"
                        tmp.write_bytes(data)
                        tmp.replace(OUT / f"{pid}.webp")
                        m[pid] = {"status": "ok", "kept": info, "bytes": len(data)}
                except Exception as e:
                    m[pid] = {"status": "failed", "error": f"{type(e).__name__}: {e}"[:200]}
                done += 1
                if done % 20 == 0:
                    save_manifest(m)
                    rate = done / (time.time() - t0)
                    print(f"{done}/{len(todo)}  {rate:.1f}/s  eta {(len(todo) - done) / rate / 60:.1f} min", flush=True)
        finally:
            save_manifest(m)
    counts = {}
    for v in m.values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    print("done:", counts)


if __name__ == "__main__":
    sys.exit(main())
