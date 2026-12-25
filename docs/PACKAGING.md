# Packaging the macOS `.app`

## Native Swift `.app` Bundle (v3.0.0, current `main`)

InfiBooth `v3.0.0` builds a standalone native arm64 macOS `.app` bundle (~7.4 MB) directly from `macos-swift/` with zero Python or PyInstaller runtime required.

### Build and Local Install

```bash
cd macos-swift
swift test -Xswiftc -warnings-as-errors
bash ./build_swift_app.sh
```

`macos-swift/build_swift_app.sh`:
1. Compiles the arm64 release binary (`swift build -c release --arch arm64`).
2. Copies the executable and `assets/icons/InfiBooth.icns` into `macos-swift/dist/InfiBooth.app`.
3. Writes `Contents/Info.plist` (`CFBundleShortVersionString` / `CFBundleVersion` `3.0.0`, `CFBundleIdentifier` `local.photobooth.app`, `LSMinimumSystemVersion` `14.0`, `NSCameraUsageDescription`).
4. If a local gitignored `macos-swift/.oauth.env` file exists with `INFIBOOTH_GOOGLE_CLIENT_ID` (and optional secret), embeds those keys for personal local builds. Remove or omit `.oauth.env` before packaging any bundle for external sharing.
5. Applies a local ad-hoc code signature (`codesign --force --deep --sign -`).

Install locally:

```bash
rm -rf /Applications/InfiBooth.app
cp -R macos-swift/dist/InfiBooth.app /Applications/InfiBooth.app
```

Signing status: local builds are ad-hoc signed for integrity on the build Mac. Distributing `InfiBooth.app` to other Macs requires Apple Developer ID signing and notarization.

Writable user data remains outside the bundle at `~/Library/Application Support/PhotoBooth/` (overridable via `PHOTOBOOTH_DATA_ROOT`).

---

## Legacy Python / PyInstaller Packaging (v1.x–v2.x Reference)

> For the historical 24 December 2026 Python/Kivy candidate, see the legacy section in [verification record](TESTING.md)
> and [release notes](RELEASE_NOTES.md).

The self-contained app bundles the Python interpreter, Kivy, OpenCV, Flask and the
other runtime dependencies plus the read-only resources, so it runs outside the
source checkout without Homebrew Python or the development `.venv`. The current
local build is ad-hoc signed. Distribution requires Developer ID signing and
notarization.

## Source ZIP for another Mac

Use a clean, reviewed commit with a default `config.ini` and bundled templates.
Check those files for private values before archiving. The following commands
run from the full Git checkout. They select the runtime and guides from the
commit, leaving out the writable library, virtual environment and Git history.
Use a fresh destination or rename an existing archive before rebuilding.

```bash
mkdir -p dist
git archive --format=zip --prefix=InfiBooth/ \
  -o dist/InfiBooth-2.1.2-source.zip HEAD \
  assets libs templates translations web tools/camera_check.py \
  config.ini photoboothapp.py install.sh install-macos.sh run-photobooth.command \
  requirements.txt requirements-camera.txt requirements-print.txt \
  README.md INSTALLATION.md docs/MACOS.md docs/CAMERA.md \
  docs/CAMERA-COMPATIBILITY.md docs/PRODUCTION-CHECKLIST.md \
  docs/ARCHITECTURE.md docs/TESTING.md docs/PACKAGING.md \
  docs/RELEASE_NOTES.md docs/CHANGELOG.md \
  docs/reviews/hardware-zve10.md
cd dist
shasum -a 256 InfiBooth-2.1.2-source.zip > InfiBooth-2.1.2-source-SHA256SUMS.txt
```

