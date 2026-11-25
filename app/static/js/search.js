import { $, $$, el, api, icon, money, productCard, spotlightCard, renderChrome, skeletonGrid, sid, toast } from "./core.js";

renderChrome("/search");
const url = new URLSearchParams(location.search);
const parseJSON = (s, d) => { try { return s ? JSON.parse(s) : d; } catch { return d; } };
const state = {
  q: url.get("q") || "", cat: url.get("cat") || "", sort: url.get("sort") || "relevance",
  filters: parseJSON(url.get("f"), {}), prefs: parseJSON(url.get("p"), { set: {}, remove: [], drop_use_cases: [], exclude_brands: [] }), limit: 24,
};
for (const k of ["set", "remove", "drop_use_cases", "exclude_brands"]) state.prefs[k] ??= k === "set" ? {} : [];
let last = null, reqId = 0;

const main = $("#main");
const qInput = el("input", { name: "q", value: state.q, "aria-label": "Search", autocomplete: "off", placeholder: "Describe what you need…" });
const catSeg = el("div", { class: "seg", role: "radiogroup", "aria-label": "Category" });
const intentBox = el("div", { class: "intent", "aria-live": "polite" });
const filtersBox = el("aside", { class: "filters", id: "filters", "aria-label": "Filters" });
const resultsHead = el("div", { class: "results-head" });
const results = el("div", { id: "results", "aria-live": "polite", "aria-busy": "false" });

main.append(el("div", { class: "wrap" },
  el("div", { class: "search-top" },
    el("form", { class: "searchbar", role: "search", onsubmit: (e) => { e.preventDefault(); const q = qInput.value.trim(); if (!q) return qInput.focus();
      state.q = q; state.prefs = { set: {}, remove: [], drop_use_cases: [], exclude_brands: [] }; state.filters = {}; state.limit = 24; run(); } },
      icon("search", 20, { style: "color:var(--muted)" }), qInput, el("button", { class: "btn btn-primary", type: "submit" }, "Search")),
    catSeg),
  intentBox,
  el("div", { class: "layout" }, filtersBox, el("section", { class: "results-col", "aria-label": "Results" }, resultsHead, results))));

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

async function run() {
  renderSeg();
  if (!state.q) { intentBox.replaceChildren(); filtersBox.replaceChildren(); resultsHead.replaceChildren();
    results.replaceChildren(el("div", { class: "state" }, el("h3", {}, "What are you looking for?"), el("p", {}, "Describe it in your own words, with a budget if you have one."))); return; }
  syncUrl();
  const id = ++reqId;
  results.setAttribute("aria-busy", "true");
  if (!last) results.replaceChildren(skeletonGrid(8)); else results.classList.add("loading");
  try {
    const d = await api("/api/search", { query: state.q, session_id: sid, category: state.cat || null, prefs: state.prefs, filters: state.filters, sort: state.sort, limit: state.limit });
    if (id !== reqId) return;
    last = d;
    render(d);
  } catch (e) {
    if (id !== reqId) return;
    results.replaceChildren(el("div", { class: "state" }, el("h3", {}, "Something went wrong"), el("p", {}, e.message),
      el("button", { class: "btn", onclick: run }, "Try again")));
  } finally { results.setAttribute("aria-busy", "false"); results.classList.remove("loading"); }
}

