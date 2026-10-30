# Audit fixes and InfiBooth rename — evidence (a54d907 → current)

Source audit: `AUDIT_A54D907_AND_INFIBOOTH_HANDOFF.md` (five must-fix findings).
Every fix below was reproduced before the change, regression-tested after it, and re-verified by
the Lead from the committed tree.

## Finding 1 — unbounded layout validation (P1) — FIXED

- Before: one slot with `source: 1000000000000` made validation iterate toward 1e12. Reproduced in
  a subprocess that did not terminate within 15 s (the regression test failed with
  "did not terminate: unbounded dense-source loop").
- Fix (`libs/layout_schema.py`, commit `95ddc95`): per-slot source range check happens before any
  dense-index work; dense check is O(number of slots). Limits added: `MAX_SLOTS=64`,
  `MAX_CAPTURES=64` (sources 0..63), `MAX_ARTWORK_LENGTH=16 MiB`, `MAX_ARTWORK_REFERENCE_LENGTH=4096`,
  `MAX_LAYOUT_BYTES=34,603,008`; helpers `limits()/max_layout_bytes()/slot_limit()/capture_limit()`.
  `get_capture_count()` clamps to 64 and never iterates toward a hostile value.
- After: hostile validation returns the clear error in **~0.0000 s**
  (`photo slot 0: source must be between 0 and 63 (got 1000000000000; …)`), and
  `get_capture_count` returns 64. Realistic 6-slot/3-source, 50-slot strip, shipped
  strip/fullpage and legacy templates still validate.
- Tests: `test/test_layout_validation_limits.py` (22) including the subprocess timeout regression;
  layout suites 93 passed. Web route additionally sets `MAX_CONTENT_LENGTH = max_layout_bytes()`.

## Finding 2 — missing template authorization (P1, inherited) — FIXED

- Before: `/api/templates` POST/overwrite, DELETE (and listing) accepted anonymous requests even
  with an admin password configured.
- Fix (`libs/web_server.py`, commit `d7af5d2`): GET/POST/DELETE/duplicate/preview all require the
  existing admin session; XHR gets JSON 401 `{"error":"Admin authentication required.",
  "code":"unauthorized"}`; mutations additionally reject cross-origin with 403 `forbidden_origin`.
  `/admin/editor` remains 302 → `/admin/login`.
- Independent verification (fresh Flask test client, admin password set):
  anonymous list/create/overwrite/delete/preview/duplicate → all **401**, template dir remained
  `[]`; after login, create/list/preview → **200** and the file was written.
- Tests: `test/test_template_editor_api.py` (24) prove anonymous attempts leave files byte-identical
  and authenticated save/overwrite/list/delete still work.

## Finding 3 — invalid capture references after editor add/delete (P2) — FIXED

- Before: delete the only source-0 slot from `[0,1,2]` produced `[1,2]` → save 400; adding a slot
  to a 6-slot/3-capture layout assigned source 6 → gaps.
- Fix (`web/editor/template_editor.html`, commit `d7af5d2`): after add/delete/source-reassign the
  editor compacts sorted unique sources to dense `0..n-1` across all slots, preserving repeated
  photo mappings and slot order; a new slot gets `source = current capture count` (never slot
  count); legacy implicit-source layouts stay legacy.
- Real-browser evidence (Playwright + installed Google Chrome, disposable loopback server):
  - delete sole source 0 → Save **200**, saved sources `[0, 1]`;
  - add slot to 6-slot/3-capture → saved `[0, 1, 2, 0, 1, 2, 3]`;
  - repeated `[0,1,0,1]` + add → `[0,1,0,1,2]`.
- `tools/browser_editor_check.py` → **6/6 checks passed**.

## Finding 4 — duplicate discarded unsaved changes (P2) — FIXED

- Before: Duplicate on a stored layout POSTed only the filename; unsaved title/geometry/crop/artwork
  were lost.
- Fix (`web/editor/template_editor.html`, commit `d7af5d2`): Duplicate deep-clones the **current
  in-memory** template (name + " (copy)") and creates a unique file via `POST /api/templates` with
  filename omitted; original file untouched; new entry appended/selected.
