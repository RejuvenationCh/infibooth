# InfiBooth v2 — “Proofing table” UI direction

Design proposal, 3 November 2026. **Mockups only — no product code has been changed.**

Open [`screens/index.html`](screens/index.html) to view every screen at both supported sizes.

The previous direction (`docs/design/ui-overhaul-2026-11-03/`) read as a dark marketing template: icon rail, rounded card grid, serif hero line, amber CTA, bokeh backdrop. This direction starts from the objects the booth actually produces — a framed print, a contact sheet of sessions, a camera monitor, a job docket — and builds the interface out of those objects.

---

> **Implementation status (2026-11-04):** shipped in InfiBooth **1.5.0** (build `1ec9b4f`). The native Kivy implementation preserves the capture/session contracts and the full frame-editor capability set. Real installed-app screenshots are in `docs/screenshots/operator-*.png`; the 20 images in this folder remain the design reference, not product screenshots.


## The idea

The operator is not browsing a dashboard. They are running a physical photo booth:

- The **framed strip is the session**. The right rail of Capture is a live proof of the actual 1080 × 1920 frame, with the three photo windows filled as takes arrive. It is not a thumbnail list with a frame preview bolted on.
- The **camera monitor is the largest surface**, because the operator’s job is watching the people in front of the lens. Everything else is arranged around it.
- The **red mark is a chinagraph pencil**, not a brand colour. It marks the shutter action, the selected take, the selected frame window, a failed save. Green appears only where something is genuinely live or completed.
- **Paper is the workspace.** The interface is warm proofing paper with ink rules; the only dark surface is the camera feed. The real frame artwork stays the most colourful object on screen.
- **Chrome is technical, not promotional.** Barlow Condensed for headings, actions and numbers; IBM Plex Mono for IDs, dimensions and machine state. No serif slogan, no decorative hero, no pill-shaped everything.

This is deliberately a working-tool aesthetic: closer to a lab contact sheet, a job ticket and a camera monitor than to a SaaS dashboard.

---

## Design system

| Token | Value | Use |
| --- | --- | --- |
| Paper | `#EAE4D7` | app background |
| Panel | `#F4EFE3` | panes, fields, cards |
| Job strip | `#DED5C3` | second-level job ticket |
| Ink | `#1A1814` | primary text and rules |
| Ink 2 / 3 | `#5C5548` / `#8E8574` | secondary / tertiary text |
| Rule | `#C6BCAA` | hairlines, dividers |
| Red | `#C23C22` | shutter, selection, error |
| Deep red | `#8E2A17` | pressed / destructive text |
| Green | `#2E6A4B` | live, completed, safe |
| Monitor | `#0B0C0B` | camera feed only |
| Monitor ink | `#ECE5D6` | overlay text on feed |

Type: **Barlow Condensed** (display, buttons, numbers), **Barlow** (body), **IBM Plex Mono** (technical labels and values). All three are SIL Open Font License and are bundled in [`assets/fonts/`](assets/fonts/), with their licence files.

Shared shell at 1280 × 800:

- **52 px workbench bar** — wordmark, top text navigation (Capture / Frames / Events / Sessions / Camera), camera health, clock, `Open photos`.
- **64 px job strip** — Event, Frame, Capture mode, and the locked session identity. This is the “job ticket” for the current run.
- **28 px status line** — state on the left, quiet operational facts on the right.

At 1024 × 700 the workbench is 44 px, the job strip 54 px, the clock loses seconds and the camera backend is hidden. The navigation remains text, not icons.

---

## Screens

### Capture — the four real states

Files: `screens/capture-ready-*.png`, `capture-countdown-*.png`, `capture-review-*.png`, `capture-save-error-*.png`.

The left side is the live monitor, the take filmstrip, and the primary action. The right rail is the current session: session number, count, the real frame proof, primary action, retake, cancel.

