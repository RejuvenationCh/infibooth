# InfiBooth

InfiBooth (`v3.0.0`) is a native Swift 6 / SwiftUI macOS photobooth studio for Apple Silicon (`macOS 14.0+`) with event-scoped frames and sessions, tethered USB DSLR capture, layered 300 DPI print layout authoring, read-only session archiving, and direct Google Drive sharing with printable guest QR codes.

[Installation](INSTALLATION.md) · [Architecture](docs/ARCHITECTURE.md) · [Camera compatibility](docs/CAMERA-COMPATIBILITY.md) · [Packaging](docs/PACKAGING.md) · [Testing](docs/TESTING.md) · [Release notes](docs/RELEASE_NOTES.md) · [Privacy](PRIVACY.md)

## Build and Run on macOS (Apple Silicon)

### Prerequisites

- macOS 14.0 or later on Apple Silicon (`arm64`)
- Xcode / Swift 6 command-line toolchain (`swift --version`)
- Optional for tethered DSLR / mirrorless cameras: [Homebrew](https://brew.sh/) + `brew install gphoto2`

### Build, Test, and Install

```bash
cd macos-swift
swift test -Xswiftc -warnings-as-errors
bash ./build_swift_app.sh
```

`build_swift_app.sh` builds the arm64 release binary, packages `assets/icons/InfiBooth.icns` and `Info.plist` into `macos-swift/dist/InfiBooth.app`, and applies a local ad-hoc code signature.

To install into `/Applications`:

```bash
rm -rf /Applications/InfiBooth.app
cp -R macos-swift/dist/InfiBooth.app /Applications/InfiBooth.app
open /Applications/InfiBooth.app
```

See [INSTALLATION.md](INSTALLATION.md) for Google Drive OAuth setup (`Sharing -> OAuth Setup` or local `macos-swift/.oauth.env`), macOS Camera permission notes, and backup steps.

## Workspaces and Capabilities

- **Event Launcher:** Visual event browser and inspector on startup with instant switching, duplication, deletion, and per-event frame counts.
- **Capture:** Live camera preview, automatic or manual shot sequences, individual last-shot retake, live collage proofing, and full-resolution 300 DPI session saving (`originals/` + `outputs/collage.jpg`).
- **Frames:** Native CoreGraphics layered v3 layout editor with per-event isolated frames (`DCIM/events/<id>/templates/`), shared template import, photo slots, PNG/JPEG overlays, text styling, undo/redo (`⌘Z` / `⇧⌘Z`), smart snap, pixel grid, center and print-safe guides, live magenta measurements, align/distribute controls, and pinch/command zoom (`⌘+`, `⌘-`, `⌘0`).
- **Events:** Per-event guest branding (title, subtitle, accent color), countdown and between-shot timing, event-scoped frame management, and guest QR toggle.
- **Sessions:** Read-only archive of saved event sessions with collage preview, Finder reveal, and per-session QR links.
- **Sharing:** Multi-account Google Drive OAuth (`drive.file` scope), 1-click `Create Event Folder`, interactive Drive folder browser, automatic Watchlist uploader (with optional `raw/` subfolder for camera originals), and a live printable Guest QR station.
- **Camera:** Direct `gphoto2` USB DSLR / mirrorless live preview, automatic macOS `PTPCamera` lock release, and full-resolution shutter capture, plus explicit `AVFoundation` webcam / HDMI capture card mode. Auto mode prefers tethered USB cameras and never silently falls back to the Mac webcam.
- **Settings (`⌘,`):** Four 60/30/10 studio palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`), custom focal accent picker, app-wide UI Scale (`90%` to `140%`), panel side swap, canvas backdrop style, and toolbar item visibility.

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
├── config.ini                  # Operator preferences, theme, camera backend, sharing settings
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

- `macos-swift/`: Primary native Swift 6 / SwiftUI macOS application (`InfiBoothCore`, `InfiBoothApp`, `InfiBoothCoreTests`, `build_swift_app.sh`).
- `assets/`: App icon (`InfiBooth.icns`) and fonts.
- `docs/`: Architecture, camera setup, packaging, testing, and release notes.
- `libs/`, `photoboothapp.py`, `test/`: Legacy Python/Kivy runtime and historical test suite retained for reference.

## License

The upstream project is available under the MIT License. This InfiBooth checkout is private.
