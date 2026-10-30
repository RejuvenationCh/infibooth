# InfiBooth editing + desktop event milestone — evidence

Baseline `27ba673` (audited desktop editor). Source plan:
`INFIBOOTH_EDITOR_AND_EVENT_PLAN.md`; audit `AUDIT_27BA673_DESKTOP_EDITOR.md`;
interface contract `docs/contracts/LAYOUT-V3.md`. All authoring/event work is native Kivy in
`InfiBooth.app` — no browser, localhost page or webview.

## Stage 1 — audited defects (commit `95b52f8`)

- Page-size/preset changes now call the document-changed hook: dirty, revision, Undo and the
  NEW/OPEN/BACK confirmation all follow; same-size no-ops stay clean.
- USE FOR EVENT applies pending name edits, always saves+validates before touching the event;
  save failure leaves the event/file unchanged and shows the error; success points at the saved
  composition.
- Empty drafts stay saveable but cannot be activated or start capture: model gate + app
  `preflight_capture`/`start_session` guard, actionable "add a photo slot" message, zero shutter
  calls.
- Regression coverage: 8 model/app tests + three sequences in the real-widget check (dirty/confirm/
  undo; pending-edit activation; simulated save failure; empty-draft enable+session rejection).

## Stage 2-3 — layered document v3 + renderer (commits `b729286`, `c5c01c7`, `957bb6c`,
`dc50128`, `d37805e`, `703f2eb`)

`libs/layout_document.py` (`LAYOUT-V3.md` §1): id/name/description/page+dpi/print_options/embedded
assets/ordered layers; v1/v2 converted in memory (background→bottom image, photos in order with
source/crop, foreground→top image), untouched legacy files byte-identical; unknown versions fail
visibly; dense capture sources (hidden photos counted, decorative layers not); stable ids; bounds.

`libs/font_resolver.py` + `libs/layer_renderer.py`: bundled Montserrat + installed-font fallback with
visible warnings; ordered layers with photo crop, image contain/cover/stretch, Pillow text
(Unicode/Indonesian, multiline alignment, colour/spacing/bold/italic), opacity/alpha, clockwise
rotation about the unrotated centre, clipping; BGR opaque page; missing assets/captures are surfaced
warnings, unusable fonts raise. `TemplateCollage` v3 branch preserves public signatures and print
duplication; legacy v1/v2 pixel paths untouched. Evidence: 0 differing pixels for converted
`strip.json`/`fullpage.json` vs legacy render; lossless PNG proof==export bit-identical; 67 renderer
tests.

## Stage 4-5 — layered canvas editor + resilience (commits `7129c2c`, `c4fed69`, `0580296`,
`00c7f8e`, `7d027cb`, `24f0053`, `3ece6ba`)

- `libs/editor_geometry.py`: pure doc↔view transforms, rotated hit-testing/corners/handles,
  aspect/rotated resize, snapping, crop pan/zoom math; 65 tests.
- `libs/editor_recovery.py`: atomic debounced drafts under `data_root/editor-recovery/drafts`,
  content-addressed legacy backups under `.../legacy-backups`, corruption tolerance, isolation;
  21 tests.
- `libs/layout_editor_model.py`: layered v3 commands (photo/text/image add/delete/duplicate/reorder/
  rename/visible/locked/opacity/geometry/rotation/crop/source/text), multi-selection align/
  distribute/nudge, dirty-vs-saved content hash, one Undo per gesture, pending-inspector flush,
  v3 save + legacy backup, recovery integration, bounded `PreviewJobManager`; 61 command tests +
  25 model regressions.
- `libs/layout_editor.py`: visible Add Text/Image/Photo, layer list with multi-select/rename/hide/
  lock/up-down/drag reorder, inspector, rotation handle+numeric, aspect lock, direct crop drag+wheel,
  snapping guides/grid, keyboard shortcuts with TextInput/modal guards, foreground peek
  (preview-only), recovery prompts, bounded preview workers.
- Real-widget evidence: see the packaged check table below (rotation hit-test, crop drag, multi-
  select align/distribute, snapping, layer controls, shortcuts, recovery, preview bound).

## Stage 6 — desktop event setup (commit `27cfd4e` + integration `641465a`)

- `libs/events.py`: optional backwards-compatible timing fields (`countdown_first`,
  `countdown_next`, `confirm_timeout_seconds`, `review_timeout_seconds`) and `effective_timing()`;
  old event files untouched.
- `libs/event_editor_model.py`: EventStore-only wrapper for list/create/duplicate/rename/activate,
  atomic settings/layout saves, layout readiness inspection (v1/v2 via schema, v3 via layout
  document incl. visible-photo/artwork/fonts), structured preflight, running-session change block.
- `libs/event_editor.py`: native event list/actions, timing/branding/filters form, layout toggles +
  EDIT LAYOUT, preflight panel (camera absence blocks launch only), save/activate/launch, unsaved
  confirm, packaged `scripted_check()`.
