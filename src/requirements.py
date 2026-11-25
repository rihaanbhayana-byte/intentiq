"""Structured requirement checks: does a product meet each thing the shopper asked for?

Every check returns met / missed / unknown. "unknown" means the catalog doesn't list that spec,
so the UI says "not listed" instead of guessing. Used by the search page, the comparison page,
the assistant and the evaluation, so they all agree.
"""
import re

import pandas as pd

from rank import GPU, battery_hours, cpu_tier

CPU_NAME = re.compile(
    r"(intel\s+core\s+i[3579][\s-]?\w*|core\s+i[3579][\s-]?\w*|amd\s+ryzen\s+[3579][\s-]?\w*|ryzen\s+[3579][\s-]?\w*|"
    r"apple\s+m[123](?:\s+(?:pro|max))?|\bm[123]\s+chip|intel\s+celeron\s+\w+|celeron\s+\w+|intel\s+pentium\s+\w+|"
    r"mediatek\s+\w+|amd\s+athlon\s+\w+|intel\s+atom\s+\w+|snapdragon\s+\w+)",
    re.I,
)


def val(x):
    """Plain Python value, None for NaN/NA."""
    try:
        if x is None or pd.isna(x):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(x, "item"):
        try:
            return x.item()
        except (ValueError, AttributeError):
            pass
    return x


def cpu_name(r):
    """Readable processor name from the title when possible, else a tidied spec field."""
    m = CPU_NAME.search(str(r.get("title") or ""))
    if m:
        name = re.sub(r"\s+", " ", m.group(1)).strip()
        fixed = {"amd": "AMD", "intel": "Intel", "apple": "Apple", "core": "Core", "ryzen": "Ryzen", "celeron": "Celeron",
                 "pentium": "Pentium", "mediatek": "MediaTek", "athlon": "Athlon", "atom": "Atom", "snapdragon": "Snapdragon",
                 "pro": "Pro", "max": "Max", "chip": "chip"}
        def word(w):
            if w.lower() in fixed:
                return fixed[w.lower()]
            if re.fullmatch(r"i[3579](-\w+)?", w, re.I):
                return "i" + w[1:].upper()
            return w.upper() if any(ch.isdigit() for ch in w) else w.capitalize()
        return " ".join(word(w) for w in name.split())
    p = val(r.get("processor"))
    if not p or str(p).lower() in ("none", "unknown", "nan"):
        return None
    return re.sub(r"[_]+", " ", str(p)).strip().title()


def money(v):
    return f"${v:,.0f}"


def _num(r, col):
    v = val(r.get(col))
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _bool(r, col):
    v = val(r.get(col))
    return None if v is None else bool(v)


def check(r, key, want, cat):
    """(label, status, detail) for one requirement."""
    if key == "max_price":
        p = _num(r, "price")
        return f"Under {money(want)}", "met" if p is not None and p <= want else "missed", f"{money(p)} (2023 price)" if p else "price not listed"
    if key == "min_ram_gb":
        v = _num(r, "ram_gb")
        return f"{want:g} GB+ RAM", ("unknown" if v is None else "met" if v >= want else "missed"), "RAM not listed" if v is None else f"{v:g} GB"
    if key == "min_storage_gb":
        v = _num(r, "storage_gb")
        return f"{want:g} GB+ storage", ("unknown" if v is None else "met" if v >= want else "missed"), "storage not listed" if v is None else f"{v:g} GB"
    if key == "max_weight_lb":
        v = _num(r, "weight_lb")
        return f"Under {want:g} lb", ("unknown" if v is None else "met" if v <= want else "missed"), "weight not listed" if v is None else f"{v:.1f} lb"
    if key == "screen_in":
        v = _num(r, "screen_in")
        return f'{want:g}" screen', ("unknown" if v is None else "met" if abs(v - want) <= 0.7 else "missed"), "screen not listed" if v is None else f'{v:g}"'
    if key == "needs_gpu":
        has = bool(GPU.search(f"{r.get('gpu') or ''} {r.get('title') or ''}"))
        return "Dedicated graphics", "met" if has else "missed", (str(val(r.get("gpu")) or "dedicated GPU") if has else "no dedicated GPU listed")
    if key == "anc" and want is False:
        v = _bool(r, "has_anc")
        return "No noise cancelling", "unknown" if v is None else "missed" if v else "met", "has noise cancelling" if v else "none listed"
    if key == "anc":
        v = _bool(r, "has_anc")
        return "Noise cancelling", "unknown" if v is None else "met" if v else "missed", "listed" if v else "not listed"
    if key == "os":
        from rank import os_ok
        label = {"chromeos": "ChromeOS", "windows": "Windows", "macos": "macOS"}.get(want, str(want))
        listed = val(r.get("os"))
        return label, "met" if os_ok(r, want) else ("unknown" if listed is None else "missed"), str(listed or "OS not listed")
    if key == "brands":
        from rank import brand_ok
        names = ", ".join(x.upper() if len(x) <= 3 else x.title() for x in want)
        return names, "met" if brand_ok(r, want) else "missed", str(r.get("brand") or "brand not listed")
    if key == "wireless":
        v = _bool(r, "is_wireless")
        return "Wireless", "unknown" if v is None else "met" if v else "missed", str(val(r.get("connection")) or "connection not listed")
    if key == "wired":
        c = val(r.get("connection"))
        return "Wired", "unknown" if c is None else "met" if c in ("wired", "both") else "missed", str(c or "connection not listed")
    if key == "form_factor":
        f = val(r.get("form_factor"))
        return str(want).replace("-", " ").capitalize(), "unknown" if f is None else "met" if f == want else "missed", str(f or "type not listed")
    if key == "exclude_brands":
        b = str(r.get("brand") or "")
        hit = b.lower() in {x.lower() for x in want}
        return "Not " + ", ".join(x.upper() if len(x) <= 3 else x.title() for x in want), "missed" if hit else "met", b
    return key, "unknown", ""


ORDER = ["max_price", "brands", "min_ram_gb", "min_storage_gb", "needs_gpu", "max_weight_lb", "screen_in", "os",
         "anc", "wireless", "wired", "form_factor", "exclude_brands"]


def report(r, intent, cat):
    """List of {key, label, status, detail} for everything the shopper asked for."""
    wants = dict(intent.get("constraints") or {})
    if intent.get("max_price"):
        wants["max_price"] = float(intent["max_price"])
    if intent.get("exclude_brands"):
        wants["exclude_brands"] = list(intent["exclude_brands"])
    inferred = set(intent.get("inferred") or [])
    out = []
    for key in sorted(wants, key=lambda k: ORDER.index(k) if k in ORDER else 99):
        want = wants[key]
        if want in (None, [], "") or (want is False and key != "anc"):
            continue
        label, status, detail = check(r, key, want, cat)
        out.append({"key": key, "label": label, "status": status, "detail": detail,
                    "source": "inferred" if key in inferred else "stated"})
    return out


def satisfied(rep, source=None):
    """True only if every requirement is met (unknown counts as not met).
    source='stated' checks only what the shopper actually asked for."""
    return all(x["status"] == "met" for x in rep if source is None or x.get("source", "stated") == source)


def derived(r):
    """Values worked out from listing text, labelled as such in the UI."""
    text = f"{r.get('title') or ''} {r.get('search_text') or ''}"
    tier_score, tier = cpu_tier(r) if r.get("category") == "laptops" else (None, None)
    return {"battery_hours": battery_hours(text), "cpu_tier": tier, "cpu_tier_score": tier_score,
            "cpu_name": cpu_name(r) if r.get("category") == "laptops" else None}
