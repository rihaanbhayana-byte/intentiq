import { $, el, api, icon, money, renderChrome, sid, getCompare, toggleCompare, productImage, specValue, ratingLine, openProduct, feedback, stateBox } from "./core.js";

renderChrome("/compare");
const params = new URLSearchParams(location.search);
let ids = (params.get("ids") || "").split(",").filter(Boolean);
if (ids.length < 2) ids = getCompare().map((x) => x.id);
let query = params.get("q") || "";
let onlyDiff = false, data = null;
const main = $("#main");
const qInput = el("input", { value: query, placeholder: "e.g. for video editing, under $1,000", "aria-label": "What do you need it for?" });
const body = el("div", { "aria-live": "polite" });

main.append(el("div", { class: "wrap" },
  el("div", { class: "page-top" },
    el("div", {}, el("div", { class: "eyebrow" }, "Compare"), el("h1", {}, "Side by side"),
      el("p", { class: "sub" }, "Specs come from the listings. The best value in each row is highlighted; anything missing is “Not listed”, never guessed.")),
    el("form", { class: "need-form", onsubmit: (e) => { e.preventDefault(); query = qInput.value.trim(); load(); } },
      el("label", { for: "need" }, "Match against your needs"),
      el("div", { class: "ask" }, el("div", { class: "ask-in" }, icon("sparkle", 16), Object.assign(qInput, { id: "need" }),
        el("button", { class: "btn btn-sm btn-primary", type: "submit" }, "Update"))))),
  body));

function sync() {
  const p = new URLSearchParams({ ids: ids.join(",") });
  if (query) p.set("q", query);
  history.replaceState(null, "", `/compare?${p}`);
}

async function load() {
  if (ids.length < 2) {
    body.replaceChildren(el("div", { class: "glass" }, stateBox({ ic: "chart", title: "Pick at least two products",
      text: "Tick “Compare” on any product, in search or in the assistant, then come back here.",
      actions: [el("a", { class: "btn btn-primary", href: "/search" }, "Find products"), el("a", { class: "btn", href: "/assistant" }, "Ask the assistant")] })));
    return;
  }
  sync();
  body.replaceChildren(el("div", { class: "skeleton", style: "height:160px;margin-bottom:16px" }), el("div", { class: "skeleton", style: "height:520px" }));
  try { data = await api("/api/compare", { ids, query, session_id: sid }); render(); }
  catch (e) { body.replaceChildren(stateBox({ error: true, title: "Couldn't compare these", text: e.message, actions: [el("button", { class: "btn", onclick: load }, "Try again")] })); }
}

const BETTER = { price: "low", ram_gb: "high", storage_gb: "high", weight_lb: "low", battery_hours: "high", screen_in: null, rating: "high", reviews: "high", adjusted: "high" };
function bestIdx(vals, dir) {
  const nums = vals.map((v) => (typeof v === "number" ? v : null));
  const ok = nums.filter((v) => v !== null);
  if (!dir || ok.length < 2 || new Set(ok).size < 2) return new Set();
  const target = dir === "high" ? Math.max(...ok) : Math.min(...ok);
  return new Set(nums.map((v, i) => (v === target ? i : -1)).filter((i) => i >= 0));
}