let d_last = {};
function render(d) {
  d_last = d;
  if (d.out_of_scope) {
    intentBox.replaceChildren(); filtersBox.replaceChildren(); resultsHead.replaceChildren();
    results.replaceChildren(el("div", { class: "state" }, el("h3", {}, "Not something IntentIQ carries yet"),
      el("p", {}, d.message),
      el("div", { class: "chips", style: "justify-content:center;margin-top:12px" }, d.categories.map((c) =>
        el("a", { class: "chip", href: `/search?cat=${c.id}&q=${encodeURIComponent(c.label)}` }, `Browse ${c.label.toLowerCase()}`)))));
    return;
  }
  if (d.needs_category) {
    intentBox.replaceChildren(); filtersBox.replaceChildren(); resultsHead.replaceChildren();
    results.replaceChildren(el("div", { class: "state" }, el("h3", {}, "Which kind of product?"),
      el("p", {}, (d.question || "I couldn't tell from your search") + " I'd rather ask than guess."),
      el("div", { class: "chips", style: "justify-content:center;margin-top:12px" }, d.categories.map((c) =>
        el("button", { class: "chip", onclick: () => { state.cat = c.id; run(); } }, c.label))),
      el("p", { style: "margin-top:16px" }, el("a", { href: `/assistant?q=${encodeURIComponent(state.q)}` }, "Or describe it to the assistant →"))));
    return;
  }
  if (state.cat === "" && d.category) { state.cat = ""; }
  renderIntent(d); renderFilters(d); renderHead(d);
  if (!d.results.length) {
    const fixes = [];
    if (Object.keys(state.filters).length) fixes.push(el("button", { class: "btn", onclick: () => { state.filters = {}; run(); } }, "Clear filters"));
    if (d.intent.max_price) fixes.push(el("button", { class: "btn", onclick: () => { state.prefs.set.max_price = Math.round(d.intent.max_price * 1.3); state.prefs.remove = state.prefs.remove.filter((x) => x !== "max_price"); run(); } },
      `Raise budget to ${money(d.intent.max_price * 1.3)}`));
    results.replaceChildren(el("div", { class: "state" }, el("h3", {}, "No products match all of that"),
      el("p", {}, "Try loosening something. Nothing here is hidden: these are all the matching products in the 2023 catalog."),
      el("div", { style: "display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:14px" }, fixes,
        el("a", { class: "btn btn-ghost", href: `/assistant?q=${encodeURIComponent(state.q)}` }, "Ask the assistant"))));
    return;
  }
  const spot = d.sort === "relevance" && d.results.length >= 3 ? spotlightCard(d.results[0], { query: state.q }) : null;
  const rest = spot ? d.results.slice(1) : d.results;
  const grid = el("div", { class: "grid" }, rest.map((p) => productCard(p, { query: state.q, rank: d.sort === "relevance" ? p.position : null })));
  const more = d.total_matches > d.results.length && state.limit < 48
    ? el("div", { style: "text-align:center;margin-top:24px" }, el("button", { class: "btn", onclick: () => { state.limit = 48; run(); } }, `Show more (${Math.min(48, d.total_matches) - d.results.length} more)`)) : null;
  results.replaceChildren(spot || "", spot ? el("h2", { class: "more-h" }, "More matches") : "", grid, more,
    el("details", { class: "stages panel" }, el("summary", {}, "How these results are ordered"),
      el("ol", {}, ["Your budget and anything you excluded are applied first, so nothing over budget is shown.",
        "Products are matched to your words by meaning, not just keywords.",
        "Products that meet your requirements (like RAM, weight or noise cancelling) move up. A spec missing from the listing never counts as met.",
        "Ratings are adjusted for how many reviews a product has, so a 5.0 from 3 reviews doesn't beat a 4.6 from 3,000.",
        "No placement is paid or sponsored."].map((t) => el("li", {}, t)))));
}

function renderIntent(d) {
  const i = d.intent;
  const parts = [];
  if (i.use_cases.length) parts.push(`for ${i.use_cases.map((u) => u.replace("_", " ")).join(" and ")}`);
  if (i.max_price) parts.push(`under ${money(i.max_price)}`);
  const u = d.understanding || {};
  const conf = u.confidence_label ? el("span", { class: `tag conf ${u.confidence_label}`, title: `Confidence ${Math.round((u.confidence || 0) * 100)}%: how much of your request IntentIQ could act on. Read by ${u.extractor === "llm" ? "the AI model" : "rules"}.` },
    `${u.confidence_label[0].toUpperCase()}${u.confidence_label.slice(1)} confidence`) : null;
  const sentence = el("p", { class: "understood" }, el("span", { class: "tag ai" }, icon("spark", 12), "Understood"), " ",
    `${u.category_label || d.category} ${parts.join(", ")}`.trim(),
    i.constraints && Object.keys(i.constraints).length ? `. Solid chips are what you asked for; dashed ones are what we inferred.` : ".", " ", conf);
  const chips = d.chips.map((c) => chipEl(c));
  for (const w of u.unresolved || []) chips.push(el("span", { class: "chip unresolved", title: "IntentIQ can't filter or score on this. It's still used as search text, but no result is checked against it." },
    icon("info", 13), `Couldn't use “${w}”`));
  if (u.corrected && Object.keys(u.corrected).length) chips.push(el("span", { class: "chip soft-note" }, `Read “${Object.keys(u.corrected).join(", ")}” as “${Object.values(u.corrected).join(", ")}”`));
  if (!i.max_price) {
    const inp = el("input", { class: "inline", type: "number", min: "1", step: "50", placeholder: "Budget", "aria-label": "Add a budget in dollars", style: "width:64px;color:var(--ink-2)" });
    inp.addEventListener("change", () => { const n = parseFloat(inp.value); if (n > 0) { state.prefs.set.max_price = n; state.prefs.remove = state.prefs.remove.filter((x) => x !== "max_price"); run(); } });
    chips.unshift(el("label", { class: "chip" }, "+ $", inp));
  }
  const brandPick = el("select", { class: "chip", "aria-label": "Exclude a brand", onchange: (e) => { if (!e.target.value) return;
    state.prefs.exclude_brands = [...new Set([...state.prefs.exclude_brands, e.target.value.toLowerCase()])]; run(); } },
    el("option", { value: "" }, "+ Exclude a brand"), (d.facets.brands || []).map((b) => el("option", { value: b.value }, b.value)));
  intentBox.replaceChildren(sentence, el("div", { class: "chips" }, chips, brandPick,
    el("a", { class: "chip", href: `/assistant?q=${encodeURIComponent(state.q)}` }, icon("chat", 13), "Refine in conversation")));
}

