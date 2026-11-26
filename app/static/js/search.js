import { $, el, api, icon, money, productRow, spotlightCard, renderChrome, skeletonRows, sid, stateBox } from "./core.js";

renderChrome("/search");
const url = new URLSearchParams(location.search);
const parseJSON = (s, d) => { try { return s ? JSON.parse(s) : d; } catch { return d; } };
const freshPrefs = () => ({ set: {}, remove: [], drop_use_cases: [], exclude_brands: [] });
const state = {
  q: url.get("q") || "", cat: url.get("cat") || "", sort: url.get("sort") || "relevance",
  filters: parseJSON(url.get("f"), {}), prefs: parseJSON(url.get("p"), freshPrefs()), limit: 24,
};
for (const k of ["set", "remove", "drop_use_cases", "exclude_brands"]) state.prefs[k] ??= k === "set" ? {} : [];
let last = null, reqId = 0, d_last = {};

const main = $("#main");
const qInput = el("input", { name: "q", value: state.q, "aria-label": "Search", autocomplete: "off", placeholder: "Describe what you need…" });
const catSeg = el("div", { class: "seg", role: "radiogroup", "aria-label": "Category" });
// Open on desktop; on phones it collapses to a one-line summary so results come first.
const readBox = el("details", { class: "read glass", "aria-label": "How IntentIQ read your request", open: !matchMedia("(max-width: 960px)").matches });
const filtersBox = el("aside", { class: "filters glass", id: "filters", "aria-label": "Filters" });
const resultsHead = el("div", { class: "results-head" });
const results = el("div", { id: "results", "aria-live": "polite", "aria-busy": "false" });

main.append(el("div", { class: "wrap" },
  el("div", { class: "search-top" },
    el("form", { class: "ask compact", role: "search", onsubmit: (e) => { e.preventDefault(); const q = qInput.value.trim(); if (!q) return qInput.focus();
      state.q = q; state.prefs = freshPrefs(); state.filters = {}; state.limit = 24; run(); } },
      el("div", { class: "ask-in" }, icon("sparkle", 18), qInput, el("button", { class: "btn btn-primary", type: "submit" }, "Search"))),
    catSeg),
  el("div", { class: "layout" },
    el("div", { class: "side-col" }, readBox, filtersBox),
    el("section", { class: "results-col", "aria-label": "Results" }, resultsHead, results))));

function renderSeg() {
  catSeg.replaceChildren(...[["", "Auto"], ["laptops", "Laptops"], ["headphones", "Headphones"]].map(([v, t]) =>
    el("button", { type: "button", role: "radio", "aria-checked": String(state.cat === v), class: state.cat === v ? "on" : "",
      onclick: () => { if (state.cat === v) return; state.cat = v; state.filters = {}; state.limit = 24; run(); } }, t)));
}

function syncUrl() {
  const p = new URLSearchParams({ q: state.q });
  if (state.cat) p.set("cat", state.cat);
  if (state.sort !== "relevance") p.set("sort", state.sort);
  if (Object.keys(state.filters).length) p.set("f", JSON.stringify(state.filters));
  const pr = state.prefs;
  if (Object.keys(pr.set).length || pr.remove.length || pr.drop_use_cases.length || pr.exclude_brands.length) p.set("p", JSON.stringify(pr));
  history.replaceState(null, "", `/search?${p}`);
  document.title = state.q ? `${state.q} · IntentIQ` : "Search · IntentIQ";
}

function clearSides() { readBox.replaceChildren(); readBox.hidden = true; filtersBox.replaceChildren(); filtersBox.hidden = true; resultsHead.replaceChildren(); }

