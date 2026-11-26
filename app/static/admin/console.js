// IntentIQ Console. Every request goes to /admin/api/*, which checks the session and role on the server;
// this script only renders what the server allows. All DOM is built with textContent (no innerHTML of data).
import { el, icon, money, COMP_LABEL, themeButton } from "/static/js/core.js";

const SECTIONS = [
  ["Monitor", [["overview", "AI Ops Overview", "chart"], ["health", "System Health", "spark"]]],
  ["Search", [["search", "Search Intelligence", "search"], ["queries", "Query Explorer", "sliders"], ["experiments", "Ranking Experiments", "wave"]]],
  ["AI", [["evaluation", "AI Evaluation", "check"], ["agent", "Agent Monitoring", "chat"], ["traces", "Request Traces", "spark"], ["models", "Model Registry", "cpu"]]],
  ["Data", [["catalog", "Catalog Management", "storage"], ["analytics", "User Analytics", "eye"]]],
  ["Admin", [["audit", "Security and Audit Logs", "info", "admin"], ["settings", "Settings", "os"]]],
];
const TITLE = Object.fromEntries(SECTIONS.flatMap(([, s]) => s.map(([k, t]) => [k, t])));
let ME = null, days = 30;

// ---------- API ----------
class Denied extends Error {}
async function req(path, { body, method } = {}) {
  const m = method || (body === undefined ? "GET" : "POST");
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (m !== "GET" && ME) headers["X-CSRF-Token"] = ME.csrf;
  let r;
  try { r = await fetch(`/admin/api/${path}`, { method: m, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin" }); }
  catch { throw new Error("Can't reach the server. Is it running?"); }
  if (r.status === 401) { location.replace(`/admin/login?next=${encodeURIComponent(location.pathname)}`); throw new Error("Signed out"); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 403) throw new Denied(d.detail || "Your role can't view this.");
  if (!r.ok) throw new Error(d.detail || `Request failed (${r.status})`);
  return d;
}

// ---------- helpers ----------
// append() would print null children as the text "null", so drop them first.
const add = (node, ...kids) => node.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
const pct = (v, dp = 0) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(dp)}%`);
const num = (v) => (v === null || v === undefined ? "—" : Number(v).toLocaleString());
const f3 = (v) => (v === null || v === undefined ? "—" : v.toFixed(3));
const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");
const bytes = (b) => (b === null || b === undefined ? "missing" : b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`);
const dur = (s) => (s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 ? `${(s / 3600).toFixed(1)} h` : `${(s / 86400).toFixed(1)} days`);
function card(title, sub, ...kids) { return el("section", { class: "panel ins-card" }, el("div", { class: "ins-card-head" }, el("h2", {}, title), sub ? el("p", { class: "sub" }, sub) : null), ...kids); }
function tile(label, value, note, tone, ic) { return el("div", { class: `tile ${tone === "accent" ? "accent" : ""}` }, el("div", { class: "tile-label" }, ic ? icon(ic, 14) : null, label), el("div", { class: "tile-value" }, value), note ? el("div", { class: `tile-note ${tone || ""}` }, note) : null); }
function tiles(...t) { return el("div", { class: "tiles", style: "margin-bottom:16px" }, t.filter(Boolean)); }
// Tables longer than 8 rows get a filter box (matches any cell text).
function table(head, rows, { numeric = [], empty = "No data yet.", filter = rows.length > 8 } = {}) {
  if (!rows.length) return el("p", { class: "empty" }, empty);
  const tbody = el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c, i) => el("td", { class: numeric.includes(i) ? "num" : null }, c ?? "—")))));
  const t = el("div", { class: "table-scroll" }, el("table", { class: "data" },
    el("thead", {}, el("tr", {}, head.map((h, i) => el("th", { scope: "col", class: numeric.includes(i) ? "num" : null }, h)))), tbody));
  if (!filter) return t;
  const count = el("span", { class: "tf-count" }, `${rows.length} rows`);
  const box = el("input", { class: "input tf", type: "search", placeholder: "Filter rows…", "aria-label": "Filter table rows", oninput: () => {
    const q = box.value.trim().toLowerCase(); let n = 0;
    for (const tr of tbody.rows) { const show = !q || tr.textContent.toLowerCase().includes(q); tr.hidden = !show; n += show; }
    count.textContent = q ? `${n} of ${rows.length} rows` : `${rows.length} rows`;
  } });
  return el("div", {}, el("div", { class: "tf-bar" }, icon("search", 14), box, count), t);
}
// Small multi-series line chart (SVG). series: [{name, points: [{x: label, y: value}]}]
function lineChart(series, { height = 160, fmt = f3, yMin = null, yMax = null } = {}) {
  const pts = series.flatMap((s) => s.points.map((p) => p.y)).filter((v) => v !== null && v !== undefined);
  if (!pts.length) return el("p", { class: "empty" }, "No runs yet.");
  const lo = yMin ?? Math.max(0, Math.min(...pts) - 0.05), hi = yMax ?? Math.min(1, Math.max(...pts) + 0.05);
  const n = Math.max(...series.map((s) => s.points.length)), W = 600, H = height, P = 28;
  const x = (i) => P + (n <= 1 ? (W - 2 * P) / 2 : (i * (W - 2 * P)) / (n - 1)), y = (v) => H - P - ((v - lo) / Math.max(1e-6, hi - lo)) * (H - 2 * P);
  const colors = ["url(#lg)", "#94a3b8", "#fbbf24", "#f472b6"];
  const grid = [lo, (lo + hi) / 2, hi].map((v) => `<line x1="${P}" x2="${W - P}" y1="${y(v)}" y2="${y(v)}" class="gl"/><text x="2" y="${y(v) + 4}" class="gt">${fmt(v)}</text>`).join("");
  const lines = series.map((s, si) => {
    let prev = false;
    const d = s.points.map((p, i) => { if (p.y == null) return ""; const c = `${prev ? "L" : "M"}${x(i)},${y(p.y)}`; prev = true; return c; }).join("");
    const dots = s.points.map((p, i) => (p.y == null ? "" : `<circle cx="${x(i)}" cy="${y(p.y)}" r="3.5" fill="${si ? colors[si] : "#8b8cff"}"><title>${s.name} · ${p.x}: ${fmt(p.y)}</title></circle>`)).join("");
    return `<path d="${d}" fill="none" stroke="${colors[si % colors.length]}" stroke-width="2.4" stroke-linecap="round"/>${dots}`;
  }).join("");
  const svg = el("svg", { __svg: true, viewBox: `0 0 ${W} ${H}`, class: "linechart", role: "img", "aria-label": series.map((s) => s.name).join(", "),
    html: `<defs><linearGradient id="lg" x1="0" x2="1"><stop offset="0" stop-color="#a78bfa"/><stop offset="1" stop-color="#38bdf8"/></linearGradient></defs>${grid}${lines}` +
      (series[0]?.points || []).map((p, i) => `<text x="${x(i)}" y="${H - 6}" class="gt" text-anchor="middle">${String(p.x).split(" · ")[0].replace(/_test$/, "")}</text>`).join("") });
  return el("div", {}, svg, el("div", { class: "legend" }, series.map((s, si) => el("span", {}, el("i", { style: `background:${si ? colors[si] : "var(--grad)"}` }), s.name))));
}
function tableToggle(head, rows, open = false) {
  const t = table(head, rows);
  return open ? t : el("details", { class: "tview" }, el("summary", {}, "Show as table"), t);
}
// Single-series bar list: identity comes from the row label, color only marks the top value.
function barList(rows, { max = 1, fmt = f3, best = "high" } = {}) {
  const vals = rows.map((r) => r.value).filter((v) => v !== null && v !== undefined);
  const top = vals.length ? (best === "high" ? Math.max(...vals) : Math.min(...vals)) : null;
  return el("div", { class: "bars", role: "list" }, rows.map((r) => {
    const w = r.value === null || r.value === undefined || !max ? 0 : Math.max(1.5, (r.value / max) * 100);
    const txt = r.value === null || r.value === undefined ? "—" : fmt(r.value);
    return el("div", { class: `bar-row ${best && r.value === top ? "top" : ""}`, role: "listitem", tabindex: "0", title: `${r.label}: ${txt}${r.note ? " · " + r.note : ""}` },
      el("span", { class: "bar-label" }, r.label), el("span", { class: "bar-track" }, el("span", { class: "bar-fill", style: `width:${Math.min(100, w)}%` })), el("span", { class: "bar-val" }, txt));
  }));
}
function spark(series, key, label) {
  if (!series.length) return el("p", { class: "empty" }, "No events in this period.");
  const max = Math.max(1, ...series.map((d) => d[key] || 0));
  return el("div", {}, el("div", { class: "spark", role: "img", "aria-label": `${label} per day` },
    series.map((d) => el("span", { style: `height:${((d[key] || 0) / max) * 100}%`, title: `${d.date}: ${num(d[key])} ${label}` }))),
    el("div", { class: "spark-x" }, el("span", {}, series[0].date), series.length > 1 ? el("span", {}, series[series.length - 1].date) : null));
}
function daysPicker(onChange) {
  return el("label", { class: "ctl" }, el("span", { class: "sub", style: "margin:0" }, "Period"),
    el("select", { class: "input", onchange: (e) => { days = +e.target.value; onChange(); } },
      [7, 30, 90].map((d) => el("option", { value: d, selected: d === days || null }, `Last ${d} days`))));
}
function note(text) { return el("div", { class: "notice", style: "margin-bottom:16px" }, icon("info", 16), el("div", {}, text)); }
function caveats(list) {
  return el("div", { class: "caveats", role: "note" }, el("strong", {}, "Read these numbers with care"), el("ul", {}, list.map((c) => el("li", {}, c))));
}
const SHORT = { bm25: "Keyword", vector: "Semantic", raw: "Hybrid", A: "Hybrid + ranker A", B: "Hybrid + ranker B" };
const ORDER = ["bm25", "vector", "raw", "A", "B"];

