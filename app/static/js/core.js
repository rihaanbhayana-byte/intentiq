// IntentIQ shared UI: DOM helper, API, nav/footer, product cards, product drawer, compare tray.
// Every element is built with textContent, so product text can never inject HTML.
export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];

export function el(tag, attrs = {}, ...kids) {
  const n = document.createElementNS(tag === "svg" || attrs.__svg ? "http://www.w3.org/2000/svg" : "http://www.w3.org/1999/xhtml", tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "__svg" || v === undefined || v === null || v === false) continue;
    if (k === "class") n.setAttribute("class", v);
    else if (k === "html") n.innerHTML = v; // only used with our own static SVG strings
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(n.dataset, v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) n.append(k.nodeType ? k : document.createTextNode(String(k)));
  return n;
}

const ICON = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 19h20"/>',
  headphones: '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
  memory: '<rect x="3" y="7" width="18" height="10" rx="1.5"/><path d="M7 11v2M11 11v2M15 11v2M6 17v3M18 17v3"/>',
  storage: '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
  screen: '<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M8 20h8M12 16v4"/>',
  weight: '<path d="M6 8h12l2 12H4z"/><circle cx="12" cy="5" r="2"/>',
  gpu: '<rect x="2" y="7" width="20" height="10" rx="1.5"/><circle cx="9" cy="12" r="2.5"/><circle cx="16" cy="12" r="2.5"/>',
  battery: '<rect x="2" y="8" width="17" height="8" rx="1.5"/><path d="M22 11v2M5 11v2M8 11v2M11 11v2"/>',
  os: '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/><rect x="3" y="13" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/>',
  wave: '<path d="M2 12h2M6 8v8M10 5v14M14 8v8M18 10v4M22 12h0"/>',
  link: '<path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
  palette: '<circle cx="12" cy="12" r="9"/><circle cx="8" cy="10" r="1.2"/><circle cx="12" cy="7.5" r="1.2"/><circle cx="16" cy="10" r="1.2"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>',
  feather: '<path d="M20 4c-6 0-12 4-13 13l-3 3M7 17h7M10 13h6"/>',
  heart: '<path d="M12 20s-7-4.4-9-9a4.8 4.8 0 0 1 9-3 4.8 4.8 0 0 1 9 3c-2 4.6-9 9-9 9z"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
};
export function icon(name, size = 18, extra = {}) {
  return el("svg", { __svg: true, width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
    "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", html: ICON[name], ...extra });
}

// ---------- session + API ----------
export const sid = (() => {
  try { let s = localStorage.getItem("iq_sid"); if (!s) { s = crypto.randomUUID(); localStorage.setItem("iq_sid", s); } return s; }
  catch { return crypto.randomUUID(); }
})();
export async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let r;
  try { r = await fetch(path, opt); } catch { throw new Error("Can't reach the IntentIQ server. Is it running?"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `Request failed (${r.status})`);
  return data;
}
export function feedback(event, p, position = null, query = "") {
  api("/feedback", { session_id: sid, event, product_id: p.id, query: (query || "").slice(0, 300), category: p.category || "", position }).catch(() => {});
}

// ---------- formatting ----------
export const money = (v) => (v === null || v === undefined ? "—" : `$${Math.round(v).toLocaleString()}`);
export function stars(r) {
  if (r === null || r === undefined) return el("span", { class: "na" }, "No rating");
  return el("span", { class: "stars", "aria-hidden": "true" }, el("span", { class: "stars-bg" }, "★★★★★"),
    el("span", { class: "stars-fg", style: `width:${Math.max(0, Math.min(100, (r / 5) * 100))}%` }, "★★★★★"));
}
export function ratingLine(p) {
  return el("span", { class: "rating" }, stars(p.rating), el("span", {}, p.rating !== null ? p.rating.toFixed(1) : ""),
    el("span", { class: "sr-only" }, `${p.rating} out of 5 stars from`), el("span", { style: "color:var(--muted)" }, `(${p.reviews.toLocaleString()})`));
}
export function specValue(s) {
  if (s.value === null || s.value === undefined || s.value === "") return null;
  if (typeof s.value === "number") return `${Number.isInteger(s.value) ? s.value : s.value.toFixed(1)}${s.unit ? " " + s.unit : ""}`;
  return String(s.value);
}
export function specLine(p) {
  const want = p.category === "laptops" ? ["processor", "ram_gb", "storage_gb", "screen_in"] : ["form_factor", "connection", "has_anc"];
  return want.map((k) => p.specs.find((s) => s.key === k)).filter(Boolean)
    .map((s) => (s.key === "has_anc" ? (s.value === "Yes" ? "Noise cancelling" : null) : specValue(s))).filter(Boolean).join(" · ");
}
export function placeholder(cat) { return icon(cat === "headphones" ? "headphones" : "laptop", 64, { class: "ph" }); }
export function productImage(p, alt = "") {
  if (!p.image) return placeholder(p.category);
  const img = el("img", { src: p.image, alt, loading: "lazy", referrerpolicy: "no-referrer" });
  img.addEventListener("error", () => img.replaceWith(placeholder(p.category)));
  return img;
}

