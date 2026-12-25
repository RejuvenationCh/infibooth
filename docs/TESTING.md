# Testing and Verification

## Native Swift Test Suite (v3.0.0, current `main`)

Run the Swift 6 unit test suite and release build from `macos-swift/`:

```bash
cd macos-swift
swift test -Xswiftc -warnings-as-errors
swift build -c release
bash ./build_swift_app.sh
plutil -lint dist/InfiBooth.app/Contents/Info.plist
```

### Current Swift Unit Coverage (`Tests/InfiBoothCoreTests/InfiBoothCoreTests.swift`)

- `testAllStudioThemesPassWCAGContrast`: verifies WCAG AA contrast across all 4 studio palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`) and custom accent overrides.
- `testLayoutEditorSingleAndMultiAlignDistributeAndUndo`: verifies canvas alignment, undo/redo, and continuous gesture undo transactions.
- `testEventSessionStoreAndCoreGraphicsRenderer`: verifies event CRUD, CoreGraphics 300 DPI rendering, JPEG export, QR generation, session saving, event-scoped template isolation, import, duplication, and deletion.
- `testPreferencesStorePreservesComments`: verifies comment-preserving reads and writes to `config.ini`.
- `testDriveAccountsAndWatchlistDeduplication`: verifies Google OAuth client JSON parsing, multi-account storage, Watchlist `raw/` routing, upload ledger deduplication, and `gphoto2 --auto-detect` output parsing.

Verified on `main` (`d5a296a`): `swift test -Xswiftc -warnings-as-errors` passed `5/5` tests in `0.078s` with `0` warnings; `build_swift_app.sh` produced a signed arm64 `dist/InfiBooth.app` (`7.4M`) with `Info.plist: OK`. Physical camera and live Google Drive upload checks remain manual operator verification.

---

## Legacy Verification Record · 24 December 2026 (Python / Kivy v2.1.2)

macOS arm64, Python 3.12.16, Kivy 2.3.1, PyInstaller 6.22.3 and bundled
libgphoto2 2.5.34. The candidate was built from the clean commit
`6ba27176fe7130734cdce9ceec5d09fd265e0bc3` with build ID
`v2.0.1-14-g6ba2717`. The version remains 2.1.2.

| Run | Outcome |
| --- | --- |
| Initial suite | 1,307 passed, 4 failed, 168 skipped. Three failures involved missing disposable templates or a default-root assumption. One password assertion matched the following comment. |
| Default suite before packaging | 1,351 passed, 168 skips for opt-in GUI and release checks. |
| Full suite with native Kivy, Chrome and built artifacts | 1,518 passed, 1 skipped in 69.32 s. The skipped comparison requires a real DCIM library in the checkout. Synthetic originals had zero matching bundle hashes. |
| Mock hardware | Multi-brand model selection, capability flags, USB replug, failed release, delayed operations, duplicate attempts, capture-only disconnect, JPEG validation and explicit video selection. Included in the suite totals. |
| Synthetic soak | 100 sessions, 303 original files. All selections, original bytes, output dimensions and session counts matched. |
| Package | Strict signature verification, checksum validation, mounted DMG self-test, fresh library and repeat launch with existing synthetic data passed. |
| Physical hardware and providers | Pending. No live capture, phone, printer, flash or external upload. |

The soak used six 3008 × 2000 JPEG inputs and a 2400 × 3600 page for
the first session, then three inputs and 600 × 1800 pages for 99 sessions.
It included manifest writes, rendering, exports and verification. Total time
was 5.224 seconds and peak RSS was 315.5 MiB. Inputs reused a solid-color
JPEG. This measures local processing without camera transfer, network or
countdown delays. The packaged upgrade check preserved SHA-256 hashes for
the edited config, template, original and session manifest.

## Source transfer check

A fresh source ZIP was extracted on the development Mac and installed with
`bash install.sh --with-camera` in a new virtual environment. The launcher
self-test loaded both templates and returned `"ok": true`. The installer and
launcher suite passed 30 checks. The source transfer uses its own dependency
installation. See [Installation](../INSTALLATION.md).

## Repeat locally

Use Python 3.12 with the base, development, camera and packaging requirements.
Set the test root before importing the app.

```bash
export PHOTOBOOTH_DATA_ROOT="$(mktemp -d)"
export KIVY_HOME="$PHOTOBOOTH_DATA_ROOT/kivy"
cp -R config.ini templates "$PHOTOBOOTH_DATA_ROOT/"
python -m pytest -rs
PHOTOBOOTH_KIVY_WIDGET_TESTS=1 PHOTOBOOTH_BROWSER_TESTS=1 python -m pytest -rs
```

The GUI run needs a macOS display, Chrome and Playwright. The default suite
keeps manual hardware scripts out of collection. The macOS CI workflow
uses separate jobs. Hosted macOS uses Kivy's WindowBase and mock OpenGL
because its SDL2 display cannot create a native OpenGL pixel format.
The GUI job exercises widget layout, event dispatch and Playwright Chromium.
For the same browser locally, run `python -m playwright install chromium --only-shell`
and set `PHOTOBOOTH_USE_BUNDLED_CHROMIUM=1` for the test command. Run the
native window checks on a Mac with a display before release.

For packaging, see [Packaging](PACKAGING.md). Run physical checks separately
using the [production checklist](PRODUCTION-CHECKLIST.md).