// ---------- 1. AI Ops Overview ----------
const SYS = { old: "Before (rules v1)", rules: "Intent v2 · rules", llm: "Intent v2 · LLM" };
async function overview(c) {
  const d = await req(`overview?days=${days}`);
  const ops = d.ai_ops || {}, s = ops.search || {}, a = ops.assistant || {};
  const all = [s, a];
  const sum = (k) => all.reduce((t, x) => t + (x[k] || 0), 0);
  const reqs = sum("n"), calls = sum("calls"), toks = sum("pt") + sum("ct"), cost = sum("cost");
  const lowConf = s.n ? (s.low_conf || 0) / s.n : null, fallbacks = reqs ? sum("fallbacks") / reqs : null;
  const B = d.benchmark || { runs: {}, history: [] };
  const before = B.runs.baseline_test?.systems?.old, now = B.runs.intent_v2_test?.systems || {};
  const bRow = (label, k, f = f3) => [label, before ? f(before[k]) : "—", ...["rules", "llm"].map((x) => (now[x] ? f(now[x][k]) : "—"))];
  // one shared x axis: each recorded run, in order; a system without a value in a run is a gap
  const runs = [...new Map(B.history.map((r) => [`${r.run_at}|${r.name}`, `${r.name} · ${r.git || ""}`])).entries()];
  const hist = {};
  for (const sys of [...new Set(B.history.map((r) => r.system))])
    hist[sys] = runs.map(([key, label]) => { const r = B.history.find((h) => `${h.run_at}|${h.name}` === key && h.system === sys); return { x: label, y: r ? r.ndcg10_B_e2e : null }; });
  add(c, daysPicker(() => show("overview")),
    tiles(
      tile("Requests traced", num(reqs), `${num(s.n || 0)} searches · ${num(a.n || 0)} assistant turns`, "accent", "spark"),
      tile("Search latency", s.p50_ms != null ? `${num(Math.round(s.p50_ms))} ms` : "—", s.p95_ms != null ? `p50 · p95 ${num(Math.round(s.p95_ms))} ms` : "no searches yet", null, "bolt"),
      tile("Assistant latency", a.p50_ms != null ? `${num(Math.round(a.p50_ms))} ms` : "—", a.p95_ms != null ? `p50 · p95 ${num(Math.round(a.p95_ms))} ms` : "no turns yet", null, "chat"),
      tile("LLM calls", num(calls), `${num(toks)} tokens · ${num(sum("errors"))} errors`, null, "cpu"),
      tile("Cost at list price", `$${cost.toFixed(4)}`, "free tiers: real cost $0", null, "chart"),
      tile("Low-confidence reads", pct(lowConf, 1), `${pct(fallbacks, 1)} of requests fell back to rules`, lowConf > 0.2 ? "down" : null, "warn")),
    el("div", { class: "two" },
      card("Held-out benchmark (test split, 88 queries)", "Frozen before Intent v2 and never used for tuning. Category worked out by the system itself; criteria labels.",
        before ? table(["Metric", SYS.old, SYS.rules, SYS.llm], [
          bRow("NDCG@10 end-to-end", "ndcg10_B_e2e"), bRow("NDCG@10, category given", "ndcg10_B_oracle"), bRow("Category accuracy", "category_acc", (v) => pct(v, 1)),
          bRow("Right action", "action_acc", (v) => pct(v, 1)), bRow("Stated constraints F1", "constraints_f1"), bRow("Needs F1", "needs_f1")], { filter: false })
          : el("p", {}, el("code", {}, "python src/evaluate_v2.py --systems old rules llm --split test")),
        el("p", { class: "sub" }, el("span", { class: "pill warn" }, "Caveat"), " Queries and labels were written by the team that built the system. ", el("a", { href: "/admin/evaluation", "data-nav": "evaluation" }, "Details"))),
      card("Eval scores over time", "NDCG@10 end-to-end on the test split, one point per recorded run (eval/history.jsonl).",
        lineChart(Object.entries(hist).map(([k, pts]) => ({ name: SYS[k] || k, points: pts })), { yMin: 0.4, yMax: 0.9 }))),
    el("div", { class: "two" },
      card("Usage", `Last ${d.days} days. ${d.data_note}`, el("dl", { class: "kv" },
        el("dt", {}, "Sessions"), el("dd", {}, num(d.sessions)), el("dt", {}, "Searches"), el("dd", {}, num(d.searches)),
        el("dt", {}, "Assistant messages"), el("dd", {}, num(d.assistant_messages)),
        el("dt", {}, "Click-through rate"), el("dd", {}, `${pct(d.ctr, 1)} (${num(d.clicks)} / ${num(d.impressions)})`),
        el("dt", {}, "Zero-result searches"), el("dd", {}, pct(d.zero_result_rate, 1)),
        el("dt", {}, "Assistant fell back to rules"), el("dd", {}, pct(d.llm_fallback_rate, 1)))),
      card("System", null, el("dl", { class: "kv" },
        el("dt", {}, "Catalog"), el("dd", {}, Object.entries(d.catalog).map(([k, v]) => `${num(v)} ${k}`).join(" · ")),
        el("dt", {}, "Uptime"), el("dd", {}, dur(d.health.uptime_s)),
        el("dt", {}, "Requests, last hour"), el("dd", {}, num(d.health.requests_last_hour)),
        el("dt", {}, "Server errors, last hour"), el("dd", {}, pct(d.health.server_error_rate, 1)),
        el("dt", {}, "Intent model"), el("dd", {}, d.flags.intent_llm_enabled ? (d.llm_configured.length ? `LLM (${d.llm_configured.join(", ")}) with rule fallback` : "rules (no API key)") : "rules (LLM switched off)"),
        el("dt", {}, "Assistant LLM"), el("dd", {}, d.flags.assistant_llm_enabled ? (d.llm_configured.length ? `on (${d.llm_configured.join(", ")})` : "on, but no API key: rules only") : "switched off in Settings"),
        el("dt", {}, "Ranker assignment"), el("dd", {}, d.flags.ranker_assignment === "ab" ? "A/B test, 50/50 by session" : `everyone gets ranker ${d.flags.ranker_assignment}`)))));
}

