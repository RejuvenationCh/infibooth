# LAYOUT-V3 / editor-events contract — IMPLEMENTED AND VERIFIED (after 27ba673)

Authoritative interfaces for the parallel workstreams. Source plan:
`INFIBOOTH_EDITOR_AND_EVENT_PLAN.md`; audit: `AUDIT_27BA673_DESKTOP_EDITOR.md`.
Status: every stage below is implemented, committed and exercised by the packaged checks
(`--editor-check`, `--desktop-check`); see `docs/reviews/editor-event-milestone.md`. Stage 1
(audited defects) is fixed in `libs/layout_editor_model.py`,
`libs/layout_editor.py`, `photoboothapp.py`, `libs/screens.py` (commit `95b52f8`); do not redo it.

Global rules: keep Kivy style, preserve Sony backend/originals/EventStore/packaging identity,
no browser/webview for authoring or event setup, no visual redesign, no sharing/AI/video expansion.
Worktree `/Users/rejuvenation/py-photobooth-simple-macos`, branch `macos-photobooth`.

## 1. Layered document v3 (`libs/layout_document.py`, owner: layout-eng)

JSON storage shape (exactly; unknown versions fail visibly, v1/v2 are converted in memory only and
existing files are never rewritten unless the user explicitly saves from the new editor):

```jsonc
{
  "schema_version": 3,
  "id": "uuid4-hex",                    // stable document identity; kept on save/reopen
  "name": "My Layout", "description": "",
  "page": {"width": 600, "height": 1800, "dpi": 300},
  "print_options": {"print_params": {...}, "duplicate_horizontal": false,
                    "duplicate_vertical": false},
  "assets": {                           // embedded/owned assets; external files never required
    "a1b2c3d4e5f6a7b8": {"filename": "frame.png", "data": "data:image/png;base64,..."}
  },
  "layers": [                            // ordered bottom -> top
    {
      "id": "uuid4-hex", "type": "photo|image|text", "name": "Photo 1",
      "x": 20, "y": 20, "width": 260, "height": 540,
      "rotation": 0.0,                  // degrees clockwise about the unrotated rect centre
      "opacity": 1.0, "visible": true, "locked": false,
      // photo only:
      "source": 0, "crop": {"x": 0.5, "y": 0.5, "zoom": 1.0},
      // image only:
      "asset": "a1b2c3d4e5f6a7b8", "fit": "contain|cover|stretch",
      // text only:
      "text": "Hello", "font": "Montserrat", "font_size": 48,
      "color": "#FFFFFF", "align": "left|center|right", "line_spacing": 1.15,
      "bold": false, "italic": false
    }
  ]
}
```

- Origin top-left, +x right, +y down (same as existing page/photos). Rotation clockwise about the
  centre of the *unrotated* rectangle; rendering must not move that centre or scale the layer.
- Photo `crop` semantics identical to v2 (`x/y` normalized crop centre, `zoom >= 1`, cover fit).
- `assets` values are data URIs (PNG/JPEG) or `{"kind":"reference","filename":...}` only for legacy
  files that still need an external file; the editor embeds on import. Max 64 assets/16 MiB each,
  MAX_LAYERS=128, page dims 100..10000, dpi 72..1200, font_size 4..1000, text <= 4000 chars,
  opacity 0..1, rotation normalized -360..360.
- DPI never changes pixel geometry (`page.width/height` are the output pixels).
- Capture semantics: `capture_sources(document)` = sources of **all** photo layers in layer order;
  `capture_count` = dense max+1 (compact like v2). Hidden photo layers still keep their source
  numbering/capture requirement; activation requires at least one **visible** photo layer and a
  positive capture count. Image/text layers create no captures. Six photo layers with sources
  0,1,2,0,1,2 ⇒ 3 captures.
- v1/v2 conversion: background → bottom image layer spanning the page (embedded data URI kept as an
  asset), each v2 `photos[i]` → photo layer in order (same geometry/source/crop, stable new id),
  foreground → top image layer spanning the page; print params/flags → `print_options`; name/page
  preserved. Legacy render output must stay pixel-identical; untouched files stay byte-identical.
