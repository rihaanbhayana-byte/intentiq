"""Step 4: rank retrieved candidates using the parsed intent, with explanations."""
import argparse
import math
import re

import numpy as np
import pandas as pd

from parse import parse_query
from search import Searcher

WEIGHTS = {
    "A": {"relevance": 0.30, "spec_fit": 0.25, "priority_fit": 0.15, "quality": 0.20, "popularity": 0.10},
    "B": {"relevance": 0.30, "spec_fit": 0.25, "priority_fit": 0.15, "quality": 0.30, "popularity": 0.00},
}
GPU = re.compile(r"nvidia|geforce|rtx|gtx|radeon rx|radeon pro|quadro|arc a\d", re.I)

# ---------- Step 8: CPU tiers and named brands/models ----------
BEATS = re.compile(r"beats?\s+(?:intel\s+)?(?:core\s+)?i\d[\w-]*", re.I)  # "Ryzen 5 (Beats i7-10850H)" is still a Ryzen 5
CPU_TIERS = [(re.compile(p, re.I), s, label) for p, s, label in [
    (r"\bi9\b|core_i9|ryzen[ _]?9|\bm[123][ _]?(?:max|ultra)\b", 1.0, "top-tier CPU"),
    (r"\bi7\b|core_i7|apple_ci7|ryzen[ _]?7|\bm[123][ _]?pro\b", 0.85, "fast CPU"),
    (r"\bi5\b|core_i5|apple_ci5|corei5|ryzen[ _]?5|\bm[123]\b|apple_m[123]", 0.65, "mid-range CPU"),
    (r"\bi3\b|core_i3|apple_ci3|ryzen[ _]?3", 0.35, "entry-level CPU"),
    (r"celeron|pentium|athlon|atom|mediatek|snapdragon|\ba[46]-|a_series|amd_a|e[ _-]?series|3015e|3020e"
     r"|n4\d{3}|n5\d{3}|\bn[12]00\b", 0.1, "basic CPU"),
]]
MODEL_BRANDS = {
    "macbook": "apple", "airpods": "apple", "imac": "apple", "legion": "lenovo", "thinkpad": "lenovo",
    "ideapad": "lenovo", "yoga": "lenovo", "zenbook": "asus", "vivobook": "asus", "rog": "asus", "tuf": "asus",
    "pavilion": "hp", "envy": "hp", "omen": "hp", "victus": "hp", "spectre": "hp", "elitebook": "hp",
    "xps": "dell", "inspiron": "dell", "alienware": "dell", "latitude": "dell", "surface": "microsoft",
    "galaxy": "samsung", "quietcomfort": "bose", "nitro": "acer", "aspire": "acer", "swift": "acer",
    "predator": "acer",
}
UNIT = re.compile(r"^\d+(?:\.\d+)?(?:gb|tb|lbs?|hz|k|in|inch|mah|mm|hrs?|h|ms|db|w)$")


KIDS = re.compile(r"\b(kids?|children|child|toddlers?|boys|girls)\b", re.I)
KIDS_Q = re.compile(r"\b(kids?|child|children|son|daughter|toddlers?|school|classroom|students?|boys?|girls?|grandchild|grandkids?|teen)\b", re.I)
BULK = re.compile(r"\b(?:(?:[5-9]|\d{2,3})\s*-?\s*(?:pack|pcs|pieces|count)|multi-?pack|bulk|wholesale|classroom|\d{2,3}\s*x)\b", re.I)
BULK_Q = re.compile(r"\b(bulk|pack|classroom|school|multipack|wholesale|several|many)\b", re.I)
SLEEP = re.compile(r"\b(sleep(?:ing)?\s*(?:mask|headband|headphones|earbuds|buds)|eye\s*mask|headband)\b", re.I)
SLEEP_Q = re.compile(r"\b(sleep|sleeping|asleep|bed|bedtime|nap|headband|mask)\b", re.I)


def mismatch(title, query):
    """(multiplier, note) when a product is clearly for a different shopper than the query describes."""
    if KIDS.search(title) and not KIDS_Q.search(query):
        return 0.72, "made for kids"
    if BULK.search(title) and not BULK_Q.search(query):
        return 0.65, "sold as a bulk multipack"
    if SLEEP.search(title) and not SLEEP_Q.search(query):
        return 0.65, "made for sleeping"
    return 1.0, None


