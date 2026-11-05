# In-app desktop layout editor — implementation and GUI verification

Status: implemented in Kivy (existing stack/style), verified through the real widget tree in the
source app and inside the packaged `InfiBooth.app` copied outside the checkout. No browser,
localhost page or webview is used by the editor.

## Files

- `libs/layout_editor_model.py` (new, no widgets): layout-v2 document model used by the editor —
  new/open/duplicate/save, page presets and custom dimensions, slot add/delete/duplicate/
  geometry/crop/source operations with capture-source compaction, embedded PNG/JPEG artwork
  (data URIs), bounded undo/redo history, sample-photo preview and final render through the real
  `TemplateCollage`, active-event assignment, validation.
- `libs/layout_editor.py` (new): Kivy `LayoutEditorScreen`, `EditorCanvas` (zoom-to-fit preview
  image + slot overlays, selection, 8 resize handles, drag/resize), properties panel, in-app
  artwork file picker (`ArtworkPickerOverlay`), layout list overlay, unsaved-changes confirm,
  asynchronous preview rendering with stale-result guards, toolbar actions.
- `libs/layout_editor_check.py` (new): scripted GUI check used by `--editor-check`.
- Integration: `libs/screens.py` (new `LAYOUT_EDITOR` screen; `EDIT LAYOUT` actions on the start,
  diagnostic and camera-error screens; `SelectFormatScreen.reload_formats()`), `photoboothapp.py`
  (`--editor-check` mode, layout reload after edits, window-sized screen manager),
  `packaging/PhotoBooth.spec` hidden imports, translations for the operator buttons.

## User workflow implemented

1. Operator opens the editor from the start screen icon, the diagnostics `EDIT LAYOUT` button, or
   the camera-error screen (camera absence never blocks editing).
2. NEW layout, OPEN existing layout from an in-app layout list, or DUPLICATE the current layout.
3. Strip (600×1800), full-page (1800×1200) presets or custom page width/height.
4. Import PNG/JPEG artwork with the in-app desktop file picker; embedded as a data URI so moving or
   deleting the original file cannot break the layout; PNG transparency is preserved.
5. Choose background or foreground layer; toggle foreground visibility while editing.
6. Add slots; select, drag and resize them on the canvas with visible outlines and eight handles;
   delete/duplicate slot actions.
7. Edit selected slot X/Y/width/height numerically; choose its capture source (`Photo #`) including
   `+ CAPTURE`; one photograph can be reused in many slots while capture count stays at the number
   of unique sources (6 slots / 3 sources → 3 captures).
8. Per-slot crop X, crop Y and zoom (numeric controls), reset crop.
9. Preview always uses sample photographs (bundled dummy assets) rendered by the real layout
   renderer at the configured output size — no camera required; preview and final render are
   byte-identical for the same inputs.
10. SAVE (new layouts get a unique filename), SAVE AS/DUPLICATE, reopen, and USE FOR EVENT adds the
    layout to the active event's template whitelist. Undo/redo covers add/delete/duplicate/
    geometry/crop/source/page/artwork changes; a continuous drag is one undo step.

Visible controls were added in the existing Kivy style; the existing screens/visual design were not
redesigned. The browser editor remains available for web/operator use, but layout authoring no
longer requires it.

## Verification — source app

Command (isolated data root, output dir):

```
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) .venv/bin/python photoboothapp.py --editor-check "$(mktemp -d)"
```

Result: exit 0, `EDITOR_CHECK_JSON {ok:true, steps:23, captures:3, slots:6, page:600x1800}`.
The check drives the actual widgets, not the model directly:

| Check | Result |
|---|---|
| Operator access from start screen / camera-error screen (camera absent) | editor opened both ways |
| Open existing layout through the in-app layout list; create new layout | fullpage.json 1800×1200 opened; new layout created |
| In-app file picker selection + import; source file deleted after import | foreground/background embedded and still render |
| Custom page dimensions + strip preset + zoom-to-fit | 721×1081 accepted; fit active |
| Add 3 slots + duplicate to 6 slots reusing 3 sources | sources `[0,0,1,1,2,2]`, captures **3** |
| Delete selected slot then undo | slot count restored, sources unchanged |
| Numeric X/Y/W/H edit through panel | `(22,34,220,160)` applied |
| Numeric crop/zoom edit | `{x:0.25,y:0.75,zoom:1.5}` applied |
| Capture-source reassignment through spinner | sources updated, still 3 captures |
| Mouse drag (synthetic pointer through real `EditorCanvas` handlers) | slot moved `(20,610)→(108,561)` |
| Undo/redo drag | restored `(20,610)`, redo `(108,561)` |
| Mouse resize through east handle | width `260→358` |
| Foreground visibility toggle | hidden preview changes; visible matches final |
| Preview vs final render | `np.array_equal` true, 600×1800; texture applied to canvas |
| Save + reopen through toolbar handlers | v2 JSON written, reopened layout identical |
| Duplicate with unsaved title/crop edits | new file has edits, original file bytes unchanged |
| Select layout for active event | filename added to event template whitelist |

Rendered artifacts were inspected: gold transparent foreground frame over six sample-photo slots
(repeated sources with independent crops), background gallery visible through gaps.

## Verification — packaged InfiBooth.app outside the checkout

`dist/InfiBooth.app` rebuilt after this work; copied to `/tmp/infibooth-editor-final`; run from
`/tmp` with a fresh data root:

```
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) /tmp/infibooth-editor-final/InfiBooth.app/Contents/MacOS/InfiBooth \
  --editor-check "$(mktemp -d)"
```

- exit 0, `ok:true`, **23/23 checks**, 3 captures / 6 slots / 600×1800 page, preview == final.
- fresh data root seeded and now contains the two edited layouts + default templates.
- copied existing-data root (Application Support + existing `DCIM`/templates/config): editor check
  exit 0, active existing event found and layout added to its whitelist; existing camera **originals
  and session manifest sha256 unchanged**.
- Bundle checks: `CFBundleName/DisplayName/Executable = InfiBooth`, `CFBundleIdentifier
  local.photobooth.app` unchanged, 219 MB arm64, no checkout dylib links or embedded checkout paths.
- Run without camera: app reports the configured Sony absent (no webcam fallback); editor check
  still passes, proving camera absence does not block editing.
- Report/artifacts (`editor-check.json`, `editor-preview.png`, `editor-final-render.png`) are written
  to the requested output directory.

## Remaining limitations (honest)

- Pointer verification uses synthetic Kivy touch events through the real canvas/hit-testing code,
  not a physical mouse; a human click-through of the packaged app is still recommended.
- The file picker is the in-app Kivy `FileChooser` (desktop UI within the app), not the native macOS
  `NSOpenPanel`.
- Interactive preview refuses canvases above 12 megapixels (saving/final rendering still work at the
  validated size, up to 10000×10000); typical strip/full-page sizes are well below the cap.
- Editor controls are functional/minimal in the existing style; no visual redesign.
- No camera-attached, Finder/TCC, printing or signing verification is claimed for this milestone;
  the earlier Sony hardware verification is unchanged.