export function toast(msg) {
  let t = $("#toast");
  if (!t) { t = el("div", { id: "toast", class: "toast", role: "status", "aria-live": "polite" }); document.body.append(t); }
  t.textContent = msg; t.classList.add("show");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 2600);
}

// ---------- nav + footer ----------
export function renderChrome(active) {
  const links = [["/", "Discover"], ["/search", "Search"], ["/assistant", "Assistant"], ["/compare", "Compare"], ["/saved", "Saved"]];
  const form = el("form", { class: "nav-search", role: "search", onsubmit: (e) => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) location.href = `/search?q=${encodeURIComponent(q)}`; } },
    icon("search", 16, { style: "color:var(--muted)" }), el("input", { name: "q", "aria-label": "Search products", placeholder: "Describe what you need…", autocomplete: "off" }));
  const mobile = el("nav", { class: "mobile-menu", id: "mobile-menu", "aria-label": "Mobile" }, links.map(([h, t]) => el("a", { href: h }, t)));
  const menuBtn = el("button", { class: "btn btn-ghost btn-icon menu-btn", "aria-label": "Menu", "aria-expanded": "false", "aria-controls": "mobile-menu",
    onclick: (e) => { const open = mobile.classList.toggle("open"); e.currentTarget.setAttribute("aria-expanded", open); } }, icon("menu"));
  const header = el("header", { class: "nav" },
    el("div", { class: "wrap" },
      el("a", { class: "logo", href: "/", "aria-label": "IntentIQ home" },
        el("span", { class: "logo-mark" }, icon("spark", 17, { stroke: "#fff" })), "IntentIQ"),
      el("nav", { class: "nav-links", "aria-label": "Main" }, links.map(([h, t]) => el("a", { href: h, "aria-current": h === active ? "page" : null }, t,
        h === "/saved" ? el("span", { class: "nav-count", id: "saved-count", hidden: !getSaved().length || null }, String(getSaved().length)) : null))),
      el("div", { class: "nav-right" }, active !== "/" && active !== "/search" ? form : null,
        el("a", { class: "btn btn-sm btn-primary", href: "/assistant" }, icon("chat", 15), "Ask the assistant"), menuBtn)),
    mobile);
  document.body.prepend(el("a", { class: "skip", href: "#main" }, "Skip to content"), header);
  document.body.append(el("footer", { class: "footer" }, el("div", { class: "wrap" },
    el("p", {}, el("strong", { style: "color:var(--ink)" }, "About the data. "),
      "Products, prices and ratings come from the public Amazon Reviews 2023 dataset (McAuley Lab). Prices are historical 2023 listings, not current prices. ",
      "IntentIQ is a portfolio project, not a store, and isn't affiliated with Amazon."),
    el("p", {}, "Results are ranked by how well each product matches what you asked for, then by review quality. Nothing is sponsored."))));
  if (!location.pathname.startsWith("/admin")) mountTray();
}

