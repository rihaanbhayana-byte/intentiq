import { $, el, api, icon, renderChrome, productCard, getSaved, compareUrl, stateBox } from "./core.js";

renderChrome("/saved");
const main = $("#main");
main.append(el("div", { class: "wrap" },
  el("header", { class: "page-top" },
    el("div", {}, el("div", { class: "eyebrow" }, "Saved products"), el("h1", {}, "Your shortlist"),
      el("p", { class: "sub" }, "Saved in this browser only. Nothing is sent to an account."))),
  el("div", { id: "body" }, el("div", { class: "skeleton", style: "height:320px" }))));

const LABEL = { laptops: "Laptops", headphones: "Headphones" };
async function render() {
  const body = $("#body");
  const saved = getSaved();
  if (!saved.length) {
    body.replaceChildren(el("div", { class: "glass" }, stateBox({ ic: "heart", title: "Nothing saved yet", text: "Tap the heart on any product to keep it here while you decide.",
      actions: [el("a", { class: "btn btn-primary", href: "/" }, "Start browsing")] })));
    return;
  }
  try {
    const d = await api(`/api/products?ids=${saved.map((x) => encodeURIComponent(x.id)).join(",")}`);
    const groups = {};
    for (const p of d.products) (groups[p.category] ||= []).push(p);
    body.replaceChildren(...Object.entries(groups).map(([cat, ps]) => el("section", { class: "saved-group" },
      el("h2", {}, LABEL[cat] || cat, el("span", { class: "sub" }, `${ps.length} saved`), el("span", { style: "flex:1" }),
        ps.length >= 2 ? el("a", { class: "btn btn-sm", href: compareUrl(ps.slice(0, 4).map((p) => p.id)) }, "Compare these") : null),
      el("div", { class: "grid" }, ps.map((p) => productCard(p, { why: false, reqs: false, detail: false }))))));
    if (d.products.length < saved.length) body.append(el("p", { class: "sub" }, `${saved.length - d.products.length} saved item(s) are no longer in the catalog.`));
  } catch (e) { body.replaceChildren(stateBox({ error: true, title: "Couldn't load your saved products", text: e.message, actions: [el("button", { class: "btn", onclick: render }, "Try again")] })); }
}
document.addEventListener("saved:change", () => setTimeout(render, 250));
render();
