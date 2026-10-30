# Layout v2 + macOS .app contract (current scope)

Status: authoritative for this work stage. Preserve current Kivy visual design, Sony capture
backend, event/session storage, originals and sharing. Deferred: sharing changes, AI/video,
visual redesign, Kivy-native slot-editor screen.

Worktree: `/Users/rejuvenation/py-photobooth-simple-macos`, branch `macos-photobooth`.
Baseline before this stage: `571 passed` (`pytest`), physical Sony capture verified
(`docs/reviews/hardware-zve10.md`). Real Sony sample originals for manual checks:
`DCIM/events/3e950bec9a09470180551e862541fcad/sessions/ffda3724fa1645329db72f2b3256f485/originals/00..02.jpg`
(3008x2000). `ptpcamerad` was stopped; camera may need re-plug.

## A. Template JSON v2 (backward compatible)

Files stay `templates/*.json`; the browser editor and `TemplateCollage` keep reading them.

```jsonc
{
  "schema_version": 2,
  "name": "My Layout", "description": "...",
  "page": {"width": 600, "height": 1800},          // output pixels; 100..10000
  "photos": [
    {
      "x": 30, "y": 30, "width": 540, "height": 520,
      "source": 0,                                  // capture index; default = slot index
      "crop": {"x": 0.5, "y": 0.5, "zoom": 1.0}     // normalized crop centre + zoom >= 1
    }
  ],
  "background": "data:image/png;base64,...",        // optional; data URI (preferred) or legacy path
  "foreground": "data:image/png;base64,...",        // optional; transparent PNG stays alpha-blended
  "duplicate_horizontal": false,
  "print_params": {"PageSize": "w288h432", "print-scaling": "fit"}
}
```

Rules:
- Absent `schema_version` = legacy v1. Legacy slots without `source`/`crop` behave exactly as today
  (source = slot index, crop centred, zoom 1). Legacy templates and all existing session saved
  photos must keep working unchanged; do not bulk-rewrite existing template files.
- `crop.x`/`crop.y` are the crop-window centre in normalized source coordinates (0..1; 0.5 =
  centre). `crop.zoom` >= 1.0; `1.0` = the smallest window that still covers the slot ("cover").
  The crop window is computed in source pixels using the slot aspect, then resized to
  `width`x`height` with the existing single-pass `FileUtils.resize_and_crop`-style quality.
- Capture count = `max(source) + 1` over slots (dense indices required; validate gaps and
  page/slot bounds). Three unique shots in six slots (`source` 0,1,2,0,1,2) => 3 captures.
  A photo may be used in any number of slots; no extra capture is taken.
- `background` renders first, photos next (each clipped to its slot), `foreground` last with alpha
  compositing. Output is exactly `page.width` x `page.height` at render time (never an editor
  screenshot). Imported background/foreground artwork is embedded as a data URI so moving the
  source artwork cannot break the layout.
- `TemplateCollage` API additions (keep existing methods/signatures):
  - `get_capture_count() -> int` (legacy: number of slots)
  - `get_capture_aspect_ratio() -> float | None` (v2: None => capture/preview full frame;
    legacy: existing first-slot ratio so old layouts render unchanged)
  - `get_slot_count() -> int`; `get_slot_sources() -> list[int]`
  - `assemble(image_paths, output_path=None, for_print=False)` keeps its signature but
    `image_paths` is indexed by capture source (length >= capture count).
  - `get_preview()` uses dummy photos for `get_capture_count()` and must use the same assemble path.
  - Validation helper (e.g. `validate_layout(data) -> list[str]`) raises/flags clear errors for
    bad page size, out-of-bounds slots, non-dense sources, invalid crop/zoom, missing name.
- `FileUtils` gains one helper (or `TemplateCollage` private) for arbitrary crop centre+zoom;
  do not change existing `resize_and_crop` behaviour for other callers.

## B. Capture/render integration (Lead-owned app/screens; layout agent publishes API)

- `PhotoboothApp.get_format_aspect_ratio(idx)` returns `get_capture_aspect_ratio()`: for v2 this is
  `None` so preview and capture use the full frame; captures are never pre-cropped to the first
  slot's aspect. Legacy templates keep current behaviour.
- `get_shots_to_take(format)` uses `get_capture_count()`; countdown/confirm/progress screens then
  naturally capture three shots for a six-slot repeated-source layout.
- `trigger_collage` passes working images for capture indices `0..capture_count-1`;
  `TemplateCollage.assemble` maps slots via `source`. Session originals stay untouched raw camera
  JPEGs; working files are full-frame (filter output if filters enabled).