// ---------- 2. Search Intelligence ----------
async function searchIntel(c) {
  const d = await req(`search-intel?days=${days}`);
  const maxCtr = Math.max(0.01, ...d.ctr_by_position.map((p) => p.ctr || 0));
  add(c, daysPicker(() => show("search")),
    el("div", { class: "two" },
      card("Searches per day", `${num(d.daily.reduce((a, x) => a + x.searches, 0))} searches · ${Object.entries(d.categories).map(([k, v]) => `${num(v)} ${k}`).join(" · ") || "none"}`, spark(d.daily, "searches", "searches")),
      card("Click-through rate by position", "Share of impressions at each rank that were clicked. A steep drop means shoppers rely on the top results.",
        d.ctr_by_position.length ? barList(d.ctr_by_position.map((p) => ({ label: `Position ${p.position}`, value: p.ctr, note: `${p.clicks}/${p.impressions}` })), { max: maxCtr, fmt: (v) => pct(v, 1), best: null }) : el("p", { class: "empty" }, "No impressions yet."))),
    card("Top queries", "Grouped case-insensitively.", table(["Query", "Category", "Searches", "Clicks", "CTR"],
      d.top_queries.map((q) => [q.query, q.category, num(q.searches), num(q.clicks), pct(q.ctr, 1)]), { numeric: [2, 3, 4] })),
    el("div", { class: "two" },
      card("Zero-result queries", "Searches where nothing matched the budget and filters. These are catalog or parsing gaps to fix first.",
        table(["Query", "Category", "Times", "Last seen"], d.zero_result.map((q) => [q.query, q.category, num(q.count), when(q.last)]), { numeric: [2], empty: "None. Every search returned results." })),
      card("Category not detected", "The parser couldn't tell laptops from headphones, so the shopper was asked to choose.",
        table(["Query", "Times"], d.needs_category.map((q) => [q.query, num(q.count)]), { numeric: [1], empty: "None." }))),
    el("p", { class: "sub" }, `Not tracked yet: ${d.not_tracked.join(", ")}.`));
}

