# InfiBooth release / installation notes

## 1.3.0 — operator workspace (packaging prepared; final artifacts pending integration GO)

Version 1.3.0 is the approved operator-workspace release. `libs/version.py` is the
single source for version/build identity (`APP_VERSION = '1.3.0'`, build id from a
clean `git describe` or `PHOTOBOOTH_BUILD_ID`), imported by the running app and by
the packaging scripts, so the bundle plist, DMG/ZIP names, checksums and metadata
all follow the same value.

Scope of this release (approved handoff): one stable operator Capture workspace
(event/frame selectors, selected-camera preview, current photos, individual retake,
frame proof and a clear next action); automatic sequence (default) and manual
capture using the configured first/subsequent countdowns; a native three-pane frame
editor (layers / canvas / contextual properties) preserving all existing layered
editor capabilities; native Events, Sessions and Camera views; camera absence allows
authoring and saving completed sessions, and there is no webcam fallback. No
browser/webview; no sharing/video/GIF/AI/printing expansion.

Packaging state (prepared — not yet an artifact claim):
- `packaging/PhotoBooth.spec` declares the operator modules as hidden imports
  (`libs.operator_workspace`, `libs.operator_capture_screen`, `libs.operator_capture`,
  `libs.operator_session`, `libs.operator_views`) and adds each only when present at
  build time, printing a warning otherwise.
- The bundle still contains only `assets/`, `web/`, `translations/`, default
  templates, default `config.ini`, gphoto2 native data and generated build metadata:
  no prototype, test, reference, screenshot, DCIM/log or private user data.
- The `InfiBooth-1.3.0-arm64.dmg`/`.zip`, SHA-256 checksums, embedded build metadata
  and signing-status file are rebuilt from the Lead's final clean HEAD at GO. No
  1.3.0 artifact, checksum, screenshot or acceptance result is claimed before that
  build; operator-workspace packaged acceptance flags are documented once the Lead
  defines them and are not invented here.
- Signing truth for 1.3.0 is unchanged: ad-hoc local signature only (no Developer ID
  or notarization credentials on this machine), Gatekeeper never bypassed; external
  distribution remains pending external credentials.

## 1.2.0 — previous release (built and locally verified 2026-10-30)

> **Status:** 1.2.0 release package built locally from build commit `c4d5078`
> (docs-only commit on top of the reliability-fix code HEAD `aa276d3`, parent `4c4f0a7`).
> The app is **ad-hoc signed for local integrity only**; Developer ID signing and
> notarization remain pending external credentials (see below). Artifact sizes and
> SHA-256 values are listed in this file. These 1.2.0 values are historical and are
> replaced by the 1.3.0 build at GO.

## What this package contains

| File | Purpose |
|---|---|
| `InfiBooth-1.2.0-arm64.dmg` | Disk image with `InfiBooth.app`, an `Applications` shortcut and a short Read Me. Apple Silicon (arm64) only. |
| `InfiBooth-1.2.0-arm64.zip` | Zipped `InfiBooth.app` for checksum verification/direct use. |
| `InfiBooth-1.2.0-arm64-SHA256SUMS.txt` | SHA-256 checksums for the DMG and ZIP. |
| `build-metadata.json` | Version, build ID, git commit, Python/PyInstaller/dependency versions and build time. |

## Artifacts built for this release (2026-10-30, build `c4d5078` / code `aa276d3`)

| File | Size | SHA-256 |
|---|---|---|
| `InfiBooth-1.2.0-arm64.dmg` | 107,363,270 bytes (102 MB) | `011ff494301d514c07f40fb58e1ed828650f64a287df70f3aa43888ed73e53bb` |
| `InfiBooth-1.2.0-arm64.zip` | 97,618,670 bytes (93 MiB) | `7ed9827180e2e9cf9bbf61fbe5c483477f601f450b658912925df9dbcf21c05f` |
| `InfiBooth.app` (built, not distributed directly) | 220 MB | bundle inside the DMG/ZIP |

Both files are listed in `dist/InfiBooth-1.2.0-arm64-SHA256SUMS.txt` (and the
stable `dist/SHA256SUMS`); `shasum -a 256 -c` passed for both.

Build metadata (`dist/build-metadata.json`, also embedded in the bundle): version
`1.2.0`, build ID `c4d5078`, git commit `c4d5078acaf01149fb593dd7eb21d06e6f840819`
(tree clean; docs-only commit on top of reliability-fix code HEAD `aa276d3`, parent `4c4f0a7`), Python 3.12.14 (arm64), PyInstaller 6.22.3 with hooks 2026.9,
macOS 27.0.1; dependencies Kivy 2.3.1, opencv-contrib-python 5.0.0.93, numpy 2.5.4,
Flask 3.1.3, gphoto2 2.6.4, Pillow 13.0.0, qrcode 8.2, psutil 7.2.2, lxml 6.1.3.
`Info.plist` carries `CFBundleShortVersionString`/`CFBundleVersion` = `1.2.0`,
`InfiBoothBuildID` = `c4d5078`, `CFBundleIconFile` = `InfiBooth.icns` (1024 px,
original artwork), `CFBundleIdentifier` = `local.photobooth.app`.

The app is self-contained: Python 3.12, Kivy, OpenCV, Flask, Pillow, qrcode,
psutil, lxml, the optional gphoto2/libgphoto2 camera stack and the read-only
resources (`assets/`, `web/`, `translations/`, default templates, default
`config.ini`) are inside the bundle. No Terminal, Homebrew, source checkout or
development virtual environment is needed to run it.