async function run() {
  renderSeg();
  if (!state.q) {
    clearSides();
    results.replaceChildren(stateBox({ title: "What are you looking for?", text: "Describe it in your own words, with a budget if you have one." }));
    return;
  }
  syncUrl();
  const id = ++reqId;
  results.setAttribute("aria-busy", "true");
  if (!last) { readBox.hidden = false; readBox.replaceChildren(el("div", { class: "skeleton", style: "height:260px" })); results.replaceChildren(el("div", { class: "skeleton", style: "height:330px;border-radius:24px;margin-bottom:14px" }), skeletonRows(4)); }
  else results.classList.add("loading");
  try {
    const d = await api("/api/search", { query: state.q, session_id: sid, category: state.cat || null, prefs: state.prefs, filters: state.filters, sort: state.sort, limit: state.limit });
    if (id !== reqId) return;
    last = d;
    render(d);
  } catch (e) {
    if (id !== reqId) return;
    results.replaceChildren(stateBox({ error: true, title: "Something went wrong", text: e.message, actions: [el("button", { class: "btn", onclick: run }, "Try again")] }));
  } finally { results.setAttribute("aria-busy", "false"); results.classList.remove("loading"); }
}

function render(d) {
  d_last = d;
  if (d.out_of_scope) {
    clearSides();
    results.replaceChildren(stateBox({ ic: "info", title: "Not something IntentIQ carries yet", text: d.message,
      actions: d.categories.map((c) => el("a", { class: "btn", href: `/search?cat=${c.id}&q=${encodeURIComponent(c.label)}` }, `Browse ${c.label.toLowerCase()}`))
        .concat(el("a", { class: "btn btn-ghost", href: `/assistant?q=${encodeURIComponent(state.q)}` }, "Ask the assistant")) }));
    return;
  }
  if (d.needs_category) {
    clearSides();
    results.replaceChildren(stateBox({ ic: "sparkle", title: "Which kind of product?", text: `${d.question || "I couldn't tell from your search."} I'd rather ask than guess.`,
      actions: d.categories.map((c) => el("button", { class: "btn", onclick: () => { state.cat = c.id; run(); } }, c.label))
        .concat(el("a", { class: "btn btn-ghost", href: `/assistant?q=${encodeURIComponent(state.q)}` }, "Describe it to the assistant →")) }));
    return;
  }
  readBox.hidden = false; filtersBox.hidden = false;
  renderRead(d); renderFilters(d); renderHead(d);
  if (!d.results.length) {
    const fixes = [];
    if (Object.keys(state.filters).length) fixes.push(el("button", { class: "btn", onclick: () => { state.filters = {}; run(); } }, "Clear filters"));
    if (d.intent.max_price) fixes.push(el("button", { class: "btn", onclick: () => { state.prefs.set.max_price = Math.round(d.intent.max_price * 1.3); state.prefs.remove = state.prefs.remove.filter((x) => x !== "max_price"); run(); } },
      `Raise budget to ${money(d.intent.max_price * 1.3)}`));
    results.replaceChildren(stateBox({ ic: "sliders", title: "No products match all of that", text: "Try loosening something. Nothing is hidden: these are all the matching products in the 2023 catalog.",
      actions: [...fixes, el("a", { class: "btn btn-ghost", href: `/assistant?q=${encodeURIComponent(state.q)}` }, "Ask the assistant")] }));
    return;
  }
  const spot = d.sort === "relevance" && d.results.length >= 3 ? spotlightCard(d.results[0], { query: state.q }) : null;
  const rest = spot ? d.results.slice(1) : d.results;
  const list = el("div", { class: "rows" }, rest.map((p) => productRow(p, { query: state.q, rank: d.sort === "relevance" ? p.position : null })));
  const more = d.total_matches > d.results.length && state.limit < 48
    ? el("div", { style: "text-align:center;margin-top:24px" }, el("button", { class: "btn", onclick: () => { state.limit = 48; run(); } }, `Show more (${Math.min(48, d.total_matches) - d.results.length} more)`)) : null;
  results.replaceChildren(spot || "", spot ? el("h2", { class: "more-h" }, "More matches") : "", list, more || "",
    el("details", { class: "stages glass" }, el("summary", {}, "How these results are ordered"),
      el("ol", {}, ["Your budget and anything you excluded are applied first, so nothing over budget is shown.",
        "Products are matched to your words by meaning and by keywords, and the two are fused.",
        "Products that meet what you asked for move up; things we only inferred count for less. A spec missing from the listing never counts as met.",
        "Ratings are adjusted for how many reviews a product has, so a 5.0 from 3 reviews doesn't beat a 4.6 from 3,000.",
        "No placement is paid or sponsored."].map((t) => el("li", {}, t)))));
}