def heavy_penalty(r, priorities, cat, source="stated"):
    """(multiplier, note) when the shopper wants something light to carry and this laptop is heavy.
    Portability is only one averaged part of priority fit (15% of the score), so on its own a 5 lb laptop could
    still rank 4th for 'on flights'. Above 4 lb the score is scaled down: up to -50% if the shopper said 'light',
    -40% if we inferred it (e.g. from 'flights'). 4.5 lb -> about -15%, 5.1 lb -> about -30%."""
    if cat != "laptops" or "portability" not in priorities:
        return None
    wt = num(r.get("weight_lb"))
    if wt is None or wt <= 4.0:
        return None
    cap = 0.5 if source == "stated" else 0.4
    return 1 - cap * clip01((wt - 4.0) / 1.5), f"heavy at {wt:g} lb"


def cpu_tier(r):
    """(score 0-1, label) from the processor field, else the title. (None, None) if unknown."""
    for text in (str(r.get("processor") or ""), str(r.get("title") or "")):
        t = BEATS.sub("", text.lower())
        for pat, score, label in CPU_TIERS:
            if pat.search(t):
                return score, label
    return None, None


def named(text, brands):
    """Brands and model terms the shopper named. 'sony wh-1000xm4' -> ({'sony'}, ['wh1000xm4'])."""
    words = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", (text or "").lower())
    found = {b for b in brands if len(b) >= 2 and re.search(r"(?<![a-z0-9])" + re.escape(b) + r"(?![a-z0-9])", text or "")}
    terms = []
    for w in words:
        if w in MODEL_BRANDS:
            found.add(MODEL_BRANDS[w])
            terms.append(w)
        elif len(w) >= 4 and re.search(r"[a-z]", w) and re.search(r"\d", w) and not UNIT.match(w):
            terms.append(w.replace("-", ""))
    return found, terms

QUIET_HINT = re.compile(r"fanless|fan-less|no fans?\b|passive(?:ly)? cool\w*|silent (?:fan|cooling|operation|running)|"
                        r"(?:quiet|whisper[\s-]quiet|low[\s-]noise) (?:fan|fans|cooling|operation|thermal)|noiseless", re.I)
LOUD_HINT = re.compile(r"\bgaming\b|\brtx\b|\bgtx\b|geforce|\bomen\b|\brog\b|legion|predator|nitro|alienware|\btuf\b|victus|\bi9\b|\d{4,5}hx?\b", re.I)
OS_PAT = {"chromeos": re.compile(r"chrome", re.I), "windows": re.compile(r"windows|win ?1[01]", re.I),
          "macos": re.compile(r"mac ?os|macbook|\bapple\b", re.I)}


def quiet_score(r):
    """(score, note) for fan noise, inferred from the listing: we have no noise measurements.
    Fanless/quiet listings score high; gaming GPUs and high-wattage CPUs score low."""
    text = f"{r.get('title') or ''} {r.get('search_text') or ''}"
    loud = GPU.search(f"{r.get('gpu') or ''} {r.get('title') or ''}") or LOUD_HINT.search(str(r.get("title") or ""))
    if loud:  # hardware beats marketing copy: a dedicated GPU needs real fans
        return 0.1, "gaming hardware: likely loud fans"
    if QUIET_HINT.search(text):
        return 0.95, "listing says fanless or quiet cooling"
    tier, _ = cpu_tier(r)
    if tier is not None and tier >= 0.85:
        return 0.5, None
    return 0.8, "no dedicated GPU: likely quieter"


def brand_ok(r, brands):
    from intent import canon_brand
    b = canon_brand(r.get("brand") or "")
    t = str(r.get("title") or "").lower()
    return any(b == x or x in t.split()[:3] for x in brands)


def os_ok(r, want):
    text = f"{r.get('os') or ''} {r.get('title') or ''}"
    return bool(OS_PAT.get(want, re.compile("$^")).search(text))


