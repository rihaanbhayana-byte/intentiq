"""Full-page screenshots of every store page and console section, for before/after design reviews.

    python tools/screenshots.py --base http://127.0.0.1:8000 --out docs/design/after --user NAME --password PASS
    (credentials can also come from IQ_SHOT_USER / IQ_SHOT_PASS; never hard-code them)

Uses Playwright with the locally installed Chrome (channel="chrome"), so no browser download is needed.
Captures desktop (1440 wide) for every page, mobile (390 wide) for the main store pages, and the search page
in light mode. Each page waits for the network to go quiet and for skeleton loaders to disappear.
"""
import argparse
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

FLAGSHIP = "quiet laptop for coding on flights"
STORE = [("home", "/"), ("search", f"/search?q={FLAGSHIP.replace(' ', '%20')}"), ("search-out-of-scope", "/search?q=gaming%20monitor%20144hz"),
         ("assistant", "/assistant"), ("compare", "/compare?ids={ids}"), ("saved", "/saved")]
# "audit" is left out by default: the audit log shows real usernames, emails typed at sign-in and IPs.
CONSOLE = ["overview", "search", "evaluation", "experiments", "queries", "agent", "traces", "models", "catalog",
           "analytics", "health", "settings"]


def settle(page):
    page.wait_for_load_state("networkidle")
    try:
        page.wait_for_function("!document.querySelector('.skeleton, [aria-busy=true]')", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(900)  # let entrance animations finish


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--out", required=True)
    ap.add_argument("--user", default=os.environ.get("IQ_SHOT_USER"))
    ap.add_argument("--password", default=os.environ.get("IQ_SHOT_PASS"))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--include-audit", action="store_true", help="also capture the audit log (contains personal data; never commit it)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", device_scale_factor=1)
        page = ctx.new_page()
        page.goto(a.base + "/")
        # a realistic state: three saved products and a compare tray, picked from a real search
        res = page.request.post(a.base + "/api/search", data=json.dumps({"query": FLAGSHIP, "session_id": "screenshots", "limit": 6}),
                                headers={"content-type": "application/json"}).json()
        ids = [r["id"] for r in res.get("results", [])][:3]
        saved = [{"id": i, "category": "laptops", "saved_at": 0} for i in ids]
        page.evaluate("([s, q]) => { localStorage.setItem('iq_saved', JSON.stringify(s)); localStorage.setItem('iq_compare_q', q); }", [saved, FLAGSHIP])

        def shot(name, path, full=True, mobile=False, light=False, action=None):
            if a.only and name not in a.only:
                return
            pg = page
            if mobile or light:
                c2 = browser.new_context(viewport={"width": 390, "height": 844} if mobile else {"width": 1440, "height": 900},
                                         color_scheme="light" if light else "dark", device_scale_factor=2 if mobile else 1,
                                         storage_state=ctx.storage_state())
                c2.add_init_script(f"try {{ localStorage.setItem('iq_theme', '{'light' if light else 'dark'}'); }} catch (e) {{}}")
                pg = c2.new_page()
            pg.goto(a.base + path)
            settle(pg)
            if action:
                action(pg)
                settle(pg)
            pg.screenshot(path=str(out / f"{name}.png"), full_page=full)
            if pg is not page:
                pg.context.close()
            print("saved", name)

        def chat(pg):
            box = pg.locator("textarea, input[type=text]").first
            box.fill("I need a quiet laptop for coding on flights, under $1,200")
            box.press("Enter")
            pg.wait_for_timeout(6000)

        for name, path in STORE:
            path = path.replace("{ids}", ",".join(ids))
            shot(name, path, action=chat if name == "assistant" else None)
        shot("search-mobile", STORE[1][1], mobile=True)
        shot("home-mobile", "/", mobile=True)
        shot("search-light", STORE[1][1], light=True)
        shot("home-light", "/", light=True)
        shot("compare-light", STORE[4][1].replace("{ids}", ",".join(ids)), light=True)
        shot("console-login", "/admin/login", full=False)
        if a.user and a.password:
            page.goto(a.base + "/admin/login")
            page.request.post(a.base + "/admin/api/login", data=json.dumps({"username": a.user, "password": a.password}),
                              headers={"content-type": "application/json", "origin": a.base})
            for sec in CONSOLE + (["audit"] if a.include_audit else []):
                shot(f"console-{sec}", "/admin" if sec == "overview" else f"/admin/{sec}")
        browser.close()


if __name__ == "__main__":
    main()
