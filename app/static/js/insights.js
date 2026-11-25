import { $, el, api, icon, money, renderChrome, COMP_LABEL } from "./core.js";

renderChrome("/insights");
const main = $("#main");
const ORDER = ["bm25", "vector", "raw", "A", "B"];
const SHORT = { bm25: "Keyword", vector: "Semantic", raw: "Hybrid", A: "Hybrid + ranker A", B: "Hybrid + ranker B" };
const METRICS = [["ndcg10", "NDCG@10"], ["p10", "Precision@10"], ["recall10", "Recall@10"], ["mrr", "MRR"], ["req_sat10", "Requirements met (top 10)"]];
let S = null, source = null;
const fmt = (v, pct = false) => (v === null || v === undefined ? "—" : pct ? `${Math.round(v * 100)}%` : v.toFixed(3));

main.append(el("div", { class: "wrap" },
  el("header", { class: "ins-head" },
    el("div", {}, el("div", { class: "eyebrow" }, "Search intelligence"), el("h1", {}, "How well does IntentIQ rank?"),
      el("p", { class: "sub" }, "Every number here comes from your evaluation runs, the live event log, or a query you trace below. Nothing is estimated.")),
    el("div", { id: "src" })),
  el("div", { id: "body" }, el("div", { class: "skeleton", style: "height:140px;margin-bottom:16px" }), el("div", { class: "skeleton", style: "height:420px" }))));

function card(title, sub, ...kids) { return el("section", { class: "panel ins-card" }, el("div", { class: "ins-card-head" }, el("h2", {}, title), sub ? el("p", { class: "sub" }, sub) : null), ...kids); }
function tile(label, value, note, good) { return el("div", { class: "tile" }, el("div", { class: "tile-label" }, label), el("div", { class: "tile-value" }, value), note ? el("div", { class: `tile-note ${good === true ? "up" : good === false ? "down" : ""}` }, note) : null); }

// One-hue bar list: identity comes from the row label, never from color.
function barList(rows, { max = 1, pct = false, unit = "", best = "high" } = {}) {
  const vals = rows.map((r) => r.value).filter((v) => v !== null && v !== undefined);
  const top = vals.length ? (best === "high" ? Math.max(...vals) : Math.min(...vals)) : null;
  return el("div", { class: "bars", role: "list" }, rows.map((r) => {
    const w = r.value === null || r.value === undefined ? 0 : Math.max(1.5, (r.value / max) * 100);
    const txt = r.value === null || r.value === undefined ? "—" : pct ? `${Math.round(r.value * 100)}%` : unit ? `${r.value}${unit}` : r.value.toFixed(3);
    return el("div", { class: `bar-row ${r.value === top ? "top" : ""}`, role: "listitem", tabindex: "0", title: `${r.label}: ${txt}${r.note ? " · " + r.note : ""}` },
      el("span", { class: "bar-label" }, r.label), el("span", { class: "bar-track" }, el("span", { class: "bar-fill", style: `width:${Math.min(100, w)}%` })),
      el("span", { class: "bar-val" }, txt));
  }));
}