- Lead integration: `EVENT_EDITOR` screen + EVENTS actions on start/diagnostic/camera-error screens;
  app providers (`get_active_session`, `get_camera_status`, `get_printer_status`,
  `get_storage_status`); session timing snapshot + per-shot countdown + zero-countdown
  exactly-one-immediate-capture; confirm/review inactivity timeouts from the frozen snapshot;
  layout reloads queued until the running session ends; v3 capture readiness requires a visible
  photo layer; edit-layout callback opens the selected layout in the editor.
- Session safety tests: event edits/activation blocked while a session is active and the stored
  event/snapshot stays unchanged (model tests + desktop check).

## Stage 7 — packaged acceptance

`--editor-check <dir>` (layered editor) and `--desktop-check <dir>` (event setup + end-to-end) run
the real Kivy widget tree; both write JSON reports/artifacts.

Exact source evidence (isolated temp `PHOTOBOOTH_DATA_ROOT`, no camera):

- `--editor-check`: exit 0, **22/22** steps, all checks above green, including
  preview==final `1800x600` `np.array_equal`, 6 photo layers/3 captures, embedded assets after
  deleting the original files, legacy backup content-identical to the original file.
- `--desktop-check`: exit 0, **12/12** steps: operator access; real event screen widgets; event
  create/configure/activate (2s first, 0s next, 12s confirm, 25s review, branding, filters);
  layout assignment; frozen timing snapshot consumers; camera-absent preflight (author allowed,
  launch blocked, 0 sessions started); active-session edit block with event unchanged; EDIT LAYOUT
  opens the editor; **end-to-end** event→edit/save v3→reopen→activate→`TemplateCollage` rendered
  output == editor preview exactly; activated timing snapshot.
- Full safe suite: **1092 passed, 2 skipped**.

Packaged rebuild and outside-checkout verification are recorded in the checklist below by the Lead
after the rebuilt `dist/InfiBooth.app` is copied to `/tmp` and exercised with fresh and existing-copy
data roots.

## Packaged app verification (outside the checkout)

- Rebuilt `dist/InfiBooth.app`: **220 MB**, unsigned local arm64; `CFBundleName/DisplayName/
  Executable = InfiBooth`, `CFBundleIdentifier local.photobooth.app` unchanged; copy at
  `/tmp/infibooth-milestone/InfiBooth.app`; verification cwd `/tmp`.
- Fresh isolated `PHOTOBOOTH_DATA_ROOT`:
  - `--editor-check` → exit 0, **22/22** steps, 6 photo layers/3 captures, page 1800×600,
    rotation hit-test, bounded preview (20 requests, 1 worker), preview==final, v3 save/reopen with
    2 embedded assets, empty-draft activation/session rejection.
  - `--desktop-check` → exit 0, **12/12** steps: event create/configure/activate (2s first, 0s next,
    12s confirm, 25s review), layout assignment, frozen timing snapshot, camera-absent preflight
    (author allowed/launch blocked/no session), active-session edit block, EDIT LAYOUT callback,
    end-to-end event→edit/save v3→reopen→activate→`TemplateCollage` render == editor preview
    (exact), activated timing snapshot.
- Existing-data copy (Application Support + existing `DCIM`/templates/config): both checks exit 0
  with the same 22/22 and 12/12; sampled camera **originals and session manifest sha256 unchanged**;
  legacy backup created under `editor-recovery/legacy-backups/` on explicit legacy save.
- Bundle independence: no embedded checkout paths and no checkout dylib links; bundled
  Montserrat TTFs present (text rendering works in the packaged app).
- Normal launch from `/tmp`: process stayed alive 7s showing the camera-absent ErrorScreen
  (expected; no webcam substitution), then exited cleanly on TERM (exit 0); no crash in the log.
- Not performed/claimed: physical mouse/trackpad click-through, Retina screenshot QA, Sony capture,
  Finder/TCC dialogs, printing, signing/notarization.

## Honest limits

- Real-widget checks use synthetic Kivy pointer/key events against the actual canvas/screen code
  (geometry, hit-testing, handlers); no physical mouse/trackpad click-through, real macOS window
  inspection/Retina capture, or Finder/TCC interaction is claimed.
- No Sony capture, physical camera, printer, signing/notarization or print-path verification in this
  milestone (the earlier physical ZV-E10 verification is unchanged); camera absence is intentional
  in all new checks.
- Multi-selection supports align/distribute/nudge/duplicate/delete but not resizing the selection
  bounding box; foreground peek is an editor-only preview aid (saved layer `visible` remains the
  final-output source of truth); grid snapping is opt-in; text is top-aligned with greedy wrapping.
- Browser editor is retained for v1/v2 compatibility only; it lists v3 layouts read-only and
  refuses create/overwrite/delete/duplicate of layered documents.