// ---------- 3. AI Evaluation ----------
const METRICS = [["ndcg10", "NDCG@10"], ["p10", "Precision@10"], ["recall10", "Recall@10"], ["mrr", "MRR"], ["req_sat10", "Requirements met (top 10)"]];
const PCT_M = ["p10", "recall10", "req_sat10"];
async function evaluation(c) {
  const S = await req("evaluation");
  let source = S.offline.llm ? "llm" : S.offline.criteria ? "criteria" : null;
  const body = el("div");
  const seg = el("div", { class: "ctl" });
  add(c, caveats(S.caveats), seg, body);
  const draw = () => {
    seg.replaceChildren(Object.keys(S.offline).length ? el("div", { class: "seg", role: "radiogroup", "aria-label": "Relevance labels" },
      Object.keys(S.offline).map((s) => el("button", { role: "radio", "aria-checked": String(s === source), class: s === source ? "on" : "", onclick: () => { source = s; draw(); } },
        s === "llm" ? "LLM-judge labels" : s === "criteria" ? "Rule-based labels" : "Hand labels"))) : null);
    const parts = [];
    if (S.missing.length) parts.push(el("div", { class: "notice missing" }, icon("info", 16), el("div", {}, el("strong", {}, "Not measured yet. "), "Run in your project folder, then reload:",
      el("ul", {}, S.missing.map((m) => el("li", {}, m.what, ": ", el("code", {}, m.command)))))));
    const off = S.offline[source];
    if (off) {
      const o = off.overall, base = o.raw, b = o.A;
      parts.push(tiles(
        tile("NDCG@10, ranker A", f3(b.ndcg10), `hybrid alone ${f3(base.ndcg10)}`, b.ndcg10 >= base.ndcg10 ? "up" : ""),
        tile("NDCG@10, ranker B", f3(o.B.ndcg10), `hybrid alone ${f3(base.ndcg10)}`, o.B.ndcg10 >= base.ndcg10 ? "up" : ""),
        tile("Top 10 meeting every requirement (A)", pct(b.req_sat10), `hybrid alone ${pct(base.req_sat10)}`),
        tile("Ranked-search latency (A)", `${b.latency_p50} ms`, `p95 ${b.latency_p95} ms over ${off.n_scored} queries`),
        S.judge?.exact ? tile("LLM judge vs one human", `${S.judge.exact[0]}/${S.judge.exact[1]}`, `exact; ${S.judge.within_one[0]}/${S.judge.within_one[1]} within one grade`) : null));
      parts.push(el("p", { class: "run-note" }, `${off.n_scored} of ${off.n_queries} queries scored · top ${off.k} · run ${off.run_at.replace("T", " ")}`, off.unanswerable.length ? ` · no relevant product in catalog: ${off.unanswerable.join(", ")}` : ""));
      parts.push(card("Retrieval and ranking systems", "Same queries for every system. Rankers re-order the hybrid top 100.",
        el("div", { class: "metric-grid" }, METRICS.map(([k, label]) => el("div", {}, el("h3", {}, label), el("p", { class: "def" }, S.formulas[label] || off.definitions[k] || ""),
          barList(ORDER.map((n) => ({ label: SHORT[n], value: o[n][k] })), { fmt: PCT_M.includes(k) ? (v) => pct(v) : f3 })))),
        tableToggle(["System", ...METRICS.map((m) => m[1]), "p50 ms", "p95 ms"], ORDER.map((n) => [off.system_names[n], ...METRICS.map(([k]) => (PCT_M.includes(k) ? pct(o[n][k]) : f3(o[n][k]))), o[n].latency_p50, o[n].latency_p95]))));
      parts.push(el("div", { class: "two" },
        card("Head to head", "Per-query NDCG@10: how often the first system beats the second.",
          el("div", { class: "h2h" }, Object.entries(off.head_to_head).map(([k, v]) => { const [x, y] = k.split("_vs_"); const t = v.wins + v.ties + v.losses || 1;
            return el("div", { class: "h2h-row" }, el("div", { class: "h2h-label" }, `${SHORT[x]} vs ${SHORT[y]}`),
              el("div", { class: "stack", role: "img", "aria-label": `${v.wins} wins, ${v.ties} ties, ${v.losses} losses` },
                el("span", { class: "seg-w", style: `width:${(v.wins / t) * 100}%` }), el("span", { class: "seg-t", style: `width:${(v.ties / t) * 100}%` }), el("span", { class: "seg-l", style: `width:${(v.losses / t) * 100}%` })),
              el("div", { class: "h2h-nums" }, `${v.wins} wins · ${v.ties} ties · ${v.losses} losses`)); })),
          el("div", { class: "legend" }, el("span", {}, el("i", { class: "seg-w" }), "wins"), el("span", {}, el("i", { class: "seg-t" }), "ties"), el("span", {}, el("i", { class: "seg-l" }), "losses"))),
        card("Weakest queries for ranker A", "Lowest NDCG@10 in the last run. Read these before changing ranking rules, then confirm on held-out queries.",
          table(["Query", "Labels", "NDCG@10"], S.worst_queries.map((q) => [`${q.id} · ${q.query}`, q.labels, q.ndcg10.toFixed(2)]), { numeric: [2] }))));
      parts.push(card("Per-query results", "NDCG@10 per system. Click a column to sort.", queryTable(off)));
      parts.push(card("Bias audit", "Brand concentration and popularity of what each system shows.",
        tableToggle(["System", "Brands in top 10", "Top-brand share", "Median reviews shown", "Shown with < 20 reviews"],
          ORDER.map((n) => { const x = off.bias[n]; return [off.system_names[n], x.unique_brands.toFixed(1), pct(x.top_brand_share), num(x.median_reviews), pct(x.share_under_20_reviews)]; }), true)));
    }
    parts.push(agentTests(S.agent));
    parts.push(card("How each metric is calculated", null, el("dl", { class: "kv" }, Object.entries(S.formulas).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]))));
    body.replaceChildren(...parts);
  };
  draw();
}
function queryTable(off) {
  let sortKey = "id", dir = 1, filter = "";
  const wrap = el("div");
  const search = el("input", { class: "input", placeholder: "Filter queries…", "aria-label": "Filter queries", style: "max-width:280px;height:34px;margin-bottom:8px", oninput: (e) => { filter = e.target.value.toLowerCase(); draw(); } });
  const cell = (v) => (v === null || v === undefined ? el("td", { class: "na" }, "—") : el("td", { class: "heat", style: `--h:${Math.round(v * 100)}` }, v.toFixed(2)));
  function draw() {
    let qs = off.queries.filter((q) => !filter || q.query.toLowerCase().includes(filter) || q.id.toLowerCase().includes(filter));
    qs = [...qs].sort((a, b) => { const va = sortKey === "id" ? a.id : a.systems[sortKey]?.ndcg10 ?? -1, vb = sortKey === "id" ? b.id : b.systems[sortKey]?.ndcg10 ?? -1; return (va > vb ? 1 : va < vb ? -1 : 0) * dir; });
    const th = (k, t) => el("th", { scope: "col" }, el("button", { class: "sort", onclick: () => { dir = sortKey === k ? -dir : -1; sortKey = k; draw(); } }, t, sortKey === k ? (dir > 0 ? " ↑" : " ↓") : ""));
    wrap.replaceChildren(el("div", { class: "table-scroll" }, el("table", { class: "data qt" },
      el("thead", {}, el("tr", {}, th("id", "Query"), ORDER.map((n) => th(n, SHORT[n])))),
      el("tbody", {}, qs.map((q) => el("tr", {}, el("th", { scope: "row" }, el("div", { class: "qid" }, q.id), el("div", {}, q.query)), ORDER.map((n) => cell(q.systems[n]?.ndcg10))))))));
  }
  draw();
  return el("div", {}, search, wrap);
}
function agentTests(a) {
  if (!a) return card("Assistant conversation tests", "Not measured yet.", el("p", {}, el("code", {}, "python src/evaluate_agent.py --mode rules llm")));
  if (a.summary) {
    const modes = a.modes, keys = Object.keys(a.summary[modes[0]]);
    return card("Assistant conversation tests", `${a.conversations} scripted multi-turn conversations, written alongside the code (development tests) · run ${a.run_at.replace("T", " ")}`,
      table(["Metric", ...modes.map((m) => (m === "llm" ? "LLM agent" : "Rules only"))], keys.map((k) => [k[0].toUpperCase() + k.slice(1), ...modes.map((m) => String(a.summary[m][k]))])),
      a.failures.length ? el("details", { class: "tview" }, el("summary", {}, `${a.failures.length} failed turns`), el("ul", { class: "fails" }, a.failures.map((f) => el("li", {}, el("strong", {}, `${f.mode} · ${f.case} turn ${f.turn}`), ` “${f.say}”: ${f.fails.join("; ")}`)))) : null);
  }
  return card("Assistant conversation tests", "From eval/agent_results.md", table(Object.keys(a.table[0]), a.table.map((r) => Object.values(r))));
}

// ---------- 4. Ranking Experiments ----------
async function experiments(c) {
  const d = await req(`experiments?days=${days}`);
  const A = d.arms.A, B = d.arms.B;
  const ci = (x) => (x.ctr_ci95 ? `${pct(x.ctr_ci95[0], 1)} to ${pct(x.ctr_ci95[1], 1)}` : "—");
  add(c, daysPicker(() => show("experiments")),
    d.assignment !== "ab" ? note(`The A/B split is paused: everyone currently gets ranker ${d.assignment}. Change it in Settings.`) : null,
    el("div", { class: "two" },
      card("Experiment: ranker A vs ranker B", null, el("dl", { class: "kv" },
        el("dt", {}, "Unit"), el("dd", {}, d.design.unit), el("dt", {}, "Split"), el("dd", {}, d.design.split),
        el("dt", {}, "Primary metric"), el("dd", {}, d.design.primary_metric), el("dt", {}, "Guardrails"), el("dd", {}, d.design.guardrails.join(", ")),
        el("dt", {}, "Difference"), el("dd", {}, "B drops popularity (0%) and raises rating quality to 30%"))),
      card("Result", null, el("p", { style: "margin:0 0 8px;font-weight:600" }, d.verdict),
        el("p", { class: "sub" }, `Two-proportion z-test on CTR: p = ${d.ctr_p_value ?? "—"}. ${d.caveat}`))),
    card("Online metrics by arm", `Last ${d.days} days. 95% intervals are Wilson score intervals.`,
      table(["Arm", "Sessions", "Searches", "Impressions", "Clicks", "CTR", "CTR 95% interval", "Saves", "Compares", "Helpful / not"],
        [["Ranker A", A], ["Ranker B", B]].map(([n, x]) => [n, num(x.sessions), num(x.searches), num(x.impressions), num(x.clicks), pct(x.ctr, 1), ci(x), num(x.saves), num(x.compares), `${x.helpful_up} / ${x.helpful_down}`]),
        { numeric: [1, 2, 3, 4, 5, 7, 8] })),
    el("div", { class: "two" },
      card("Offline comparison", "Same 30 development queries.", Object.keys(d.offline).length ? table(["Labels", "NDCG@10 A", "NDCG@10 B", "P@10 A", "P@10 B"],
        Object.entries(d.offline).map(([k, v]) => [k === "llm" ? "LLM judge" : "Rule-based", f3(v.overall.A.ndcg10), f3(v.overall.B.ndcg10), pct(v.overall.A.p10), pct(v.overall.B.p10)]), { numeric: [1, 2, 3, 4] }) : el("p", { class: "empty" }, "Run the offline evaluation first.")),
      card("Ranker weights", "Hand-set, not fitted.", table(["Component", "A", "B"], Object.keys(d.weights.A).map((k) => [COMP_LABEL[k] || k, pct(d.weights.A[k]), pct(d.weights.B[k])]), { numeric: [1, 2] }))));
}

