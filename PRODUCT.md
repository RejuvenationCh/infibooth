# InfiBooth
<!-- impeccable:product-schema 1 -->

## Platform
macOS desktop, native Swift 6 / SwiftUI (`macos-swift/`, macOS 14.0+ Apple Silicon), using native CoreGraphics, AVFoundation, CoreImage, Vision, and persistent in-process `libgphoto2` USB DSLR tethering. Preserves full on-disk data compatibility with the legacy Python/Kivy library (`~/Library/Application Support/PhotoBooth/`).

## Users
An on-site photobooth operator runs the booth from a Mac, configures events and layered frames, controls captures and retakes, browses archived sessions, and shares finished strips with guests via Google Drive QR codes.

## Product Purpose
Capture event photographs, render 300 DPI framed results (with optional embedded Google Motion Photo and animated GIF), apply offline face-aware Beauty and color filters, preserve camera originals, and deliver guest photos reliably via direct Google Drive sharing.

## Capabilities and Constraints
Startup Event Launcher plus six operational workspaces (`Capture`, `Frames`, `Events`, `Sessions`, `Sharing`, `Camera`) and `Settings`. Supports automatic and manual capture, customizable audio cues (countdown mode, shutter, photo taken, skipped), retakes, offline Vision + CoreImage Beauty Filter and color filters with operator strength sliders, Google Motion Photo `.jpg` (`MVIMG_`) packing and playback, layered v3 photo/artwork/text frame editing with auto-cutout placement, undo/redo, and live measurements, event-scoped frames, read-only session archiving, Finder reveal, multi-account Google Drive OAuth (`drive.file`), interactive Drive folder browsing, automatic Watchlist uploads with configurable folder layouts, and printable Guest QR codes. Never silently replaces a tethered DSLR with the Mac webcam.

## Visual System
Four 60/30/10 studio palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`) with custom focal accent picker, app-wide UI Scale (`90%` to `140%`), controls-only adaptive Liquid Glass on canvas HUD overlays, and a unified single-row macOS titlebar with double-click zoom and window dragging.

## Product Principles
Capture and data correctness first. Media and artboard own the largest area. Keep the next action visible. Preserve existing data layouts (`event.json`, `session.json`, `templates/*.json`, `config.ini`) with zero backend servers.