KEYWORDS = {
    "durability": re.compile(r"waterproof|sweat[\s-]?proof|sweat[\s-]?resistant|\bipx?[4-8]\b|\bip[4-6]\d\b", re.I),
    "comfort": re.compile(r"comfortabl|ergonomic|memory[\s-]foam|cushion|lightweight|light[\s-]?weight", re.I),
    "microphone": re.compile(r"microphone|\bmics?\b|\benc\b|\bcvc\b|clear calls?|call quality", re.I),
    "bass": re.compile(r"\bbass\b", re.I),
    "sound_quality": re.compile(r"hi-?fi|hi-?res|high[\s-]?resolution|audiophile|lossless|planar|\baptx\b|\bldac\b|studio", re.I),
    "display": re.compile(r"oled|amoled|qhd|\b4k\b|\b2k\b|retina|\bips\b|\b120hz\b|\b144hz\b|\b165hz\b", re.I),
    "durability_laptops": re.compile(r"rugged|mil-?std|military|durable|toughbook|spill[\s-]?(?:proof|resistant)|drop[\s-]?tested", re.I),
}
BATTERY = [
    re.compile(r"(\d{1,2})\s*(?:\+\s*)?(?:hours?|hrs?|h)\b\s*(?:of\s*)?(?:battery|playtime|play time|playback|talk time)", re.I),
    re.compile(r"battery(?:\s+life)?\s*(?:of|up to|:)?\s*(?:up to\s*)?(\d{1,2})\s*(?:hours?|hrs?|h)\b", re.I),
]


def num(x):
    return None if x is None or pd.isna(x) else float(x)


def truthy(x):
    return False if x is None or pd.isna(x) else bool(x)


def clip01(x):
    return float(min(1.0, max(0.0, x)))


def short(have, need):
    """1.0 if the requirement is met, otherwise a steep penalty (8GB vs 16GB -> 0.25)."""
    return 1.0 if have >= need else (have / need) ** 2


def battery_hours(text):
    for pat in BATTERY:
        m = pat.search(text or "")
        if m and 3 <= float(m.group(1)) <= 70:
            return float(m.group(1))
    return None


def spec_fit(r, cons, cat, inferred=()):
    """How well the product meets the hard-ish requirements. Returns (score or None, notes).
    A requirement we inferred from a use case counts 0.6 as much as one the shopper stated."""
    parts, weights, notes = [], [], []

    def add(key, score, note=None):
        parts.append(score)
        weights.append(0.6 if key in inferred else 1.0)
        if note:
            notes.append(note)

    if cons.get("brands"):
        ok = brand_ok(r, cons["brands"])
        add("brands", 1.0 if ok else 0.0, None if ok else f"{r.get('brand')} (not the brand you named)")
    if cat == "laptops":
        ram, sto = num(r["ram_gb"]), num(r["storage_gb"])
        wt, scr = num(r["weight_lb"]), num(r["screen_in"])
        if "min_ram_gb" in cons:
            need = cons["min_ram_gb"]
            if ram is None:
                add("min_ram_gb", 0.3)
            else:
                add("min_ram_gb", short(ram, need), f"{ram:g}GB RAM " + (f"meets your {need:g}GB need" if ram >= need else f"(you wanted {need:g}GB)"))
        if "min_storage_gb" in cons:
            need = cons["min_storage_gb"]
            if sto is None:
                add("min_storage_gb", 0.3)
            else:
                add("min_storage_gb", short(sto, need), f"{sto:g}GB storage " + ("is enough" if sto >= need else f"(you wanted {need:g}GB)"))
        if cons.get("needs_gpu"):
            has = bool(GPU.search(f"{r['gpu']} {r['title']}"))
            add("needs_gpu", 1.0 if has else 0.0, "dedicated GPU" if has else "no dedicated GPU")
        if "max_weight_lb" in cons:
            mx = cons["max_weight_lb"]
            if wt is None:
                add("max_weight_lb", 0.4)
            else:
                add("max_weight_lb", 1.0 if wt <= mx else clip01(mx / wt) ** 2, f"{wt:g} lb " + ("is under your limit" if wt <= mx else f"(limit {mx:g})"))
        if cons.get("os"):
            ok = os_ok(r, cons["os"])
            label = {"chromeos": "ChromeOS", "windows": "Windows", "macos": "macOS"}[cons["os"]]
            add("os", 1.0 if ok else 0.0, label if ok else f"{label} not listed")
        if "screen_in" in cons:
            want = cons["screen_in"]
            if scr is None:
                add("screen_in", 0.3)
            else:
                ok = abs(scr - want) <= 0.7
                add("screen_in", 1.0 if ok else 0.0, f"{scr:g}-inch screen" + ("" if ok else f" (you wanted {want:g})"))
    else:
        if cons.get("anc") is True:
            ok = truthy(r["has_anc"])
            add("anc", 1.0 if ok else 0.0, "noise cancelling" if ok else "no noise cancelling listed")
        elif cons.get("anc") is False:
            ok = not truthy(r["has_anc"])
            add("anc", 1.0 if ok else 0.0, "no noise cancelling, as you asked" if ok else "has noise cancelling (you didn't want it)")
        if cons.get("wireless"):
            ok = truthy(r["is_wireless"])
            add("wireless", 1.0 if ok else 0.0, "wireless" if ok else "not wireless")
        if cons.get("wired"):
            ok = r["connection"] in ("wired", "both")
            add("wired", 1.0 if ok else 0.0, "wired" if ok else "not wired")
        if "form_factor" in cons:
            ok = r["form_factor"] == cons["form_factor"]
            add("form_factor", 1.0 if ok else 0.0, cons["form_factor"] if ok else f"not {cons['form_factor']}")
    if not parts:
        return None, notes
    return float(np.average(parts, weights=weights)), notes


