# InfiBooth

InfiBooth (`v3.0.0`) is a native Swift 6 / SwiftUI macOS photobooth studio for Apple Silicon (`macOS 14.0+`) with event-scoped frames and sessions, tethered USB DSLR capture, layered 300 DPI print layout authoring, read-only session archiving, and direct Google Drive sharing with printable guest QR codes.

[Installation](INSTALLATION.md) · [Architecture](docs/ARCHITECTURE.md) · [Camera compatibility](docs/CAMERA-COMPATIBILITY.md) · [Packaging](docs/PACKAGING.md) · [Testing](docs/TESTING.md) · [Release notes](docs/RELEASE_NOTES.md) · [Privacy](PRIVACY.md)

## Quick Start on macOS (Apple Silicon)

### Prerequisites

- macOS 14.0 or later on Apple Silicon (`arm64`)
- Xcode or Swift 6 command-line toolchain (`xcode-select --install`)

### One-Command Setup

```bash
bash setup.sh
```

`setup.sh` checks your Swift toolchain, installs `gphoto2` via [Homebrew](https://brew.sh/) if missing, runs the Swift unit tests, builds `macos-swift/dist/InfiBooth.app` with a self-contained `gphoto2` runtime bundled inside the app, installs to `/Applications/InfiBooth.app` (preserving existing data in `~/Library/Application Support/PhotoBooth/`), and launches InfiBooth.

Useful commands:

```bash
bash setup.sh --skip-tests --no-open
bash macos-swift/build_dmg.sh                             # Build drag-to-Applications DMG + ZIP + SHA256SUMS
bash macos-swift/build_swift_app.sh --no-bundle-gphoto2   # Webcam-only build without gphoto2
```

See [INSTALLATION.md](INSTALLATION.md) for Google Drive OAuth setup (local `macos-swift/.oauth.env` or `gdrive_oauth_client.json`), macOS Camera permission notes, and backup steps.

## Workspaces and Capabilities

- **Event Launcher:** Visual event browser and inspector on startup with instant switching, duplication, deletion, and per-event frame counts.
- **Capture:** Live camera preview, automatic or manual shot sequences, crisp vector countdown overlay, customizable audio cues (countdown per-second / once-per-shot / once-per-sequence, shutter, photo taken, skipped, with custom `.mp3`/`.wav`/`.m4a`/`.aiff`/`.caf` imports), shutter flash toggle, tap-any-shot retake, 6 curated color filters with visual swatches, offline Vision + CoreImage face-aware Beauty Filter (`Photo -> Beauty -> Color`), Visitor Review sheet, and full-resolution 300 DPI saving (`originals/`, `outputs/collage.jpg` with optional embedded Google Motion Photo, and optional `outputs/animated.gif`).
- **Frames:** Native CoreGraphics layered v3 layout editor with per-event isolated frames (`DCIM/events/<id>/templates/`), auto-placed photo slots from PNG overlays, shared template import, aspect-locked photo slots, text styling, undo/redo (`⌘Z` / `⇧⌘Z`), smart snap, pixel grid, center and safe guides, live magenta measurements, align/distribute controls, and pinch/command zoom (`⌘+`, `⌘-`, `⌘0`).
- **Events:** Per-event guest branding (title, subtitle, accent color), countdown and between-shot timing, operator-only Beauty Filter and Color Filter strength sliders, animated GIF toggle and speed control, Motion Photo mode (`Off`, `Motion Strip`, `Motion Strip + Raws`), event-scoped frame management, and guest QR toggle.
- **Sessions:** Event session gallery with collage, inline `LIVE` Motion Photo playback, and animated GIF playback, Finder reveal, per-session QR links, safe single-session deletion (with confirmation), and 1-click Export All (client-ready `MVIMG_` Motion Photos / collages + `GIFs/` folder).
- **Sharing:** Multi-account Google Drive OAuth (`drive.file` scope), 1-click `Create Event Folder`, interactive Drive folder browser, configurable Drive folder layouts (combined or per-session folders with optional `raw/` camera originals), automatic Watchlist uploader (`MVIMG_` naming for Motion Photos), and a live printable Guest QR station.
- **Camera:** Persistent in-process `libgphoto2` USB DSLR / mirrorless session (`~25 FPS` live view and ~1.4s zero-respawn shutter capture on Sony, Canon, Nikon, and Fujifilm) with bundled relocatable `gphoto2` fallback, automatic macOS `PTPCamera` lock release, USB disconnect detection and background auto-reconnect, Camera Dry Run test shot, plus explicit `AVFoundation` webcam / HDMI capture card mode with device picker and WYSIWYG mirroring. Auto mode prefers tethered USB cameras and never silently falls back to the Mac webcam.
- **Settings (`⌘,`):** Four 60/30/10 studio palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`), custom focal accent picker, app-wide UI Scale (`90%` to `140%`), per-cue audio controls (countdown timing mode, independent toggles, custom audio file picker and preview), shutter flash toggle, Visitor Filter Picker style, panel side swap, canvas backdrop style, and toolbar item visibility.

## Keyboard Shortcuts

- `⌘1` to `⌘6`: Switch between Capture, Frames, Events, Sessions, Sharing, and Camera
- `⇧⌘E`: Return to Event Launcher (All Events)
- `⌘,`: Open Settings
- `⌘S` / `⇧⌘S`: Save current frame / Save frame copy
- `⌘Z` / `⇧⌘Z`: Undo / Redo in Frame Editor
- `⌘D`: Duplicate selected layer
- `⌘+`, `⌘-`, `⌘0`: Zoom in, zoom out, reset zoom across grids and Frame Editor canvas

## Data Directory

InfiBooth stores all user data locally on your Mac with zero remote backend servers:

```text
~/Library/Application Support/PhotoBooth/
├── config.ini                  # Operator preferences, theme, camera backend, audio, sharing settings
├── audio/                      # Imported custom sound cues (countdown, shutter, photo taken, skipped)
├── templates/                  # Shared frames available to import into any event
├── PhotoExports/               # Exported printable QR PNGs and operator exports
├── gdrive_accounts.json        # Local Google Drive OAuth tokens (when signed in)
├── gdrive_oauth_client.json    # Optional imported Google Cloud Desktop OAuth client
└── DCIM/
    └── events/
        └── <event-id>/
            ├── event.json
            ├── templates/      # Frames scoped to this event
            ├── upload_ledger.json
            └── sessions/
                └── <session-id>/
                    ├── session.json
                    ├── originals/
                    └── outputs/collage.jpg
```

Set `PHOTOBOOTH_DATA_ROOT=/path/to/dir` to override the writable library root for testing or portable setups. The native Swift app reads and writes the same library structure used by earlier v2.x macOS builds.

## Repository Layout

- `setup.sh`: One-command macOS installer (`gphoto2`, Swift tests, release build, `/Applications` install).
- `macos-swift/`: Native Swift 6 / SwiftUI macOS application (`InfiBoothCore`, `InfiBoothApp`, `InfiBoothCoreTests`, `build_swift_app.sh`, `build_dmg.sh`).
- `assets/icons/`: App icon (`InfiBooth.icns`).
- `docs/`: Architecture, camera setup, packaging, testing, and release notes.

*(The earlier v2.x Python/Kivy implementation was retired from `main` in favor of the native Swift macOS app and remains available in git history.)*

## License

The upstream project is available under the MIT License. This InfiBooth checkout is private.
