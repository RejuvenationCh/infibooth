# Packaging the macOS `.app`

The self-contained app bundles the Python interpreter, Kivy, OpenCV, Flask and the
other runtime dependencies plus the read-only resources, so it runs outside the
source checkout without Homebrew Python or the development `.venv`. The local
build is **unsigned and not notarized**: it is fine for this Mac, not for
distribution (see the pending checks below).

## What is bundled vs. what is writable

Bundled read-only resources (inside `PhotoBooth.app/Contents/Frameworks`, which is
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

Output: `dist/PhotoBooth.app` (git-ignored, about 220 MB, arm64, ad-hoc signed by
PyInstaller with no Developer ID). The script checks that the interpreter exists,
that PyInstaller is installed, removes stale `packaging/build`/`dist/PhotoBooth.app`,
runs `python -m PyInstaller --noconfirm --clean packaging/PhotoBooth.spec`, then
verifies the executable exists and prints its architecture.

`packaging/PhotoBooth.spec` is the source of truth for bundled data, the windowed
`BUNDLE` layout, the Info.plist camera/local-network usage strings, and the custom
runtime hook.

## Run

Copy the app anywhere (e.g. `/Applications`) and double-click it in Finder, or:

```bash
open "dist/PhotoBooth.app"
```

A local build is not quarantined, so Gatekeeper does not block it. No Terminal,
browser, or development venv is needed; the booth window starts directly and the
Flask sharing server still starts for guest downloads. The `run-photobooth.command`
launcher remains the source-checkout development path.

### Headless self-test

The app exposes a headless self-test (no window, camera, or web server) that seeds
the data root, loads config/templates through the resolved paths, and renders a
synthetic v2 layout:

```bash
cd /tmp
"/path/to/PhotoBooth.app/Contents/MacOS/PhotoBooth" --self-test
# exit 0 on success; prints one line: SELFTEST_JSON {...}

# fresh isolated data root:
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) \
  "/path/to/PhotoBooth.app/Contents/MacOS/PhotoBooth" --self-test
```

The entry point disables Kivy's own argument parsing for this flag internally, so no
environment variable is required.

## Final rebuild verification (Lead, after the --self-test argv fix)

Rebuilt from the current committed tree after the entry-point fix (self-test no longer
needs `KIVY_NO_ARGS=1`), copied to `/tmp/pb-final/PhotoBooth.app` (outside the checkout):

- Bundle: 219 MB, `Mach-O 64-bit executable arm64`, 0 PyInstaller warnings; bundles
  `web/editor/template_editor.html`, `translations/en.json|fr.json`, default templates,
  config.ini, and 21 gphoto2 camlibs + its libgphoto2/libusb dylibs.
- `cd /tmp && PhotoBooth.app/Contents/MacOS/PhotoBooth --self-test` → exit 0,
  `frozen:true`, `resource_root` under the copied app bundle, default data root
  `~/Library/Application Support/PhotoBooth`, `ok:true`, render 900×300.
- Same self-test with `PHOTOBOOTH_DATA_ROOT=$(mktemp -d)` → exit 0, freshly seeded
  `config.ini`, `templates/{fullpage,strip}.json`, `logs/`, `DCIM/`, `ok:true`.
- Normal launch from `/tmp` with a fresh isolated `PHOTOBOOTH_DATA_ROOT`: process stayed
  alive, data root seeded (`DCIM/events`, `DCIM/save`, `DCIM/tmp`, templates, logs),
  app log shows `Window: Provider: sdl2`, `Base: Start application main loop`, the
  auto-created event and `WebServer: Server started successfully`; `lsof` found **0**
  open files under the source checkout; SIGTERM quit cleanly.
- No Sony attached during this run: the app logged
  `No tethered camera matches MODEL='Sony ZV-E10 (Control)' ... Detected cameras: none`
  and showed its error screen — it did **not** silently use the built-in webcam.
- `otool -L` on the executable has no load command pointing at the source checkout.

## Verification recorded for this port (2026-10-30)

Performed on macOS 27.0.1 / arm64 with PyInstaller 6.22.3. "Build" is a real local
build; the app was copied to `/private/tmp` (outside the checkout) before running.

- `bash packaging/build_app.sh` → exit 0; `dist/PhotoBooth.app` 219 MB; executable
  `Mach-O 64-bit executable arm64`; bundle identifier `local.photobooth.app`.
- `"/private/tmp/pb-app-accept/PhotoBooth.app/Contents/MacOS/PhotoBooth" --self-test`
  (cwd `/private/tmp`) → exit 0:
  `SELFTEST_JSON {"frozen": true, "data_root": ".../Library/Application Support/PhotoBooth", "resource_root": ".../pb-app-accept/PhotoBooth.app/Contents/Frameworks", "config_path": ".../config.ini", "dcim": ".../DCIM", "templates": ["fullpage.json", "strip.json"], "layout_errors": [], "capture_count": 2, "render_shape": [900, 300, 3], "render_file_bytes": 25432, "preview_shape": [900, 300, 3], "ok": true}`
- Same self-test with a fresh `PHOTOBOOTH_DATA_ROOT=$(mktemp -d)` → exit 0, same
  JSON shape with `data_root` under the temp dir and freshly seeded `config.ini`,
  `templates/fullpage.json`, `templates/strip.json`, `logs/photobooth_*.txt`,
  `DCIM/`; `ok: true`.
- Normal `open -n` launch from the copied app with an absent
  `~/Library/Application Support/PhotoBooth` → app process stayed alive
  (`Contents/MacOS/PhotoBooth`, 9 s observation), fresh data root seeded as above,
  Kivy log contained `Window: Provider: sdl2` and `Base: Start application main
  loop`, templates loaded from `Application Support/PhotoBooth/templates/`, and the
  Flask server logged `WebServer: Server started successfully` on `0.0.0.0:5000`.
  `lsof` showed **zero** open files under the source checkout.
- Clean quit (SIGTERM) → process exited within 2 s; log shows
  `Base: Leaving application in progress...`, `WebServer: Server stopped`,
  `UsbTransfer: stop()`.
- Expected environment error only: no Sony ZV-E10 was attached, so the configured
  `[Camera] BACKEND=gphoto2` selection reported `No tethered camera matches
  MODEL='Sony ZV-E10 (Control)'...` and the booth showed its error screen — it did
  **not** silently fall back to a webcam. `gphoto2` was loaded from the bundle
  (it reported "Detected cameras: none" instead of a dependency error).
- Bundle contents checked: `Contents/Frameworks/{assets,web,translations,templates,
  config.ini}`, `web/editor/template_editor.html`, `translations/en.json|fr.json`,
  `gphoto2/*.dylibs` (libgphoto2/libusb), 21 camlibs + 4 iolibs. `otool -L` on all
  Mach-O files shows no load command pointing at the source checkout.
- Non-fatal warning still present in the app log: duplicate SDL2/Cocoa class names
  from OpenCV's and Kivy's separate SDL2 copies (`objc[...]: Class ... implemented
  in both ...`). The window starts and quits cleanly; this pre-existing dependency
  conflict is unchanged by packaging.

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
| Rebuild after changing Python sources | Re-run `bash packaging/build_app.sh`; editing `dist/PhotoBooth.app` is never required |