- **Ready:** new session, `0 / 3 taken`, empty windows in the frame proof, `Start sequence` as the only red action, retake disabled. Job strip reads `No session · 3 windows`.
- **Countdown:** feed dimmed, `PHOTO 2 OF 3`, a huge paper `3`, countdown ticks, `Hold still`. Take 1 is captured; take 2 is outlined and labelled `CAPTURING`; take 3 waits. The primary is disabled and reads `Capturing…`; `Cancel session` is available. Session `014 · locked`, count `1 / 3`.
- **Review:** all three takes in the filmstrip, take 2 selected, its frame window outlined in red on the proof, `Finish & next`, `Retake selected photo` enabled, `Show live preview` on the monitor, count `3 / 3`.
- **Save error:** red `SAVE FAILED` band over the monitor with “The framed collage could not be written. Your three photos are intact.” Primary becomes `Retry save`; retake is disabled; the note says no recapture is needed; cancel remains available.

All labels visible in these states are the real workflow labels: `Start sequence`, `Finish & next`, `Retry save`, `Cancel session`, `Show live preview`, countdown and camera status strings.

### Frame editor — one workspace, three context states

Files: `screens/frame-editor-*.png`, `frame-editor-text-*.png`, `frame-editor-artwork-*.png`.

The existing three-pane editor is retained, because it already matches the job: page and layer stack on the left, canvas in the centre, contextual inspector on the right. Only the skin changes — light table instead of dark panels, red selection handles instead of blue, technical mono chrome.

The primary frame-editor screens show the real active frame `Halloween_Twisted_Grin.json` (v3, 1080 × 1920, 300 dpi), the real four-layer stack (Photo 3 / Photo 2 / Photo 1 / locked original artwork), Photo 2 selected with eight resize handles, and the actual photo-window geometry in the inspector.

Two supplementary states prove the contextual inspector is not a static photo panel:

- **Text layer selected** (`frame-editor-text-*.png`): a fifth “HALLOWEEN 2026” text layer appears at the top of the stack and on the page; the inspector swaps to content, font, size, colour, line spacing, alignment, bold/italic and `APPLY TEXT`, plus the same placement and rotation groups. This text layer is an unsaved demonstration of the controls — the real `Halloween_Twisted_Grin.json` contains no text layer.
- **Artwork selected** (`frame-editor-artwork-*.png`): the locked original becomes the selection; the inspector shows the artwork file, `Fit` (contain / cover / stretch), `REPLACE ARTWORK`, read-only full-page geometry and background-only arrange.

Every editor capability group is present and reachable:

- Toolbar: `BACK`, `FRAMES`, `Import frame...`, `Add photo area`, `Add text`, `UNDO`, `REDO`, `SAVE`, `SAVE COPY`, `SAVE & USE`.
- Page: name, width/height, `SET`, `STRIP 2×6`, `FULL PAGE`, `DUP H`, `DUP V`, event assignment, page facts.
- Layers: add/select/multi-select/rename/reorder (drag handle and UP/DN), show/hide, lock/unlock, duplicate, delete, file `NEW` / `OPEN` / `DUPLICATE` / `RECOVERY`, `Add decoration image...`.
- Canvas: `FIT`, `−` / `+` zoom, `SNAP`, `GRID`, `LOCK RATIO`, `FG PEEK`, `CROP`; move, resize, rotate, crop pan/zoom.
- Inspector: Position & size with apply/reset; rotation with apply/−90/+90; opacity with apply, visible/hidden, locked/editable; photo source and crop with apply/reset/zoom; image fit and `REPLACE ARTWORK`; text content, font, size, colour, leading, alignment, bold/italic, apply; arrange left/centre/right/top/middle/bottom, distribute H/V; 60-step undo/redo exists in the real toolbar state.
- At 1024 the panes narrow to 220 / fluid / 286 px; the inspector scrolls, the layer list keeps its own scroll, and every toolbar action remains visible in one row.

Dialog flows that are not separate screens (save-and-use event picker, recovery, unsaved-changes guard, cancel confirmation) remain part of the implementation scope; the mockup only shows their entry points.

### Events

Files: `screens/events-*.png`.

Presented as a job docket rather than a settings form. Left: event list with real IDs, statuses and session counts. Centre: 01 identity, 02 timing, 03 booth filters, 04 branding, 05 run sheet, 06 output preview. Right: assigned layouts with real filenames and usage, preflight (3 of 4 checks; camera intentionally unverified), the guest-facing start screen, and delivery settings.