- Functions (exact):
  `detect_version(data)`, `load_document(data, *, source_filename=None) -> LayoutDocument`,
  `validate_document(doc) -> list[str]` (never raises on malformed values),
  `to_storage(doc) -> dict`, `capture_sources(doc) -> list[int]`,
  `capture_count(doc) -> int`, `visible_photo_layers(doc) -> list`,
  `new_document(width, height, name) -> LayoutDocument`,
  `add_asset(doc, data_bytes, filename) -> asset_id`,
  `resolve_asset(doc, asset_id) -> bytes|None` (data URI decode; no filesystem/network).
  `LayoutDocument` exposes `.id .name .description .page(width,height,dpi) .print_options .assets
  .layers .source_version .converted_from_legacy(default False)`; layers are dict-like/objects with
  `.id .type .name .x .y .width .height .rotation .opacity .visible .locked` plus type fields.
- `layout_schema` remains the v1/v2 validator; new code must not weaken it. `TemplateCollage`
  consumers get v3 capture metadata from the adapter.

## 2. Renderer (`libs/layer_renderer.py`, `libs/font_resolver.py`, `libs/template_collage.py`;
owner: renderer-eng)

`render_document(document, capture_paths, *, proof=True) -> np.ndarray` → BGR uint8 page-size image
(no print duplication in this function; TemplateCollage keeps its existing `assemble(output_path,
for_print)` contract and handles print duplication after rendering). Requirements:
- Compose layers bottom→top with opacity and alpha; photo layers cropped per layer from
  `capture_paths[source]`; image layers from embedded assets (fit contain/cover/stretch, letterbox
  transparent/white as appropriate); text layers rasterized with Pillow at document pixel scale.
- Rotation about the unrotated centre, clockwise; clip at page edges; hidden layers skipped.
- Text: font resolution via `font_resolver`; bundled default font must always work (Montserrat
  family in `assets/fonts`); missing installed font → explicit fallback warning, never silent
  proof/export divergence; Indonesian/Unicode and multiline alignment supported; color `#RRGGBB`.
- `font_resolver.resolve_font(name, bold=False, italic=False) -> FontResolution(path, size_scaler,
  warnings)`; aliases for bundled fonts; `bundled_font_names()`. No downloads/network.
- `TemplateCollage` integration (renderer-eng owns this file's v3 branch only): if template data is
  v3, use layout_document+layer_renderer for `assemble`/`get_preview`; add
  `get_capture_count`/`get_capture_aspect_ratio` for v3 (capture aspect None → full frame; cache the
  document parse); page size/dpi from document; legacy v1/v2 paths must remain byte-identical.
- Preview/proof and final export use this same function; JPEG export differences are compression
  only, lossless (PNG) export must equal proof exactly.
- Pixel fixtures: 4×6 @300dpi = 1200×1800; 2×6 = 600×1800; custom pixel sizes; text Unicode,
  multiline align; two independent logo layers; transparent frame over photos; reorder/opacity;
  rotations 0/90/arbitrary; clipping; repeated crops; hidden layers; legacy parity.

## 3. Editor model/UI (`libs/layout_editor_model.py`, `libs/layout_editor.py`, new
`libs/editor_geometry.py`, `libs/editor_recovery.py`; owner: editor-eng)

- Model editing switches to `layout_document` for v3 while preserving existing editor workflows
  (page presets, artwork import, slots, crop/zoom, save/reopen/duplicate, event use, undo/redo).
  New doc = v3; v1/v2 open converts in memory; save writes v3 **explicitly** and keeps a recovery
  backup of the original file under `data_root/editor-recovery/legacy-backups/` (never overwrite
  user files silently; failed writes leave the previous file and recovery draft intact).
- Layer operations: add/delete/duplicate/reorder (up/down and drag list), rename, visible, locked,
  opacity; add text/image (in-app picker → embedded asset), add photo layer; inspector for geometry
  X/Y/W/H, rotation, opacity, visibility, lock; photo source + crop; image fit; text content/font/
  size/color/alignment/line spacing/bold/italic.
- Multi-selection (Shift-click / layer list), alignment (left/center/right/top/middle/bottom),
  distribution (horizontal/vertical), snapping to page/grid/other layer edges with a consistent
  *screen-space* threshold (convert to document units via current zoom).
- Rotation handle + numeric angle; aspect-locked resize (Shift/checkbox); direct photo-crop mode
  (drag to pan, wheel/zoom control) with inverse-transform hit-testing.
- `libs/editor_geometry.py`: one set of pure functions for document↔screen transforms,
  inverse-rotated hit testing, handle positions (8 resize + rotation), selection bounds, snapping,
  aspect-lock resize math. Tested at multiple zoom/window sizes.
- Commands/history: one undo entry per continuous gesture (drag/resize/rotate/crop), all mutations
  advance revision; no-ops do not; dirty state equals "current document differs from last saved
  content" (Undo back to saved content is clean); inspector edits are flushed/applied consistently
  before Save/Save As/Duplicate/activation/close; invalid field input keeps editor open with a
  message and does not mutate the document.