Extract the ZIP into a disposable directory, install and run the self-test
as described in [Installation](../INSTALLATION.md). Send the source ZIP and
its matching checksum. The source ZIP needs Python and internet access for
the initial install. The arm64 app ZIP contains the locally signed app.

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
cd /path/to/InfiBooth
bash packaging/build_app.sh
```

Output: `dist/InfiBooth.app` (git-ignored, about 220 MB, arm64). The script checks
that the interpreter and PyInstaller exist, removes only its own stale build
outputs, regenerates the icon if it is missing, writes
`dist/build-metadata.json` (version, build ID, git commit, Python/PyInstaller/
dependency versions, build time), runs `python -m PyInstaller --noconfirm --clean
packaging/PhotoBooth.spec`, then verifies the executable, the Info.plist version
and build ID and the bundled icon before printing its architecture.

Version and build identity are single-sourced in `libs/version.py`:
`APP_VERSION` (currently `1.2.0`) and `PHOTOBOOTH_BUILD_ID` → `git describe
--always --dirty`. `packaging/PhotoBooth.spec` bundles that metadata, the windowed
`BUNDLE` layout, the `InfiBooth.icns` entry, the Info.plist camera/local-network
usage strings and the custom runtime hook. The generated
`assets/icons/InfiBooth.icns` / `InfiBooth-source.png` are original artwork from
`packaging/make_icon.py` (deep-navy/gold palette, no third-party icon).

After the app build, produce the signed release package:

```bash
bash packaging/sign_app.sh     # real Developer ID if configured, else ad-hoc + honest status
bash packaging/build_dmg.sh    # DMG + app ZIP + SHA-256 checksums, mounted read-only self-test
```

## Run

Copy the app anywhere (e.g. `/Applications`) and double-click it in Finder, or:

```bash
open "dist/InfiBooth.app"
```

A local build is not quarantined, so Gatekeeper does not block it. No Terminal,
browser, or development venv is needed; the booth window starts directly and the
Flask sharing server still starts for guest downloads. The `run-photobooth.command`
launcher remains the source-checkout development path.

## Distribution package (versioned DMG, checksums, signing status)

`packaging/build_dmg.sh` produces the copy-to-Applications DMG and the checksums:

```
dist/InfiBooth-1.2.0-arm64.dmg
dist/InfiBooth-1.2.0-arm64.zip
dist/InfiBooth-1.2.0-arm64-SHA256SUMS.txt   (+ dist/SHA256SUMS)
dist/InfiBooth-1.2.0-arm64-signing.txt
dist/build-metadata.json
```

The DMG contains `InfiBooth.app`, an `Applications` shortcut and a short
`Read Me.txt`. The script mounts the DMG `-nobrowse -readonly`, checks those
contents, and runs the packaged app's headless `--self-test` from the mounted
image with a fresh `PHOTOBOOTH_DATA_ROOT`, which proves the bundle also works from
a read-only location. It then writes SHA-256 checksums for the DMG and ZIP and
detaches the image. Only its own staging/artifact files are replaced.

`packaging/sign_app.sh` detects configured credentials honestly
(`security find-identity -v -p codesigning`, `PHOTOBOOTH_CODESIGN_IDENTITY`): a
real "Developer ID Application" identity is used with hardened runtime and
timestamp; otherwise the app is re-signed **ad-hoc for local integrity only**, and
`codesign --verify --deep --strict` plus the informational `spctl --assess` result
are recorded in the signing-status file. Notarization only runs with a Developer ID
signature and `PHOTOBOOTH_NOTARY_PROFILE` (`notarytool submit --wait` + `stapler
staple`/`validate`). Gatekeeper is never disabled, quarantine is never stripped,
no `sudo` is used. On this machine only a local self-signed identity exists, so
Developer ID signing and notarization remain external, pending actions — see
[RELEASE_NOTES.md](RELEASE_NOTES.md).

Release artifact tests in `test/test_packaging.py` skip until
`dist/build-metadata.json` exists (i.e. the final GO rebuild), then verify version
metadata, icon presence, resource/data allowlists, absence of real-photo hashes and
private config, checksums, DMG integrity and no source-checkout linkage in Mach-O
load commands.

### Operator-workspace build (InfiBooth 1.3.0, final code HEAD `45cc40b`)

- `libs/version.py` is bumped to `APP_VERSION = '1.3.0'` and remains the single
  source used by the runtime app, the spec, and the build/DMG scripts; plist
  version/build id, DMG/ZIP filenames, checksums and metadata all derive from it
  (no version is hardcoded in the packaging scripts).
- The spec declares the new operator modules as hidden imports and includes each
  only when it exists at build time (with an explicit build-time warning otherwise):
  `libs.operator_workspace`, `libs.operator_capture_screen`, `libs.operator_capture`,
  `libs.operator_session`, `libs.operator_views`.
- The bundle allowlist is unchanged. Tests assert that no prototype, test, reference,
  screenshot, DCIM/log or private user data is bundled, and that no real-photo hashes
  from the local library appear in the artifact.
- Built from clean HEAD `45cc40b` (`45cc40b02e3713ac645096095fcb3015f628539e`, final
  idle-capture/Start-sequence frame-count fix + refreshed screenshots):
  `build_app.sh` → exit 0 (220 MB app, version 1.3.0, build id 45cc40b, icon and
  plist verified); `sign_app.sh` → exit 0 (ad-hoc, `codesign --verify --deep
  --strict` pass, `spctl --assess` rejected, notarization pending);
  `build_dmg.sh` → exit 0 with `InfiBooth-1.3.0-arm64.dmg` 107,436,752 bytes,
  `InfiBooth-1.3.0-arm64.zip` 97,729,967 bytes and SHA-256 values
  `ac889904…186db1e` / `dd36f0ff…8ac3f1e` (`shasum -c` OK). The DMG was mounted
  read-only (`InfiBooth.app`, `Applications -> /Applications`, Read Me), writes
  rejected, and the packaged `--self-test` from the mounted image with a fresh
  `PHOTOBOOTH_DATA_ROOT` returned `ok: true`.
- Packaged acceptance flags in this build: `--operator-check DIR` (synthetic
  fake-camera workflow) and `--operator-screenshot DIR` (native 1280x800/1024x700
  screenshots), alongside `--self-test`, `--editor-check DIR`, `--desktop-check DIR`.
  Final-artifact synthetic runs: `--operator-check` from a copy outside the checkout
  exited 0 with `"ok": true` (3-capture auto session, retake with old originals
  unchanged, 600x1800 offline save retry, manual session, cancel);
  `--operator-screenshot` exited 0 with both PNG sizes.
- Tests at this HEAD: full safe suite **1207 passed, 30 skipped**; packaging tests
  **24 passed** (release-artifact checks active). Physical Sony was not rerun for
  this artifact (camera not detected); hardware acceptance is separate evidence.
- Signing remains ad-hoc only unless a real Developer ID/notary profile is configured;
  the actual `codesign`/`spctl` results are recorded honestly. No notarization or
  frictionless external-distribution claim is made for this local build.

### Instance lock / shutdown acceptance

A second instance is refused by the OS advisory lock on `<data root>/.infibooth.lock`.
The file is deliberately persistent and is never deleted by the app; its PID text is
informational only, and ownership is released by the kernel on process exit or crash. Do not
remove the file as part of uninstall/troubleshooting while an instance may be running.

`on_stop()` keeps the lock through session, worker, web-server and camera cleanup, and each step
is attempted even if an earlier one fails. For external shutdown-race testing, setting
`PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS=<n>` holds the process (and lock) briefly after cleanup; this is
acceptance-only and has no effect by default. Packaged checks should verify: second launch refused
while running, still refused during the hold window, relaunch succeeds after normal exit and after
a killed process, and the persistent lock file remains in all cases.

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

### Operator workspace acceptance

The packaged app can exercise the operator workflow with a synthetic camera and isolated
data (never a real camera or user library):

```bash
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) "$APP/Contents/MacOS/InfiBooth" --operator-check "$(mktemp -d)"
PHOTOBOOTH_DATA_ROOT=$(mktemp -d) "$APP/Contents/MacOS/InfiBooth" --operator-screenshot "$(mktemp -d)"
```

`--operator-check` drives the real Kivy workspace/controller through automatic and manual
capture, selected-source retake, injected save failure + offline retry, completion and
session cancellation, writing `operator-check.json`. `--operator-screenshot` writes native
screenshots at 1280×800 and 1024×700. Both use a clearly synthetic camera; physical-camera
evidence must be recorded separately against the exact artifact.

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

Other headless acceptance flags available from the packaged app (all with an
isolated `PHOTOBOOTH_DATA_ROOT` when testing existing libraries):

- `--editor-check DIR` — drives the real layered editor and writes report/render artifacts.
- `--desktop-check DIR` — event creation/settings/assignment, preflight and rendered-output match.
- `--camera-check DIR` — camera diagnostics (camera-eng runs this with the physical Sony).
- `--live-session-check DIR` — real physical-camera booth session with a generated layered layout:
  runs 3 captures + originals (camera-produced full-frame stills), builds the layered collage
  (600x1800), saves the session, then releases and reopens the camera. Requires the attached
  Sony and must not run alongside other camera users.
- `--recovery-check-write DIR` then a **fresh process** `--recovery-check-read DIR` with the same
  data root — interrupted-save/recovery check (the write step exits abruptly on purpose).
- `PHOTOBOOTH_AUTO_QUIT_SECONDS=5` — clean quit/restart checks; `PHOTOBOOTH_NO_DIALOG=1` — headless
  second-instance checks. These are verification aids, not normal user settings.
- `PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS` — acceptance-only hook to widen the shutdown window for the
  instance-lock/ownership race check; not a user setting.
- `--operator-check DIR` — synthetic fake-camera operator-workspace workflow (auto/manual capture,
  retake with originals preserved, save-failure retry offline, cancel); no physical camera/user data.
- `--operator-screenshot DIR` — native operator workspace screenshots at 1280x800 and 1024x700.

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

### Distribution build (InfiBooth 1.2.0, build `c4d5078` / code HEAD `aa276d3`)

- `bash packaging/build_app.sh` → exit 0; `dist/InfiBooth.app` 220 MB, executable
  `Mach-O 64-bit executable arm64`, `CFBundleShortVersionString`/`CFBundleVersion`
  = 1.2.0, `InfiBoothBuildID` = c4d5078, `CFBundleIconFile` = `InfiBooth.icns`
  (1024 px original artwork) present in `Contents/Resources/`; version and icon are
  post-build verified by the script and by `test/test_packaging.py`.
- `bash packaging/sign_app.sh` → exit 0. Only a local self-signed identity exists,
  so the app was re-signed **ad-hoc for local integrity only**;
  `codesign --verify --deep --strict` = pass, `codesign -dv` shows
  `Signature=adhoc`, `spctl --assess` = rejected (expected, recorded honestly),
  notarization = pending. Status: `dist/InfiBooth-1.2.0-arm64-signing.txt`.
- `bash packaging/build_dmg.sh` → exit 0:
  `dist/InfiBooth-1.2.0-arm64.dmg` = 107,363,270 bytes,
  `dist/InfiBooth-1.2.0-arm64.zip` = 97,618,670 bytes,
  `dist/InfiBooth-1.2.0-arm64-SHA256SUMS.txt` (+ `dist/SHA256SUMS`) written and
  `shasum -a 256 -c` passes. DMG mounted `-nobrowse -readonly` with
  `InfiBooth.app`, `Applications -> /Applications` and `Read Me.txt`; mounting is
  genuinely read-only (`touch` rejected with "Read-only file system").
- Mounted-DMG self-test with a fresh `PHOTOBOOTH_DATA_ROOT` → exit 0:
  `frozen: true`, `resource_root` inside the mounted
  `InfiBooth.app/Contents/Frameworks`, templates loaded, `render_shape [900, 300, 3]`,
  `ok: true` — the bundle runs from a read-only image with no checkout/venv.
- Tests at this HEAD: full safe suite **1138 passed, 11 skipped**; packaging tests
  **23 passed** (release-artifact checks active). SHA-256 values are also in
  [RELEASE_NOTES.md](RELEASE_NOTES.md).
- Post-build acceptance (single-instance, read-only app-bundle, editor/desktop/
  recovery checks, physical camera path) is run by the Lead/camera workstream, not
  claimed here.

## Not verified / pending

- Developer ID signing, notarization and distribution to other Macs: this build is
  ad-hoc signed locally; Gatekeeper assessment is expected to reject it and was not
  bypassed. External developer credentials are required.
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