// ---------- "How I read this" ----------
const LABEL = (c) => c.label;
function renderRead(d) {
  const u = d.understanding || {}, i = d.intent;
  const pct = Math.round((u.confidence || 0) * 100);
  const rm = (label, fn) => el("button", { class: "x", type: "button", "aria-label": `Remove ${label}`, onclick: () => { fn(); state.limit = 24; run(); } }, icon("close", 12));
  const because = (k) => { const r = (u.requirements || []).concat(u.needs || []).find((x) => (x.key || x.name) === k); return r && r.because ? r.because : null; };
  const stated = [], inferred = [];
  for (const c of d.chips) {
    if (c.kind === "budget") {
      const inp = el("input", { class: "inline", type: "number", min: "1", step: "50", value: Math.round(c.value), "aria-label": "Budget in dollars" });
      inp.addEventListener("change", () => { const n = parseFloat(inp.value); if (n > 0) { state.prefs.set.max_price = n; run(); } });
      stated.push(el("span", { class: "chip pref stated" }, "Under $", inp, rm(c.label, () => { delete state.prefs.set.max_price; state.prefs.remove.push("max_price"); })));
    } else if (c.kind === "use_case") {
      stated.push(el("span", { class: "chip pref stated", title: "A use you mentioned. Removing it also removes what was inferred from it." }, LABEL(c), rm(c.label, () => state.prefs.drop_use_cases.push(c.key))));
    } else if (c.kind === "exclude_brand") {
      stated.push(el("span", { class: "chip pref stated" }, c.label, rm(c.label, () => { state.prefs.exclude_brands = state.prefs.exclude_brands.filter((b) => b !== c.key); })));
    } else if (c.kind === "requirement" || c.kind === "priority") {
      const label = c.kind === "priority" ? c.label.replace(/^Prefers /, "").replace(/^\w/, (m) => m.toUpperCase()) : c.label;
      const onX = c.kind === "priority" ? () => state.prefs.remove.push(c.key) : () => { delete state.prefs.set[c.key]; state.prefs.remove.push(c.key); };
      if (c.source === "inferred") {
        const b = because(c.key);
        inferred.push(el("span", { class: "chip pref inferred", title: `Inferred${b ? ` from “${b}”` : ""}. Remove it if it doesn't apply.` }, label, b ? el("span", { class: "because" }, `from “${b}”`) : null, rm(label, onX)));
      } else stated.push(el("span", { class: "chip pref stated", title: "You asked for this." }, label, rm(label, onX)));
    }
  }
  if (!i.max_price) {
    const inp = el("input", { class: "inline", type: "number", min: "1", step: "50", placeholder: "Budget", "aria-label": "Add a budget in dollars" });
    inp.addEventListener("change", () => { const n = parseFloat(inp.value); if (n > 0) { state.prefs.set.max_price = n; state.prefs.remove = state.prefs.remove.filter((x) => x !== "max_price"); run(); } });
    stated.push(el("label", { class: "chip add" }, "+ $", inp));
  }
  const unresolved = (u.unresolved || []).map((w) => el("span", { class: "chip unresolved", title: "IntentIQ can't filter or score on this. It's still used as search text, but no result is checked against it." }, icon("warn", 13), w));
  const brandPick = el("select", { class: "chip add", "aria-label": "Exclude a brand", onchange: (e) => { if (!e.target.value) return;
    state.prefs.exclude_brands = [...new Set([...state.prefs.exclude_brands, e.target.value.toLowerCase()])]; run(); } },
    el("option", { value: "" }, "+ Exclude a brand"), (d.facets.brands || []).map((b) => el("option", { value: b.value }, b.value)));
  const how = u.extractor === "llm" ? "Read by the AI model, checked by code" : "Read by built-in rules" + (u.llm_error ? " (AI model unavailable)" : "");
  const nInf = inferred.length, nUn = unresolved.length;
  readBox.replaceChildren(...[
    el("summary", {},
      el("div", { class: "read-title" }, icon("sparkle", 16), "How I read this",
        el("span", { class: "read-peek" }, `${pct}% · ${nInf} inferred${nUn ? ` · ${nUn} not used` : ""}`)),
      el("div", { class: "conf", title: "How much of your request IntentIQ could act on. Computed from what it understood, not self-reported by the model." },
        el("div", { class: "conf-row" }, el("span", {}, `${u.confidence_label ? u.confidence_label[0].toUpperCase() + u.confidence_label.slice(1) : ""} confidence`), el("b", {}, `${pct}%`)),
        el("div", { class: "meter" }, el("i", { style: `width:${pct}%` })))),
    el("h4", {}, "Category"), el("div", { class: "tok" }, el("span", { class: "chip pref stated" }, u.category_label || d.category,
      u.category_source === "inferred" ? el("span", { class: "because" }, "inferred") : null)),
    el("h4", {}, "You asked for"), el("div", { class: "tok" }, stated),
    el("h4", {}, "I inferred"), inferred.length ? el("div", { class: "tok" }, inferred) : el("p", { class: "empty-note" }, "Nothing beyond your words."),
    el("h4", {}, "Couldn't use"), unresolved.length ? el("div", { class: "tok" }, unresolved) : el("p", { class: "empty-note" }, "Nothing. Every part of your request was used."),
    u.corrected && Object.keys(u.corrected).length ? el("p", { class: "empty-note", style: "margin-top:10px" }, `Read “${Object.keys(u.corrected).join(", ")}” as “${Object.values(u.corrected).join(", ")}”.`) : null,
    el("div", { class: "read-actions" }, brandPick, el("a", { class: "chip add", href: `/assistant?q=${encodeURIComponent(state.q)}` }, icon("chat", 13), "Refine in conversation")),
    el("div", { class: "legend" }, el("span", { class: "ls" }, "Stated"), el("span", { class: "li" }, "Inferred"), el("span", { class: "lu" }, "Not used")),
    el("p", { class: "empty-note", style: "margin-top:10px;font-size:12px" }, how)].filter(Boolean));
}

