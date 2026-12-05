"""Intent v2: one typed model of what the shopper wants, extracted by an LLM with a rule-based fallback.

Why this module exists
- Before v2, three copies of the same keyword rules (parse.parse_query, agent.intent_for, discovery.build_intent)
  silently dropped anything they didn't recognise ("quiet", "flights"), and use-case guesses ("coding -> 16 GB")
  were indistinguishable from things the shopper actually said. The UI then claimed "meets everything you asked
  for" on results that ignored half the request.
- v2 keeps three things separate and visible: what the shopper STATED, what we INFERRED (and why), and what we
  COULDN'T USE (`unresolved`). Confidence is computed from those, not self-reported by the model.

Principle: the LLM interprets, code decides. The LLM maps free text onto a fixed vocabulary; code validates every
field (allowed keys, types, numbers that must appear in the query, brands that must be named), applies the
use-case policy from configs/*.yaml, and falls back to rules when the LLM is slow, rate-limited or off.
"""
import difflib
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from parse import CONFIGS, any_has, has, parse_price

ROOT = Path(__file__).resolve().parent.parent

# ---------------- vocabulary (per category, from configs + typed constraint schema) ----------------
CONSTRAINTS = {
    "laptops": {"min_ram_gb": "number", "min_storage_gb": "number", "max_weight_lb": "number", "screen_in": "number",
                "needs_gpu": "bool", "os": ["windows", "macos", "chromeos"]},
    "headphones": {"anc": "bool", "wireless": "bool", "wired": "bool",
                   "form_factor": ["in-ear", "on-ear", "over-ear", "open-ear"]},
}
for _c in CONSTRAINTS.values():
    _c.update({"brands": "list", "exclude_brands": "list"})
NEEDS = {cat: list(cfg["priorities"]) for cat, cfg in CONFIGS.items()}
USE_CASES = {cat: list(cfg["use_cases"]) for cat, cfg in CONFIGS.items()}
CAT_LABEL = {cat: cfg.get("label", cat.title()) for cat, cfg in CONFIGS.items()}

# Things people ask for that the catalog doesn't sell (relative to the current categories).
OUT_OF_SCOPE = ["camera", "cameras", "vlogging camera", "iphone", "phone", "phones", "smartphone", "tv", "tvs", "television",
                "monitor", "monitors", "ipad", "tablet", "tablets", "speaker", "speakers", "soundbar", "keyboard", "keyboards",
                "mouse", "mice", "smartwatch", "smart watch", "apple watch", "fitness tracker", "router", "printer", "projector",
                "drone", "desktop computer", "gaming pc"]
ACCESSORY = r"(bag|backpack|sleeve|case|charger|stand|dock|docking station|cable|adapter|mount|cover|skin|ear ?pads?|tips|hanger)s?"
ITEM_LABEL = {"cameras": "camera", "vlogging camera": "camera", "phones": "phone", "smartphone": "phone", "iphone": "phone",
              "tvs": "TV", "tv": "TV", "television": "TV", "monitors": "monitor", "tablets": "tablet", "ipad": "tablet",
              "speakers": "speaker", "keyboards": "keyboard", "mice": "mouse", "smart watch": "smartwatch",
              "apple watch": "smartwatch", "fitness tracker": "smartwatch"}

FILLER = set("""a an the and or but for to of in on at by with from into my me i im i'm we our you your it its this that these
those some something anything thing things stuff need needs needed want wants wanted looking look find get buy buying getting
good great best better nice really very just also too so as is are be was were will would should could can can't cant won't
wont dont don't doesn't doesnt isn't isnt not no any all more most much many lot lots one ones like kind sort type please
help recommend recommendation suggest suggestions which what who whose where when how have has had do does did make makes
mostly mainly usually sometimes occasional occasionally some new old other another about around under over below above up
down out off than then there here only even still yet way use used using uses while during after before every each per
day days week weeks year years time times work works him her his hers them they their he she dad mom son daughter kid kids
wife husband girlfriend boyfriend friend friends grandma grandpa family gift present someone person people that's it's
without with within run runs handle play plays playing watch watching doing edit pro max plus mini ultra able enough
actually definitely probably maybe kinda sorta bit little whole own thanks thank hey hi hello""".split())
NOT_A_UNIT = re.compile(r"^\d+(?:\.\d+)?(?:k|gb|tb|lbs?|pounds?|inch(?:es)?|in|hours?|hrs?|h|mm|hz)?$")


class Requirement(BaseModel):
    key: str
    value: bool | float | str | list[str]
    source: Literal["stated", "inferred"] = "stated"
    because: str | None = None  # the phrase or use case it came from


class Need(BaseModel):
    name: str
    source: Literal["stated", "inferred"] = "stated"
    because: str | None = None