// ---------- 5. Query Explorer ----------
async function queries(c) {
  const q = el("input", { class: "input", value: new URLSearchParams(location.search).get("q") || "Lightweight laptop for video editing under $1,000", "aria-label": "Query to trace", maxlength: 300 });
  const cat = el("select", { class: "input", style: "width:auto", "aria-label": "Category" }, [["", "Detect category"], ["laptops", "Laptops"], ["headphones", "Headphones"]].map(([v, t]) => el("option", { value: v }, t)));
  const out = el("div", { "aria-live": "polite" });
  const go = async (e) => {
    e?.preventDefault();
    out.replaceChildren(el("div", { class: "skeleton", style: "height:240px" }));
    try { renderTrace(out, await req("trace", { body: { query: q.value, category: cat.value || null } })); }
    catch (err) { out.replaceChildren(el("div", { class: "notice" }, err.message)); }
  };
  add(c, card("Trace a query", "Runs one query through every stage on this server: intent extraction, keyword, semantic and hybrid retrieval, then both rankers.",
    el("form", { class: "insp-form", onsubmit: go }, q, cat, el("button", { class: "btn btn-primary", type: "submit" }, "Trace")), out));
  go();
}
function renderTrace(out, t) {
  if (t.needs_category) { out.replaceChildren(el("div", { class: "notice" }, "The parser couldn't tell laptops from headphones, so the app would ask the shopper. Pick a category above.")); return; }
  const total = t.stages.reduce((a, s) => a + s.ms, 0) || 1;
  out.replaceChildren(
    el("h3", { class: "mini" }, `Execution stages · ${t.total_ms} ms total`),
    el("div", { class: "timeline", role: "list" }, t.stages.map((s) => el("div", { class: "tl-row", role: "listitem" }, el("span", { class: "bar-label" }, s.stage),
      el("span", { class: "bar-track" }, el("span", { class: "bar-fill", style: `width:${Math.max(1.5, (s.ms / total) * 100)}%` })), el("span", { class: "bar-val" }, `${s.ms} ms`)))),
    el("h3", { class: "mini" }, "Extracted intent (solid = requirement, dashed = preference)"),
    el("div", { class: "chips" }, el("span", { class: "chip pref" }, t.category), t.chips.length ? t.chips.map((x) => el("span", { class: `chip pref ${x.kind === "priority" ? "soft" : ""}` }, x.label)) : el("span", { class: "sub" }, "No requirements found")),
    el("details", { class: "tview" }, el("summary", {}, "Raw intent JSON"), el("pre", { style: "font-size:12px;overflow:auto;background:var(--surface-2);padding:10px;border-radius:8px" }, JSON.stringify(t.intent, null, 2))),
    el("h3", { class: "mini" }, "Top 5 by retrieval system (✓ = meets every requirement)"),
    el("div", { class: "mode-grid" }, ["bm25", "vector", "hybrid"].map((m) => { const d = t.modes[m];
      return el("div", { class: "mode" }, el("div", { class: "mode-head" }, el("strong", {}, d.label), el("span", { class: "sub" }, `${d.ms} ms · ${d.all_met_top10}/10 meet all`)),
        el("ol", {}, d.top.map((p) => el("li", {}, el("span", { class: p.all_met ? "ok" : "no" }, p.all_met ? "✓" : "·"), el("span", { class: "t", title: p.title }, p.title), el("span", { class: "p" }, money(p.price)))))); })),
    el("h3", { class: "mini" }, "After ranking: score breakdown of the top 3"),
    el("div", { class: "mode-grid two-col" }, ["A", "B"].map((r) => { const d = t[`ranked_${r}`];
      return el("div", { class: "mode" }, el("div", { class: "mode-head" }, el("strong", {}, `Ranker ${r}`), el("span", { class: "sub" }, `${d.ms} ms · ${d.all_met_top10}/10 meet all`)),
        d.top.slice(0, 3).map((p, i) => el("div", { class: "bd" }, el("div", { class: "bd-title" }, `${i + 1}. ${p.title.slice(0, 70)}`, el("span", { class: "p" }, ` · score ${p.score.toFixed(3)}`)),
          Object.keys(COMP_LABEL).map((k) => { const v = p.breakdown?.[k], w = p.breakdown?.weights?.[k];
            return el("div", { class: "score-bar" }, el("span", {}, `${COMP_LABEL[k]} ${w ? Math.round(w * 100) + "%" : "(off)"}`), el("span", { class: "track" }, el("span", { class: "fill", style: `width:${v === null || v === undefined || !w ? 0 : v * 100}%` })),
              el("span", { style: "text-align:right" }, v === null || v === undefined ? "—" : Math.round(v * 100))); }),
          p.why?.length ? el("div", { class: "sub", style: "font-size:12px" }, p.why.join(" · ")) : null))); })));
}

// ---------- 6. Agent Monitoring ----------
async function agent(c) {
  const d = await req(`agent?days=${days}`);
  const modes = Object.entries(d.by_mode);
  add(c, daysPicker(() => show("agent")),
    !d.llm_enabled ? note("The LLM is switched off in Settings, so the assistant runs on rules only.") : null,
    tiles(tile("Assistant turns", num(d.turns), `last ${d.days} days`), tile("Fell back to rules", pct(d.fallback_rate, 1), "LLM unavailable, rate-limited or timed out"),
      tile("Asked a clarifying question", pct(d.clarify_rate, 1)), tile("Safety check replaced a reply", pct(d.guard_rate, 1), "unverified product, price or reference")),
    el("div", { class: "two" },
      card("How turns were answered", null, modes.length ? barList(modes.map(([k, v]) => ({ label: k, value: v, note: d.modes_help[k] })), { max: Math.max(...modes.map(([, v]) => v)), fmt: num, best: null }) : el("p", { class: "empty" }, "No assistant turns yet."),
        el("dl", { class: "kv", style: "margin-top:12px" }, Object.entries(d.modes_help).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]))),
      card("LLM providers", "Keys stay on the server in .env; only whether one is set is shown.",
        table(["Provider", "Model", "Key"], d.providers.map((p) => [p.name, p.model, el("span", { class: `pill ${p.configured ? "good" : ""}` }, p.configured ? "set" : "not set")])),
        el("p", { class: "sub" }, `Since the server started: ${num(d.llm_calls_since_start.calls)} calls, ${num(d.llm_calls_since_start.errors)} errors, ${num(d.llm_calls_since_start.rate_limited)} rate-limited.`))),
    card("Why the assistant fell back to rules", "Provider errors grouped by cause. Raw error text is in the Detail column below.",
      (d.fallback_reasons || []).length ? barList(d.fallback_reasons.map((x) => ({ label: x.reason, value: x.count })), { max: Math.max(...d.fallback_reasons.map((x) => x.count)), fmt: num, best: null }) : el("p", { class: "empty" }, "No fallbacks with a recorded reason in this period.")),
    card("Recent turns", "Newest first. Shopper messages are truncated to 300 characters when logged.",
      table(["Time", "Session", "Handled by", "Message", "Category", "Detail"], d.recent.map((r) => [when(r.ts), el("code", {}, r.session), el("span", { class: `pill ${r.event === "guard_triggered" ? "bad" : r.event === "llm_fallback" ? "warn" : r.event === "chat_llm" ? "accent" : ""}` }, r.event.replace("chat_", "")), r.message, r.category || "—", r.detail ? el("code", {}, r.detail.slice(0, 160)) : "—"]))),
    agentTests(d.tests),
    el("p", { class: "sub" }, `Not tracked yet: ${d.not_tracked.join(", ")} (planned with the tool-based agent).`));
}