// ---------- saved products (this browser only) ----------
const SKEY = "iq_saved";
export function getSaved() { try { return JSON.parse(localStorage.getItem(SKEY) || "[]"); } catch { return []; } }
export function isSaved(id) { return getSaved().some((x) => x.id === id); }
export function toggleSaved(p, query = "") {
  let list = getSaved();
  const on = !list.some((x) => x.id === p.id);
  list = on ? [{ id: p.id, category: p.category, saved_at: Date.now() }, ...list].slice(0, 48) : list.filter((x) => x.id !== p.id);
  try { localStorage.setItem(SKEY, JSON.stringify(list)); } catch { toast("Your browser blocked saving."); return isSaved(p.id); }
  feedback(on ? "save" : "unsave", p, null, query);
  const c = $("#saved-count"); if (c) { c.textContent = String(list.length); c.hidden = !list.length; }
  for (const b of $$(`button[data-save="${CSS.escape(p.id)}"]`)) setHeart(b, on);
  document.dispatchEvent(new CustomEvent("saved:change"));
  toast(on ? "Saved. Find it under Saved." : "Removed from Saved.");
  return on;
}
function setHeart(b, on) { b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); b.setAttribute("aria-label", `${on ? "Remove from" : "Save"} ${b.dataset.title}`); }
export function saveButton(p, query = "", cls = "save") {
  const b = el("button", { class: cls, type: "button", dataset: { save: p.id, title: p.title.slice(0, 80) }, title: "Save for later",
    onclick: (e) => { e.stopPropagation(); toggleSaved(p, query); } }, icon("heart", 17));
  setHeart(b, isSaved(p.id));
  return b;
}

// ---------- compare tray (shared across pages) ----------
const KEY = "iq_compare";
export function getCompare() { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch { return []; } }
function saveCompare(list) { try { localStorage.setItem(KEY, JSON.stringify(list)); } catch {} renderTray(); document.dispatchEvent(new CustomEvent("compare:change")); }
export function inCompare(id) { return getCompare().some((x) => x.id === id); }
export function toggleCompare(p, on, query = "") {
  let list = getCompare();
  if (on) {
    if (list.length && list[0].category !== p.category) { toast("Compare products from one category at a time."); return false; }
    if (list.length >= 4) { toast("You can compare up to 4 products."); return false; }
    if (!list.some((x) => x.id === p.id)) list.push({ id: p.id, category: p.category, title: p.title, brand: p.brand, image: p.image });
    feedback("compare", p, null, query);
  } else list = list.filter((x) => x.id !== p.id);
  if (query) try { localStorage.setItem("iq_compare_q", query); } catch {}
  saveCompare(list);
  return true;
}
export function clearCompare() { saveCompare([]); }
document.addEventListener("compare:change", () => { for (const cb of $$("input[data-cmp]")) cb.checked = inCompare(cb.dataset.cmp); });
function mountTray() {
  document.body.append(el("div", { class: "tray", id: "tray", role: "region", "aria-label": "Compare tray" }));
  renderTray();
}
function renderTray() {
  const t = $("#tray"); if (!t) return;
  const list = getCompare();
  t.replaceChildren(
    el("div", { class: "thumbs" }, list.map((x) => el("div", { class: "thumb", title: x.title }, x.image ? el("img", { src: x.image, alt: "", referrerpolicy: "no-referrer" }) : placeholder(x.category)))),
    el("span", { style: "font-size:14px;font-weight:600" }, `${list.length} selected`),
    el("button", { class: "btn btn-sm btn-ghost", onclick: clearCompare }, "Clear"),
    el("a", { class: "btn btn-sm btn-accent", href: compareUrl(), "aria-disabled": list.length < 2 ? "true" : null,
      onclick: (e) => { if (list.length < 2) { e.preventDefault(); toast("Pick at least 2 products."); } } }, "Compare"));
  t.classList.toggle("show", list.length > 0 && location.pathname !== "/compare");
}
export function compareUrl(ids) {
  const list = ids || getCompare().map((x) => x.id);
  let q = ""; try { q = localStorage.getItem("iq_compare_q") || ""; } catch {}
  return `/compare?ids=${list.map(encodeURIComponent).join(",")}${q ? "&q=" + encodeURIComponent(q) : ""}`;
}


