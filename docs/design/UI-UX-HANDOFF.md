# InfiBooth — full project + UI/UX handoff

**Snapshot:** 2026-11-04
**Repo:** `/Users/rejuvenation/py-photobooth-simple-macos`
**Branch:** `macos-photobooth`
**Latest product commit:** `02a53af` (global header consistency, editor compact fix, active-label cleanup)
**This handoff:** docs-only addition on top of that commit
**Working tree:** docs-only changes; product code committed
**Installed app:** `/Applications/InfiBooth.app`, version **2.0.1**, build **`02a53af`**
**Product:** InfiBooth, a native macOS Kivy photo-booth operator app for tethered Sony cameras (any gPhoto2-detected model).

The app is functional and tested. **InfiBooth 2.0 — the dark professional creative-tool workspace — is implemented and installed** (commit `02a53af`, version 2.0.1). The 2.0 design source is repo-root `design.md` / `restrictions.md` / `deepseek_prompt.md`, with the implementation report at `docs/design/infibooth-2.0/PHASE-1-REPORT.md`. The earlier paper “proofing table” direction is superseded and retained only as historical reference.

---

## 1. What the app is

InfiBooth runs a photobooth at events:

- Operator selects an **event**, a **frame/layout**, and a capture mode.
- Camera live view is shown in the Capture workspace.
- A session captures **3 photos** (3 frame placements from 3 sources), with automatic countdowns or manual trigger.
- The operator reviews thumbnails, can retake an individual photo while preserving originals, then finishes.
- Finishing renders the frozen frame + selected photos into the event's photo library, creates the session manifest, and shares/saves.
- A three-pane frame editor edits layout-v3 and legacy frames.
- Events, Sessions and Camera pages support the operator.

### Hard invariants (must survive any redesign)

- Same Sony camera for live preview and still capture; **no webcam fallback**.
- Persistent `flock` single-instance ownership through shutdown.
- Originals, sessions, events, layouts and recovery data are never destroyed by UI actions.
- Retakes preserve every physical original; only source selection changes.
- Event and layout are frozen for a session; stale-generation guards prevent cross-event saves.
- Finish failure keeps the session, selections and originals, and offers retry without camera.
- Existing v3/legacy frame-editor capabilities must remain, not be replaced by a simplified editor.
- `1024×700` and `1280×800` are required operator sizes.
- Product name, bundle ID `local.photobooth.app`, data root `~/Library/Application Support/PhotoBooth`, and `PHOTOBOOTH_DATA_ROOT` must not change.

---

## 2. Architecture and key files

Native Python/Kivy application, packaged with PyInstaller. No web frontend; do not replace it with React/Electron.

| Area | Files / notes |
|---|---|
| App entry, config, camera, capture, save | `photoboothapp.py` |
| Screen manager / routing / keyboard | `libs/screens.py` |
| Operator Capture shell | `libs/operator_workspace.py` |
| Capture state machine | `libs/operator_capture.py` |
| Sessions / Camera views | `libs/operator_views.py` |
| Session domain, source selection | `libs/sessions.py` |
| Frozen layout load/render | `libs/operator_session.py` |
| Per-event frame preference | `libs/operator_preferences.py` |
| Frame editor | `libs/layout_editor.py` |
| Event editor | `libs/event_editor.py`, `libs/event_editor_model.py` |
| Binding operator contract | `docs/contracts/OPERATOR-WORKSPACE.md` |
| Version | `libs/version.py` |
| Packaging | `packaging/` scripts, PyInstaller spec |

Runtime environment (verified):

- Python **3.12 arm64** in `.venv`
- Kivy **2.3.1**
- OpenCV **5.0.0.93**, numpy **2.5.4**, Pillow **13**
- gphoto2 **2.6.4** / libgphoto2 **2.5.34**
- Flask **3.1.3** (sharing/web surface)
- pytest **9**, PyInstaller **6.22.3**

### Data and domain model

Production data root:

`~/Library/Application Support/PhotoBooth`

