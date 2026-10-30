# Packaging the macOS `.app`

The self-contained app bundles the Python interpreter, Kivy, OpenCV, Flask and the
other runtime dependencies plus the read-only resources, so it runs outside the
source checkout without Homebrew Python or the development `.venv`. The local
build is **unsigned and not notarized**: it is fine for this Mac, not for
distribution (see the pending checks below).

## What is bundled vs. what is writable

Bundled read-only resources (inside `InfiBooth.app/Contents/Frameworks`, which is
`sys._MEIPASS` at runtime):

- `assets/`, `web/`, `translations/`, default `templates/*.json`, default `config.ini`
- Kivy/OpenCV/numpy/Pillow/qrcode/psutil/lxml/Flask and their dylibs
- `gphoto2` with its bundled libgphoto2/libusb dylibs and the libgphoto2
  `camlibs`/`iolibs` drivers (when the optional package is installed in the build venv)

Writable user data (created/seeded on first launch by
`libs.app_paths.seed_user_data()`):

```
~/Library/Application Support/PhotoBooth/
├── config.ini           # copied from the bundle once; user edits are never overwritten
├── templates/           # seeded defaults; web editor writes here
├── logs/                # Kivy/application logs
└── DCIM/                # events/, save/, tmp/ photos and session data
```

`PHOTOBOOTH_DATA_ROOT=/some/dir` overrides the writable root (tests/portable runs).
Nothing from the source checkout is needed at runtime; the bundle does not include
`DCIM/` or `logs/`.

## Build

Prerequisites: macOS arm64, the project `.venv` created by `bash install.sh`, and
the build-only packages:

```bash
.venv/bin/python -m pip install -r requirements-packaging.txt   # PyInstaller 6.22.3
```

Build:

```bash
cd /path/to/py-photobooth-simple-macos
bash packaging/build_app.sh
```

Output: `dist/InfiBooth.app` (git-ignored, about 220 MB, arm64, ad-hoc signed by
PyInstaller with no Developer ID). The script checks that the interpreter exists,
that PyInstaller is installed, removes stale `packaging/build`/`dist/InfiBooth.app`,
runs `python -m PyInstaller --noconfirm --clean packaging/PhotoBooth.spec`, then
verifies the executable exists and prints its architecture.

`packaging/PhotoBooth.spec` is the source of truth for bundled data, the windowed
`BUNDLE` layout, the Info.plist camera/local-network usage strings, and the custom
runtime hook.

## Run

Copy the app anywhere (e.g. `/Applications`) and double-click it in Finder, or:

```bash
open "dist/InfiBooth.app"
```

A local build is not quarantined, so Gatekeeper does not block it. No Terminal,
browser, or development venv is needed; the booth window starts directly and the
Flask sharing server still starts for guest downloads. The `run-photobooth.command`
launcher remains the source-checkout development path.

### Desktop event/editor acceptance checks

The rebuilt app can drive the real layered editor and native event setup headlessly:

```bash
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) "$APP/Contents/MacOS/InfiBooth" --editor-check "$(mktemp -d)"
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) "$APP/Contents/MacOS/InfiBooth" --desktop-check "$(mktemp -d)"
```

`--editor-check` covers layered canvas editing, assets/recovery, repeated captures, preview/export
parity and save/reopen; `--desktop-check` covers event creation/settings/assignment, preflight,
session-safety and the end-to-end event → layout → activation → rendered-output match. Both write
JSON reports plus preview/render artifacts and exit 0 only when every step passes. Existing data
roots must be copied/isolated for verification; the checks never touch camera originals.

### In-app desktop editor check

The packaged app can drive its real in-app layout editor headlessly (window opens, scripted GUI
actions run, then it exits) to verify the editor outside the checkout without a browser or camera:

```bash
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) \
  "/path/to/InfiBooth.app/Contents/MacOS/InfiBooth" --editor-check "$(mktemp -d)"
# exit 0; writes editor-check.json + editor-preview.png + editor-final-render.png
```

It exercises the real widgets (file picker, drag/resize pointer events, numeric panels, undo/redo,
preview/final render parity, save/reopen/duplicate, event assignment). See
`docs/reviews/desktop-editor.md`; the screenshot-free report is the evidence.

### Headless self-test

The app exposes a headless self-test (no window, camera, or web server) that seeds
the data root, loads config/templates through the resolved paths, and renders a
synthetic v2 layout:

```bash
cd /tmp
"/path/to/InfiBooth.app/Contents/MacOS/InfiBooth" --self-test
# exit 0 on success; prints one line: SELFTEST_JSON {...}

# fresh isolated data root:
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) \
  "/path/to/InfiBooth.app/Contents/MacOS/InfiBooth" --self-test
```

The entry point disables Kivy's own argument parsing for this flag internally, so no
environment variable is required.

## Final verification (InfiBooth, audit-fix build)

Built from the committed tree at code commit `84f80cc` after the five audit fixes and the
InfiBooth rename; unsigned local arm64 build.

- `bash packaging/build_app.sh` → exit 0; `dist/InfiBooth.app`, 219 MB, executable
  `Mach-O 64-bit executable arm64`; no stale `dist/PhotoBooth.app`.
- Bundle metadata: `CFBundleName`/`CFBundleDisplayName` = **InfiBooth**, executable **InfiBooth**;
  `CFBundleIdentifier` remains **`local.photobooth.app`** (stable app identity), and the writable
  data root remains `~/Library/Application Support/PhotoBooth` (`PHOTOBOOTH_DATA_ROOT` unchanged).
- Copied to `/tmp` (outside the checkout); `InfiBooth.app/Contents/MacOS/InfiBooth --self-test`
  (no env workaround) → exit 0, `product_name: InfiBooth`, `frozen: true`, templates loaded,
  `ok: true`; same with a fresh `PHOTOBOOTH_DATA_ROOT` (seeds config/templates/logs/DCIM).
- Existing-data compatibility: copy of the real `~/Library/Application Support/PhotoBooth`
  combined with current `DCIM`/`templates`/`config.ini`, run with
  `PHOTOBOOTH_DATA_ROOT=<copy>` → self-test found **2 events, 1 session, 1 legacy session, both
  templates**, `ok: true`; existing original JPEG and session manifest sha256 unchanged.
- Normal launch from `/tmp` with a fresh isolated data root: app stayed alive, `Window: Provider:
  sdl2`, `Base: Start application main loop`, web server started, **0** open files under the
  source checkout, clean SIGTERM quit. No camera attached: app reported the configured Sony as
  absent and did **not** fall back to the built-in webcam.
- Bundle/dependency checks: no checkout dylib links (`otool -L`), no embedded checkout path under
  `Contents/Frameworks`, web editor/translations/default templates present, gphoto2 camlibs+dylibs
  bundled.
- In-app desktop layout editor included: `--editor-check` passed 23/23 GUI checks from `/tmp` with
  a fresh data root and from a copy of the existing data root (originals/session manifests
  unchanged); no browser/webview involved.
- Audit fixes in this build: template APIs require admin auth (401/403), bounded layout validation
  (hostile source index fails in ~0.0000 s; slot/capture/artwork limits), editor source compaction,
  duplicate-of-current-document, preview relative-artwork resolution with visible 400 errors, and a
  real-Chrome editor check (6/6). Evidence: `docs/reviews/audit-fixes-a54d907.md`.

## Not verified / pending

- Code signing/notarization/distribution (no Developer ID used); Gatekeeper
  behavior for a downloaded copy is untested.
- Finder double-click interaction and macOS Camera/Local Network permission
  prompts (the TCC prompts were not exercised; the test camera was not attached).
- Camera-attached launch and clean-quit camera release (no Sony/webcam attached).
- Intel/universal build (spec targets arm64 only), and the packaged app on an
  older minimum macOS than the build host.
- Real guest phone sharing, printing, and booth-session capture from the packaged app.

## Troubleshooting

| Symptom | Action |
|---|---|
| `PyInstaller is not installed` | `.venv/bin/python -m pip install -r requirements-packaging.txt` |
| App starts but sharing is unavailable | Another process may hold `[Sharing] PORT` (default 5000); the booth still runs. Change the port in `config.ini` and restart |
| `objc[...] Class ... implemented in both ... Kivy ... cv2` | Known non-fatal OpenCV/Kivy duplicate SDL2 warning; imports/app start continue |
| Camera error screen in the packaged app | The selected tethering camera is absent; attach it or set `[Camera] BACKEND=opencv` in the writable `config.ini` |
| Rebuild after changing Python sources | Re-run `bash packaging/build_app.sh`; editing `dist/InfiBooth.app` is never required |
