# IntentIQ design system: "Aurora"

Direction A from the Phase 1.5 exploration (`design/directions/`), approved and built across every store page and
the console. References: Linear, Raycast, Vercel. Before/after screenshots are kept locally in `docs/design/` (not in git); regenerate them with the command below.

## Principles
- **Dark first, light supported.** `<html data-theme>` is set by `/static/js/theme.js` before first paint (no flash).
  Dark is the default; the sun/moon button in the nav and console stores the choice in `localStorage.iq_theme`.
- **One signature gradient** (`--grad`: violet → electric blue), used only on primary actions, AI elements
  (sparkle marks, "How I read this", score rings, the top pick's border) and highlights. Everything else is neutral.
- **Evidence over decoration.** Every AI surface shows provenance: stated vs inferred chips, "couldn't use" chips,
  a computed confidence meter, green/amber evidence lines, a match score with its breakdown one click away.
- **No one-off styles.** Pages are empty shells (`<main id="main">`) rendered by JS from shared components in
  `app/static/js/core.js`, styled only by `app/static/css/app.css` (+ `admin.css` for the console). A test fails if a
  page ships an inline `<style>` or `style=` attribute.

## Tokens (`app/static/css/app.css`)
| Group | Tokens |
|---|---|
| Surfaces | `--bg`, `--bg-2`, `--bg-3`, `--surface`, `--surface-2`, `--surface-3` (translucent layers on dark) |
| Lines | `--line`, `--line-2`, `--line-3` |
| Text | `--ink`, `--ink-2`, `--muted`, `--faint` |
| Accent | `--grad`, `--grad-soft`, `--grad-border`, `--accent`, `--accent-ink`, `--accent-weak`, `--accent-line` |
| Status | `--good`, `--warn`, `--bad` and their `-weak` fills |
| Product tiles | `--tile`, `--tile-glow`, `--tile-glow-2`, `--raw-blend`, `--raw-dim` |
| Radius | `--r-xs` 6 · `--r-sm` 8 · `--r` 12 · `--r-lg` 16 · `--r-xl` 22 |
| Spacing | `--s1`…`--s8` = 4, 8, 12, 16, 24, 32, 48, 72 px |
| Type | Geist (UI) and Geist Mono (specs, prices in tables, scores), self-hosted variable fonts (OFL) |
| Motion | `--ease` cubic-bezier(.2,.8,.2,1); fade-in with stagger, shimmer skeletons, hover lift; all disabled under `prefers-reduced-motion` |

## Components (`app/static/js/core.js`)
`productCard` (grid), `productRow` (ranked list), `spotlightCard` (top pick with score ring), `scoreRing`,
`matchPill`, `evidence`, `reqBadges` (dashed = inferred), `stateBox` (empty / error / info states), `skeletonRows`,
`themeButton`, quick-view drawer, compare tray. Console: `tile` (KPI), `table` (auto filter box above 8 rows),
`barList`, `spark`, `lineChart`.

## Product imagery
Amazon photos have white backgrounds, which look like stickers on a dark UI. Two layers fix that:

1. **Offline cut-outs** (`src/cutouts.py`): rembg `isnet-general-use` on CPU, trimmed and centred on a 640×640
   transparent canvas with consistent padding, saved as WebP. Laptops are cross-checked against a white-background
   flood fill so bright screens are never punched out. Resumable (manifest + atomic writes), retries downloads.
   Output lives in `data/images/` (git-ignored, ~115 MB for the full catalog). Regenerate:
   ```bash
   pip install -r requirements-images.txt
   python src/cutouts.py              # resumable; re-run any time
   python src/cutouts.py --retry-failed
   ```
   The API adds `cutout: "/media/cutouts/<id>.webp"` to a product when the file exists.
2. **Tiles**: cut-outs sit on a dark tile with a soft radial glow in the accent colour, drop shadow, hover lift.
   Without a cut-out the original photo is shown as `img.raw`: in light mode it multiplies into the tile; in dark mode
   the whole tile becomes a muted neutral surface and the photo multiplies into it, so white never shows as a box.

## Screenshots
`python tools/screenshots.py --base http://127.0.0.1:8000 --out docs/design/after` (Playwright with the local
Chrome; console sections need `IQ_SHOT_USER` / `IQ_SHOT_PASS` for a console account).