Contents include event folders, session manifests, layout templates, `config.ini`, logs, recovery data, and rendered photo outputs. Tests must use an isolated `PHOTOBOOTH_DATA_ROOT`; never point destructive tests at the production library.

Sessions preserve:

- event snapshot and generation guard (stale saves rejected)
- frozen frame/layout contents and file
- per-capture original and working image
- source selection for frame placements (3 placements / 3 sources)
- capture `source` and `take` metadata
- output manifest and share state

Frame editor supports layout-v3 and legacy templates, including layers, photo areas, text, artwork, visibility/lock, reorder, crop/snap/ratio, history, recovery, Save / Save copy / Save & use.

---

## 3. Current functional state (1.5.0)

Implemented and tested:

- Operator Capture workspace with event/frame/mode selectors, live camera preview, thumbnails/review, individual retake, frame proof, Finish & next, cancel confirmation, save retry.
- Automatic and manual capture modes, configured countdowns.
- Per-event frame selection memory: `[Operator] FRAME_<eventid>` in `config.ini`; restore order = remembered frame → current → event's first assigned frame → first available.
- Camera exposure follows the camera (`[Camera] FOLLOW_CAMERA_EXPOSURE=True`), instead of forcing config shutter/aperture/ISO.
- Camera connection hardening: saved `[Camera] PORT` is a hint; automatic PTP daemon recovery releases `/usr/libexec/ptpcamerad`, waits for USB re-enumeration and retries up to 10s.
- Async camera connecting state, visible status, no decorative blurred preview bars.
- Three-pane frame editor with drag reorder, scrollable/reachable panes at 1024×700 and 1280×800, readable `UP`/`DN`/`::` labels.
- Native PyInstaller `.app`, DMG and ZIP packaging, checksums, metadata, ad-hoc signing.

### Release history relevant to the UI

- 1.3.6 — camera exposure follows camera.
- 1.3.7 — stale `[Camera] PORT` treated as a hint; safe camera resolution.
- 1.3.8 — automatic PTP claim recovery on macOS.
- 1.3.9 — asynchronous “connecting” state; removed blurred preview side bars.
- 1.4.0 — frame editor drag/reorder/UX.
- 1.4.1 — per-event frame memory; scrollable/reachable editor panes; readable `UP`/`DN`/`::` labels.
- 1.5.0 — operator workspace v2 proofing-table redesign; paper/ink shell, rebuilt Capture rail and proof, reskinned Frames/Events/Sessions/Camera.
- 2.0.0 — dark professional creative-tool UI; camera-first Capture, Photoshop-style Frame Editor, project Events, photographic read-only Sessions, technician Camera; readable type floor.
- 2.0.1 — one shared global operator header across all tabs; no per-tab BACK/breadcrumb chrome; ACTIVE/IDLE badges removed; Sessions inspector cleanup; generic Sony camera copy/one-click reset; editor compact-pane fix; current installed build.

**Installed 2.0.1 artifact:**

- `dist/InfiBooth-2.0.1-arm64.dmg` — SHA-256 `63a9b9d05196e172b4443ac6a2ae80a69c4972a5475d9a63f1d15ae4823c930c`
- `dist/InfiBooth-2.0.1-arm64.zip` — SHA-256 `5f9229de2a2460b9ed0a7b450f2472f9742667a95025652e386143af87d2b598`
- Build metadata records version 2.0.1, build `02a53af`, commit `02a53af`, clean tree at build time.
- DMG read-only self-test passes. Signing is **ad-hoc only**; Gatekeeper/notarization is not claimed.
- Full default suite at this HEAD: **1292 passed, 120 skipped**; widget-enabled suite **1411 passed, 1 skipped**; packaging **17 passed, 7 skipped**.
- Installed bundle launches with `PHOTOBOOTH_DATA_ROOT` isolated and `--operator-screenshot` returns `ok: true` with both 1024×700 and 1280×800 PNGs.