// ---------- 6b. Request traces ----------
let traceFlag = "", traceKind = "";
async function traces(c) {
  const qs = new URLSearchParams({ days, kind: traceKind, flag: traceFlag });
  const d = await req(`traces?${qs}`);
  const s = d.summary || {};
  const sel = (opts, cur, on) => { const e = el("select", { class: "input", style: "width:auto;height:32px;font-size:13px" }, opts.map(([v, l]) => el("option", { value: v, selected: v === cur ? "" : null }, l))); e.addEventListener("change", () => { on(e.value); show("traces"); }); return e; };
  const detail = el("div");
  const open = async (id) => {
    const t = await req(`traces/${id}`);
    const it = t.data.intent || {};
    detail.replaceChildren(card(`Trace ${t.id}`, `${t.kind} · ${when(t.ts)} · ${num(t.total_ms)} ms · ${t.status}`,
      el("dl", { class: "kv" }, ["Query", t.query, "Extractor", t.extractor || "—", "Confidence", it.confidence ?? "—", "Category", t.category || "—",
        "Fallback", t.fallback || "—", "Unresolved", (it.unresolved || []).join(", ") || "—"].flatMap((v, i) => i % 2 ? [el("dd", {}, String(v))] : [el("dt", {}, v)])),
      el("h3", {}, "Requirements"), table(["Key", "Value", "Source", "Because"], (it.requirements || []).map((r) => [r.key, JSON.stringify(r.value), r.source, r.because || "—"]), { empty: "None." }),
      el("h3", {}, "Spans"), table(["Stage", "Start (ms)", "Duration (ms)"], (t.data.spans || []).map((x) => [x.name, num(x.start_ms), num(x.ms)]), { empty: "None." }),
      el("h3", {}, "LLM calls"), table(["Provider", "Model", "Purpose", "OK", "Cached", "ms", "Tokens in/out", "List-price cost", "Error"],
        (t.data.llm || []).map((x) => [x.provider, x.model || "—", x.purpose, x.ok ? "yes" : "no", x.cached ? "yes" : "no", num(x.ms), `${num(x.prompt_tokens)} / ${num(x.completion_tokens)}`, `$${(x.cost_usd || 0).toFixed(5)}`, x.error || "—"]), { empty: "No LLM calls." })));
    detail.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const kinds = Object.entries(s);
  add(c, daysPicker(() => show("traces")),
    tiles(...kinds.map(([k, v]) => tile(`${k}: requests`, num(v.n), `p50 ${num(v.p50_ms)} ms · p95 ${num(v.p95_ms)} ms`)),
      ...kinds.map(([k, v]) => tile(`${k}: LLM tokens`, num((v.pt || 0) + (v.ct || 0)), `${num(v.calls)} calls, ${num(v.errors)} errors · list price $${(v.cost || 0).toFixed(4)}`))),
    note(d.cost_note),
    card("Requests", "Newest first. Click a row to see the full trace.",
      el("div", { style: "display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap" },
        sel([["", "All kinds"], ["search", "Search"], ["assistant", "Assistant"]], traceKind, (v) => (traceKind = v)),
        sel([["", "All requests"], ["low_confidence", "Low confidence"], ["unresolved", "Unresolved terms"], ["fallback", "LLM fallback"], ["out_of_scope", "Out of scope"], ["zero_results", "Zero results"], ["error", "Errors"]], traceFlag, (v) => (traceFlag = v))),
      (() => {
        const tb = table(["Time", "Kind", "Query", "Read by", "Confidence", "Results", "ms", "LLM calls", "Flags"],
          d.traces.map((t) => [when(t.ts), t.kind, t.query, t.extractor || "—", t.confidence ?? "—", t.n_results ?? "—", num(t.total_ms), num(t.llm_calls),
            [t.fallback ? "fallback" : "", t.unresolved ? `${t.unresolved} unresolved` : "", t.out_of_scope ? "out of scope" : "", t.clarify ? "clarify" : ""].filter(Boolean).join(", ") || "—"]),
          { empty: "No traces in this period yet. Run a search on the store." });
        tb.querySelectorAll("tbody tr").forEach((tr, i) => { if (d.traces[i]) { tr.style.cursor = "pointer"; tr.addEventListener("click", () => open(d.traces[i].id).catch((e) => fail(detail, e))); } });
        return tb;
      })()),
    detail);
}

// ---------- 7. Model Registry ----------
async function models(c) {
  const d = await req("models");
  const tone = { production: "good", "A/B arm": "accent", planned: "", configured: "good", "no API key": "warn", "offline only": "" };
  add(c, card("Models and components", "Everything that scores, retrieves or generates in IntentIQ, with how it was built.",
    table(["Component", "Stage", "Status", "What it is", "Training", "Offline NDCG@10"], d.models.map((m) => [
      el("strong", {}, m.name), m.stage, el("span", { class: `pill ${tone[m.status] ?? ""}` }, m.status), m.type,
      m.weights ? `${m.trained_on}: ${Object.entries(m.weights).map(([k, v]) => `${COMP_LABEL[k] || k} ${Math.round(v * 100)}%`).join(", ")}` : m.trained_on,
      m.offline ? f3(m.offline.ndcg10) : "—"]))));
}

// ---------- 8. Catalog Management ----------
async function catalog(c, state = { category: "laptops", q: "", page: 1 }) {
  const d = await req(`catalog?category=${state.category}&q=${encodeURIComponent(state.q)}&page=${state.page}`);
  const reload = (patch) => catalog(c, { ...state, ...patch }).catch((e) => fail(c, e));
  const qIn = el("input", { class: "input", placeholder: "Search titles…", value: state.q, "aria-label": "Search product titles", maxlength: 80 });
  c.replaceChildren(
    el("form", { class: "ctl", onsubmit: (e) => { e.preventDefault(); reload({ q: qIn.value, page: 1 }); } },
      el("div", { class: "seg", role: "radiogroup", "aria-label": "Category" }, ["laptops", "headphones"].map((k) => el("button", { type: "button", role: "radio", "aria-checked": String(k === state.category), class: k === state.category ? "on" : "", onclick: () => reload({ category: k, page: 1, q: "" }) }, k[0].toUpperCase() + k.slice(1)))),
      qIn, el("button", { class: "btn btn-sm", type: "submit" }, "Search")),
    note(d.note),
    tiles(tile("Products", num(d.count)), tile("Brands", num(d.brands)), tile("Median 2023 price", money(d.price.median), `${money(d.price.min)} to ${money(d.price.max)}`),
      tile("Median rating", d.rating_median.toFixed(1), `${num(d.ratings_total)} ratings in total`)),
    el("div", { class: "two" },
      card("Spec completeness", "Share of products where the field was found in the listing. Missing specs count as not met in ranking.",
        barList(d.fill_rates.map((f) => ({ label: f.field, value: f.filled })), { fmt: (v) => pct(v), best: null })),
      card("Top brands", null, barList(d.top_brands.map((b) => ({ label: b.brand, value: b.count })), { max: d.top_brands[0]?.count || 1, fmt: num, best: null }))),
    card("Products", `${num(d.matches)} ${state.q ? `matching “${state.q}”` : "in this category"}`,
      table(["ASIN", "Title", "Brand", "Price", "Rating", "Missing fields"], d.products.map((p) => [el("code", {}, p.id), p.title, p.brand, money(p.price),
        p.rating ? `${p.rating.toFixed(1)} (${num(p.ratings)})` : "—", p.missing.length ? el("span", { class: "pill warn" }, p.missing.join(", ")) : el("span", { class: "pill good" }, "complete")]), { numeric: [3] }),
      el("div", { class: "pager" }, `Page ${d.page} of ${d.pages}`,
        el("button", { class: "btn btn-sm", disabled: d.page <= 1 || null, onclick: () => reload({ page: d.page - 1 }) }, "Previous"),
        el("button", { class: "btn btn-sm", disabled: d.page >= d.pages || null, onclick: () => reload({ page: d.page + 1 }) }, "Next"))));
}

// ---------- 9. User Analytics ----------
async function analytics(c) {
  const d = await req(`analytics?days=${days}`);
  const top = d.funnel[0].count || 1;
  add(c, daysPicker(() => show("analytics")), note(d.privacy),
    el("div", { class: "two" },
      card("Sessions per day", null, spark(d.daily, "sessions", "sessions")),
      card("Shopping funnel", "Sessions reaching each step, out of all sessions in the period.",
        el("div", { class: "funnel" }, barList(d.funnel.map((f) => ({ label: f.step, value: f.count })), { max: top, fmt: (v) => `${num(v)} · ${pct(v / top)}`, best: null })))),
    card("Daily activity", null, table(["Date", "Sessions", "Searches", "Assistant turns", "Clicks", "Saves", "Compares"],
      [...d.daily].reverse().map((x) => [x.date, num(x.sessions), num(x.searches), num(x.assistant), num(x.clicks), num(x.saves), num(x.compares)]), { numeric: [1, 2, 3, 4, 5, 6] })),
    card("Entry points", "Sessions that used each way of finding products.", table(["Surface", "Sessions"], Object.entries(d.surfaces).map(([k, v]) => [k, num(v)]), { numeric: [1] })));
}

// ---------- 10. System Health ----------
async function health(c) {
  const d = await req("health");
  const h = d.requests, er = h.server_error_rate;
  add(c, note(h.note),
    tiles(tile("Status", el("span", {}, el("span", { class: `status-dot ${er === null || er < 0.01 ? "good" : er < 0.05 ? "warn" : "bad"}` }), er === null || er < 0.01 ? "Healthy" : "Errors"), `up ${dur(h.uptime_s)}`),
      tile("Requests, last hour", num(h.requests)), tile("Server errors, last hour", pct(er, 2)),
      tile("Assistant LLM", d.llm.enabled ? (d.llm.providers.length ? "On" : "No key") : "Off", d.llm.providers.join(", ") || "rules only")),
    card("Latency by endpoint group, last hour", "Server-side time per request, measured in middleware.",
      table(["Group", "Requests", "p50 ms", "p95 ms", "p99 ms", "4xx", "5xx"], h.groups.map((g) => [g.group, num(g.requests), g.p50_ms, g.p95_ms, g.p99_ms, num(g.client_errors), g.server_errors ? el("span", { class: "pill bad" }, num(g.server_errors)) : "0"]), { numeric: [1, 2, 3, 4, 5, 6] })),
    el("div", { class: "two" },
      card("Data files", null, el("dl", { class: "kv" }, Object.entries(d.files).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, bytes(v))]), el("dt", {}, "Products loaded"), el("dd", {}, num(d.catalog.products)))),
      card("Runtime", null, el("dl", { class: "kv" }, el("dt", {}, "Environment"), el("dd", {}, d.runtime.environment), el("dt", {}, "Python"), el("dd", {}, d.runtime.python),
        el("dt", {}, "Secure cookies"), el("dd", {}, d.runtime.secure_cookies ? "yes" : "no (development; set IQ_ENV=production behind HTTPS)"),
        el("dt", {}, "Session limits"), el("dd", {}, `${d.runtime.session_hours} h, ${d.runtime.idle_minutes} min idle`),
        el("dt", {}, "LLM calls since start"), el("dd", {}, `${num(d.llm.calls.calls)} (${num(d.llm.calls.errors)} errors)`)))));
}

