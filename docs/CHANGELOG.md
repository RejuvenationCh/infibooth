# Changelog

## 3.0.0 native macOS Swift / SwiftUI rewrite

- Rewrote InfiBooth as a native Swift 6 / SwiftUI macOS 14+ application under `macos-swift/` (`InfiBoothCore` + `InfiBoothApp`) preserving full compatibility with `~/Library/Application Support/PhotoBooth/`.
- Added startup Event Launcher with visual frame previews, search, inspector, and event-scoped frame isolation (`DCIM/events/<id>/templates/`).
- Built native CoreGraphics 300 DPI v3 Frame Editor with undo/redo, live magenta measurements, smart snap, center/print-safe guides, pixel grid, pinch/command zoom, and floating Liquid Glass HUD controls.
- Added direct `gphoto2` USB DSLR live preview, automatic macOS `PTPCamera` lock release, and full-resolution shutter capture alongside explicit `AVFoundation` webcam / capture card mode (never silently substitutes webcam for DSLR).
- Added dedicated Sharing tab with multi-account Google Drive OAuth (`drive.file`), 1-click `Create Event Folder`, interactive Drive folder browser, automatic Watchlist uploader (with optional `raw/` subfolder), and live printable Guest QR station.
- Added Settings studio (`⌘,`) with four 60/30/10 studio palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`), custom accent picker, app-wide UI Scale (`90%` to `140%`), and customizable toolbar.
- Aligned unified single-row macOS titlebar with traffic lights and restored native titlebar drag and double-click-to-zoom (`d5a296a`).

## 2.1.2 reliability candidate

- Strict final rendering, decoded image budgets and proof recovery after
  optional GPU tile failure.
- Atomic capture registration and original publication, destination checks,
  interrupted session inventory and explicit resume.
- Serialized camera ownership, timeout reconciliation, multi-brand matching,
  serial checks, capture-only mode and explicit video input selection.
- Frozen sharing enforcement, delivery-gated FrameDays links, admin cookie
  invalidation, guest cache restrictions and disabled legacy bulk deletion.
- Disposable test roots, macOS checks and a separate physical acceptance checklist.

See [Audit](AUDIT.md) and [Testing](TESTING.md) for the build and remaining gates.