function matchLine(d) {
  const m = d.match_summary;
  if (!m || !d.results.length) return "Sorted by how well each one fits your request";
  const parts = [];
  if (m.stated_requirements) parts.push(el("b", {}, `${m.stated_met} of the top ${m.shown} meet everything you asked for.`));
  else parts.push(el("b", {}, "Ranked on fit to your words."));
  if (m.inferred) parts.push(` ${m.all_met} also meet what I inferred.`);
  if (m.unresolved && m.unresolved.length) parts.push(` Not checked: ${m.unresolved.map((x) => `“${x}”`).join(", ")}.`);
  return parts;
}

function renderHead(d) {
  const sort = el("select", { class: "input", "aria-label": "Sort by", onchange: (e) => { state.sort = e.target.value; run(); } },
    [["relevance", "Best match"], ["price_asc", "Price: low to high"], ["price_desc", "Price: high to low"], ["rating", "Rating (review-adjusted)"], ["reviews", "Most reviewed"]]
      .map(([v, t]) => el("option", { value: v, selected: v === state.sort }, t)));
  const nf = Object.keys(state.filters).length;
  resultsHead.replaceChildren(
    el("div", {}, el("h1", { class: "rh-title" }, `${d.total_matches.toLocaleString()} ${d.understanding?.category_label?.toLowerCase() || d.category} ranked for you`),
      el("p", { class: "sub" }, matchLine(d))),
    el("div", { class: "rh-actions" },
      el("button", { class: "btn btn-sm filters-toggle", "aria-controls": "filters", "aria-expanded": "false", onclick: (e) => { const o = filtersBox.classList.toggle("open"); e.currentTarget.setAttribute("aria-expanded", o); } },
        icon("sliders", 15), nf ? `Filters (${nf})` : "Filters"),
      sort));
}