// ---------- 11. Security and Audit Logs ----------
async function audit(c) {
  const d = await req("audit");
  const tone = { ok: "good", failed: "bad", denied: "bad", rate_limited: "warn", rejected: "warn" };
  const filter = el("select", { class: "input", "aria-label": "Filter events", onchange: () => draw() },
    [["", "All events"], ["login", "Sign-ins"], ["logout", "Sign-outs"], ["authz", "Denied by role"], ["csrf", "CSRF failures"], ["settings", "Settings changes"], ["user", "Account changes"]].map(([v, t]) => el("option", { value: v }, t)));
  const list = el("div");
  const draw = () => {
    const rows = d.events.filter((e) => !filter.value || e.action.startsWith(filter.value));
    list.replaceChildren(table(["Time", "User", "Action", "Target", "Outcome", "IP", "Detail"], rows.map((e) => [when(e.ts), e.username || "—", e.action, e.target || "—",
      el("span", { class: `pill ${tone[e.outcome] || ""}` }, e.outcome), el("code", {}, e.ip || "—"), e.detail || ""]), { empty: "No matching events." }));
  };
  draw();
  add(c, el("div", { class: "two" },
    card("Controls in place", null, el("ul", { class: "fails" }, d.controls.map((x) => el("li", {}, x)))),
    card("Accounts", "Created and disabled with src/admin_cli.py, never from the browser.", table(["User", "Role", "Status", "Last sign-in"],
      d.users.map((u) => [u.username, el("span", { class: `role ${u.role}` }, u.role), u.active ? "active" : el("span", { class: "pill bad" }, "disabled"), when(u.last_login)])))),
    card("Active sessions", null, table(["User", "Role", "Signed in", "Last active", "Expires", "IP"], d.sessions.map((s) => [s.username, s.role, when(s.created_at), when(s.last_seen), when(s.expires_at), el("code", {}, s.ip)]))),
    card("Audit log", "Last 200 events, newest first.", el("div", { class: "ctl" }, filter), list));
}