// ---------- product card ----------
export function reqBadges(reqs) {
  if (!reqs || !reqs.length) return null;
  const sym = { met: "✓", missed: "✕", unknown: "?" };
  const words = { met: "meets", missed: "misses", unknown: "doesn't list" };
  return el("div", { class: "reqs", "aria-label": "Your requirements" }, reqs.map((r) =>
    el("span", { class: `req ${r.status} ${r.source === "inferred" ? "inferred" : ""}`, title: `${r.label}: ${r.detail}${r.source === "inferred" ? " (inferred from your request, not stated)" : ""}` }, el("span", { "aria-hidden": "true" }, sym[r.status]),
      el("span", { class: "sr-only" }, words[r.status] + " "), r.label)));
}
export const COMP_LABEL = { relevance: "Search match", spec_fit: "Requirements", priority_fit: "Preferences", quality: "Rating quality", popularity: "Popularity" };
export function breakdown(p) {
  const b = p.breakdown; if (!b) return null;
  return el("details", { class: "breakdown" }, el("summary", {}, "Why it ranks here"),
    el("div", { class: "rows" }, Object.keys(COMP_LABEL).map((k) => {
      const v = b[k]; const w = b.weights ? b.weights[k] : null;
      return el("div", { class: "score-bar", title: v === null ? "Not used for this query" : `${COMP_LABEL[k]}: ${Math.round(v * 100)} / 100, weight ${Math.round((w || 0) * 100)}%` },
        el("span", {}, COMP_LABEL[k]), el("span", { class: "track" }, el("span", { class: "fill", style: `width:${v === null || !w ? 0 : Math.round(v * 100)}%` })),
        el("span", { style: "text-align:right;font-variant-numeric:tabular-nums" }, v === null ? "—" : !w ? "off" : Math.round(v * 100)));
    }), b.exact_model ? el("div", { class: "specline" }, "+ boost: matches the model you named") : null,
    el("div", { class: "specline" }, `Weighting: ${Object.entries(b.weights || {}).filter(([, w]) => w).map(([k, w]) => `${COMP_LABEL[k]} ${Math.round(w * 100)}%`).join(", ")}`)));
}
const specOf = (p, k) => p.specs.find((s) => s.key === k)?.value ?? null;
// Badges are computed from listed data only.
export function badges(p) {
  const out = [];
  if (p.adjusted_rating >= 4.5 && p.reviews >= 200) out.push(["star", "Top rated"]);
  const w = specOf(p, "weight_lb"), bat = specOf(p, "battery_hours");
  if (p.category === "laptops" && typeof w === "number" && w <= 3.2) out.push(["feather", "Lightweight"]);
  if (typeof bat === "number" && bat >= (p.category === "laptops" ? 12 : 30)) out.push(["battery", `${bat} hr battery`]);
  if (p.category === "headphones" && specOf(p, "has_anc") === "Yes") out.push(["wave", "Noise cancelling"]);
  if (p.category === "laptops" && /rtx|gtx|geforce|radeon rx/i.test(String(specOf(p, "gpu") || ""))) out.push(["gpu", "Dedicated GPU"]);
  return out.slice(0, 2);
}
function badgeRow(p) {
  const b = badges(p);
  return b.length ? el("div", { class: "badges" }, b.map(([ic, t]) => el("span", { class: "badge" }, icon(ic, 12), t))) : null;
}
function compareBox(p, query) {
  const cb = el("input", { type: "checkbox", "aria-label": `Compare ${p.title}` });
  cb.checked = inCompare(p.id); cb.dataset.cmp = p.id;
  cb.addEventListener("change", () => { if (!toggleCompare(p, cb.checked, query)) cb.checked = !cb.checked; });
  return cb;
}
export function productCard(p, opt = {}) {
  const { query = "", rank = null, why = true, reqs = true, detail = true, compact = false } = opt;
  const open = () => openProduct(p.id, query, p);
  const link = el("a", { class: "btn btn-sm btn-ghost", href: p.url, target: "_blank", rel: "noopener noreferrer", onclick: () => feedback("click", p, p.position, query) }, "Listing", icon("ext", 14));
  const whyList = why && p.why && p.why.length ? el("div", { class: "why" }, el("strong", {}, "Why it's here"),
    el("ul", {}, p.why.slice(0, compact ? 2 : 4).map((w) => el("li", {}, w)))) : null;
  return el("article", { class: "card fade-in", "data-id": p.id },
    el("div", { class: "media", onclick: open, role: "presentation" }, productImage(p),
      rank ? el("span", { class: "rankpill" }, `#${rank}`) : null, badgeRow(p),
      el("button", { class: "quick", type: "button", onclick: (e) => { e.stopPropagation(); open(); }, "aria-label": `Quick view: ${p.title}` }, icon("eye", 15), "Quick view"),
      saveButton(p, query)),
    el("div", { class: "body" },
      el("div", { class: "brand" }, p.brand || "Unknown brand"),
      el("button", { class: "title", onclick: open, "aria-label": `${p.title}, view details` }, p.title),
      el("div", { class: "price-row" }, el("div", { class: "price" }, money(p.price), el("small", {}, "2023 price")), ratingLine(p)),
      el("div", { class: "specline" }, specLine(p)),
      reqs ? reqBadges(p.requirements) : null,
      whyList,
      detail && !compact ? breakdown(p) : null,
      el("div", { class: "actions" }, el("label", { class: "cmp-toggle" }, compareBox(p, query), "Compare"), el("span", { style: "flex:1" }), link)));
}
// Wide "top pick" card for the first search result.
export function spotlightCard(p, opt = {}) {
  const { query = "" } = opt;
  const open = () => openProduct(p.id, query, p);
  const stated = (p.requirements || []).filter((r) => r.source !== "inferred");
  const met = stated.filter((r) => r.status === "met").length, total = stated.length;
  return el("article", { class: "spotlight fade-in", "data-id": p.id },
    el("div", { class: "spot-media media", onclick: open, role: "presentation" }, productImage(p), badgeRow(p)),
    el("div", { class: "spot-body" },
      el("div", { class: "spot-eyebrow" }, icon("spark", 14), "Top pick for you", total ? el("span", { class: "spot-fit" }, `${met}/${total} of your requirements met`) : null),
      el("div", { class: "brand" }, p.brand || ""),
      el("h2", { class: "spot-title" }, el("button", { class: "title", onclick: open }, p.title)),
      el("div", { class: "price-row" }, el("div", { class: "price big" }, money(p.price), el("small", {}, "2023 price")), ratingLine(p)),
      el("div", { class: "specline" }, specLine(p)),
      reqBadges(p.requirements),
      p.why && p.why.length ? el("ul", { class: "spot-why" }, p.why.slice(0, 5).map((w) => el("li", {}, icon("check", 14), el("span", {}, w)))) : null,
      el("div", { class: "spot-actions" }, el("button", { class: "btn btn-primary", onclick: open }, icon("eye", 15), "Quick view"),
        el("a", { class: "btn", href: p.url, target: "_blank", rel: "noopener noreferrer", onclick: () => feedback("click", p, p.position, query) }, "View listing", icon("ext", 14)),
        el("label", { class: "btn btn-ghost" }, compareBox(p, query), "Compare"), saveButton(p, query, "btn btn-ghost btn-icon save-inline")),
      breakdown(p)));
}
export function skeletonGrid(n = 8) { return el("div", { class: "grid" }, Array.from({ length: n }, () => el("div", { class: "skeleton sk-card" }))); }