function render() {
  const body = $("#body");
  const off = S.offline[source];
  const sources = Object.keys(S.offline);
  $("#src").replaceChildren(sources.length ? el("div", { class: "seg", role: "radiogroup", "aria-label": "Relevance labels" },
    sources.map((s) => el("button", { role: "radio", "aria-checked": String(s === source), class: s === source ? "on" : "", onclick: () => { source = s; render(); } },
      s === "llm" ? "LLM-judge labels" : s === "criteria" ? "Rule-based labels" : "Hand labels"))) : null);
  const parts = [];
  if (S.missing.length) parts.push(el("div", { class: "notice missing", role: "note" }, icon("info", 16), el("div", {},
    el("strong", {}, "Not measured yet. "), "Run these in your project folder, then reload:",
    el("ul", {}, S.missing.map((m) => el("li", {}, m.what, ": ", el("code", {}, m.command)))))));
  if (off) {
    const o = off.overall, base = o.raw, best = o.B.ndcg10 >= o.A.ndcg10 ? "B" : "A", b = o[best];
    const lift = base.ndcg10 ? ((b.ndcg10 - base.ndcg10) / base.ndcg10) * 100 : null;
    parts.push(el("div", { class: "tiles" },
      tile(`NDCG@10, ${SHORT[best].replace("Hybrid", "hybrid")}`, fmt(b.ndcg10), lift !== null ? `+${lift.toFixed(0)}% vs hybrid retrieval alone (${fmt(base.ndcg10)})` : null, true),
      tile("Precision@10", fmt(b.p10, true), `retrieval alone: ${fmt(base.p10, true)}`, b.p10 >= base.p10),
      tile("Top 10 meeting every requirement", fmt(b.req_sat10, true), `retrieval alone: ${fmt(base.req_sat10, true)}`, b.req_sat10 >= base.req_sat10),
      tile("Median ranked-search latency", `${b.latency_p50} ms`, `p95 ${b.latency_p95} ms, offline run`),
      S.judge && S.judge.exact ? tile("LLM judge vs human", `${Math.round((S.judge.exact[0] / S.judge.exact[1]) * 100)}%`, `exact agreement on ${S.judge.exact[1]} items; ${S.judge.within_one[0]}/${S.judge.within_one[1]} within one grade`) : null));
    parts.push(el("p", { class: "run-note" }, `${off.n_scored} of ${off.n_queries} golden queries scored, top ${off.k}, labels: ${source === "llm" ? "LLM judge (spot-checked by hand)" : source === "criteria" ? "rule-based criteria from golden.yaml" : "hand labels"} · run ${off.run_at.replace("T", " ")}`,
      off.unanswerable.length ? ` · no relevant product in catalog: ${off.unanswerable.join(", ")}` : ""));
    parts.push(card("Keyword vs semantic vs hybrid vs ranked", "Same 30 queries for every system. Retrieval systems return their own top 10; rankers re-order the hybrid top 100.",
      el("div", { class: "metric-grid" }, METRICS.map(([k, label]) => el("div", {}, el("h3", { title: off.definitions[k] || "" }, label, el("span", { class: "help" }, " ⓘ")),
        el("p", { class: "def" }, off.definitions[k] || ""),
        barList(ORDER.map((n) => ({ label: SHORT[n], value: o[n][k] })), { max: 1, pct: k === "req_sat10" || k === "p10" || k === "recall10" })))),
      tableToggle(["System", ...METRICS.map((m) => m[1]), "p50 ms", "p95 ms"], ORDER.map((n) => [off.system_names[n], ...METRICS.map(([k]) => fmt(o[n][k], ["req_sat10", "p10", "recall10"].includes(k))), o[n].latency_p50, o[n].latency_p95]))));
    parts.push(el("div", { class: "two" },
      card("Latency per system", "Offline run on your machine, per query. Ranking adds the scoring step on top of hybrid retrieval.",
        el("h3", { class: "mini" }, "Median (p50)"), barList(ORDER.map((n) => ({ label: SHORT[n], value: o[n].latency_p50 })), { max: Math.max(...ORDER.map((n) => o[n].latency_p95 || 0)) || 1, unit: " ms", best: "low" }),
        el("h3", { class: "mini" }, "Slow tail (p95)"), barList(ORDER.map((n) => ({ label: SHORT[n], value: o[n].latency_p95 })), { max: Math.max(...ORDER.map((n) => o[n].latency_p95 || 0)) || 1, unit: " ms", best: "low" })),
      card("Head to head", "Per-query NDCG@10: how often the first system beats the second.",
        el("div", { class: "h2h" }, Object.entries(off.head_to_head).map(([k, v]) => { const [x, y] = k.split("_vs_"); const t = v.wins + v.ties + v.losses || 1;
          return el("div", { class: "h2h-row" }, el("div", { class: "h2h-label" }, `${SHORT[x]} vs ${SHORT[y]}`),
            el("div", { class: "stack", role: "img", "aria-label": `${v.wins} wins, ${v.ties} ties, ${v.losses} losses` },
              el("span", { class: "seg-w", style: `width:${(v.wins / t) * 100}%`, title: `${v.wins} wins` }), el("span", { class: "seg-t", style: `width:${(v.ties / t) * 100}%`, title: `${v.ties} ties` }),
              el("span", { class: "seg-l", style: `width:${(v.losses / t) * 100}%`, title: `${v.losses} losses` })),
            el("div", { class: "h2h-nums" }, `${v.wins} W · ${v.ties} T · ${v.losses} L`)); })),
        el("div", { class: "legend" }, el("span", {}, el("i", { class: "seg-w" }), "wins"), el("span", {}, el("i", { class: "seg-t" }), "ties"), el("span", {}, el("i", { class: "seg-l" }), "losses")))));
    parts.push(card("Per-query results", "Intent extracted by the parser, and NDCG@10 per system. Click a column to sort.", queryTable(off)));
    parts.push(card("Bias audit", "Brand concentration and popularity of what each system shows across the golden queries.",
      tableToggle(["System", "Avg brands in top 10", "Avg top-brand share", "Median reviews shown", "Shown with < 20 reviews", "Most-exposed brands (exposure / catalog share)"],
        ORDER.map((n) => { const b = off.bias[n]; return [off.system_names[n], b.unique_brands.toFixed(1), `${Math.round(b.top_brand_share * 100)}%`, b.median_reviews.toLocaleString(), `${Math.round(b.share_under_20_reviews * 100)}%`,
          b.top3.map((x) => `${x.brand} ${Math.round(x.exposure * 100)}% / ${Math.round(x.catalog * 100)}%`).join(", ")]; }), true)));
  }
  parts.push(el("div", { class: "two" }, agentCard(), onlineCard()));
  parts.push(inspector());
  body.replaceChildren(...parts);
}