// ---------- 12. Settings ----------
async function settings(c) {
  const d = await req("settings");
  const box = el("div");
  const row = (f) => {
    let ctl;
    const save = async (value, input) => {
      input.disabled = true;
      try { const r = await req(`settings/${f.key}`, { method: "PUT", body: { value } }); f.value = r.value; flash(`Saved ${f.key}.`); }
      catch (e) { flash(e.message, true); }
      draw();
    };
    if (f.type === "bool") ctl = el("button", { class: "switch", role: "switch", "aria-checked": String(f.value), "aria-label": f.key, disabled: !d.can_edit || null, onclick: (e) => save(!f.value, e.currentTarget) });
    else if (f.type === "choice") ctl = el("select", { class: "input", style: "width:auto", "aria-label": f.key, disabled: !d.can_edit || null, onchange: (e) => save(e.target.value, e.target) }, f.choices.map((x) => el("option", { value: x, selected: x === f.value || null }, x)));
    else ctl = el("input", { class: "input", style: "width:90px", type: "number", min: f.min, max: f.max, value: f.value, "aria-label": f.key, disabled: !d.can_edit || null, onchange: (e) => save(+e.target.value, e.target) });
    return el("div", { class: "flag" }, el("div", {}, el("code", {}, f.key), f.value !== f.default ? el("span", { class: "pill accent", style: "margin-left:8px" }, "changed") : null), ctl,
      el("div", { class: "help-t" }, f.help), el("div", { class: "meta" }, f.updated_at ? `Last changed by ${f.updated_by} on ${when(f.updated_at)} · default ${f.default}` : `Default ${f.default}`));
  };
  const msg = el("div", { "aria-live": "polite" });
  const flash = (t, bad) => { msg.replaceChildren(el("div", { class: "notice", style: `margin-bottom:12px;${bad ? "border-color:var(--bad)" : ""}` }, t)); setTimeout(() => msg.replaceChildren(), 4000); };
  const draw = () => box.replaceChildren(...d.flags.map(row));
  draw();
  add(c, !d.can_edit ? note("You have the analyst role, so settings are read-only. Ask an admin to change them.") : null, msg,
    card("Feature flags", "Take effect within 5 seconds, without a restart. Every change is written to the audit log.", box));
}

// ---------- shell ----------
const VIEWS = { overview, search: searchIntel, evaluation, experiments, queries, agent, traces, models, catalog, analytics, health, audit, settings };
const LEAD = {
  overview: "How the AI is doing right now: traced requests, latency, LLM usage and cost, held-out quality and its trend.",
  search: "What shoppers search for, where search fails and how results get clicked.",
  evaluation: "Offline relevance evaluation of every retrieval and ranking system, with how each number is computed.",
  experiments: "The live A/B test between rankers, with confidence intervals.",
  queries: "Inspect any query end to end.",
  agent: "How the shopping assistant answers, falls back and is kept grounded.",
  traces: "Every search and assistant turn: how the intent was read, each stage's timing, every LLM call and its cost.",
  models: "Every model and scoring component, with how it was built and how it scores offline.",
  catalog: "Catalog coverage and data quality. Read-only.",
  analytics: "Sessions, funnel and engagement from the event log.",
  health: "Request volume, latency and errors from this server process.",
  audit: "Sign-ins, denied requests and settings changes. Admins only.",
  settings: "Feature flags for the assistant and the ranking experiment.",
};
function fail(c, e) {
  c.replaceChildren(e instanceof Denied
    ? el("div", { class: "panel ins-card denied" }, el("h2", {}, "Admins only"), el("p", { class: "sub" }, `${e.message} You're signed in as ${ME.username} (${ME.role}).`))
    : el("div", { class: "notice" }, icon("info", 16), el("div", {}, el("strong", {}, "Couldn't load this section. "), e.message)));
}
async function show(section, push = false) {
  if (!VIEWS[section]) section = "overview";
  if (push) history.pushState({}, "", `/admin${section === "overview" ? "" : "/" + section}`);
  document.title = `${TITLE[section]} · IntentIQ Console`;
  for (const a of document.querySelectorAll(".side a.nav-i")) a.setAttribute("aria-current", a.dataset.nav === section ? "page" : "false");
  document.querySelector("#title").textContent = TITLE[section];
  const c = document.querySelector("#content");
  c.replaceChildren(el("p", { class: "lead" }, LEAD[section]));
  const holder = el("div", {}, el("div", { class: "skeleton", style: "height:120px;margin-bottom:16px" }), el("div", { class: "skeleton", style: "height:320px" }));
  add(c, holder);
  document.querySelector(".side").classList.remove("open");
  try { const inner = el("div"); await VIEWS[section](inner); holder.replaceWith(inner); }
  catch (e) { fail(holder, e); }
  c.focus({ preventScroll: true });
}
function sectionFromPath() { const s = location.pathname.replace(/^\/admin\/?/, "").split("/")[0]; return s || "overview"; }

async function boot() {
  try { ME = await req("me"); } catch { return; }
  const side = el("aside", { class: "side", "aria-label": "Console navigation" },
    el("a", { class: "logo", href: "/admin", "data-nav": "overview" }, el("span", { class: "logo-mark" }, icon("spark", 15, { stroke: "#fff", "stroke-width": "2.2" })), el("span", {}, "IntentIQ", el("small", {}, "Console"))),
    SECTIONS.map(([group, items]) => [el("h4", {}, group), items.map(([k, t, ic, role]) => el("a", { class: "nav-i", href: `/admin${k === "overview" ? "" : "/" + k}`, "data-nav": k },
      icon(ic, 16), t, role === "admin" && ME.role !== "admin" ? el("span", { class: "lock pill", title: "Admins only" }, "admin") : null))]),
    el("div", { class: "foot" }, el("a", { href: "/", target: "_blank", rel: "noopener" }, "Open the store ↗"), el("div", {}, "Data: Amazon Reviews 2023 (McAuley Lab)")));
  const signOut = el("button", { class: "btn btn-sm", onclick: async () => { try { await req("logout", { body: {} }); } catch {} location.replace("/admin/login"); } }, "Sign out");
  const top = el("header", { class: "top" },
    el("button", { class: "btn btn-sm btn-ghost btn-icon menu-toggle", "aria-label": "Menu", onclick: () => side.classList.toggle("open") }, icon("menu")),
    el("div", {}, el("div", { class: "crumb" }, "IntentIQ Console"), el("h1", { id: "title" }, "")),
    el("div", { class: "who" }, themeButton(),
      ME.autologin ? el("span", { class: "pill warn", title: "Signed in automatically because you're on this computer in development. Set IQ_ADMIN_AUTOLOGIN=0 to turn this off; it never applies in production or from other machines." }, "Local auto sign-in") : null,
      el("span", { class: `role ${ME.role}` }, ME.role), el("span", { class: "uname" }, ME.username), ME.autologin ? null : signOut));
  document.querySelector("#shell").replaceChildren(side, el("div", {}, top, el("main", { class: "content", id: "content", tabindex: "-1" })));
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-nav]");
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || a.target) return;
    e.preventDefault(); show(a.dataset.nav, true);
  });
  window.addEventListener("popstate", () => show(sectionFromPath()));
  show(sectionFromPath());
}
boot();