function chipEl(c) {
  const rm = (fn) => el("button", { class: "x", type: "button", "aria-label": `Remove ${c.label}`, onclick: () => { fn(); state.limit = 24; run(); } }, icon("close", 13));
  if (c.kind === "budget") {
    const inp = el("input", { class: "inline", type: "number", min: "1", step: "50", value: Math.round(c.value), "aria-label": "Budget in dollars" });
    inp.addEventListener("change", () => { const n = parseFloat(inp.value); if (n > 0) { state.prefs.set.max_price = n; run(); } });
    return el("span", { class: "chip pref" }, "Under $", inp, rm(() => { delete state.prefs.set.max_price; state.prefs.remove.push("max_price"); }));
  }
  if (c.kind === "use_case") return el("span", { class: "chip pref" }, c.label, rm(() => state.prefs.drop_use_cases.push(c.key)));
  const why = (k) => ((d_last.understanding || {}).requirements || []).concat((d_last.understanding || {}).needs || []).find((r) => (r.key || r.name) === k);
  const tip = (k, src) => { const r = why(k); return src === "inferred" ? `Inferred${r && r.because ? ` from “${r.because}”` : ""}. Remove it if it doesn't apply.` : "You asked for this."; };
  if (c.kind === "requirement") return el("span", { class: `chip pref ${c.source === "inferred" ? "inferred" : ""}`, title: tip(c.key, c.source) }, c.source === "inferred" ? icon("spark", 12) : null, c.label, rm(() => { delete state.prefs.set[c.key]; state.prefs.remove.push(c.key); }));
  if (c.kind === "priority") return el("span", { class: `chip pref soft ${c.source === "inferred" ? "inferred" : ""}`, title: tip(c.key, c.source) }, c.label, rm(() => state.prefs.remove.push(c.key)));
  if (c.kind === "exclude_brand") return el("span", { class: "chip pref" }, c.label, rm(() => { state.prefs.exclude_brands = state.prefs.exclude_brands.filter((b) => b !== c.key); }));
  return el("span", { class: "chip" }, c.label);
}

function matchLine(d) {
  const m = d.match_summary;
  if (!m || !d.results.length) return "Sorted by how well each one fits your request";
  const top = `the top ${m.shown}`;
  const parts = [];
  if (m.stated_requirements) parts.push(`${m.stated_met} of ${top} meet everything you asked for`);
  else parts.push(`Ranked on fit to your words; you didn't state hard requirements`);
  if (m.inferred) parts.push(`${m.all_met} also meet what we inferred`);
  if (m.unresolved && m.unresolved.length) parts.push(`not checked: ${m.unresolved.map((x) => `“${x}”`).join(", ")}`);
  return parts.join(" · ");
}

function renderHead(d) {
  const sort = el("select", { class: "input", style: "width:auto;height:36px", "aria-label": "Sort by", onchange: (e) => { state.sort = e.target.value; run(); } },
    [["relevance", "Best match"], ["price_asc", "Price: low to high"], ["price_desc", "Price: high to low"], ["rating", "Rating (review-adjusted)"], ["reviews", "Most reviewed"]]
      .map(([v, t]) => el("option", { value: v, selected: v === state.sort }, t)));
  const nf = Object.keys(state.filters).length;
  resultsHead.replaceChildren(
    el("div", {}, el("h1", { class: "rh-title" }, `${d.total_matches.toLocaleString()} ${d.category === "laptops" ? "laptops" : "headphones"} ranked for you`),
      el("p", { class: "sub" }, matchLine(d))),
    el("div", { class: "rh-actions" },
      el("button", { class: "btn btn-sm filters-toggle", "aria-controls": "filters", "aria-expanded": "false", onclick: (e) => { const o = filtersBox.classList.toggle("open"); e.currentTarget.setAttribute("aria-expanded", o); } },
        icon("sliders", 15), nf ? `Filters (${nf})` : "Filters"),
      el("label", { class: "sr-only", for: "sort" }, "Sort"), sort));
}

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
  kids.push(group("Brand", ...multi("brands", f.brands || [])));
  filtersBox.replaceChildren(...kids);
}

run();