- `libs/editor_recovery.py`: atomic debounced drafts under `data_root/editor-recovery/` (outside the
  templates glob), keyed by document id + source filename; `save_draft/load/list/discard`; reopen
  offers Recover/Discard without overwriting the saved layout; never restore a draft into another
  document/event; remove draft only after successful save or explicit discard.
- Preview job manager: at most one active render worker + one latest pending snapshot; stale tokens
  reject old results; rapid edits never spawn unbounded workers; preview-limit/render errors keep
  the document editable/saveable and are visible.
- Temporary "peek under foreground" affects the editor preview only; saved `visible` stays the
  source of truth for final output.
- Keyboard shortcuts (Cmd/Ctrl+Z, Shift+Cmd+Z, Cmd+C/V/D, Delete/Backspace, arrows 1 px/Shift 10)
  must not fire while a TextInput is focused or a modal picker is open; visible buttons remain.
- Real-widget checks: add text/image/logo, rotate+hit-test, crop drag, multi-select+align,
  reorder/hide/lock, undo/redo, recovery, save/reopen, preview=final, rapid preview edits.

## 4. Desktop event setup (`libs/event_editor_model.py`, `libs/event_editor.py`, `libs/events.py`;
owner: event-eng)

- Reuse EventStore only (`list_events/get_event/create_event/duplicate_event/save_event/
  get_active_event_id/set_active_event_id`, existing atomic writes). No new HTTP API.
- `EventEditorModel`: list/get active/create/duplicate/rename/activate; update event settings and
  layouts; validate; preflight. Preserve IDs/assets.
- New optional event settings with backward-compatible defaults (added to `libs/events.py` schema
  validation/defaults so old events keep working):
  - `countdown_first` and `countdown_next`: int 0..60; absence falls back to existing event
    `countdown` (default 5). Runtime: first shot uses countdown_first, later shots countdown_next.
  - `confirm_timeout_seconds`: int 1..300 default 30 (ConfirmCapture inactivity → home).
  - `review_timeout_seconds`: int 1..300 default 60 (Review inactivity → home; existing 60).
  - existing `filters`, `templates`, `share_enabled`, `print_enabled`, `public_gallery`,
    branding `title/subtitle/accent_color/logo`, countdown preserved.
- `EventEditorScreen` (Kivy, existing style): event list + create/duplicate/rename/activate; layout
  assignment (add/remove templates, capture-readiness markers, Edit Layout action); settings form;
  branding; preflight results; save/apply; launch booth action.
- Preflight: every assigned layout file exists/parses/validates, has ≥1 visible photo layer and
  positive capture count, artwork/fonts resolve, storage OK, camera identity/readiness. Camera
  absence must not block authoring; it blocks launching capture with an actionable message.
- Session safety: editing/activating an event while a guest session is active must not mutate that
  session's frozen snapshot or layouts mid-capture; queue for next session or block visibly (Lead
  wires the app/session check; model exposes `change_blocked_reason(active_session)`).
- Lead wires `photoboothapp.py`/`libs/screens.py`: EVENT_EDITOR screen + operator buttons; session
  timing snapshot (`session.event_snapshot.settings`), countdown_first/next consumers, confirm/
  review inactivity timers from the snapshot; zero countdown → exactly one immediate capture;
  preflight/camera-launch guards; no shared-file edits by agents.

## 5. Integration ownership (Lead) and verification (Stage 7)

- Lead owns `photoboothapp.py`, `libs/screens.py`, `libs/config.py`, translations, PyInstaller spec,
  `libs/layout_editor_check.py` extensions, shared integrations. Agents deliver scoped modules +
  tests and message the Lead with exact wiring snippets.
- Browser/web editor: must not silently flatten v3. `libs/web_server.py` template save/duplicate/
  listing must refuse v3 editing with a clear error while still listing it read-only (Lead minimal
  patch; do not expand sharing).
- Packaged acceptance: rebuild `dist/InfiBooth.app`; copy outside checkout; fresh
  `PHOTOBOOTH_DATA_ROOT`; native checks via `--editor-check` extended to event creation →
  layout edit/save/reopen → activation → rendered output match, plus rich canvas tools, save
  failure, empty-draft rejection, recovery, slow-preview edits; existing-data copy compatibility;
  preserve bundle id/data root/env; no camera required. Physical mouse/Sony/Finder/TCC/printing/
  signing only claimed if actually performed.