- Real-browser evidence: unsaved title `Innsbruck unsaved name`, slot `x=12`, crop
  `{0.25,0.75,1}` → duplicate file contains exactly those values with name
  `Innsbruck unsaved name (copy)`; original file bytes unchanged.

## Finding 5 — preview lost relative-path artwork (P2) — FIXED

- Before: preview rendered from a temp-dir JSON, so relative artwork resolved against the temp dir
  and returned a successful blank white preview while the saved template rendered correctly.
- Fix (`libs/web_server.py`, commit `d7af5d2`): non-data-URI background/foreground references are
  resolved against the validated template asset base (`templates_directory`; absolute paths only if
  inside templates dir/data root) before rendering. Missing/disallowed artwork returns HTTP 400
  JSON listing the references; no blank success.
- Tests + browser evidence: relative green artwork preview centre pixel BGR `(0,190,0)` and
  `np.array_equal` with the saved template's real `TemplateCollage` render; missing relative
  artwork → 400 `{"error":"Template artwork could not be resolved.", …, "missing":[…]}`;
  data-URI previews unchanged.

## Rename to InfiBooth

- Visible name updated: Kivy window title and start label, translations en/fr (start + web page
  titles/headings/descriptions), admin/login/logs/events pages, guest error page, installer and
  launcher banners, `camera_check` description, email/WhatsApp defaults, packaging executable,
  bundle/display metadata, build output **`dist/InfiBooth.app`**, README/INSTALLATION and docs.
- Preserved deliberately: repository/module names, `PHOTOBOOTH_DATA_ROOT`,
  `~/Library/Application Support/PhotoBooth`, bundle identifier `local.photobooth.app`, legacy Pi
  hotspot SSID `PhotoBooth`, internal API fields and all existing data. No data migration needed.

## Final verification

- Full suite: **719 passed, 1 skipped** (`pytest`; browser pytest module skipped unless
  `PHOTOBOOTH_BROWSER_TESTS=1`, then it passed).
- Real-browser harness: `.venv/bin/python tools/browser_editor_check.py` → **6/6 passed**.
- Hostile validation: ~0.0000 s with bounded error; capture count clamped to 64.
- Built `dist/InfiBooth.app` (219 MB, unsigned arm64) from the committed tree; metadata:
  CFBundleName/DisplayName `InfiBooth`, executable `InfiBooth`, CFBundleIdentifier
  `local.photobooth.app` (stable identity preserved); executable is Mach-O arm64.
- Copied outside the checkout, `--self-test` (no env workaround):
  `product_name: InfiBooth`, `frozen: true`, templates loaded, `ok: true` (default and fresh
  `PHOTOBOOTH_DATA_ROOT`).
- Existing-data compatibility: copied real `~/Library/Application Support/PhotoBooth` +
  current `DCIM`/`templates`/`config.ini` into a temp data root → self-test found **2 events,
  1 session, 1 legacy session, both templates**, `ok: true`; existing originals and session
  manifest sha256 unchanged.
- Normal launch from `/tmp` with a fresh isolated data root: Kivy `Window: Provider: sdl2`,
  `Base: Start application main loop`, 0 open files under the source checkout, clean SIGTERM.
  Camera was absent: app reported the configured Sony missing and did **not** fall back to the
  built-in webcam.
- Dependency/identity checks: no checkout dylib links or embedded checkout paths; web editor
  bundled; no stale `dist/PhotoBooth.app`.

## Remaining gaps (unchanged / not claimed)

- Kivy-native layout editor remains deferred; authoring still needs the browser editor. Normal
  booth capture/review does not need a browser.
- Browser coverage is the audit flows above, not full mouse drag/resize/import acceptance.
- Preview shows base web output (no print duplication tiling).
- Playwright is an optional dev-only dependency.
- No camera-attached packaged-app run, Finder/TCC prompt observation, printing, or signing/
  notarization was performed in this stage.
