import { $, el, api, icon, money, productCard, renderChrome, sid, toast, compareUrl, productImage, specValue, reqBadges, stateBox, openProduct, matchScore } from "./core.js";

renderChrome("/assistant");
const main = $("#main");
let reset = true, busy = false, products = [], category = null, searchText = [];
const STARTERS = ["Something good for my dad", "A laptop for my MBA with some video editing, under $1,000",
  "Something to block noise on long flights", "Wireless earbuds for the gym under $50"];

const log = el("div", { class: "log", role: "log", "aria-live": "polite", "aria-label": "Conversation" });
const suggest = el("div", { class: "chips suggest", "aria-label": "Suggestions" });
const input = el("textarea", { rows: 1, maxlength: 500, "aria-label": "Message", placeholder: "Ask, or refine: cheaper, lighter, exclude HP…" });
const sendBtn = el("button", { class: "btn btn-primary btn-icon", type: "submit", "aria-label": "Send" }, icon("arrow", 17));
const modeTag = el("span", { class: "tag" }, "Ready");
const prefsBox = el("div", { class: "chips", "aria-label": "Your preferences" });
const cmpBox = el("div", { id: "cmp-inline" });
const recos = el("div", { class: "recos", "aria-live": "polite" });
const recoHead = el("div", { class: "reco-head" });
const tabs = el("div", { class: "tabs", role: "tablist" });

main.append(el("div", { class: "split" },
  el("section", { class: "chat-col", id: "chat-panel", "aria-label": "Conversation" },
    el("div", { class: "chat-head" }, el("div", {}, el("h1", {}, icon("sparkle", 16), "Assistant"), el("p", { class: "sub" }, "Researches, compares and explains. Refine as you go.")),
      el("div", { style: "display:flex;gap:8px;align-items:center" }, modeTag,
        el("button", { class: "btn btn-sm", onclick: newChat }, "New chat"))),
    log, suggest,
    el("form", { class: "composer", onsubmit: (e) => { e.preventDefault(); send(input.value); } }, el("div", { class: "composer-in" }, input, sendBtn)),
    el("p", { class: "fine" }, "Answers use only products in the 2023 catalog. Prices are historical.")),
  el("section", { class: "reco-col", id: "reco-panel", "aria-label": "Recommendations" },
    recoHead, prefsBox, cmpBox, recos)));
main.prepend(tabs);

input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input.value); } });
input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 140) + "px"; });

function renderTabs() {
  const sel = document.body.dataset.tab || "chat";
  tabs.replaceChildren(...[["chat", "Chat"], ["reco", `Products${products.length ? ` (${products.length})` : ""}`]].map(([k, t]) =>
    el("button", { role: "tab", "aria-selected": String(sel === k), onclick: () => { document.body.dataset.tab = k; renderTabs(); } }, t)));
}