function tableToggle(head, rows, open = false) {
  const t = el("table", { class: "data" }, el("thead", {}, el("tr", {}, head.map((h) => el("th", { scope: "col" }, h)))), el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c, i) => (i ? el("td", {}, c) : el("th", { scope: "row" }, c)))))));
  return open ? el("div", { class: "table-scroll" }, t) : el("details", { class: "tview" }, el("summary", {}, "Show as table"), el("div", { class: "table-scroll" }, t));
}

function queryTable(off) {
  let sortKey = "id", dir = 1, filter = "";
  const wrap = el("div");
  const search = el("input", { class: "input", placeholder: "Filter queries…", "aria-label": "Filter queries", style: "max-width:280px;height:36px", oninput: (e) => { filter = e.target.value.toLowerCase(); draw(); } });
  function cell(v) { if (v === null || v === undefined) return el("td", { class: "na" }, "—"); return el("td", { class: "heat", style: `--h:${Math.round(v * 100)}` }, v.toFixed(2)); }
  function draw() {
    let qs = off.queries.filter((q) => !filter || q.query.toLowerCase().includes(filter) || q.id.toLowerCase().includes(filter));
    qs = [...qs].sort((a, b) => { const va = sortKey === "id" ? a.id : a.systems[sortKey]?.ndcg10 ?? -1, vb = sortKey === "id" ? b.id : b.systems[sortKey]?.ndcg10 ?? -1; return (va > vb ? 1 : va < vb ? -1 : 0) * dir; });
    const th = (k, t) => el("th", { scope: "col" }, el("button", { class: "sort", onclick: () => { dir = sortKey === k ? -dir : -1; sortKey = k; draw(); }, "aria-sort": sortKey === k ? (dir > 0 ? "ascending" : "descending") : null }, t, sortKey === k ? (dir > 0 ? " ↑" : " ↓") : ""));
    wrap.replaceChildren(el("div", { class: "table-scroll" }, el("table", { class: "data qt" },
      el("thead", {}, el("tr", {}, th("id", "Query"), el("th", { scope: "col" }, "Extracted intent"), ORDER.map((n) => th(n, SHORT[n])))),
      el("tbody", {}, qs.map((q) => el("tr", {}, el("th", { scope: "row" }, el("div", { class: "qid" }, q.id), el("div", {}, q.query)),
        el("td", {}, intentChips(q.intent)), ORDER.map((n) => cell(q.systems[n]?.ndcg10))))))));
  }
  draw();
  return el("div", {}, search, wrap);
}
function intentChips(i) {
  if (!i) return "—";
  const bits = [];
  if (i.max_price) bits.push(`≤ ${money(i.max_price)}`);
  for (const u of i.use_cases || []) bits.push(u.replace("_", " "));
  for (const [k, v] of Object.entries(i.constraints || {})) bits.push(k === "min_ram_gb" ? `${v}GB+ RAM` : k === "min_storage_gb" ? `${v}GB+ storage` : k === "max_weight_lb" ? `≤ ${v} lb` : v === true ? k.replace("needs_", "").replace("_", " ") : `${k.replace("_", " ")}: ${v}`);
  return bits.length ? el("div", { class: "mini-chips" }, bits.map((b) => el("span", {}, b))) : el("span", { class: "na" }, "none");
}

