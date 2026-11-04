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
  **1411 passed, 1 skipped**.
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

- Version: 2.0.0; build id `9bd5cd0`, commit `9bd5cd0`, built from clean HEAD.
- `dist/InfiBooth-2.0.0-arm64.dmg` — SHA-256 `e14f1b4e0e078f5999496572aa022c193d2d17ee9d76c4304198672ae9d1e0ec`
- `dist/InfiBooth-2.0.0-arm64.zip` — SHA-256 `d64fa19bb582d51c7741af31b3939db86b22cdc4af2eb06bb68be73a82ca2192`
- DMG read-only self-test passed; installed to `/Applications/InfiBooth.app`.
- Signing: ad-hoc only; Gatekeeper assessment rejected as expected. Not
  distribution-ready without Developer ID/notarization.
- Installed bundle verifies version 2.0.0/build `9bd5cd0` and its headless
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

## 2.0.1 follow-up — consistent operator chrome

- One global `OperatorHeader` now appears on Capture, Frame Editor, Events,
  Sessions and Camera: INFIBOOTH mark, five text tabs, camera status, clock,
  Open photos. Editor/Events no longer render their own BACK chrome.
- Removed ACTIVE/IDLE event badges and ACTIVE/INACTIVE docket chips.
- Sessions inspector de-duplicated and tightened; Camera page presents the
  configured model honestly but supports any gPhoto2-detected Sony model with a
  `Use any Sony camera` reset.
- Editor compact-pane overflow fixed for the added header at 1024×700.
- Tests: default **1292 passed, 120 skipped**; widget-enabled **1411 passed,
  1 skipped**; packaging 17 passed, 7 skipped.
- Artifact: version 2.0.1, build `02a53af`; DMG SHA-256
  `63a9b9d05196e172b4443ac6a2ae80a69c4972a5475d9a63f1d15ae4823c930c`;
  ZIP SHA-256
  `5f9229de2a2460b9ed0a7b450f2472f9742667a95025652e386143af87d2b598`.
  Ad-hoc signed; Gatekeeper rejected as expected. Physical Sony capture not
  rerun (camera undetected).