class Intent(BaseModel):
    query: str
    category: str | None = None
    category_source: Literal["stated", "inferred", "chosen", "none"] = "none"
    out_of_scope: bool = False
    wanted_item: str | None = None
    should_clarify: bool = False
    clarify_question: str | None = None
    max_price: float | None = None
    requirements: list[Requirement] = Field(default_factory=list)
    needs: list[Need] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)
    corrected: dict[str, str] = Field(default_factory=dict)  # typo -> correction
    confidence: float = 0.5
    extractor: Literal["rules", "llm"] = "rules"
    llm_error: str | None = None
    ms: float = 0.0

    # ----- views -----
    def req(self, key):
        return next((r for r in self.requirements if r.key == key), None)

    def constraints(self, source=None):
        return {r.key: r.value for r in self.requirements if source is None or r.source == source}

    @property
    def confidence_label(self):
        return "high" if self.confidence >= 0.75 else "medium" if self.confidence >= 0.5 else "low"

    def to_legacy(self):
        """The dict shape used by rank.py, requirements.py and the existing pages."""
        cons = {r.key: r.value for r in self.requirements if r.key != "exclude_brands"}
        ex = self.req("exclude_brands")
        return {"category": self.category, "max_price": self.max_price, "use_cases": list(self.use_cases),
                "priorities": [n.name for n in self.needs], "constraints": cons, "text": self.query.lower(),
                "exclude_brands": sorted({canon_brand(b) for b in (ex.value if ex else [])}),
                "inferred": [r.key for r in self.requirements if r.source == "inferred"],
                "needs_source": {n.name: n.source for n in self.needs},
                "unresolved": list(self.unresolved)}

    def to_benchmark(self):
        """The schema of eval/benchmark_v2 (stated constraints only)."""
        return {"category": self.category, "out_of_scope": self.out_of_scope, "should_clarify": self.should_clarify,
                "max_price": self.max_price, "constraints": self.constraints("stated"), "needs": [n.name for n in self.needs]}

    def to_public(self):
        """What the pages show: provenance, unresolved words and confidence."""
        return {"category": self.category, "category_label": CAT_LABEL.get(self.category), "category_source": self.category_source,
                "out_of_scope": self.out_of_scope, "wanted_item": self.wanted_item, "should_clarify": self.should_clarify,
                "clarify_question": self.clarify_question, "max_price": self.max_price,
                "requirements": [r.model_dump() for r in self.requirements], "needs": [n.model_dump() for n in self.needs],
                "use_cases": self.use_cases, "unresolved": self.unresolved, "corrected": self.corrected,
                "confidence": round(self.confidence, 2), "confidence_label": self.confidence_label,
                "extractor": self.extractor, "llm_error": bool(self.llm_error), "ms": self.ms}


# ---------------- brands ----------------
COMMON_WORD_BRANDS = {"generic", "unknown", "drop", "monster", "senso", "soul", "jam", "snug", "lark", "headphones",
                      "headphone", "earbuds", "gaming", "wireless", "studio", "sport", "pro", "air", "life", "fit", "233621"}
KNOWN_BRANDS = {"apple", "beats", "google", "razer", "bose", "sony", "sennheiser", "anker", "soundcore", "jbl", "samsung",
                "microsoft", "lenovo", "dell", "hp", "asus", "acer", "msi", "lg", "skullcandy", "audio-technica", "jabra",
                "shure", "beyerdynamic", "akg", "logitech", "hyperx", "steelseries", "corsair", "huawei", "xiaomi"}
BRAND_ALIAS = {"hewlett packard": "hp", "hewlett-packard": "hp", "audio technica": "audio-technica", "audiotechnica": "audio-technica",
               "sennheiser consumer audio": "sennheiser", "sennheiser pro audio": "sennheiser", "motorola sound": "motorola",
               "anker": "soundcore", "bang & olufsen": "bang & olufsen", "b&o": "bang & olufsen"}
MODEL_BRANDS = {"macbook": "apple", "airpods": "apple", "imac": "apple", "legion": "lenovo", "thinkpad": "lenovo",
                "ideapad": "lenovo", "yoga": "lenovo", "zenbook": "asus", "vivobook": "asus", "rog": "asus", "tuf": "asus",
                "pavilion": "hp", "envy": "hp", "omen": "hp", "victus": "hp", "spectre": "hp", "elitebook": "hp",
                "xps": "dell", "inspiron": "dell", "alienware": "dell", "latitude": "dell", "surface": "microsoft",
                "quietcomfort": "bose", "nitro": "acer", "aspire": "acer", "predator": "acer", "chromebook": None}


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9&]+", " ", str(s).lower())).strip()


def canon_brand(name):
    n = _norm(name)
    if n in BRAND_ALIAS:
        return BRAND_ALIAS[n]
    raw = str(name).lower().strip()
    if raw in BRAND_ALIAS:
        return BRAND_ALIAS[raw]
    if raw in KNOWN_BRANDS:
        return raw
    first = n.split(" ")[0] if n else n
    if " " in n and first in KNOWN_BRANDS:
        return first
    return raw


_BRANDS = {}


def brand_vocab(cat, catalog_only=False):
    """{alias phrase (normalised) -> canonical brand} for brands that are safe to detect in free text.
    catalog_only: only brands with products in this category (used to infer the category from a brand)."""
    if (cat, catalog_only) in _BRANDS:
        return _BRANDS[(cat, catalog_only)]
    vocab = {}
    words = {w for cfg in CONFIGS.values() for w in cfg["keywords"]}
    for cfg in CONFIGS.values():
        for uc in cfg["use_cases"].values():
            words |= set(uc["triggers"])
        for ws in cfg["priorities"].values():
            words |= set(ws)
    try:
        df = pd.read_parquet(ROOT / "data" / "catalog.parquet", columns=["category", "brand"])
        counts = df[df["category"] == cat]["brand"].dropna().astype(str).str.lower().value_counts()
        names = [b for b, n in counts.items() if n >= 2]
    except Exception:
        names = []
    for b in list(names) + ([] if catalog_only else sorted(KNOWN_BRANDS)):
        canon = canon_brand(b)
        for alias in {b, _norm(b), canon, _norm(canon)}:
            if len(alias) >= 2 and alias not in COMMON_WORD_BRANDS and alias not in words:
                vocab[alias] = canon
    known = set(vocab.values())
    for alias, canon in BRAND_ALIAS.items():
        if not catalog_only or canon in known:
            vocab[_norm(alias)] = canon
    _BRANDS[(cat, catalog_only)] = vocab
    return vocab


