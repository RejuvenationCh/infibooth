# InfiBooth 2.0 — implementation report

Status: implemented in the working tree, tested, packaged after this report.
Version: 2.0.0. Specs: repo-root `design.md`, `restrictions.md`,
`deepseek_prompt.md`. Phase 0 framework map: `PHASE-0-AUDIT.md`.

## What changed

- **Shared shell** — dark neutral chrome, text navigation, real active-event and
  camera-status context, per-workspace status line, compact layout at 1024×700.
  Windowed by default; no fullscreen requirement.
- **Capture** — image-first black stage with real camera feed (letterboxed, never
  distorted), live/review/error states, dynamic N-of-N count, take strip, real
  frame proof, readable primary/retake/cancel actions. Synthetic camera exists
  only in `--operator-screenshot` acceptance mode and is labelled in the UI.
- **Frame Editor** — Photoshop-style dark three-pane workspace: compact toolbar,
  context bar, layers, artboard, contextual inspector. Every existing editor
  control, label, shortcut, crop/layer/save/recovery behaviour is retained.
- **Events** — project-oriented dark workspace with real event cards, active
  state, docket sections for details/timing/filters/branding/layouts/preflight.
  All existing fields, validation and persistence are retained.
- **Sessions** — read-only dark photographic archive: event filter, chronological
  rows with three-slot proof, selected final collage in the centre, metadata and
  safe Finder/QR actions in the inspector. Missing outputs are explicit.
- **Camera** — setup/diagnostics page with selected model/backend/port, true
  connection state, retry, form, collapsible advanced diagnostics and existing
  Save + reconnect path. Disconnected state is honest.
- **Typography** — 12 px functional floor, 13–14 px controls, 20–24 px workspace
  headings; Montserrat UI + IBM Plex Mono for IDs/technical values. Type scales
  from real window height; `INFIBOOTH_FONT_SCALE` allows simulation.
- **Fonts/assets** — bundled OFL Montserrat/IBM Plex Mono (and Barlow files kept
  for the earlier design; no runtime dependency on them).

## Verification

- Default suite: **1266 passed, 98 skipped**.
- Widget-enabled suite (`PHOTOBOOTH_KIVY_WIDGET_TESTS=1`, `KIVY_GL_BACKEND=mock`):
  **1356 passed, 8 skipped**.
- Packaging: **17 passed, 7 skipped**.
- Capture/workspace targeted: 28 passed. Display settings: 3 passed.
- All verification was headless; no windows were shown during tests/captures.
- Native screenshots: `docs/screenshots/operator-{capture,editor,events,sessions,camera}-{1024x700,1280x800}.png`.

## Honest limitations

- The Sony ZV-E10 is not detected on this machine. Physical capture was not
  re-verified; screenshot mode uses a clearly labelled synthetic camera.
- The host display is 1280×800, so 1512×982 and 1920×1080 windows cannot be
  captured here. Layout/type scaling is exercised by the window-height scale and
  `INFIBOOTH_FONT_SCALE` simulations; pixel-level proof at those sizes is
  deferred.
- Sessions source-photo thumbnails are not decoded for every row; the selected
  collage and metadata are shown, and the archive remains read-only. This avoids
  scanning hundreds of session directories or decoding large images eagerly.
- Editor modal dialogs retain the existing light dialog surface because the
  current contrast tests and native dialog behaviour depend on it; the editor
  workspace itself is dark.
- No camera backend, capture protocol, renderer, layout schema, session store or
  production photo data was changed.

## Artifact

- Version: 2.0.0; build id `e21ce25`, commit `e21ce25`, built from clean HEAD.
- `dist/InfiBooth-2.0.0-arm64.dmg` — SHA-256 `ad6cc35e21891c91a249f7868700bd61ae1599d876843927f46a33188b028755`
- `dist/InfiBooth-2.0.0-arm64.zip` — SHA-256 `0ec84b122f9b11b49265c0ba434a38ecde6680aaf1264ab5d4866db5bb505a30`
- DMG read-only self-test passed; installed to `/Applications/InfiBooth.app`.
- Signing: ad-hoc only; Gatekeeper assessment rejected as expected. Not
  distribution-ready without Developer ID/notarization.
- Installed bundle verifies version 2.0.0/build `e21ce25` and its headless
  `--operator-screenshot` path returns `ok: true`.

## Alignment and Sony support pass (2026-11-04)

- Shared geometry moved into `libs/ui_layout.py`: `PAGEBAR_H=56`, `TOOLBAR_H=40`,
  `CONTROL_H=34`, `HEADER_H=52`, `HEADER_COMPACT_H=44`, `LABEL_COL=88`.
- Global header controls now share one centre line; Sessions/Camera/Events page
  bars use the same single-line title+meta block and right-side action strip.
- Sessions filter, table headers, and inspector use one 34 dp row grid; Camera
  fields use an 88 dp label column; Capture job strip uses three equal columns
  and a top-aligned session block.
- Added `test/test_ui_layout_geometry.py` plus cross-page shell-fit regressions.
- Sony support: `libs/sony_models.py` matches any gPhoto2-reported Sony model,
  strips transport suffixes, preserves exact-model ambiguity, and is used by
  candidate selection and stale-port recovery. Existing windowed/headless
  behavior and camera protocols are unchanged.

Focused suites: 167 passed (alignment, views, editor/events, device selection,
Sony matcher). Camera hardware still undetected; all screenshots remain
synthetic-camera captures in isolated data roots.