## Installation

1. Open `InfiBooth-1.2.0-arm64.dmg`.
2. Drag **InfiBooth** into the **Applications** folder (the DMG includes an
   Applications shortcut for exactly this).
3. Launch InfiBooth from Applications or Finder.

User data is kept in `~/Library/Application Support/PhotoBooth/` (config,
templates, logs, photos). It is preserved across app replacement/upgrades and is
never seeded over existing files; `PHOTOBOOTH_DATA_ROOT` can override the location
for tests or portable use. The product rename from the earlier working name does
not create a new empty library.

### Verify the download

```bash
shasum -a 256 -c InfiBooth-1.2.0-arm64-SHA256SUMS.txt
```

## Signing / notarization status (honest)

- **Developer ID:** not available on the build machine at packaging time
  (`security find-identity -v -p codesigning` shows only a local self-signed
  identity). The release build is therefore **ad-hoc signed for local integrity
  only** and the signature is verified with `codesign --verify --deep --strict`.
- **Notarization:** not performed — no notarytool keychain profile / Apple
  Developer credentials are configured. `packaging/sign_app.sh` can notarize and
  staple only when `PHOTOBOOTH_NOTARY_PROFILE` and a real Developer ID identity
  are supplied; it never fakes or bypasses this.
- **Gatekeeper:** remains enabled. `spctl --assess` is expected to reject an
  ad-hoc/non-notarized build, and that result is recorded rather than treated as
  success. Do not disable Gatekeeper, strip quarantine attributes or use
  `spctl --master-disable` to install this build; those are not valid installation
  steps. On another Mac this unsigned build may be blocked by Gatekeeper — that is
  the external notarization limitation reported to the project owner, not a
  packaging bug.
- A locally tested ad-hoc build is **not** proof of frictionless distribution to
  other Macs.

## Build traceability

`packaging/build_app.sh` reads the version from `libs/version.py` (single source)
and the build identity from `PHOTOBOOTH_BUILD_ID` or `git describe --always
--dirty`, writes `dist/build-metadata.json`, embeds a copy in the bundle, and
records `InfiBoothBuildID` in `Info.plist` together with:

- `CFBundleIdentifier`: `local.photobooth.app` (unchanged)
- executable/display name: `InfiBooth`
- `CFBundleShortVersionString` / `CFBundleVersion`: `1.2.0`

Build with `bash packaging/build_app.sh`, then `bash packaging/sign_app.sh`, then
`bash packaging/build_dmg.sh` (which mounts the DMG read-only, runs the packaged
app's headless self-test from the mounted image with a fresh data root, and writes
the checksums). Full build documentation: [PACKAGING.md](PACKAGING.md).

## Verification performed for this release

Pre-release verification (see [PACKAGING.md](PACKAGING.md) for commands):

- Automated: final safe suite **1138 passed, 11 skipped** (the 11 skips are
  environment-gated); packaging tests **23 passed**, including version/icon/DMG/
  checksum checks, resource allowlist and no-real-photo-hash checks against the
  built artifact.
- `bash packaging/build_app.sh` → exit 0: `dist/InfiBooth.app` 220 MB, executable
  `Mach-O 64-bit executable arm64`, plist version/build ID/icon verified above.
- This build includes the persistent instance-lock/shutdown-ownership reliability fix
  (`aa276d3`, held/flock lock through shutdown; deterministic regressions added). The
  packaged lock/shutdown/relaunch/crash acceptance is run by the Lead on this artifact;
  `PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS` is an acceptance-only env hook, not a user setting.
- The bundle includes the `--live-session-check DIR` diagnostic (real physical Sony session:
  3 captures/originals, layered 600x1800 collage, saved session, camera release). The
  physical live-session run is executed by the Lead/camera workstream; it is not claimed
  by this packaging report.
- `bash packaging/sign_app.sh` → exit 0: ad-hoc signature because no Developer ID
  identity exists; `codesign --verify --deep --strict` = **pass**;
  `spctl --assess` = **rejected** (expected, recorded honestly); notarization
  pending. Status file: `dist/InfiBooth-1.2.0-arm64-signing.txt`.
- `bash packaging/build_dmg.sh` → exit 0: DMG mounted read-only with
  `InfiBooth.app`, `Applications -> /Applications` and `Read Me.txt` verified; the
  packaged app's `--self-test` **from the mounted read-only DMG** with a fresh
  `PHOTOBOOTH_DATA_ROOT` exited 0 with `frozen: true`,
  `resource_root = <mounted>/InfiBooth.app/Contents/Frameworks`, templates loaded,
  `render_shape: [900, 300, 3]`, `ok: true`; the mount rejected writes
  ("Read-only file system").
- Earlier packaged builds: windowed launch from outside the checkout seeded
  Application Support data, started the Kivy main loop and the Flask share server,
  and quit cleanly.

## Known limits / not verified

- Not notarized and not Developer ID signed; external distribution untested.
- Real Finder double-click/TCC permission prompts not exercised in this release
  verification; camera-attached capture was not re-run for this package.
- Apple Silicon arm64 only (no Intel/universal build).
- `LSMinimumSystemVersion` is declared as 13.0 but the build was produced and
  tested on macOS 27.0.1.
- Sharing-server expansions, printing, GIF/video/AI features remain out of scope
  for this milestone; optional printing and sharing are not launch dependencies.
- Physical printer, guest-phone and real-camera acceptance are reported separately
  by the project owner; nothing here claims those checks passed.