Real data is used throughout: both events, five-second countdowns, filters off, sharing on, print off, public gallery off, accent `#007BFF` (shown only as the actual branding swatch, never as UI chrome), the 101-session split, and the two real layout files.

The centre column scrolls; at 1280 sections 01–04 reach the status line and the run sheet and output preview are below the fold. At 1024 the column scrolls further. Nothing is missing — it is a real 700/800 px-tall working surface, not a poster, and the paper fade at the bottom marks the continuation.

### Sessions

Files: `screens/sessions-*.png`.

A contact sheet, not a table. Each card is a vertical proof of the real frame with its three captures, a status stamp (`Completed` green, `Abandoned` red), session number, take count, date/time and original count. Selected session 014 has a red grease-pencil outline. The right inspector is explicitly read-only and carries the real fields: event, start/finish, takes, 3 originals preserved, `collage.png`, `layout.json`, share token, plus `Open in Finder` and `Show QR / Sharing`.

At 1280 the sheet shows 14 sample cards in two rows; at 1024 it shows 12 so the static frame ends on a clean row. In the real app the sheet scrolls/paginates; the 12-card composition is a mockup device, not a data limit. Counts on the screen are the real production numbers: 101 sessions, 93 completed, 8 abandoned.

### Camera

Files: `screens/camera-*.png`.

The current honest state: camera unavailable. The left stage is a dark no-signal surface with a drawn camera rig, the configured device name, and the real explanation — the same Sony camera must provide preview and stills; there is no webcam fallback. The right form exposes Backend (`gphoto2`), Model (`Sony ZV-E10 (Control)`), USB port (`Auto-detect`), `Retry connection`, advanced diagnostics (`Webcam index`, last error, port scan), `Save + reconnect`, and the one-camera policy.

The shell switches its camera indicator to amber `unavailable` on this page. This is the state the app was actually in at the last check (no tethered camera matched, 1 November 2026). Capture and the other screens deliberately show the connected/simulated state so the workflow can be reviewed; that juxtaposition is mockup-only.

---

## What is preserved

The mockup is grounded in the code and contract, not invented:

- Capture state machine: automatic sequence and one-photo-at-a-time modes, countdown/capturing/saving busy phases, review, retake, finish, save error and retry, cancel with originals preserved, session guard.
- Session semantics: event and layout frozen per session; original camera files retained for every take; finish failure keeps the session and selections; no recapture on retry.
- Keyboard: Enter/Space triggers the primary action; `R` retakes when enabled; Esc closes overlays / cancels an unfinished session.
- Editor: all controls and documented behaviours above, including the v3 frame format, legacy page presets, layer ordering, crop, text, decoration images, undo/redo, recovery.
- Events: timing, filters, branding, layout assignment, preflight, activation, launch.
- Sessions: read-only inspection, Finder reveal, QR/sharing state.
- Camera: configured backend/model/port, retry, advanced overrides, save and reconnect.

The detailed code-level inventory is in [`research/CAPABILITY-INVENTORY.md`](research/CAPABILITY-INVENTORY.md) (735 lines, with file:line citations). It also lists a few real contract/code label mismatches that implementation should settle rather than copy blindly.

---

## Data and honesty

- Production photo data was read only; nothing under `~/Library/Application Support/PhotoBooth` was modified.
- The frame artwork is the real `Halloween_Twisted_Grin.json` artwork and the real Mantai strip artwork, extracted for the mockup. They contain no people.
- All photographic content in these screens is the empty-backdrop session `412fa79e76714c6a9b8a32931bbfcfc3` (three stills, no people), used as an explicitly labelled placeholder. No real party/session photos were copied into the repo.
- Capture shows a **simulated connected camera**. The real Sony ZV-E10 was not detected at the last check; live capture was not verified for this design. The Camera screen shows the true unavailable state.
- No webcam fallback is designed in. Preview and still must come from the same Sony camera.
- Session/event counts, IDs, timings, filenames and layout usage are from the production data snapshot.

---

## Decisions to validate