function agentCard() {
  const a = S.agent;
  if (!a) return card("Assistant conversations", "Not measured yet.", el("p", {}, el("code", {}, "python src/evaluate_agent.py --mode rules llm")));
  if (a.summary) {
    const modes = a.modes;
    const keys = Object.keys(a.summary[modes[0]]);
    return card("Assistant conversations", `${a.conversations} scripted multi-turn conversations · run ${a.run_at.replace("T", " ")}`,
      tableToggle(["Metric", ...modes.map((m) => (m === "llm" ? "LLM agent" : "Rules only"))], keys.map((k) => [k[0].toUpperCase() + k.slice(1), ...modes.map((m) => String(a.summary[m][k]))]), true),
      a.failures.length ? el("details", { class: "tview" }, el("summary", {}, `${a.failures.length} failed turns`), el("ul", { class: "fails" }, a.failures.map((f) => el("li", {}, el("strong", {}, `${f.mode} · ${f.case} turn ${f.turn}`), ` “${f.say}”: ${f.fails.join("; ")}`)))) : null);
  }
  const t = a.table;
  return card("Assistant conversations", "From eval/agent_results.md", tableToggle(Object.keys(t[0]), t.map((r) => Object.values(r)), true));
}

function onlineCard() {
  const on = S.online || {};
  const rk = Object.keys(on).sort();
  if (!rk.length) return card("Live A/B test", "No events logged yet. Every search, click, vote and comparison on this app is recorded locally.", el("p", { class: "sub" }, "Use the app, then reload this page."));
  const g = (r, k) => on[r][k] ?? 0;
  return card("Live A/B test (this app's event log)", "Visitors are split 50/50 between rankers by session. Small samples are noisy: treat this as instrumentation working, not a result.",
    tableToggle(["Ranker", "Sessions", "Searches", "Impressions", "Clicks", "CTR", "Helpful votes", "Comparisons"],
      rk.map((r) => [`Ranker ${r}`, g(r, "sessions"), g(r, "search"), g(r, "impression"), g(r, "click"), on[r].ctr === null ? "—" : `${(on[r].ctr * 100).toFixed(1)}%`,
        on[r].helpful_rate === null ? "—" : `${Math.round(on[r].helpful_rate * 100)}% of ${g(r, "up") + g(r, "down")}`, g(r, "compare")]), true));
}