function bubble(role, content, meta) {
  const b = el("div", { class: `msg ${role} fade-in` }, role === "bot" ? el("span", { class: "avatar", "aria-hidden": "true" }, icon("spark", 14, { stroke: "#fff", "stroke-width": "2.2" })) : null,
    el("div", {}, el("div", { class: "bubble" }, content), meta ? el("div", { class: "meta" }, icon("check", 12), meta) : null));
  log.append(b);
  log.scrollTop = log.scrollHeight;
  return b;
}
function richText(text) {
  text = text.replace(/\(\s*ref\.?\s*#?\s*(\d{1,2})\s*\)|\bref\.?\s*#?\s*(\d{1,2})\b/gi, (_, a, b) => `[${a || b}]`); // "(ref 1)" -> [1]
  // [3] becomes a button that scrolls to product 3; **bold** is rendered; other markdown symbols are dropped.
  return text.split("\n").map((l) => l.replace(/^\s*(#{1,4}\s+|[-*•]\s+)/, "")).filter((l) => l.trim()).map((line) =>
    el("p", {}, line.split(/(\*\*[^*]+\*\*|\[\d{1,2}\])/).map((part) => {
      const m = part.match(/^\[(\d{1,2})\]$/);
      if (m) return el("button", { class: "ref", type: "button", "aria-label": `Show product ${m[1]}`, onclick: () => focusRef(+m[1]) }, m[1]);
      const b = part.match(/^\*\*([^*]+)\*\*$/);
      return b ? el("strong", {}, b[1]) : part.replace(/\*\*/g, "");
    })));
}
// Reveal the reply word by word (the reply is complete and already verified; this is presentation only).
function stream(node, text) {
  const words = text.replace(/\*\*/g, "").split(/(\s+)/);
  const caret = el("span", { class: "caret" });
  const span = el("span");
  node.replaceChildren(span, caret);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return Promise.resolve();
  const per = Math.max(8, Math.min(28, 1100 / Math.max(1, words.length)));
  return new Promise((res) => {
    let i = 0;
    const tick = () => { span.textContent += words.slice(i, i + 2).join(""); i += 2; log.scrollTop = log.scrollHeight; if (i < words.length) setTimeout(tick, per); else res(); };
    tick();
  });
}
function inlineCards(ps) {
  return el("div", { class: "inline-cards" }, ps.map((p, i) => el("button", { class: "mini", type: "button", onclick: () => openProduct(p.id, searchText.join(". ")), "aria-label": `Product ${i + 1}: ${p.title}` },
    el("div", { class: "media" }, productImage(p)),
    el("span", { class: "mt" }, el("b", { class: "mono" }, `[${i + 1}] `), p.title),
    el("span", { class: "mp" }, money(p.price), matchScore(p) !== null ? el("i", {}, `${matchScore(p)} match`) : null))));
}
function focusRef(n) {
  const card = $(`.recos article:nth-of-type(${n})`);
  if (!card) return;
  document.body.dataset.tab = "reco"; renderTabs();
  for (const c of document.querySelectorAll(".recos .card.focus")) c.classList.remove("focus");
  card.classList.add("focus"); card.scrollIntoView({ behavior: "smooth", block: "center" });
}

function suggestions() {
  let items = STARTERS;
  if (products.length) {
    const brands = [...new Set(products.slice(0, 3).map((p) => p.brand).filter(Boolean))];
    items = ["Show me cheaper alternatives", category === "laptops" ? "I prefer something lighter" : "Which one has better battery life?",
      brands[0] ? `Exclude ${brands[0]}` : null, "Compare the top three", "Why is #1 recommended?", category === "laptops" ? "Which one has better battery life?" : "Which is cheapest?"].filter(Boolean);
  }
  suggest.replaceChildren(...[...new Set(items)].map((t) => el("button", { class: "chip", type: "button", onclick: () => send(t) }, t)));
}

async function send(text) {
  text = (text || "").trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true; input.value = ""; input.style.height = "auto";
  bubble("user", text);
  const stepText = el("span", {}, "Reading your request…");
  const typing = bubble("bot", el("span", { class: "thinking", "aria-label": "Thinking" }, el("span", { class: "orb" }), stepText));
  const steps = ["Reading your request…", "Searching the catalog…", "Ranking against your needs…", "Checking every claim…"];
  let si = 0; const ticker = setInterval(() => { si = Math.min(si + 1, steps.length - 1); stepText.textContent = steps[si]; }, 900);
  try {
    const d = await api("/api/assistant/chat", { message: text, session_id: sid, reset });
    reset = false;
    clearInterval(ticker); typing.remove();
    const metaBits = [d.mode === "results" ? "Answered from the products shown" : "Every product and price checked against the catalog"];
    if (d.guard) metaBits.push("replaced an answer we couldn't verify");
    const msg = bubble("bot", el("span"), null);
    await stream(msg.querySelector(".bubble"), d.reply);
    msg.querySelector(".bubble").replaceChildren(...richText(d.reply));
    msg.lastChild.append(el("div", { class: "meta" }, icon("check", 12), metaBits.join(" · ")));
    if (d.updated && d.products && d.products.length && !d.clarify) msg.lastChild.append(inlineCards(d.products.slice(0, 3)));
    if (d.mode !== "results") modeTag.className = `tag ${d.mode === "llm" ? "ai" : ""}`;
    if (d.mode !== "results") modeTag.replaceChildren(el("span", { class: "dot" }), d.mode === "llm" ? "AI assistant" : "Quick mode");
    if (d.mode !== "results") modeTag.title = d.mode === "llm" ? "Answers are written by an AI model and checked against the catalog." : "The AI model is busy or off, so answers come from fast built-in rules. Results are still from the catalog.";
    if (d.updated) searchText.push(text);
    renderRight(d);
    if (d.focus_ref) setTimeout(() => focusRef(d.focus_ref), 150);
    if (d.compare_ids && d.compare_ids.length >= 2) showCompare(d.compare_ids);
  } catch (e) {
    clearInterval(ticker); typing.remove();
    bubble("bot", el("p", {}, `Sorry, something went wrong: ${e.message}`));
  } finally { busy = false; sendBtn.disabled = false; suggestions(); input.focus(); }
}

function renderRight(d) {
  category = d.category || category;
  products = d.products || [];
  renderTabs();
  recoHead.replaceChildren(el("div", {}, el("h2", {}, products.length ? `${products.length} picks for you` : "Recommendations"),
    el("p", { class: "sub" }, products.length ? "Ranked against your requirements. Click a [number] in the chat to jump to it." : "Products appear here as soon as the assistant searches.")),
    products.length ? el("a", { class: "btn btn-sm", href: compareUrl(products.slice(0, 3).map((p) => p.id)), onclick: () => { try { localStorage.setItem("iq_compare_q", searchText.join(". ")); } catch {} } }, "Compare top 3") : "");
  prefsBox.replaceChildren(...(d.chips || []).map(prefChip));
  if (!products.length) { recos.replaceChildren(stateBox({ title: "Picks appear here", text: "Tell the assistant what you're shopping for. It searches, ranks and explains, and you can refine as you go." })); return; }
  recos.replaceChildren(...products.map((p) => productCard(p, { query: searchText.join(". "), rank: p.position })));
}

function prefChip(c) {
  const remove = async (key) => {
    try { renderRight({ ...(await api("/api/assistant/prefs", { session_id: sid, remove: [key] })) }); bubble("bot", el("p", {}, `Removed “${c.label}” and updated the results.`)); suggestions(); }
    catch (e) { toast(e.message); }
  };
  const x = (key) => el("button", { class: "x", type: "button", "aria-label": `Remove ${c.label}`, onclick: () => remove(key) }, icon("close", 13));
  if (c.kind === "budget") {
    const inp = el("input", { class: "inline", type: "number", min: "1", step: "50", value: Math.round(c.value), "aria-label": "Budget in dollars" });
    inp.addEventListener("change", async () => { const n = parseFloat(inp.value); if (!(n > 0)) return;
      try { renderRight(await api("/api/assistant/prefs", { session_id: sid, set: { max_price: n } })); bubble("bot", el("p", {}, `Budget set to ${money(n)}. Results updated.`)); } catch (e) { toast(e.message); } });
    return el("span", { class: "chip pref" }, "Under $", inp, x("max_price"));
  }
  if (c.kind === "exclude_brand") return el("span", { class: "chip pref" }, c.label, x(`brand:${c.key}`));
  if (c.kind === "requirement" || c.kind === "priority") return el("span", { class: `chip pref ${c.source === "inferred" ? "inferred" : "stated"}`, title: c.source === "inferred" ? "Inferred from what you said" : "You asked for this" }, c.label, x(c.key));
  return el("span", { class: "chip pref soft", title: "From what you said. Say “not for gaming” to change it." }, c.label);
}

async function showCompare(ids) {
  cmpBox.replaceChildren(el("div", { class: "skeleton", style: "height:200px;margin-bottom:16px" }));
  try {
    const d = await api("/api/compare", { ids, query: searchText.join(". "), session_id: sid });
    const keys = d.products[0].specs.map((s) => s.key);
    cmpBox.replaceChildren(el("div", { class: "cmp-mini glass fade-in" },
      el("div", { class: "cmp-mini-head" }, el("strong", {}, "Side by side"), el("span", { style: "flex:1" }),
        el("a", { class: "btn btn-sm", href: compareUrl(ids) }, "Full comparison"), el("button", { class: "btn btn-sm btn-ghost btn-icon", "aria-label": "Close comparison", onclick: () => cmpBox.replaceChildren() }, icon("close", 14))),
      el("div", { class: "table-scroll" }, el("table", { class: "cmp-table" },
        el("thead", {}, el("tr", {}, el("th", {}), d.products.map((p) => el("th", { scope: "col" },
          el("div", { class: "cmp-img" }, productImage(p)), el("div", { class: "cmp-name" }, p.title), p.id === d.recommendation.id ? el("span", { class: "tag ai", title: `Best match for your request: it ${d.recommendation.reasons.join(", ")}` }, "Best match") : null)))),
        el("tbody", {},
          el("tr", {}, el("th", { scope: "row" }, "2023 price"), d.products.map((p) => el("td", {}, money(p.price)))),
          el("tr", {}, el("th", { scope: "row" }, "Rating"), d.products.map((p) => el("td", {}, `${p.rating ?? "—"} (${p.reviews.toLocaleString()})`))),
          keys.slice(0, 7).map((k) => el("tr", {}, el("th", { scope: "row" }, d.products[0].specs.find((s) => s.key === k).label),
            d.products.map((p) => { const v = specValue(p.specs.find((s) => s.key === k)); return el("td", {}, v ?? el("span", { class: "na" }, "Not listed")); }))),
          el("tr", {}, el("th", { scope: "row" }, "Your requirements"), d.products.map((p) => el("td", {}, reqBadges(p.requirements) ?? "—")))))),
      el("p", { class: "rec-line" }, el("strong", {}, "Best match for your request: "), d.recommendation.title.length > 72 ? d.recommendation.title.slice(0, 70).replace(/\s+\S*$/, "") + "…" : d.recommendation.title, ". It ", d.recommendation.reasons.join(", "),
        d.recommendation.tradeoffs.length ? `. Trade-off: it ${d.recommendation.tradeoffs.join(", ")}.` : ".")));
    document.body.dataset.tab = "reco"; renderTabs();
    cmpBox.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { cmpBox.replaceChildren(el("div", { class: "notice" }, e.message)); }
}

function newChat() {
  reset = true; products = []; category = null; searchText = [];
  log.replaceChildren(); cmpBox.replaceChildren();
  bubble("bot", el("p", {}, "Hi! What are you shopping for? Tell me who it's for and how they'll use it. A budget helps too."));
  renderRight({ chips: [], products: [] }); suggestions();
  modeTag.className = "tag"; modeTag.textContent = "Ready";
  input.focus();
}

newChat();
api("/api/meta").then((m) => { modeTag.replaceChildren(el("span", { class: "dot" }), m.llm ? "AI available" : "Rule-based (no AI key)"); if (m.llm) modeTag.className = "tag ai"; }).catch(() => {});
const q0 = new URLSearchParams(location.search).get("q");
if (q0) send(q0);