def priority_fit(r, priorities, cat, price_band=None):
    """Softer preferences (portability, performance, battery, quiet, value...). Returns (score or None, notes).
    price_band: (p10, p90) of the candidate prices, used for 'value'."""
    parts, notes = [], []
    for p in priorities:
        if p == "portability" and cat == "laptops":
            wt = num(r["weight_lb"])
            if wt is not None:
                parts.append(clip01((5.0 - wt) / 2.5))  # 2.5 lb -> 1.0, 5 lb -> 0.0
                if wt <= 3.5:
                    notes.append(f"light at {wt:g} lb")
        elif p == "performance" and cat == "laptops":
            ram, sto = num(r["ram_gb"]), num(r["storage_gb"])
            gpu = bool(GPU.search(f"{r['gpu']} {r['title']}"))
            cpu, cpu_label = cpu_tier(r)
            c = cpu if cpu is not None else 0.4
            parts.append(float(np.mean([clip01((ram or 0) / 16), clip01((sto or 0) / 512), 1.0 if gpu else 0.4, c, c])))
            if cpu is not None and cpu <= 0.35:
                notes.append(cpu_label)  # Step 8: be honest about weak processors
        elif p == "quiet" and cat == "laptops":
            sc, note = quiet_score(r)
            parts.append(sc)
            if note:
                notes.append(note)
        elif p == "durability" and cat == "laptops":
            hit = KEYWORDS["durability_laptops"].search(f"{r['title']} {r['search_text']}")
            parts.append(1.0 if hit else 0.25)
            if hit:
                notes.append(f"mentions {hit.group(0).lower()}")
        elif p == "value":
            price = num(r["price"])
            if price is not None and price_band and price_band[1] > price_band[0]:
                lo, hi = price_band
                parts.append(clip01((hi - price) / (hi - lo)))
        elif p == "battery":
            h = battery_hours(r["search_text"])
            if h:
                parts.append(clip01(h / (12 if cat == "laptops" else 30)))
                notes.append(f"lists {h:g} hrs battery")
            else:
                parts.append(0.3)  # unknown: no battery field in the catalog yet
        elif p == "noise_cancelling":
            parts.append(1.0 if truthy(r["has_anc"]) else 0.0)
        elif p in KEYWORDS:
            hit = KEYWORDS[p].search(f"{r['title']} {r['search_text']}")
            parts.append(1.0 if hit else 0.25)
            if hit:
                notes.append(f"mentions {hit.group(0).lower()}")
    return (float(np.mean(parts)) if parts else None), notes