The product now ships the **2.0 UI**. Final screenshots are in `docs/screenshots/operator-*.png`; the implementation report is `docs/design/infibooth-2.0/PHASE-1-REPORT.md`.

---

## 4. The current UI/UX task

The user wants a broad UI/UX improvement — the whole app may be overhauled — but explicitly asked for a **mockup first**.

A first mockup was produced in:

`docs/design/ui-overhaul-2026-11-03/`

- `README.md` — design rationale, tokens, flow
- `capture.html` — Capture ready/review states (`?state=review`)
- `editor.html` — frame editor
- `screens/` — rendered screenshots at 1280×800 and 1024×700
- `assets/` — Manrope/Fraunces fonts and preview image `preview-bokeh.jpg`

**User feedback after seeing it:** *“looking too AI slop.”*

That is the central design problem to solve. Do **not** simply polish v1. Treat its visual language as rejected.

### Why v1 reads as AI slop

Honest diagnosis:

- generic “premium dark dashboard” palette (near-black + amber + cream)
- a left icon rail with tiny labels plus card-grid layout — the default AI dashboard shell
- a decorative serif display headline (“Ready when you are.”) doing branding work in an operational screen
- uniformly rounded cards, pills and faint borders everywhere
- tiny uppercase eyebrow labels over every section
- a large bokeh image standing in for the actual product (a photobooth frame/print)
- the layout could belong to any SaaS admin tool; it does not feel derived from **this** product

The new direction should feel specifically like a **photo booth and its physical output**, not a themed dashboard.

### Design brief for v2

Required thinking:

1. **Start from the artifact.** The product produces a vertical framed print strip. Use that as the visual organising idea: contact sheet, print strip, frame proof, crop marks, registration marks, film edge numbering, paper stock, camera monitor — but use them as *functional* elements, not decoration.
2. **Start from the operator's job.** At a party the operator needs: is the camera live, what event/frame is loaded, how many shots remain, what do I press next, and is the last session safe. Hierarchy should answer those before showing settings.
3. **Avoid the AI-dashboard defaults.** No default dark SaaS palette; no generic left icon rail as the whole navigation idea; no serif marketing headline in an operator rail; no uniform card grid; no decorative bokeh hero.
4. **Use real UI content.** Frame artwork, real event names, actual frame geometry, actual capture counts, real camera status. Placeholders should be honest (empty slot, not fake stock photo).
5. **Keep it operable.** Touch targets, keyboard shortcuts, focus rings, failure states, disabled states, 1024×700 support, no hidden controls.
6. **Make it feel built for macOS and a photobooth.** Consider light/warm paper surfaces, industrial typography, a camera top-plate or control-surface metaphor, a physical shutter affordance, a print-strip progress rail. One strong idea is better than five.

The user is design-sensitive and has rejected generic “premium dark” work. A second mockup should be **deliberately different in concept**, not just colour/type changes.

---

## 5. Constraints for implementation (after mockup approval)

- Native **Kivy** app. No web/React rewrite.
- Bundle fonts with OFL licenses if new fonts are used; bundle new icons or build an atlas.
- Preserve all existing controller/app-adapter contracts from `docs/contracts/OPERATOR-WORKSPACE.md`.
- Keep check modes working: `--editor-check`, `--desktop-check`, `--camera-check`, `--recovery-check-*`, `--live-session-check`, `--self-test`.
- Tests use isolated temp data roots; never run destructive tests against the production library.
- Path-scoped commits only. Do not reset/clean a shared tree.
- Current camera state: **Sony ZV-E10 was not detected at the last launch**. Older live-camera verification exists on builds `54185e9` / `bbc5f1e`, but it does **not** cover any newer 1.4.1 or redesign build. Do not claim physical-camera acceptance for a new build unless it is rerun and tied to the exact artifact.
- Signing remains ad-hoc unless a Developer ID/notarization path is explicitly added; do not claim Gatekeeper success.

---

## 6. Testing, verification and packaging

### Tests