def _phrase_in(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


NEG = r"(?:no|not|without|except|excluding|exclude|avoid|isn'?t|aren'?t|other than|anything but|hate|skip|but not|never)"


def find_brands(text, cat):
    """(brands named as wanted, brands excluded). 'not sony or bose' excludes both; 'airpods alternative' wants neither."""
    t = _norm(text.replace("’", "'"))
    vocab = brand_vocab(cat)
    excluded = set()
    for m in re.finditer(NEG + r"\s+((?:(?:a|an|any)\s+)?[a-z0-9&\-]+(?:\s*(?:,|or|and|nor)\s*[a-z0-9&\-]+){0,3})", text.lower()):
        for tok in re.split(r"\s*(?:,|\bor\b|\band\b|\bnor\b)\s*", m.group(1)):
            tok = _norm(re.sub(r"^(?:a|an|any)\s+", "", tok))
            if tok in vocab:
                excluded.add(vocab[tok])
    wanted = set()
    for alias, canon in vocab.items():
        if _phrase_in(t, alias) and not re.search(r"(?<![a-z0-9])" + re.escape(alias) +
                                                  r"\s+(?:docs|drive|meet|music|tv|play|classroom|sheets|slides|maps|pay|store)\b", t):
            wanted.add(canon)
    for w, canon in MODEL_BRANDS.items():
        if canon and _phrase_in(t, w):
            wanted.add(canon)
    # "airpods pro alternative", "like a macbook", "cheaper than bose" -> not a brand requirement
    for canon in list(wanted):
        aliases = [a for a, c in vocab.items() if c == canon] + [w for w, c in MODEL_BRANDS.items() if c == canon]
        for a in aliases:
            if re.search(r"(?:like|similar to|alternative to|instead of|cheaper than|than|vs|versus)\s+(?:the\s+|a\s+|an\s+)?" + re.escape(a) + r"\b", t) \
                    or re.search(r"\b" + re.escape(a) + r"(?:\s+[a-z0-9]+){0,2}\s+(?:alternative|alternatives|dupe|knockoff|competitor)\b", t):
                wanted.discard(canon)
    return sorted(wanted - excluded), sorted(excluded)


# ---------------- typo correction ----------------
@lru_cache(maxsize=1)
def _vocab_words():
    words = set()
    for cfg in CONFIGS.values():
        phrases = list(cfg["keywords"]) + list(cfg.get("implies", []))
        for uc in cfg["use_cases"].values():
            phrases += uc["triggers"]
        for ws in cfg["priorities"].values():
            phrases += ws
        for p in phrases:
            words |= set(re.findall(r"[a-z]+", p.lower()))
    words |= {"laptop", "headphones", "wireless", "bluetooth", "cancelling", "canceling", "student", "college", "battery",
              "keyboard", "screen", "budget", "under", "gaming", "earbuds", "noise", "lightweight", "programming"}
    return sorted(w for w in words if len(w) >= 4)


def correct_typos(text):
    """Fix obvious misspellings of our own vocabulary ('lapotp' -> 'laptop'). Never touches numbers or short words."""
    vocab = _vocab_words()
    vs = set(vocab)
    fixed = {}

    def sub(m):
        w = m.group(0)
        if len(w) < 5 or w in vs or w in FILLER:
            return w
        c = difflib.get_close_matches(w, vocab, n=1, cutoff=0.8)
        # a misspelling keeps its first letter and length; 'monitor' is not a typo of 'monitoring'
        if c and c[0] != w and c[0][0] == w[0] and abs(len(c[0]) - len(w)) <= 1:
            fixed[w] = c[0]
            return c[0]
        return w
    out = re.sub(r"[a-z]+", sub, text)
    return out, fixed


# ---------------- rule extractor ----------------
NUM_GB = re.compile(r"(\d+(?:\.\d+)?)\s*(gb|tb)\b(?:\s*(?:of\s*)?(ram|memory|ssd|storage|hard drive|hdd|nvme|emmc))?")
PRICE_EXTRA = [r"(?:around|about|roughly|approximately|approx\.?|~)\s*\$?\s*(\d[\d,]*(?:\.\d+)?)\s*(k(?![a-z]))?(?!\s*(?:lbs?|pounds?|gb|tb|inch|hours?|hz))",
               r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k(?![a-z]))?\s*(?:or so|ish|range|tops|max)\b"]


def price_of(text):
    p = parse_price(text)
    if p is not None:
        return p
    for pat in PRICE_EXTRA:
        m = re.search(pat, text)
        if m:
            v = float(m.group(1).replace(",", ""))
            return v * 1000 if m.group(2) else v
    # One bare dollar figure in a shopping request is the budget ("wake mom, $150"), unless it's a floor.
    amounts = re.findall(r"(?<![a-z])(over|above|more than|at least|from|starting at)?\s*\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k(?![a-z]))?", text)
    if len(amounts) == 1 and not amounts[0][0]:
        v = float(amounts[0][1].replace(",", ""))
        return v * 1000 if amounts[0][2] else v
    return None


def _add_req(reqs, key, value, source, because):
    for r in reqs:
        if r.key == key:
            if r.source == "inferred" and source == "stated":
                r.value, r.source, r.because = value, source, because
            elif key.startswith("min_") and isinstance(value, (int, float)) and float(value) > float(r.value) and r.source == source:
                r.value = float(value)
            return
    reqs.append(Requirement(key=key, value=value, source=source, because=because))


def _add_need(needs, name, source, because):
    for n in needs:
        if n.name == name:
            if n.source == "inferred" and source == "stated":
                n.source, n.because = "stated", because
            return
    needs.append(Need(name=name, source=source, because=because))


def detect(text):
    """(category, how): stated by a keyword, inferred from an implying phrase, or none."""
    hits = {cat: sum(has(text, k) for k in cfg["keywords"]) for cat, cfg in CONFIGS.items()}
    best = max(hits, key=hits.get)
    if hits[best] and list(hits.values()).count(hits[best]) == 1:
        return best, "stated"
    imp = {cat: sum(has(text, k) for k in cfg.get("implies", [])) for cat, cfg in CONFIGS.items()}
    best = max(imp, key=imp.get)
    if imp[best] and list(imp.values()).count(imp[best]) == 1:
        return best, "inferred"
    # a brand or model line sold in only one category ("audio technica m50x", "thinkpad")
    tn = _norm(text)
    by_brand = [cat for cat in CONFIGS if any(_phrase_in(tn, a) for a in brand_vocab(cat, catalog_only=True))]
    laptop_lines = {w for w, c in MODEL_BRANDS.items() if c and w not in ("airpods", "quietcomfort")}
    if any(_phrase_in(tn, w) for w in laptop_lines):
        by_brand.append("laptops")
    if any(_phrase_in(tn, w) for w in ("airpods", "quietcomfort")):
        by_brand.append("headphones")
    by_brand = sorted(set(by_brand))
    if len(by_brand) == 1:
        return by_brand[0], "inferred"
    return None, "none"


# "dad watches TV at night" names the TV as what they're doing, not what they want to buy.
USE_CONTEXT = r"(?:watch|watches|watching|watched|in front of|while)\s+(?:the\s+|a\s+|his\s+|her\s+|my\s+|our\s+)?"


def _used_as_context(text, item):
    if item not in ("tv", "tvs", "television"):
        return False
    return re.search(USE_CONTEXT + re.escape(item) + r"(?![a-z0-9])", text) is not None


def scope_check(text, cat_stated):
    """(out_of_scope, item). 'laptop bag' and 'gaming monitor' are out of scope; 'laptop with good speakers' is not."""
    kws = [k for cfg in CONFIGS.values() for k in cfg["keywords"]]
    for k in kws:
        m = re.search(r"(?<![a-z0-9])" + re.escape(k) + r"\s+" + ACCESSORY + r"(?![a-z0-9])", text)
        if m:
            return True, f"{k} {m.group(1)}"
    if cat_stated:
        return False, None
    for item in sorted(OUT_OF_SCOPE, key=len, reverse=True):
        if _phrase_in(text, item) and not _used_as_context(text, item):
            return True, ITEM_LABEL.get(item, item)
    return False, None


def explicit_specs(t, cat, reqs, needs):
    spans = []
    if cat == "laptops":
        for m in NUM_GB.finditer(t):
            n, unit, kind = float(m.group(1)), m.group(2), m.group(3)
            gb = n * 1000 if unit == "tb" else n
            if kind in ("ram", "memory") or (kind is None and unit == "gb" and gb <= 64):
                _add_req(reqs, "min_ram_gb", gb, "stated", m.group(0))
            else:
                _add_req(reqs, "min_storage_gb", gb, "stated", m.group(0))
            spans.append(m.span())
        if m := re.search(r"(?:under|below|less than|max|at most|no more than|lighter than)\s*(\d+(?:\.\d+)?)\s*(?:lbs?|pounds?)", t):
            _add_req(reqs, "max_weight_lb", float(m.group(1)), "stated", m.group(0))
            _add_need(needs, "portability", "stated", m.group(0))
            spans.append(m.span())
        if m := re.search(r"(\d{2}(?:\.\d)?)\s*(?:-?\s*inch(?:es)?|in\b|\"|”)", t):
            v = float(m.group(1))
            if 10 <= v <= 19:
                _add_req(reqs, "screen_in", v, "stated", m.group(0))
                spans.append(m.span())
        if m := re.search(r"\b(rtx|gtx|nvidia|geforce|radeon|dedicated (?:graphics|gpu)|graphics card|discrete (?:graphics|gpu)|gpu)\b", t):
            _add_req(reqs, "needs_gpu", True, "stated", m.group(0))
            spans.append(m.span())
        if m := re.search(r"\bgaming\s+(laptop|notebook|computer|pc)s?\b", t):
            _add_req(reqs, "needs_gpu", True, "stated", m.group(0))
        if re.search(r"\bchromebooks?\b", t) and not re.search(NEG + r"\s+(?:a\s+)?chromebook", t):
            _add_req(reqs, "os", "chromeos", "stated", "chromebook")
        elif m := re.search(r"\b(windows|win ?11|win ?10)\b", t):
            _add_req(reqs, "os", "windows", "stated", m.group(0))
        elif m := re.search(r"\b(macbook|mac ?os|macos)\b", t):
            _add_req(reqs, "os", "macos", "stated", m.group(0))
        if m := re.search(r"\b(i7|i9|ryzen\s*[79]|m[123]\s*(?:pro|max))\b", t):
            _add_need(needs, "performance", "stated", m.group(0))
    else:
        if m := re.search(r"\b(?:without|no|not|don'?t want|non)[\s-]+(?:\w+\s+){0,2}?(?:noise[\s-]*cancel\w*|anc)\b", t):
            _add_req(reqs, "anc", False, "stated", m.group(0))
            spans.append(m.span())
            needs[:] = [n for n in needs if n.name != "noise_cancelling"]
        elif m := re.search(r"noise[\s-]*cancel\w*|\banc\b", t):
            _add_req(reqs, "anc", True, "stated", m.group(0))
            _add_need(needs, "noise_cancelling", "stated", m.group(0))
            spans.append(m.span())
        wl = re.search(r"\b(wireless|bluetooth|cordless|true wireless|wire[\s-]?free)\b", t)
        wd = re.search(r"\b(wired|cable|corded|3\.5\s*mm|usb[\s-]?c wired|aux)\b", t)
        both = re.search(r"\bboth\b", t)
        if wl and wd and both:
            _add_req(reqs, "wireless", True, "stated", wl.group(0))
            _add_req(reqs, "wired", True, "stated", wd.group(0))
        elif wl and not re.search(r"\bwired\b", t):
            _add_req(reqs, "wireless", True, "stated", wl.group(0))
        elif wd and re.search(r"\bwired\b", t):
            _add_req(reqs, "wired", True, "stated", wd.group(0))
        for form, pat in [("open-ear", r"open[\s-]?ear|bone[\s-]?conduction"), ("over-ear", r"over[\s-]?(?:the[\s-]?)?ear"),
                          ("on-ear", r"\bon[\s-]?ear"), ("in-ear", r"\bin[\s-]?ear|earbuds?|\biems?\b|earphones?")]:
            if m := re.search(pat, t):
                _add_req(reqs, "form_factor", form, "stated", m.group(0))
                break
        if re.search(r"\bairpods?\b", t) and not any(r.key == "form_factor" for r in reqs):
            _add_req(reqs, "form_factor", "in-ear", "stated", "airpods")
            _add_req(reqs, "wireless", True, "stated", "airpods")
    return spans


def rules_extract(query, category=None):
    t0 = time.perf_counter()
    raw = query.strip()
    text, fixed = correct_typos(raw.lower().replace("’", "'"))
    cat, how = (category, "chosen") if category else detect(text)
    oos, item = (False, None) if category else scope_check(text, how == "stated")
    it = Intent(query=raw, corrected=fixed, max_price=price_of(text))
    if oos:
        it.out_of_scope, it.wanted_item = True, item
        it.confidence = 0.85
        it.ms = round((time.perf_counter() - t0) * 1000, 2)
        return it
    if cat is None:
        it.should_clarify = True
        it.clarify_question = "Are you shopping for a laptop or headphones, and what will you mostly use it for?"
        it.unresolved = unresolved_terms(text, None, [])
        it.confidence = 0.2
        it.ms = round((time.perf_counter() - t0) * 1000, 2)
        return it
    it.category, it.category_source = cat, how
    cfg = CONFIGS[cat]
    reqs, needs = it.requirements, it.needs
    for name, uc in cfg["use_cases"].items():
        hit = next((tr for tr in uc["triggers"] if has(text, tr)), None)
        if hit:
            it.use_cases.append(name)
            for p in uc.get("priorities", []):
                _add_need(needs, p, "inferred", hit)
            for k, v in uc.get("requires", {}).items():
                _add_req(reqs, k, v, "inferred", hit)
    for name, words in cfg["priorities"].items():
        hit = next((w for w in words if has(text, w)), None)
        if hit:
            _add_need(needs, name, "stated", hit)
    if re.search(r"\bbudget\s*(?:of|is|around|about|:|\$|\d)", text) and not re.search(r"\bbudget\s+(?:laptop|headphone|earbud|gaming|pick|option)", text):
        needs[:] = [n for n in needs if not (n.name == "value" and n.because == "budget")]  # "budget around 1500" is a price
    explicit_specs(text, cat, reqs, needs)
    wanted, excluded = find_brands(text, cat)
    if wanted:
        _add_req(reqs, "brands", wanted, "stated", ", ".join(wanted))
    if excluded:
        _add_req(reqs, "exclude_brands", excluded, "stated", ", ".join(excluded))
    # an inferred requirement the shopper contradicted ('wireless' vs the studio use case's 'wired') is dropped
    reqs[:] = [r for r in reqs if not (r.key in ("wired", "wireless") and r.source == "inferred" and any(
        x.key == ("wired" if r.key == "wireless" else "wireless") and x.source == "stated" for x in reqs))]
    it.unresolved = unresolved_terms(text, cat, reqs)
    it.confidence = confidence(it)
    it.ms = round((time.perf_counter() - t0) * 1000, 2)
    return it


def _covered_phrases(cat):
    cfg = CONFIGS[cat]
    ph = list(cfg["keywords"]) + list(cfg.get("implies", []))
    for uc in cfg["use_cases"].values():
        ph += uc["triggers"]
    for ws in cfg["priorities"].values():
        ph += ws
    return sorted(set(ph), key=len, reverse=True)


SPEC_WORDS = r"\b(?:\d+(?:\.\d+)?\s*(?:gb|tb|lbs?|pounds?|inch(?:es)?|in|hours?|hrs?|k)?|ram|memory|ssd|storage|hard drive|screen|display|" \
             r"wireless|bluetooth|wired|cable|over[\s-]?ear|on[\s-]?ear|in[\s-]?ear|open[\s-]?ear|bone conduction|earbuds?|noise[\s-]*cancel\w*|" \
             r"anc|rtx|gtx|nvidia|geforce|radeon|gpu|graphics card|dedicated graphics|windows|macos|chromebook|i[3579]|ryzen\s*\d|m[123]|" \
             r"under|below|budget|max|around|about|less than|at most|dollars?|usd|price)\b|\$\s*[\d,.]+k?"


def unresolved_terms(text, cat, reqs):
    """Content words we could not map onto the vocabulary, as short phrases (max 4)."""
    t = re.sub(SPEC_WORDS, " ", text)
    for p in (_covered_phrases(cat) if cat else [k for cfg in CONFIGS.values() for k in cfg["keywords"] + cfg.get("implies", [])]):
        t = re.sub(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", " ", t)
    if cat:
        for alias in brand_vocab(cat):
            if _phrase_in(t, alias):
                t = re.sub(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", " ", t)
        for w in MODEL_BRANDS:
            t = re.sub(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", " ", t)
    words = re.findall(r"[a-z][a-z'\-]*|[^\sa-z]+", t)
    phrases, cur = [], []
    for w in words:
        if re.fullmatch(r"[a-z][a-z'\-]*", w) and w not in FILLER and len(w) >= 3 and not NOT_A_UNIT.match(w):
            cur.append(w)
        else:
            if cur:
                phrases.append(" ".join(cur))
            cur = []
    if cur:
        phrases.append(" ".join(cur))
    seen = []
    for p in phrases:
        if p not in seen:
            seen.append(p)
    return seen[:4]


def confidence(it):
    """Heuristic, not a probability: how much of the request we could act on."""
    if it.out_of_scope:
        return 0.85
    if not it.category:
        return 0.2
    c = {"stated": 0.9, "chosen": 0.9, "inferred": 0.7}.get(it.category_source, 0.5)
    c -= 0.12 * min(len(it.unresolved), 3)
    if not it.requirements and not it.needs and not it.max_price and len(it.query.split()) > 3:
        c -= 0.1
    if it.extractor == "llm":
        c += 0.05
    return round(max(0.05, min(0.98, c)), 2)


# ---------------- LLM extractor ----------------
def _schema_text():
    lines = []
    for cat in CONFIGS:
        cons = ", ".join(f"{k} ({'one of ' + '|'.join(v) if isinstance(v, list) else v})" for k, v in CONSTRAINTS[cat].items())
        lines.append(f"- {cat}: constraints: {cons}\n  needs: {', '.join(NEEDS[cat])}\n  use_cases: {', '.join(USE_CASES[cat])}")
    return "\n".join(lines)


SYSTEM = """You turn a shopper's request into structured intent for IntentIQ, a store that sells ONLY these categories:
{schema}

Return JSON only, exactly this shape:
{{"category": "laptops"|"headphones"|null,
  "out_of_scope": bool, "wanted_item": string|null,
  "max_price": number|null,
  "requirements": [{{"key": str, "value": number|bool|str|[str], "source": "stated"|"inferred", "because": "short phrase from the request"}}],
  "needs": [{{"name": str, "source": "stated"|"inferred", "because": "short phrase"}}],
  "use_cases": [str],
  "unresolved": [str],
  "clarify_question": string|null}}

Rules:
- category: the product the shopper wants. If they don't name one but it is clearly implied ("podcasts on walks" ->
  headphones), use it. If it could reasonably be either category ("a gift for someone who travels", "tech for a
  flight", "starting college"), use null and write ONE short clarify_question. Don't guess.
- out_of_scope: true when they want a product we don't sell (camera, phone, TV, monitor, tablet, speaker, keyboard,
  smartwatch, router, a laptop bag or other accessory...). Then category is null and wanted_item names it.
- max_price: only a budget the shopper gave ("under $800", "around 1500", "1k"). Never guess one.
- requirements: hard constraints. source "stated" = the shopper said it or it defines the product they named
  ("16GB RAM", "noise cancelling" -> anc true, "earbuds" -> form_factor in-ear, "gaming laptop" -> needs_gpu true,
  "chromebook" -> os chromeos, "not Sony or Bose" -> exclude_brands, "Lenovo ThinkPad" -> brands ["lenovo"],
  "without noise cancelling" -> anc false, "both bluetooth and a cable" -> wireless true AND wired true).
  source "inferred" = a reasonable implication of their situation, with `because` saying why ("video editing").
  Only use the constraint keys listed for the category. Use numbers without units (GB, lb, inches).
  A product they want something LIKE ("an airpods alternative") is not a brand requirement.
- needs: qualities they care about, from the category's needs list only. "stated" if they said it, "inferred" if
  their situation clearly implies it (flights -> portability and battery for a laptop; noise cancelling for headphones).
  "quiet"/"silent"/"fanless"/"won't sound like a jet engine" -> quiet. "cheap"/"budget"/"cheapest" -> value;
  "premium" or "best money can buy" is NOT value. Infer only needs the situation makes clearly important; fewer is
  better than a long list. A spec the shopper typed ("32gb ram", "8gb minimum") is a STATED requirement.
  Set anc only when they say noise cancelling / ANC; "block out noise" alone is the need noise_cancelling.
- use_cases: from the category's use_cases list, when the request matches one.
- unresolved: short phrases from the request that matter to the shopper but can't be expressed with the fields
  above (e.g. "numeric keypad", "fingerprint reader", "works with glasses"). Copy them from the request. Don't list
  filler words or things you already captured.
Examples:
"light laptop for photoshop on trains, no Dell, under 1.2k" ->
{{"category":"laptops","out_of_scope":false,"wanted_item":null,"max_price":1200,
 "requirements":[{{"key":"exclude_brands","value":["dell"],"source":"stated","because":"no Dell"}},
  {{"key":"min_ram_gb","value":16,"source":"inferred","because":"photoshop"}}],
 "needs":[{{"name":"portability","source":"stated","because":"light"}},{{"name":"performance","source":"inferred","because":"photoshop"}},
  {{"name":"battery","source":"inferred","because":"on trains"}}],
 "use_cases":["video_editing","travel"],"unresolved":[],"clarify_question":null}}
"over-ear headphones with a detachable cable for my studio" ->
{{"category":"headphones","out_of_scope":false,"wanted_item":null,"max_price":null,
 "requirements":[{{"key":"form_factor","value":"over-ear","source":"stated","because":"over-ear"}}],
 "needs":[{{"name":"sound_quality","source":"inferred","because":"studio"}}],
 "use_cases":["studio"],"unresolved":["detachable cable"],"clarify_question":null}}
"a present for my brother" ->
{{"category":null,"out_of_scope":false,"wanted_item":null,"max_price":null,"requirements":[],"needs":[],"use_cases":[],
 "unresolved":[],"clarify_question":"Happy to help! Is it a laptop or headphones, and what does he mostly use it for?"}}
"""


def _numbers_in(text):
    """Every number a shopper could have meant, including 1k = 1000 and 1tb = 1000."""
    out = set()
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(k|tb)?\b", text.lower()):
        v = float(m.group(1).replace(",", ""))
        out.add(v)
        if m.group(2):
            out.add(v * 1000)
    return out


def _coerce(cat, key, value):
    kind = CONSTRAINTS[cat].get(key)
    if kind is None:
        return None
    if kind == "number":
        try:
            v = float(value)
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "yes", "1"):
            return True
        if str(value).lower() in ("false", "no", "0"):
            return False
        return None
    if kind == "list":
        vals = value if isinstance(value, list) else [value]
        return [canon_brand(v) for v in vals if isinstance(v, str) and v.strip()] or None
    v = str(value).lower().strip()
    return v if v in kind else None


def validate_llm(query, data, rules, category=None):
    """Turn raw LLM JSON into a trusted Intent. Everything the model says is checked against the query and vocabulary."""
    q = query.lower().replace("’", "'")
    nums = _numbers_in(q)
    it = Intent(query=query, extractor="llm", corrected=rules.corrected)
    cat = category or data.get("category")
    if cat not in CONFIGS:
        cat = None
    if category is None and data.get("out_of_scope") and cat is None:
        it.out_of_scope = True
        it.wanted_item = str(data.get("wanted_item") or "that")[:40]
        it.confidence = confidence(it)
        return it
    mp = data.get("max_price")
    try:
        mp = float(mp) if mp is not None else None
    except (TypeError, ValueError):
        mp = None
    it.max_price = mp if (mp is not None and mp in nums) else rules.max_price  # a budget must be in the request
    if cat is None:
        it.should_clarify = True
        it.clarify_question = str(data.get("clarify_question") or rules.clarify_question or
                                  "Are you shopping for a laptop or headphones?")[:200]
        it.confidence = confidence(it)
        return it
    it.category = cat
    it.category_source = "chosen" if category else ("stated" if rules.category == cat and rules.category_source == "stated" else "inferred")
    vocab = brand_vocab(cat)
    qn = _norm(q)
    for r in data.get("requirements") or []:
        if not isinstance(r, dict):
            continue
        key = str(r.get("key", ""))
        val = _coerce(cat, key, r.get("value"))
        if val is None:
            continue
        src = "inferred" if r.get("source") == "inferred" else "stated"
        because = str(r.get("because") or "")[:60] or None
        if key in ("brands", "exclude_brands"):
            val = [b for b in val if _phrase_in(qn, _norm(b)) or any(_phrase_in(qn, a) for a, c in vocab.items() if c == b)
                   or any(_phrase_in(qn, w) for w, c in MODEL_BRANDS.items() if c == b)]
            if not val:
                continue
            src = "stated"
        if isinstance(val, float) and src == "stated" and val not in nums:
            src = "inferred"  # a number the shopper never typed can't be 'stated'
        _add_req(it.requirements, key, val, src, because)
    for n in data.get("needs") or []:
        if isinstance(n, dict) and n.get("name") in NEEDS[cat]:
            _add_need(it.needs, n["name"], "inferred" if n.get("source") == "inferred" else "stated",
                      str(n.get("because") or "")[:60] or None)
    for u in data.get("use_cases") or []:
        if u in CONFIGS[cat]["use_cases"] and u not in it.use_cases:
            it.use_cases.append(u)
            uc = CONFIGS[cat]["use_cases"][u]
            for k, v in uc.get("requires", {}).items():  # use-case policy comes from config, not the model
                if not it.req(k) and not (k in ("wired", "wireless") and it.req("wired" if k == "wireless" else "wireless")):
                    _add_req(it.requirements, k, v, "inferred", u.replace("_", " "))
    # rules are near-perfect on explicit specs ("16gb ram", "under 3 lbs"): a stated rule value wins
    for r in rules.requirements:
        if r.source != "stated":
            continue
        mine = it.req(r.key)
        if mine is None:
            it.requirements.append(r.model_copy())
        elif mine.source == "inferred" or (r.key not in ("brands", "exclude_brands") and mine.value != r.value
                                           and isinstance(r.value, float)):
            mine.value, mine.source, mine.because = r.value, "stated", r.because
    for n in rules.needs:
        if n.source == "stated":
            _add_need(it.needs, n.name, "stated", n.because)
    if (a := it.req("anc")) and a.value is False:
        it.needs = [n for n in it.needs if n.name != "noise_cancelling"]
    if (a := it.req("anc")) and a.value is True:
        _add_need(it.needs, "noise_cancelling", a.source, a.because)
    it.unresolved = [u for u in (str(x)[:40] for x in (data.get("unresolved") or [])) if u and u.lower() in q][:4]
    it.confidence = confidence(it)
    if not category and rules.category != cat:
        # the model read a category the rules couldn't confirm: say so with lower confidence
        it.confidence = round(max(0.05, min(it.confidence - 0.15, 0.65)), 2)
    return it


# Intent extraction is narrow structured mapping, so it uses a smaller, faster model than the agent, with low
# reasoning effort (about 0.6 s vs 1.5 s), and it has its own free-tier rate-limit bucket.
INTENT_MODELS = {"groq": os.environ.get("INTENT_GROQ_MODEL", "openai/gpt-oss-20b")}
INTENT_EXTRA = {"groq": {"reasoning_effort": "low"}}


def llm_extract(query, rules, category=None, deadline=6.0, cache=True, retries=1):
    import llm
    msgs = [{"role": "system", "content": SYSTEM.format(schema=_schema_text())},
            {"role": "user", "content": query if not category else f"[shopping in category: {category}] {query}"}]
    msg, _provider = llm.chat(msgs, temperature=0, timeout=deadline, deadline=deadline, retries=retries, cache=cache,
                              response_format={"type": "json_object"}, purpose="intent", models=INTENT_MODELS, extra=INTENT_EXTRA)
    content = msg.get("content") or ""
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        raise ValueError("no JSON object in the model's reply")
    return validate_llm(query, json.loads(m.group(0)), rules, category)


_CACHE = {}


def extract(query, use_llm=True, category=None, cache=True, deadline=6.0, retries=1):
    """The single entry point. Returns a validated Intent; never raises for LLM problems."""
    key = (query.strip(), bool(use_llm), category)
    if cache and key in _CACHE:
        return _CACHE[key].model_copy(deep=True)
    t0 = time.perf_counter()
    rules = rules_extract(query, category)
    it = rules
    if use_llm:
        import llm
        if llm.available():
            try:
                it = llm_extract(query, rules, category, deadline=deadline, cache=cache, retries=retries)
            except Exception as e:  # rate limit, timeout, bad JSON: the rules answer stands
                it = rules.model_copy(deep=True)
                it.llm_error = f"{type(e).__name__}: {e}"[:300]
        # no API key: rules by configuration, not a failure, so nothing is logged as a fallback
    it.ms = round((time.perf_counter() - t0) * 1000, 1)
    if cache and not it.llm_error:
        if len(_CACHE) > 2000:
            _CACHE.clear()
        _CACHE[key] = it.model_copy(deep=True)
    return it


def apply_prefs(legacy, prefs):
    """Shopper edits from the chips (set / remove / drop_use_cases / exclude_brands) on a legacy intent dict."""
    prefs = prefs or {}
    out = {**legacy, "constraints": dict(legacy["constraints"]), "priorities": list(legacy["priorities"]),
           "use_cases": list(legacy["use_cases"]), "inferred": list(legacy.get("inferred", []))}
    c = out["constraints"]
    for uc in prefs.get("drop_use_cases") or []:
        if uc in out["use_cases"]:
            out["use_cases"].remove(uc)
            cfg = CONFIGS[out["category"]]["use_cases"].get(uc, {})
            for k in cfg.get("requires", {}):
                if k in out["inferred"]:
                    c.pop(k, None)
                    out["inferred"].remove(k)
            for p in cfg.get("priorities", []):
                if p in out["priorities"]:
                    out["priorities"].remove(p)
    for k in prefs.get("remove") or []:
        if k == "max_price":
            out["max_price"] = None
        c.pop(k, None)
        if k in out["inferred"]:
            out["inferred"].remove(k)
        if k in out["priorities"]:
            out["priorities"].remove(k)
    num_keys = {k for cat in CONSTRAINTS.values() for k, v in cat.items() if v == "number"}
    for k, v in (prefs.get("set") or {}).items():
        if v in (None, "", False):
            continue
        if k == "max_price":
            out["max_price"] = float(v)
        elif k in CONSTRAINTS.get(out["category"], {}):
            c[k] = float(v) if k in num_keys else v
            if k in out["inferred"]:
                out["inferred"].remove(k)  # the shopper set it, so it's stated now
            if k == "wireless":
                c.pop("wired", None)
            if k == "wired":
                c.pop("wireless", None)
    out["exclude_brands"] = sorted(set(out.get("exclude_brands") or []) | {canon_brand(b) for b in prefs.get("exclude_brands") or []})
    return out


if __name__ == "__main__":
    import sys
    for q in [a for a in sys.argv[1:] if not a.startswith("--")] or ["quiet laptop for coding on flights"]:
        it = extract(q, use_llm="--rules" not in sys.argv)
        print(json.dumps(it.to_public(), indent=1))