// ---------- product quick view ----------
const SPEC_ICON = { processor: "cpu", cpu_tier: "cpu", ram_gb: "memory", storage_gb: "storage", screen_in: "screen", weight_lb: "weight", gpu: "gpu",
  os: "os", battery_hours: "battery", form_factor: "headphones", connection: "link", has_anc: "wave", color: "palette" };
// Listing bullets often look like "【Display】 15.6in ..." or "DISPLAY: ...". Split into a heading and text; never add words.
function parseFeature(f) {
  const t = String(f).replace(/\s+/g, " ").trim();
  let m = t.match(/^[【\[]\s*([^】\]]{2,60})\s*[】\]]\s*[-:–—]?\s*(.*)$/);
  if (m) return { head: m[1].trim(), text: m[2].trim() };
  m = t.match(/^([A-Z][A-Za-z0-9&/+\- ]{2,40}?)\s*[:：–—-]\s+(.*)$/);
  if (m && m[1].split(" ").length <= 6) return { head: m[1].trim(), text: m[2].trim() };
  return { head: null, text: t };
}
function titleCase(s) { return s === s.toUpperCase() ? s.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase()) : s; }
function highlight(f) {
  const { head, text } = parseFeature(f);
  const long = text.length > 170;
  const body = el("p", {}, long ? text.slice(0, 160).replace(/\s+\S*$/, "") + "…" : text);
  const more = long ? el("button", { class: "more", type: "button", onclick: (e) => { body.textContent = text; e.currentTarget.remove(); } }, "Read more") : null;
  return el("li", { class: "hl" }, head ? el("h4", {}, titleCase(head)) : null, body, more);
}
let drawer;
export async function openProduct(id, query = "") {
  if (!drawer) {
    drawer = el("dialog", { class: "drawer", "aria-label": "Product quick view" }); document.body.append(drawer);
    drawer.addEventListener("click", (e) => { if (e.target === drawer) drawer.close(); });
  }
  const body = el("div", { class: "drawer-body" }, el("div", { class: "skeleton", style: "height:340px;border-radius:18px" }), el("div", { class: "skeleton", style: "height:140px" }));
  const close = el("button", { class: "btn btn-sm btn-ghost btn-icon", "aria-label": "Close", onclick: () => drawer.close() }, icon("close"));
  drawer.replaceChildren(el("div", { class: "drawer-head" }, el("span", { class: "eyebrow" }, "Quick view"), close), body);
  if (!drawer.open) drawer.showModal();
  close.focus();
  try {
    const d = await api(`/api/product/${encodeURIComponent(id)}${query ? "?q=" + encodeURIComponent(query) : ""}`);
    const p = d.product;
    const listed = p.specs.filter((s) => specValue(s) !== null);
    const missing = p.specs.filter((s) => specValue(s) === null).map((s) => s.label.replace(" (listed)", ""));
    const cb = compareBox(p, query);
    const buy = el("div", { class: "buybar" },
      el("div", {}, el("div", { class: "price big" }, money(p.price)), el("div", { class: "specline" }, "2023 listed price · not a current offer")),
      el("label", { class: "btn" }, cb, "Compare"), saveButton(p, query, "btn btn-icon save-inline"),
      el("a", { class: "btn btn-primary", href: p.url, target: "_blank", rel: "noopener noreferrer", onclick: () => feedback("click", p, null, query) }, "View on Amazon", icon("ext", 15)));
    body.replaceChildren(
      el("div", { class: "hero" }, productImage(p, p.title), badgeRow(p)),
      el("div", { class: "qv-head" },
        el("div", { class: "brand" }, p.brand || ""),
        el("h2", {}, p.title),
        el("div", { class: "qv-rating" },
          el("span", { class: "qv-score" }, p.rating !== null ? p.rating.toFixed(1) : "—"),
          el("div", {}, stars(p.rating), el("div", { class: "specline" }, `${p.reviews.toLocaleString()} ratings · review-adjusted ${p.adjusted_rating.toFixed(2)}`)))),
      p.requirements && p.requirements.length ? el("section", { class: "qv-sec" }, el("h3", {}, "Against your request"), reqBadges(p.requirements)) : null,
      el("section", { class: "qv-sec" }, el("h3", {}, "Key specs"),
        el("div", { class: "spec-tiles" }, listed.map((s) => el("div", { class: "spec-tile" }, el("span", { class: "spec-ic" }, icon(SPEC_ICON[s.key] || "info", 18)),
          el("div", {}, el("div", { class: "spec-label" }, s.label.replace(" (listed)", "")), el("div", { class: "spec-val" }, specValue(s)))))),
        missing.length ? el("p", { class: "specline", style: "margin-top:10px" }, `Not in the listing: ${missing.join(", ")}. IntentIQ doesn't guess these.`) : null),
      p.features && p.features.length ? el("section", { class: "qv-sec" }, el("h3", {}, "Highlights from the listing"), el("ul", { class: "hl-list" }, p.features.slice(0, 6).map(highlight))) : null,
      d.similar.length ? el("section", { class: "qv-sec" }, el("h3", {}, "Similar products"),
        el("div", { class: "sim-row" }, d.similar.slice(0, 4).map((s) => el("button", { class: "sim", type: "button", onclick: () => openProduct(s.id, query) },
          el("div", { class: "stage sim-img" }, productImage(s)), el("div", { class: "sim-t" }, s.title), el("div", { class: "sim-p" }, money(s.price), el("span", {}, ` · ★ ${s.rating ?? "—"}`)))))) : null,
      el("a", { class: "btn btn-ghost", style: "justify-self:start", href: `/assistant?q=${encodeURIComponent((query ? query + ". " : "") + "Tell me about options like the " + (p.brand || "") + " " + p.title.split(",")[0])}` }, icon("chat", 15), "Ask the assistant about this"),
      buy);
  } catch (e) { body.replaceChildren(el("div", { class: "state" }, el("h3", {}, "Couldn't load this product"), el("p", {}, e.message))); }
}