def rank(cand, intent, cat, prior_mean, ranker="A", k=8, brand_cap=3):
    w = WEIGHTS[ranker]
    cons, pri = intent["constraints"], intent["priorities"]
    rel_max = cand["score"].max() or 1.0
    log_max = math.log1p(cand["num_ratings"].max()) or 1.0
    finals, whys, parts = [], [], []
    named_brands, terms = named(intent.get("text", ""), set(cand["brand"].astype(str).str.lower()))  # Step 8
    named_brands |= set(cons.get("brands") or [])
    inferred = set(intent.get("inferred") or [])
    prices = cand["price"].astype(float)
    band = (float(prices.quantile(0.1)), float(prices.quantile(0.9))) if len(prices) else None
    for _, r in cand.iterrows():
        sf, n1 = spec_fit(r, cons, cat, inferred)
        pf, n2 = priority_fit(r, pri, cat, band)
        v, m = float(r["num_ratings"]), 50.0
        bayes = (v / (v + m)) * float(r["avg_rating"]) + (m / (v + m)) * prior_mean
        comps = {
            "relevance": r["score"] / rel_max,
            "spec_fit": sf,
            "priority_fit": pf,
            "quality": clip01((bayes - 3.0) / 2.0),  # 3 stars -> 0, 5 stars -> 1
            "popularity": math.log1p(v) / log_max,
        }
        used = {c: x for c, x in comps.items() if x is not None and w[c] > 0}
        score = sum(w[c] * x for c, x in used.items()) / sum(w[c] for c in used)
        title = re.sub(r"[\s-]", "", str(r["title"]).lower())
        exact = bool(terms) and all(t.replace("-", "") in title for t in terms)
        mult, mis = mismatch(str(r["title"]), intent.get("text", ""))
        heavy = heavy_penalty(r, pri, cat, (intent.get("needs_source") or {}).get("portability", "stated"))
        if heavy:
            mult *= heavy[0]
            mis = mis or heavy[1]
        finals.append((score + (0.25 if exact else 0.0)) * mult)  # Step 8 exact-model boost; mismatch penalty
        parts.append({**{c: (None if x is None else round(float(x), 4)) for c, x in comps.items()},  # kept for the UI
                      "weights": {c: w[c] for c in comps}, "exact_model": exact, "penalty": mis})
        notes = (["matches the model you named"] if exact else []) + ([f"ranked lower: {mis}"] if mis else []) + (n1 + n2)[:4] + [f"rated {r['avg_rating']:.1f} by {int(v):,} buyers"]
        whys.append(" | ".join(notes))
    out = cand.assign(final=finals, why=whys, breakdown=parts).sort_values("final", ascending=False)

    chosen, counts, skipped = [], {}, []
    for i, r in out.iterrows():
        b = str(r["brand"]).lower()
        if brand_cap and b not in named_brands and counts.get(b, 0) >= brand_cap:  # Step 8: no cap on named brands
            skipped.append(i)
            continue
        chosen.append(i)
        counts[b] = counts.get(b, 0) + 1
        if len(chosen) == k:
            break
    chosen += skipped[: k - len(chosen)]
    return out.loc[chosen]


def show(df, cat, with_why=True):
    for n, (_, r) in enumerate(df.iterrows(), 1):
        if cat == "laptops":
            spec = f"{r['ram_gb']:g}GB/{r['storage_gb']:g}GB/{r['screen_in']:g}in/{r['weight_lb']:.1f}lb"
        else:
            spec = f"{r['form_factor']}/{r['connection']}" + ("/ANC" if truthy(r["has_anc"]) else "")
        score = f"{r['final']:.2f}" if "final" in df.columns else "  - "
        print(f"{n:>2}. ${r['price']:>5.0f}  {str(r['brand'])[:11]:<11} {spec:<28} {score}  {r['title'][:55]}")
        if with_why and "why" in df.columns:
            print(f"      why: {r['why']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--category", choices=["laptops", "headphones"], default=None)
    ap.add_argument("--ranker", choices=["A", "B"], default="A")
    ap.add_argument("--brand-cap", type=int, default=3)
    ap.add_argument("--raw", action="store_true", help="show retrieval order only, no re-ranking")
    ap.add_argument("-k", type=int, default=8)
    a = ap.parse_args()

    intent = parse_query(a.query, default_category=a.category)
    cat = a.category or intent["category"]
    if cat is None:
        print("Couldn't tell whether you want laptops or headphones. Add --category laptops|headphones.")
        print("(In the real product the app would ask this as a follow-up question.)")
        raise SystemExit
    print("\nIntent:", {k: v for k, v in intent.items() if v not in (None, [], {})})

    s = Searcher()
    cand = s.search(a.query, cat, intent["max_price"], k=100, mode="hybrid")
    if cand.empty:
        print("No products matched. Try a higher budget.")
        raise SystemExit
    prior = float(s.df.loc[s.df["category"] == cat, "avg_rating"].mean())

    if a.raw:
        print(f"\n[RAW retrieval order, no re-ranking] {a.query!r}\n")
        show(cand.head(a.k), cat, with_why=False)
    else:
        print(f"\n[RANKED, ranker {a.ranker}, brand cap {a.brand_cap}] {a.query!r}\n")
        show(rank(cand, intent, cat, prior, a.ranker, a.k, a.brand_cap), cat)