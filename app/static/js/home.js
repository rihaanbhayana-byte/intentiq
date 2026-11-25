import { $, el, api, icon, money, productCard, renderChrome, productImage, toast } from "./core.js";

renderChrome("/");
const main = $("#main");

function go(q, cat = "", filters = null) {
  const p = new URLSearchParams({ q });
  if (cat) p.set("cat", cat);
  if (filters && Object.keys(filters).length) p.set("f", JSON.stringify(filters));
  location.href = `/search?${p}`;
}

const input = el("input", { name: "q", "aria-label": "Describe what you're looking for", autocomplete: "off",
  placeholder: "e.g. a light laptop for my MBA with some video editing, under $1,000" });
const examples = el("div", { class: "chips", style: "justify-content:center;margin-top:18px" });
const stats = el("div", { class: "hero-stats" });

main.append(
  el("section", { class: "hero" }, el("div", { class: "wrap narrow" },
    el("div", { class: "eyebrow" }, "Intelligent product discovery"),
    el("h1", {}, "Find what fits your life."),
    el("p", { class: "lede" }, "Describe what you need in your own words. IntentIQ works out the requirements behind it, ranks real products against them, and tells you why each one made the list, including where it falls short."),
    el("form", { class: "searchbar", role: "search", onsubmit: (e) => { e.preventDefault(); const q = input.value.trim(); if (q) go(q); else input.focus(); } },
      icon("search", 20, { style: "color:var(--muted)" }), input,
      el("button", { class: "btn btn-primary", type: "submit" }, "Search")),
    examples,
    el("p", { class: "assist-link" }, "Not sure what you need? ", el("a", { href: "/assistant" }, "Talk it through with the shopping assistant →")),
    stats)),
  el("section", { class: "wrap", id: "banner", "aria-label": "Featured search" }),
  el("section", { class: "wrap section", "aria-labelledby": "col-h" },
    el("div", { class: "section-head" }, el("div", {}, el("h2", { id: "col-h" }, "Try asking for…"),
      el("p", { class: "sub" }, "Each collection is a rule over the catalog, with live counts. Nothing is hand-picked."))),
    el("div", { class: "col-grid", id: "cols" }, Array.from({ length: 8 }, () => el("div", { class: "skeleton", style: "height:210px;border-radius:14px" })))),
  el("div", { id: "sections" }),
  el("section", { class: "wrap section", id: "categories", "aria-labelledby": "cat-h" },
    el("div", { class: "section-head" }, el("div", {}, el("div", { class: "eyebrow" }, "Browse"), el("h2", { id: "cat-h" }, "Shop by category"))),
    el("div", { class: "cat-grid", id: "cats" }, Array.from({ length: 2 }, () => el("div", { class: "skeleton", style: "height:150px;border-radius:14px" })))),
  el("section", { class: "wrap section", "aria-labelledby": "how" },
    el("h2", { id: "how", class: "sr-only" }, "How IntentIQ works"),
    el("div", { class: "steps" }, [
      ["1", "Understands your need", "“Video editing” becomes 16 GB+ RAM. “Long flights” becomes noise cancelling. Your budget becomes a hard limit."],
      ["2", "Searches by meaning and keywords", "Semantic search finds what you mean, keyword search catches exact models, and the two are fused."],
      ["3", "Ranks and explains", "Every product is scored on your requirements, preferences and review quality, with the reasons shown."],
    ].map(([n, t, d]) => el("div", { class: "step" }, el("span", { class: "step-n" }, n), el("h3", {}, t), el("p", {}, d))))),
  el("section", { class: "wrap section" }, el("div", { class: "cta" },
    el("div", {}, el("div", { class: "eyebrow", style: "color:#c7cbf7" }, "Shopping assistant"),
      el("h2", {}, "Rather talk it through?"),
      el("p", {}, "Tell the assistant who it's for and how they'll use it. Then refine as you go: “cheaper”, “lighter”, “exclude HP”, “compare the top three”.")),
    el("a", { class: "btn btn-lg", href: "/assistant" }, icon("chat", 16), "Start a conversation"))),
);