- Retake flow: per-shot retake replaces that capture's working file; originals and other slots are
  unaffected. Failed save/recovery must not overwrite originals (existing session behaviour kept).
- Camera selection stays explicit (`gphoto2` + `Sony ZV-E10 (Control)` in this worktree's config);
  never silently fall back to the built-in camera.

## C. Editor/API (in-app Kivy editor implemented; browser editor retained, no visual redesign)

The required authoring UI is now the in-app Kivy editor (`libs/layout_editor.py` /
`libs/layout_editor_model.py`, verified via `photoboothapp.py --editor-check`). The existing browser
editor and its routes are retained for web/operator use; they are not required for layout authoring.
Its previous minimal-control additions remain:
- Per selected photo frame, add minimal controls: `Photo #` (source select 0..capture_count-1),
  crop X, crop Y, zoom (number inputs; defaults 0.5/0.5/1), plus "reset crop". Show source number
  on the frame label and always draw the slot rectangle/foreground layering.
- Add/keep: add/remove frame, drag + resize (existing behaviour must keep working), background/
  foreground PNG/JPEG import embedded as data URI (existing behaviour), duplicate layout, save to
  server, custom page width/height, template list/select, print params/duplicate flags.
- Add `POST /api/templates/preview` (or GET with JSON body avoided): render the posted template
  through `TemplateCollage` with dummy photos and return `image/png`; editor shows that render as
  the composition check so "editing result = final output" is verifiable. Reject invalid layouts
  with clear JSON errors (validation helper from section A imported by web_server, not duplicated).
- Add `POST /api/templates/<filename>/duplicate` (admin session) returning the new filename; or
  implement duplicate with the existing POST + filename=null; document which.
- Keep `/admin/editor` and existing `/api/templates` behaviour/backward compatibility. No sharing
  changes. Tests use Flask test client + tmp templates dir + synthetic images; no real browser QA
  claim unless actually performed.

## D. Self-contained macOS .app (installer agent; Lead integrates paths)

- New `libs/app_paths.py` (stdlib only): `is_frozen()`, `resource_root()` (bundle `_MEIPASS`/
  `Contents/Resources` when frozen, repo root otherwise), `data_root()`
  (`~/Library/Application Support/PhotoBooth` when frozen, repo root in dev),
  `config_path()`, `templates_dir()`, `logs_dir()`, `dcim_dir()`, `seed_user_data(...)` which
  copies default `config.ini` and `templates/*.json` into the data root only if missing
  (never overwrite user edits). Development behaviour is unchanged.
- Packaging: PyInstaller macOS `.app` (windowed, arm64, Kivy + Flask + OpenCV + numpy + qrcode +
  Pillow + psutil + lxml + gphoto2 with its bundled `.dylibs`); bundle read-only resources
  (`assets/`, `web/`, `translations/`, default `templates/`, default `config.ini`, docs optional);
  writable `config.ini`, `templates/`, `logs/`, `DCIM/` live under `data_root()`. No runtime
  dependency on Homebrew Python, the dev `.venv`, the source checkout, or opening a browser;
  the Flask server still starts for guest sharing but booth capture/review/print does not need it.
- New build script/spec (e.g. `packaging/build_app.sh` + `.spec`) and verification: build, copy
  `.app` to a path outside the checkout, launch it (Finder/`open` acceptable evidence if observed),
  confirm process/window start, fresh `data_root()` creation, template/config seeding, clean quit.
  Report honestly which launch/permission/hardware checks were actually performed.
- Lead edits `libs/config.py`, `photoboothapp.py`, and coordinates `libs/web_server.py` to use
  `app_paths` once the interface is published; installer agent must not edit those files.

## E. Acceptance for this stage

1. `pytest` suite green; new tests for v2 render/crop/zoom/repeat/transparency/back-compat/
   validation, editor API (preview/duplicate/save round-trip), capture-count/aspect integration.
2. Scripted end-to-end (no hardware needed): synthetic captures -> v2 layout (bg + 2 slots sharing
   one source + transparent foreground) -> render at page size -> verify pixel positions, alpha
   over photo, repeated source, crop/zoom differences, output dimensions; then repeat using the
   three real Sony originals from the live session and inspect the rendered strip.
3. Capture-flow integration test proves 6 slots with 3 unique sources => 3 captures, full-frame
   working files, originals unchanged.
4. No silent webcam fallback, no destructive overwrite of originals, legacy template/session
   compatibility.
5. `.app` builds and launches outside the checkout with user data in Application Support; real
   Finder/camera/on-site checks that could not be run are reported as pending, not passed.
6. Explicitly deferred: Kivy-native slot editor screen (browser editor is the current authoring
   UI), sharing expansions, AI/video, visual redesign.
