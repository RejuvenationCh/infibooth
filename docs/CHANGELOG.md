# Changelog

## 3.0.0 Native macOS Swift 6 / SwiftUI Release

- Rewrote InfiBooth as a native Swift 6 / SwiftUI macOS 14+ Apple Silicon app under `macos-swift/` (`InfiBoothCore` + `InfiBoothApp`) preserving full compatibility with `~/Library/Application Support/PhotoBooth/`.
- Added one-command installer (`setup.sh`), bundled relocatable `gphoto2` / `libgphoto2` runtime (0 external Homebrew leaks), and drag-to-Applications DMG packager (`macos-swift/build_dmg.sh`).
- Added persistent in-process `libgphoto2` USB DSLR tethering (`LibGPhotoSession`) cutting Sony A7C 24 MP shutter latency from 6-9s down to ~1.4s with ~25 FPS live preview, automatic `PTPCamera` lock release, USB reconnect recovery, and explicit `AVFoundation` webcam / capture card mode (never silently substitutes webcam for DSLR).
- Built native CoreGraphics 300 DPI v3 Frame Editor with event-scoped frames, PNG overlay auto-cutout photo slot placement, undo/redo, live magenta measurements, smart snap, aspect-locked slots, and floating Liquid Glass HUD controls.
- Added offline Vision + CoreImage face-aware Beauty Filter (`Photo -> Beauty -> Color`) with operator-only per-event strength sliders, throttled `BeautyFaceCache` for live preview and video clips, 6 curated color filters with visual swatches, and Visitor Review Sheet.
- Added Google Motion Photo (`.jpg` / `MVIMG_`) packing and inline `LIVE` playback in Sessions, animated GIF export, single-pass 24 MP session save pipeline with parallel raw Motion Photo encoding, and persisted `has_motion_photo` metadata in `session.json`.
- Added customizable audio cues (countdown per-second / once-per-shot / once-per-sequence, shutter, photo taken, skipped, custom audio file imports) and crisp vector countdown typography.
- Added dedicated Sharing workspace with multi-account Google Drive OAuth (`drive.file`), 1-click `Create Event Folder`, interactive Drive folder browser, configurable Drive folder layouts, automatic Watchlist uploader, and live printable Guest QR station.
- Added Settings studio (`⌘,`) with four WCAG-checked 60/30/10 palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`), custom accent picker, app-wide UI Scale (`90%` to `140%`), unified single-row titlebar with native drag and double-click-to-zoom, and clean termination shutdown.

## 2.1.2 (Retired Python / Kivy)

- Strict final rendering, decoded image budgets, and proof recovery after optional GPU tile failure.
- Atomic capture registration and original publication, interrupted session inventory, and explicit resume.
- Serialized camera ownership, timeout reconciliation, multi-brand matching, and explicit video input selection.