```bash
cd /Users/rejuvenation/py-photobooth-simple-macos
.venv/bin/python -m pytest
```

At this handoff: **1263 passed, 98 skipped**, exit 0.

Opt-in real-widget editor tests:

```bash
PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_NO_FILELOG=1 \
  .venv/bin/python -m pytest test/test_layout_editor_kivy.py -q
```

### Packaging

```bash
bash packaging/build_app.sh
bash packaging/sign_app.sh
bash packaging/build_dmg.sh
```

Build from a clean committed HEAD. Record version, build id, commit, dirty flag, DMG/ZIP checksums, and signing status. The build scripts include a DMG read-only self-test.

### Installed app inspection

```bash
plutil -p /Applications/InfiBooth.app/Contents/Info.plist \
  | grep -E 'CFBundleShortVersionString|InfiBoothBuildID'
```

### Acceptance areas that need re-verification after any redesign build

- Full suite and opt-in widget tests.
- Real Kivy launch at 1280×800 and 1024×700; screenshots of every main screen and failure state.
- Fresh data root and existing production-style data root (copy; never modify originals).
- Finish/save success and forced save failure with retry; retake with originals preserved.
- Frozen event/frame + stale-generation rejection.
- Single-instance/lock, close/Cmd+Q safeguards, crash/recovery.
- Read-only DMG run and bundle/data-root separation.
- Physical Sony capture if connected; otherwise explicitly “not rerun.”
- Ad-hoc signing only unless a Developer ID/notarization path is added.

---

## 7. Status after 2.0 implementation

1. The 2.0 brief replaced the prior paper direction; the dark creative-tool UI is implemented in native Kivy without changing capture/session/renderer/persistence contracts.
2. Main files: shell + Capture (`libs/operator_workspace.py`), frame editor (`libs/layout_editor.py`), Events (`libs/event_editor.py`), Sessions/Camera (`libs/operator_views.py`), theme (`libs/ui_v2.py`), screenshot isolation (`libs/operator_screenshot_mode.py`).
3. Full default suite **1292 passed, 120 skipped**; widget-enabled suite **1411 passed, 1 skipped**; packaging **17 passed, 7 skipped**. All verification headless.
4. Rebuilt **2.0.1** from clean HEAD `02a53af`, ad-hoc signed, DMG read-only self-test passed, installed into `/Applications/InfiBooth.app`.
5. Physical Sony capture was **not rerun** because the camera is not detected. Screenshots use a clearly labelled **synthetic operator camera**; do not claim physical-camera acceptance for build `02a53af`.
6. The host display is 1280×800; 1512×982/1920×1080 windows could not be captured pixel-for-pixel. Type scaling is driven by real window height and can be simulated with `INFIBOOTH_FONT_SCALE`.
7. Remaining validation if hardware/large display becomes available: physical capture, 1512/1920 visual pass, DMG install on a second clean account, and a quick operator pass with existing production data.

---

## 8. Key source areas

- `libs/operator_workspace.py` — Capture workspace shell
- `libs/operator_capture.py` — capture state machine
- `libs/operator_views.py` — Sessions/Camera views
- `libs/layout_editor.py` / `libs/event_editor.py` — editors
- `photoboothapp.py` — app adapters, camera, capture, save
- `libs/sessions.py`, `libs/operator_session.py` — session/frozen layout domain
- `libs/operator_preferences.py` — per-event frame memory
- `docs/contracts/OPERATOR-WORKSPACE.md` — binding adapter contract
- `docs/design/ui-overhaul-2026-11-03/` — rejected v1 mockup (reference only)

---

## 9. Decisions needed from the user

Before implementation:

1. Which v2 visual direction is approved?
2. Should all five screens be restyled before the first build, or Capture + editor first?
3. Any brand assets/labels/colour cues that must be preserved?
4. Is the mockup’s navigation model accepted, or should navigation stay closer to the current top tabs?

The copy-ready prompt for a fresh chat is in `docs/design/UI-UX-NEW-CHAT-PROMPT.md`.
