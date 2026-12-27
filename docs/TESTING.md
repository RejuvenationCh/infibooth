# Testing and Verification

## Native Swift Test Suite (`v3.0.0`)

Run the Swift 6 unit test suite (strict concurrency, warnings treated as errors) and release build:

```bash
cd macos-swift
swift test -Xswiftc -warnings-as-errors
bash ./build_swift_app.sh
plutil -lint dist/InfiBooth.app/Contents/Info.plist
codesign --verify --deep --strict dist/InfiBooth.app
```

Or run the full one-command setup and verification from the repository root:

```bash
bash setup.sh --no-open
```

## Unit Test Coverage (`macos-swift/Tests/InfiBoothCoreTests/`)

The suite covers 34 unit tests across `InfiBoothCore` (plus 1 opt-in live hardware E2E test skipped by default):

- **Theme & Accessibility:** WCAG AA contrast across all 4 studio palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`) and custom hex accent overrides.
- **Frame Editor & Layout Engine:** Layer CRUD, single- and multi-layer align/distribute, undo/redo transactions, photo presets, aspect lock, crop geometry, PNG cutout auto-detection, and CoreGraphics 300 DPI rendering.
- **Photo Processing & Beauty:** EXIF orientation, WYSIWYG mirroring, per-photo color filters, Vision + CoreImage `Photo -> Beauty -> Color` pipeline order and operator strength blending, throttled `BeautyFaceCache`, visual swatches, and looping GIF export (including direct `CGImage` single-pass export).
- **Motion Photos & Live Video:** MJPEG stream splitting, rolling `LiveMotionRingBuffer`, `AVAssetWriter` H.264 moving strip and single-shot clip exports, single-pass `prepareProcessedClips`, Google Motion Photo XMP packing/extraction, and preview temp file cleanup.
- **Camera & `libgphoto2`:** Process timeout and EOF pipe synchronization, bundled `gphoto2` runtime and `libgphoto2.6.dylib` resolution, summary parsing, disconnect/reconnect thresholds, shutter failure hints, and `AVFoundation` device resolution.
- **Audio Cues:** Countdown timing modes (`perSecond`, `oncePerShot`, `oncePerSequence`), custom sound file import, and storage management.
- **Events, Sessions & Google Drive:** Event CRUD, event-scoped template isolation, atomic session saves with persisted `has_motion_photo` flag (and legacy JPEG header fallback), safe single-session deletion, client export, comment-preserving `config.ini` writes, Google OAuth client parsing, Drive folder layout previews, and Watchlist deduplication.

## Opt-In Live USB Camera E2E Test

With a tethered Sony, Canon, Nikon, or Fujifilm camera connected over USB (in PC Remote mode), run the live hardware E2E test:

```bash
cd macos-swift
INFIBOOTH_HARDWARE_TEST=1 swift test --filter testLiveUSBCameraEndToEndStreamShutterAndLiveMP4
```

This connects over persistent `libgphoto2`, records live preview bursts, fires two real full-resolution shutter captures, applies Beauty + color filters, renders a 300 DPI collage and animated GIF, encodes a moving strip MP4, and verifies byte-for-byte Google Motion Photo packing and extraction.

## CI

GitHub Actions (`.github/workflows/macos-tests.yml`) runs on every push to `main` and pull request on `macos-15`: shell syntax checks (`bash -n`), `swift test -Xswiftc -warnings-as-errors`, arm64 release `.app` packaging, `plutil -lint`, and strict `codesign --verify`.