1. **The proofing-table direction itself** — warm paper, ink rules, dark monitor, one chinagraph red. Is this the right distance from v1?
2. **The frame proof as the session object** in the Capture rail, replacing the old three thumbnail strip. It costs rail width (340 px / 310 px at 1024) but makes the output visible during the run.
3. **Reduced colour** — red only for shutter/selection/error, green only for live/completed. Is the result calm enough, or too quiet?
4. **Dense technical type**, especially in Events and the editor at 1024 (6–9 px labels at 2×). It is legible at native scale but deliberately small. Scaling it up will cost density and force more scrolling.
5. **Editor kept as three panes** rather than redesigned. All capabilities remain in familiar groups; only the skin and selection language change.
6. **Sessions as a contact sheet** rather than the current list/tree. This is the largest structural change and will need thumbnail generation and a sensible virtualization strategy.
7. **Camera page shows the unavailable state**, not a mocked connected camera. Is that the honest default for review, with the connected treatment only on Capture?
8. **Scrolling is accepted** on Events and in the editor inspector at these heights. If the preference is “everything visible at 1024 without scrolling”, the information density has to drop.

---

## Rendering

The screens are static HTML/CSS driven by one query string: `?page=capture|editor|events|sessions|camera&state=ready|countdown|review|save-error|text|artwork`.

```bash
cd docs/design/ui-v2-2026-11-03

# One stage, both sizes:
tools/render.sh screens-src/app.html --stage capture-ready \
  --query "page=capture&state=ready"

# All stages:
for spec in \
  "capture-ready|page=capture&state=ready" \
  "capture-countdown|page=capture&state=countdown" \
  "capture-review|page=capture&state=review" \
  "capture-save-error|page=capture&state=save-error" \
  "frame-editor|page=editor" \
  "frame-editor-text|page=editor&state=text" \
  "frame-editor-artwork|page=editor&state=artwork" \
  "events|page=events" \
  "sessions|page=sessions" \
  "camera|page=camera"; do
  stage="${spec%%|*}"; query="${spec#*|}"
  tools/render.sh screens-src/app.html --stage "$stage" --query "$query"
done
```

`tools/render.sh` calls `tools/shot.mjs`, which uses the Chrome DevTools Protocol to set an exact 1024 × 700 or 1280 × 800 viewport at 2× and waits for fonts and images. Output sizes are validated as 2048 × 1400 and 2560 × 1600. Do not use Chrome’s `--screenshot` CLI for these files: on this machine it subtracts window chrome from the layout viewport and produces a misleading 613/713 px-tall layout inside a correctly sized PNG.

| Path | Contents |
| --- | --- |
| [`screens/`](screens/) | 20 final PNGs, 10 stages × 2 sizes |
| [`screens/index.html`](screens/index.html) | visual index of all 20 |
| [`screens-src/app.html`](screens-src/app.html) | all page markup and state logic |
| [`screens-src/style.css`](screens-src/style.css) | design system and layout |
| [`assets/frame/`](assets/frame/) | real frame artwork |
| [`assets/stills/`](assets/stills/) | labelled empty-backdrop placeholders |
| [`assets/fonts/`](assets/fonts/) | bundled OFL fonts and licences |
| [`research/CAPABILITY-INVENTORY.md`](research/CAPABILITY-INVENTORY.md) | code-level capability map |

---

## After approval

The implementation would be native Kivy, in the existing operator shell — not a web view:

1. Map the paper/ink tokens and the three font families into Kivy styles; bundle the fonts.
2. Rebuild the Capture shell around the monitor, take strip and frame proof, keeping the existing controller and labels; render the proof from the real layout data.
3. Re-skin the editor and event editor without changing bindings, dialogs or save semantics.
4. Build the Sessions contact sheet against the existing read-only session model, with thumbnail caching.
5. Keep the Camera form and honest unavailable state; no webcam fallback.
6. Test at 1024 × 700 and 1280 × 800, run the full suite with an isolated `PHOTOBOOTH_DATA_ROOT`, capture the installed-app screenshots, and rebuild/install per the handoff.

No implementation starts until this direction is approved.
