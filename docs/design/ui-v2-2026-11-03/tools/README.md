# Mockup render harness

Deterministic screenshots of the static HTML mockups in `../screens-src/`, at
the two fixed product sizes:

| CSS viewport | Device pixels @2× | Default output |
| --- | --- | --- |
| 1024 × 700 | **2048 × 1400** | `../screens/<stage>-1024.png` |
| 1280 × 800 | **2560 × 1600** | `../screens/<stage>-1280.png` |

`render.sh` validates the PNG dimensions after every capture. A wrong size or a
missing file fails the run instead of leaving a plausible-looking bad image.

## Quick start

Run from the design folder (`docs/design/ui-v2-2026-11-03/`):

```bash
# Both sizes; stage name becomes the output basename
./tools/render.sh screens-src/app.html --stage capture-ready \
  --query "page=capture&state=ready"
# -> screens/capture-ready-1024.png  (2048 × 1400)
# -> screens/capture-ready-1280.png  (2560 × 1600)

# One size only
./tools/render.sh screens-src/app.html --stage frame-editor \
  --query "page=editor" --size 1024x700
```

All eight stages:

```bash
while IFS='|' read -r stage query; do
  [ -n "$stage" ] || continue
  ./tools/render.sh screens-src/app.html --stage "$stage" --query "$query" || exit 1
done <<'STAGES'
capture-ready|page=capture&state=ready
capture-countdown|page=capture&state=countdown
capture-review|page=capture&state=review
capture-save-error|page=capture&state=save-error
frame-editor|page=editor
events|page=events
sessions|page=sessions
camera|page=camera
STAGES
```

## How it works

`render.sh` calls `tools/shot.mjs`, which spawns Chrome with the DevTools
Protocol enabled and uses `Emulation.setDeviceMetricsOverride` to set the layout
viewport to exactly 1024 × 700 or 1280 × 800 at device scale 2. It waits for the
load event, `document.fonts.ready`, every `img.decode()`, and a settle delay,
then uses `Page.captureScreenshot` from the surface. No cropping and no
stitching are involved.

This matters on macOS: Chrome's `--headless=new --window-size=1024,700
--screenshot=...` subtracts 87 px of window chrome from the layout viewport,
even though the PNG is still 2048 × 1400. That yields a page laid out 613 px
tall inside a 700 px image and clips the status line. Do **not** use the CLI
`--screenshot` pipeline for these mockups.

## Options

```
--out DIR        Output directory (default: <design>/screens)
--base NAME      Output basename (default: input filename without .html)
--stage NAME     Alias for --base -> screens/<stage>-1024.png / -1280.png
--query Q        Page query string; overrides any ?query on the page spec.
                 A leading "?" is optional; quote it in the shell.
--url URL        file:// URL to render (instead of a path positional)
--size WxH       Render only this size; repeatable. Replaces the defaults.
--width N        One custom width (requires --height)
--height N       One custom height (requires --width)
--scale N        Device scale factor (default 2)
--budget MS      Extra settle time after fonts/images load (default 300)
--keep-profile   Keep the throwaway Chrome profile + logs (debugging)
-h, --help       Usage
```

Environment: `CHROME_BIN` (default: `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`),
`NODE_BIN` (default: `node`), `RENDER_TIMEOUT` (watchdog seconds per screenshot,
default 30), `RENDER_VERBOSE=1` (print the exact URL per size).

Page paths resolve relative to the CWD, then under `<design>/screens-src/`
(with or without `.html`), then `<design>/…`, or as a `file://` URL. Anything
after `?` is a query string, not part of the path.

## Page constraints

- **Viewport-fixed.** Keep `html, body { width: 100%; height: 100%;
  overflow: hidden; }` and lay out to `100vw/100vh`. The harness does not scroll
  or stitch; if content overflows the page, it is cropped.
- **Local assets only.** Pages run from `file://` with file access enabled, so
  local `<img>`, `@font-face`, CSS and JS work. Avoid network fetches; they make
  captures non-deterministic.
- **Fonts.** Link `../assets/fonts/fonts.css` (relative from `screens-src/`) or
  use relative `@font-face` URLs. `font-display: block` is intentional: a
  screenshot must never silently capture fallback type.
- **State is query-driven.** `screens-src/app.html` reads `page` and `state`
  synchronously on load; no long timers are needed for a capture.

## Self-test

`tools/selftest.sh` checks the toolchain and renders `tools/probe.html` at both
sizes plus a query-string variant. Probe captures live in `tools/probe-out/`.
They are harness evidence, not design deliverables.

```bash
./tools/selftest.sh
```