function render() {
  const d = data, P = d.products, rec = d.recommendation;
  const n = P.length;
  const row = (label, cells, rawVals = null, dir = null, help = null) => {
    const best = bestIdx(rawVals || [], dir);
    const texts = cells.map((c) => (c && c.textContent !== undefined ? c.textContent : String(c ?? "")));
    const same = new Set(texts).size === 1;
    return el("tr", { class: same ? "same" : "", hidden: onlyDiff && same ? true : null },
      el("th", { scope: "row" }, label, help ? el("span", { class: "help", title: help }, " ⓘ") : null),
      cells.map((c, i) => el("td", { class: best.has(i) ? "best" : "" }, c ?? el("span", { class: "na" }, "Not listed"),
        best.has(i) ? el("span", { class: "best-tag" }, icon("check", 12), el("span", { class: "sr-only" }, "best "), "Best") : null)));
  };
  const specKeys = P[0].specs.map((s) => s.key);
  const reqKeys = [...new Set(P.flatMap((p) => (p.requirements || []).map((r) => r.key)))];
  const sym = { met: "✓ Meets", missed: "✕ Misses", unknown: "? Not listed" };
  body.replaceChildren(
    el("section", { class: "rec fade-in", "aria-label": "Recommendation" },
      el("div", { class: "rec-img" }, productImage(P.find((p) => p.id === rec.id))),
      el("div", {}, el("span", { class: "tag ai" }, icon("sparkle", 12), "Best match for your request"),
        el("h2", {}, rec.title),
        el("p", { class: "sub" }, `Based on ${rec.based_on}. ${rec.method}.`),
        el("ul", { class: "rec-list" }, rec.reasons.map((r) => el("li", {}, icon("check", 15, { style: "color:var(--good)" }), el("span", {}, r[0].toUpperCase() + r.slice(1)))),
          rec.tradeoffs.map((t) => el("li", { class: "trade" }, el("span", { class: "tri", "aria-hidden": "true" }, "⇄"), el("span", {}, "Trade-off vs the runner-up: it " + t)))))),
    el("div", { class: "cmp-tools" }, d.chips.length ? el("div", { class: "chips" }, el("span", { class: "sub", style: "margin:0" }, "Your needs:"), d.chips.map((c) => el("span", { class: "chip pref soft" }, c.label))) : el("span"),
      el("label", { class: "cmp-toggle" }, el("input", { type: "checkbox", checked: onlyDiff, onchange: (e) => { onlyDiff = e.target.checked; render(); } }), "Show only differences")),
    el("div", { class: "table-scroll glass" }, el("table", { class: "cmp" },
      el("colgroup", {}, el("col", { style: "width:180px" }), P.map(() => el("col", {}))),
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, el("span", { class: "sr-only" }, "Attribute")), P.map((p) => el("th", { scope: "col", class: p.id === rec.id ? "pick" : "" },
        el("div", { class: "head-card" },
          el("button", { class: "rm", "aria-label": `Remove ${p.title} from comparison`, onclick: () => { ids = ids.filter((x) => x !== p.id); toggleCompare(p, false); load(); } }, icon("close", 14)),
          el("button", { class: "head-img", onclick: () => openProduct(p.id, query), "aria-label": `Details for ${p.title}` }, productImage(p)),
          el("div", { class: "brand" }, p.brand), el("div", { class: "name" }, p.title),
          el("div", { class: "price" }, money(p.price), el("small", {}, "2023")),
          p.id === rec.id ? el("span", { class: "tag ai", title: "Scores highest against your requirements. Reasons are listed above." }, "Best match") : el("span", { class: "tag" }, `#${p.rank_in_set} of ${n}`),
          el("a", { class: "btn btn-sm", href: p.url, target: "_blank", rel: "noopener noreferrer", onclick: () => feedback("click", p, null, query) }, "View listing", icon("ext", 13))))))),
      el("tbody", {},
        el("tr", { class: "group" }, el("th", { colspan: n + 1 }, "Overview")),
        row("2023 price", P.map((p) => money(p.price)), P.map((p) => p.price), "low"),
        row("Rating", P.map((p) => ratingLine(p)), P.map((p) => p.adjusted_rating), "high", "Best mark uses the review-adjusted rating, so 4.9 from 7 buyers doesn't beat 4.6 from 5,000."),
        row("Reviews", P.map((p) => p.reviews.toLocaleString()), P.map((p) => p.reviews), "high"),
        el("tr", { class: "group" }, el("th", { colspan: n + 1 }, "Specifications")),
        specKeys.map((k) => { const lab = P[0].specs.find((s) => s.key === k).label;
          const raw = P.map((p) => p.specs.find((s) => s.key === k)?.value ?? null);
          return row(lab, P.map((p) => specValue(p.specs.find((s) => s.key === k))), raw, BETTER[k] ?? null); }),
        reqKeys.length ? el("tr", { class: "group" }, el("th", { colspan: n + 1 }, "Your requirements")) : null,
        reqKeys.map((k) => { const lab = P.map((p) => (p.requirements || []).find((r) => r.key === k)).find(Boolean).label;
          return row(lab, P.map((p) => { const r = (p.requirements || []).find((x) => x.key === k); return r ? el("span", { class: `req ${r.status}`, title: r.detail }, sym[r.status]) : "—"; })); }),
        el("tr", { class: "group" }, el("th", { colspan: n + 1 }, "Strengths and weaknesses")),
        el("tr", {}, el("th", { scope: "row" }, "Strengths"), P.map((p) => el("td", {}, p.strengths.length ? el("ul", { class: "sw good" }, p.strengths.map((s) => el("li", {}, s))) : el("span", { class: "na" }, "None stand out in this set")))),
        el("tr", {}, el("th", { scope: "row" }, "Weaknesses"), P.map((p) => el("td", {}, p.weaknesses.length ? el("ul", { class: "sw bad" }, p.weaknesses.map((s) => el("li", {}, s))) : el("span", { class: "na" }, "None found in the data"))))))),
    el("p", { class: "specline", style: "margin-top:12px" }, "Strengths and weaknesses are computed from the listed specs and ratings of these products only. “Best” marks the best listed value in each row."));
}

load();
