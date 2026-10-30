# InfiBooth 1.2.0 — release / installation note (draft)

> **Status:** release package built locally from build commit `bbc5f1e`
> (tooling/docs commit on top of the live-session acceptance code HEAD `605128c`)
> (InfiBooth 1.2.0). The app is **ad-hoc signed for local integrity only**;
> Developer ID signing and notarization remain pending external credentials (see
> below). Artifact sizes and SHA-256 values are listed in this file.

## What this package contains

| File | Purpose |
|---|---|
| `InfiBooth-1.2.0-arm64.dmg` | Disk image with `InfiBooth.app`, an `Applications` shortcut and a short Read Me. Apple Silicon (arm64) only. |
| `InfiBooth-1.2.0-arm64.zip` | Zipped `InfiBooth.app` for checksum verification/direct use. |
| `InfiBooth-1.2.0-arm64-SHA256SUMS.txt` | SHA-256 checksums for the DMG and ZIP. |
| `build-metadata.json` | Version, build ID, git commit, Python/PyInstaller/dependency versions and build time. |

## Artifacts built for this release (2026-10-30, build `bbc5f1e` / code `605128c`)

| File | Size | SHA-256 |
|---|---|---|
| `InfiBooth-1.2.0-arm64.dmg` | 107,366,774 bytes (102 MB) | `e3a23c62d712ed7a3ca2e732197e508e131f21538783f4c7facb9f1e1cf11d18` |
| `InfiBooth-1.2.0-arm64.zip` | 97,618,254 bytes (93 MiB) | `1c55df0533130267db8fe41d502e614a45552f3f12e30ee5ee4bb63a8eeb14b0` |
| `InfiBooth.app` (built, not distributed directly) | 220 MB | bundle inside the DMG/ZIP |

Both files are listed in `dist/InfiBooth-1.2.0-arm64-SHA256SUMS.txt` (and the
stable `dist/SHA256SUMS`); `shasum -a 256 -c` passed for both.

Build metadata (`dist/build-metadata.json`, also embedded in the bundle): version
`1.2.0`, build ID `bbc5f1e`, git commit `bbc5f1e44f12c96ae1faa67ec0da245270d74e9d`
(tree clean; parent chain includes live-session acceptance code HEAD `605128c`), Python 3.12.14 (arm64), PyInstaller 6.22.3 with hooks 2026.9,
macOS 27.0.1; dependencies Kivy 2.3.1, opencv-contrib-python 5.0.0.93, numpy 2.5.4,
Flask 3.1.3, gphoto2 2.6.4, Pillow 13.0.0, qrcode 8.2, psutil 7.2.2, lxml 6.1.3.
`Info.plist` carries `CFBundleShortVersionString`/`CFBundleVersion` = `1.2.0`,
`InfiBoothBuildID` = `bbc5f1e`, `CFBundleIconFile` = `InfiBooth.icns` (1024 px,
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

- Automated: final safe suite **1133 passed, 11 skipped** (the 11 skips are
  environment-gated); packaging tests **23 passed**, including version/icon/DMG/
  checksum checks, resource allowlist and no-real-photo-hash checks against the
  built artifact.
- `bash packaging/build_app.sh` → exit 0: `dist/InfiBooth.app` 220 MB, executable
  `Mach-O 64-bit executable arm64`, plist version/build ID/icon verified above.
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