// ---------- filters ----------
function setFilter(k, v) { if (v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length) || v === false) delete state.filters[k]; else state.filters[k] = v; state.limit = 24; run(); }
function group(title, ...kids) { return el("fieldset", { class: "fgroup" }, el("legend", {}, title), ...kids); }
function multi(key, items, fmt = (v) => v) {
  const cur = new Set(state.filters[key] || []);
  return items.map((it) => el("label", { class: "check" }, el("input", { type: "checkbox", checked: cur.has(it.value), onchange: (e) => {
    e.target.checked ? cur.add(it.value) : cur.delete(it.value); setFilter(key, [...cur]); } }), fmt(it.value), el("span", { class: "count" }, it.count)));
}
function radios(key, items, fmt) {
  const name = `f-${key}`;
  return [el("label", { class: "check" }, el("input", { type: "radio", name, checked: state.filters[key] === undefined, onchange: () => setFilter(key, null) }), "Any"),
    ...items.map((it) => el("label", { class: "check" }, el("input", { type: "radio", name, checked: state.filters[key] === it.value, onchange: () => setFilter(key, it.value) }), fmt(it.value), el("span", { class: "count" }, it.count)))];
}
function renderFilters(d) {
  const f = d.facets || {};
  const nf = Object.keys(state.filters).length;
  const pmin = el("input", { class: "input", type: "number", min: "0", placeholder: f.price ? `${Math.floor(f.price.min)}` : "Min", value: state.filters.price_min ?? "", "aria-label": "Minimum price" });
  const pmax = el("input", { class: "input", type: "number", min: "0", placeholder: f.price ? `${Math.ceil(f.price.max)}` : "Max", value: state.filters.price_max ?? "", "aria-label": "Maximum price" });
  const applyPrice = () => { const a = parseFloat(pmin.value), b = parseFloat(pmax.value);
    if (!isNaN(a)) state.filters.price_min = a; else delete state.filters.price_min;
    if (!isNaN(b)) state.filters.price_max = b; else delete state.filters.price_max; state.limit = 24; run(); };
  const kids = [
    el("div", { class: "fhead" }, el("strong", {}, "Filters"), nf ? el("button", { class: "btn btn-sm btn-ghost", onclick: () => { state.filters = {}; run(); } }, "Clear all") : null),
    group("Price (2023)", el("form", { class: "price-filter", onsubmit: (e) => { e.preventDefault(); applyPrice(); } }, pmin, el("span", {}, "to"), pmax, el("button", { class: "btn btn-sm", type: "submit" }, "Go"))),
    group("Rating", ...radios("min_rating", f.rating || [], (v) => `${v}★ & up`)),
  ];
  if (d.category === "laptops") kids.push(
    group("Memory", ...radios("min_ram", f.ram || [], (v) => `${v} GB+`)),
    group("Storage", ...radios("min_storage", f.storage || [], (v) => (v >= 1000 ? "1 TB+" : `${v} GB+`))),
    group("Weight", ...radios("max_weight", f.weight || [], (v) => `Under ${v} lb`)),
    group("Screen", ...multi("screens", (f.screens || []).filter((x) => x.count), (v) => `${v}"`)),
    group("Graphics", el("label", { class: "check" }, el("input", { type: "checkbox", checked: !!state.filters.gpu, onchange: (e) => setFilter("gpu", e.target.checked) }), "Dedicated GPU", el("span", { class: "count" }, f.gpu ?? 0))));
  else kids.push(
    group("Type", ...multi("form", f.form || [], (v) => v.replace("-", " "))),
    group("Connection", ...multi("connection", f.connection || [], (v) => v)),
    group("Features", el("label", { class: "check" }, el("input", { type: "checkbox", checked: !!state.filters.anc, onchange: (e) => setFilter("anc", e.target.checked) }), "Noise cancelling", el("span", { class: "count" }, f.anc ?? 0))));
  kids.push(group("Brand", ...multi("brands", (f.brands || []).slice(0, 14))));
  filtersBox.replaceChildren(...kids);
}

run();