function inspector() {
  const q = el("input", { class: "input", value: "Lightweight laptop for video editing under $1,000", "aria-label": "Query to trace" });
  const out = el("div", { "aria-live": "polite" });
  const go = async (e) => {
    e?.preventDefault(); out.replaceChildren(el("div", { class: "skeleton", style: "height:240px" }));
    try { renderTrace(out, await api("/api/insights/trace", { query: q.value })); } catch (err) { out.replaceChildren(el("div", { class: "notice" }, err.message)); }
  };
  setTimeout(go, 50);
  return card("Live query inspector", "Runs one query through every stage on this server and shows timings, extracted intent and what each system returns.",
    el("form", { class: "insp-form", onsubmit: go }, q, el("button", { class: "btn btn-primary", type: "submit" }, "Trace query")), out);
}
function renderTrace(out, t) {
  if (t.needs_category) { out.replaceChildren(el("div", { class: "notice" }, "The parser couldn't tell laptops from headphones for this query, so the app would ask the shopper. Add “laptop” or “headphones”.")); return; }
  const total = t.stages.reduce((a, s) => a + s.ms, 0) || 1;
  out.replaceChildren(
    el("h3", { class: "mini" }, `Execution stages · ${t.total_ms} ms total`),
    el("div", { class: "timeline", role: "list" }, t.stages.map((s) => el("div", { class: "tl-row", role: "listitem" }, el("span", { class: "bar-label" }, s.stage),
      el("span", { class: "bar-track" }, el("span", { class: "bar-fill", style: `width:${Math.max(1.5, (s.ms / total) * 100)}%` })), el("span", { class: "bar-val" }, `${s.ms} ms`)))),
    el("h3", { class: "mini" }, "Extracted intent"),
    el("div", { class: "chips" }, el("span", { class: "chip pref" }, t.category), t.chips.length ? t.chips.map((c) => el("span", { class: `chip pref ${c.kind === "priority" ? "soft" : ""}` }, c.label)) : el("span", { class: "sub" }, "No requirements found")),
    el("h3", { class: "mini" }, "Top 5 by system (✓ = meets every requirement)"),
    el("div", { class: "mode-grid" }, ["bm25", "vector", "hybrid"].map((m) => { const d = t.modes[m];
      return el("div", { class: "mode" }, el("div", { class: "mode-head" }, el("strong", {}, d.label), el("span", { class: "sub" }, `${d.ms} ms · ${d.all_met_top10}/10 meet all`)),
        el("ol", {}, d.top.map((p) => el("li", {}, el("span", { class: p.all_met ? "ok" : "no", "aria-label": p.all_met ? "meets all" : "misses something" }, p.all_met ? "✓" : "·"), el("span", { class: "t" }, p.title), el("span", { class: "p" }, money(p.price)))))); })),
    el("h3", { class: "mini" }, "After ranking: score breakdown of the top 3"),
    el("div", { class: "mode-grid two-col" }, ["A", "B"].map((r) => { const d = t[`ranked_${r}`];
      return el("div", { class: "mode" }, el("div", { class: "mode-head" }, el("strong", {}, `Ranker ${r}`), el("span", { class: "sub" }, `${d.ms} ms · ${d.all_met_top10}/10 meet all`)),
        d.top.slice(0, 3).map((p, i) => el("div", { class: "bd" }, el("div", { class: "bd-title" }, `${i + 1}. ${p.title.slice(0, 70)}`, el("span", { class: "p" }, ` · score ${p.score.toFixed(3)}`)),
          Object.keys(COMP_LABEL).map((k) => { const v = p.breakdown?.[k], w = p.breakdown?.weights?.[k];
            return el("div", { class: "score-bar" }, el("span", {}, `${COMP_LABEL[k]} ${w ? Math.round(w * 100) + "%" : "(off)"}`), el("span", { class: "track" }, el("span", { class: "fill", style: `width:${v === null || v === undefined || !w ? 0 : v * 100}%` })),
              el("span", { style: "text-align:right" }, v === null || v === undefined ? "—" : Math.round(v * 100))); })))); })));
}

(async () => {
  try {
    S = await api("/api/insights/summary");
    source = S.offline.llm ? "llm" : S.offline.criteria ? "criteria" : Object.keys(S.offline)[0] || null;
    render();
  } catch (e) { $("#body").replaceChildren(el("div", { class: "state" }, el("h3", {}, "Couldn't load the evaluation"), el("p", {}, e.message))); }
})();