(async () => {
  try {
    const [meta, feat] = await Promise.all([api("/api/meta"), api("/api/featured")]);
    examples.replaceChildren(...meta.examples.slice(0, 5).map((q) => el("button", { class: "chip example-chip", type: "button", onclick: () => go(q) }, q)));
    stats.replaceChildren(
      el("span", {}, el("strong", {}, meta.total.toLocaleString()), " products"),
      el("span", {}, el("strong", {}, meta.categories.length), " categories"),
      el("span", {}, el("strong", {}, meta.categories.reduce((a, c) => a + c.brands, 0).toLocaleString()), " brands"),
      el("span", {}, "2023 Amazon data, ", el("a", { href: "#about" }, "about the data")));
    const catIcon = { laptops: "laptop", headphones: "headphones" };
    const catBlurb = { laptops: "From $200 Chromebooks to creator workstations. Filter by memory, weight, screen and graphics.",
      headphones: "Earbuds, over-ear and studio headphones. Filter by type, connection and noise cancelling." };
    $("#cats").replaceChildren(...meta.categories.map((c) => el("a", { class: "cat-card", href: `/search?q=${encodeURIComponent(c.id === "laptops" ? "laptop" : "headphones")}&cat=${c.id}` },
      el("span", { class: "cat-icon" }, icon(catIcon[c.id] || "spark", 26)),
      el("div", {}, el("h3", {}, c.label), el("p", {}, catBlurb[c.id] || ""),
        el("div", { class: "cat-meta" }, `${c.count.toLocaleString()} products · ${c.brands} brands · ${money(c.price_min)}–${money(c.price_max)} (2023 prices)`)),
      icon("arrow", 18, { class: "cat-arrow" }))));
    const star = feat.sections[0] && feat.sections[0].products.find((p) => p.image) || null;
    const lead = feat.collections.find((c) => c.id === "ultralight") || feat.collections[0];
    if (lead) $("#banner").replaceChildren(el("button", { class: "banner", type: "button", onclick: () => go(lead.query, lead.category, lead.filters) },
      el("div", { class: "banner-text" }, el("span", { class: "try" }, "Try it"), el("h2", {}, lead.prompt),
        el("p", {}, `${lead.count.toLocaleString()} matching products, ranked against what you need and explained.`),
        el("span", { class: "btn btn-primary banner-cta" }, "See the picks", icon("arrow", 16))),
      el("div", { class: "banner-img" }, productImage({ image: lead.image || (star && star.image), category: lead.category }))));
    $("#cols").replaceChildren(...feat.collections.map((c) => el("button", { class: "col-card", type: "button", onclick: () => go(c.query, c.category, c.filters),
      "aria-label": `${c.prompt}. ${c.count} products` },
      el("div", { class: "col-img" }, productImage({ image: c.image, category: c.category })),
      el("div", { class: "col-text" }, el("span", { class: "col-prompt" }, c.prompt),
        el("span", { class: "col-meta" }, `${c.title} · ${c.count.toLocaleString()} products`)))));
    $("#sections").replaceChildren(...feat.sections.map((s) => el("section", { class: "wrap section", "aria-label": s.title },
      el("div", { class: "section-head" }, el("div", {}, el("h2", {}, s.title), el("p", { class: "sub" }, s.subtitle)),
        el("button", { class: "btn btn-sm", onclick: () => go(s.category === "laptops" ? "laptop" : "headphones", s.category, s.filters) }, "See all", icon("arrow", 14))),
      el("div", { class: "rail" }, s.products.map((p) => productCard(p, { why: false, reqs: false, detail: false, compact: true }))))));
  } catch (e) {
    toast(e.message);
    $("#cats").replaceChildren(el("div", { class: "state" }, el("h3", {}, "Couldn't load the catalog"), el("p", {}, e.message)));
    $("#cols").replaceChildren();
  }
})();
input.focus();
