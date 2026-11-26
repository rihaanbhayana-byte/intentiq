import { $, el, api, icon, money, productCard, renderChrome, productImage, stateBox } from "./core.js";

renderChrome("/");
const main = $("#main");

function go(q, cat = "", filters = null) {
  const p = new URLSearchParams({ q });
  if (cat) p.set("cat", cat);
  if (filters && Object.keys(filters).length) p.set("f", JSON.stringify(filters));
  location.href = `/search?${p}`;
}

const input = el("input", { name: "q", "aria-label": "Describe what you need", autocomplete: "off",
  placeholder: "A quiet laptop for coding on long flights, under $1,200…" });
const examples = el("div", { class: "chips", "aria-label": "Example requests" });
const stats = el("div", { class: "stats" });
const meta = el("div", { class: "ask-meta" });

main.append(
  el("section", { class: "home-hero" },
    el("div", { class: "mesh", "aria-hidden": "true" }, el("i"), el("i"), el("i")), el("div", { class: "grid-bg", "aria-hidden": "true" }),
    el("div", { class: "wrap" },
      el("span", { class: "pill-eyebrow" }, el("b", {}, "Intent v2"), "Reads what you said, what it inferred, and what it couldn't use"),
      el("h1", { class: "display" }, "Describe what you need.", el("br"), el("span", { class: "grad-text" }, "We'll find what fits.")),
      el("p", { class: "lede" }, "IntentIQ turns plain language into requirements, ranks real products against them, and shows the evidence behind every pick."),
      el("form", { class: "ask", role: "search", onsubmit: (e) => { e.preventDefault(); const q = input.value.trim(); if (q) go(q); else input.focus(); } },
        el("div", { class: "ask-in" }, icon("sparkle", 20), input,
          el("button", { class: "btn btn-primary btn-lg", type: "submit" }, "Find matches", el("span", { class: "kbd" }, "↵")))),
      meta, examples, stats)),
  el("section", { class: "wrap section", "aria-labelledby": "col-h" },
    el("div", { class: "section-head" }, el("div", {}, el("h2", { id: "col-h" }, "Start from an intent"),
      el("p", { class: "sub" }, "Each one is a rule over the catalog with a live count. Nothing is paid placement."))),
    el("div", { class: "intent-grid", id: "cols" }, Array.from({ length: 8 }, () => el("div", { class: "skeleton", style: "height:280px;border-radius:22px" })))),
  el("div", { id: "sections" }),
  el("section", { class: "wrap section", id: "categories", "aria-labelledby": "cat-h" },
    el("div", { class: "section-head" }, el("div", {}, el("div", { class: "eyebrow" }, "Browse"), el("h2", { id: "cat-h" }, "Shop by category"))),
    el("div", { class: "cat-grid", id: "cats" }, Array.from({ length: 2 }, () => el("div", { class: "skeleton", style: "height:148px;border-radius:22px" })))),
  el("section", { class: "wrap section", "aria-labelledby": "how" },
    el("div", { class: "section-head" }, el("div", {}, el("div", { class: "eyebrow" }, "How it works"), el("h2", { id: "how" }, "Intent first, then evidence"))),
    el("div", { class: "steps" }, [
      ["1", "Reads your intent", "An AI model maps your words to requirements and preferences. Code checks every field, marks what it inferred, and tells you what it couldn't use."],
      ["2", "Searches by meaning and keywords", "Semantic search finds what you mean, keyword search catches exact models, and the two are fused before ranking."],
      ["3", "Ranks on evidence", "Every product is scored on your requirements, preferences and review quality. Misses are shown, not hidden."],
    ].map(([n, t, d]) => el("div", { class: "step glass" }, el("span", { class: "step-n" }, n), el("h3", {}, t), el("p", {}, d))))),
  el("section", { class: "wrap section" }, el("div", { class: "cta" },
    el("div", {}, el("div", { class: "eyebrow" }, "Shopping assistant"),
      el("h2", {}, "Rather talk it through?"),
      el("p", {}, "Tell the assistant who it's for and how they'll use it, then refine: “cheaper”, “lighter”, “exclude HP”, “compare the top three”.")),
    el("a", { class: "btn btn-primary btn-lg", href: "/assistant" }, icon("sparkle", 15), "Start a conversation"))),
);

(async () => {
  try {
    const [m, feat] = await Promise.all([api("/api/meta"), api("/api/featured")]);
    examples.replaceChildren(...m.examples.slice(0, 5).map((q) => el("button", { class: "chip example-chip", type: "button", onclick: () => go(q) }, icon("sparkle", 13), q)));
    const brands = m.categories.reduce((a, c) => a + c.brands, 0);
    meta.replaceChildren(el("span", {}, `${m.total.toLocaleString()} products`), el("span", {}, "·"),
      el("span", {}, m.categories.map((c) => c.label).join(" and ")), el("span", {}, "·"), el("span", {}, "Every pick explained"));
    stats.replaceChildren(
      el("div", {}, el("b", {}, m.total.toLocaleString()), "real products"),
      el("div", {}, el("b", {}, brands.toLocaleString()), "brands"),
      el("div", {}, el("b", {}, "120"), "held-out test queries"),
      el("div", {}, el("b", {}, "0"), "paid placements"));
    $("#cols").replaceChildren(...feat.collections.map((c) => el("button", { class: "intent-card fade-in", type: "button", onclick: () => go(c.query, c.category, c.filters),
      "aria-label": `${c.prompt}. ${c.count} products` },
      el("div", { class: "col-img" }, productImage({ image: c.image, cutout: c.cutout, category: c.category })),
      el("span", { class: "ic-prompt" }, c.prompt),
      el("span", { class: "ic-meta" }, el("span", {}, c.title), el("b", {}, `${c.count.toLocaleString()} fit →`)))));
    const catBlurb = { laptops: "From $200 Chromebooks to creator workstations. Memory, weight, screen and graphics.",
      headphones: "Earbuds, over-ear and studio headphones. Type, connection and noise cancelling." };
    const cover = (cat) => feat.collections.find((c) => c.category === cat && (c.cutout || c.image)) || {};
    $("#cats").replaceChildren(...m.categories.map((c) => el("a", { class: "cat-card glass", href: `/search?q=${encodeURIComponent(c.id === "laptops" ? "laptop" : "headphones")}&cat=${c.id}` },
      el("div", { class: "col-img" }, productImage({ ...cover(c.id), category: c.id })),
      el("div", {}, el("h3", {}, c.label), el("p", {}, catBlurb[c.id] || ""),
        el("div", { class: "cat-meta" }, `${c.count.toLocaleString()} products · ${c.brands} brands · ${money(c.price_min)}–${money(c.price_max)}`)),
      icon("arrow", 18, { style: "color:var(--faint)" }))));
    $("#sections").replaceChildren(...feat.sections.map((s) => el("section", { class: "wrap section", "aria-label": s.title },
      el("div", { class: "section-head" }, el("div", {}, el("h2", {}, s.title), el("p", { class: "sub" }, s.subtitle)),
        el("button", { class: "btn btn-sm", onclick: () => go(s.category === "laptops" ? "laptop" : "headphones", s.category, s.filters) }, "See all", icon("arrow", 14))),
      el("div", { class: "rail" }, s.products.map((p) => productCard(p, { why: false, reqs: false, detail: false, compact: true }))))));
  } catch (e) {
    $("#cols").replaceChildren(stateBox({ error: true, title: "Couldn't load the catalog", text: e.message,
      actions: [el("button", { class: "btn", onclick: () => location.reload() }, "Try again")] }));
    $("#cats").replaceChildren();
  }
})();
input.focus();
