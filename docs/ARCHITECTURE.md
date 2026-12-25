# InfiBooth Architecture

InfiBooth `v3.0.0` is a native Swift 6 / SwiftUI macOS application under `macos-swift/`, split into a pure testable core library (`InfiBoothCore`) and a SwiftUI desktop app (`InfiBoothApp`). It reads and writes the same `~/Library/Application Support/PhotoBooth/` library layout as earlier v2.x releases (`PHOTOBOOTH_DATA_ROOT` overrides the root for tests or portable runs).

## Swift Package Structure (`macos-swift/`)

### `InfiBoothCore` (`Sources/InfiBoothCore/`)
- `AppPaths.swift`: Resolves the writable data root (`~/Library/Application Support/PhotoBooth/` or `PHOTOBOOTH_DATA_ROOT`), config file, shared templates, `DCIM/events/`, and `PhotoExports/`.
- `CameraEngine.swift`: `@MainActor` hardware controller supporting `auto` (DSLR first, never silently swaps to webcam), `gphoto2` (direct USB DSLR live preview via `--capture-preview`, automatic macOS `PTPCamera` lock release, and full-res shutter capture via `--capture-image-and-download`), and `webcam` (`AVFoundation` capture session).
- `LayoutDocument.swift`: Versioned v3 layered layout schema (`LayoutPage`, `LayoutLayer`, `LayoutAsset`, `LayoutCrop`) and pure undoable `LayoutEditorEngine` (add photo/artwork/text layers, single- and multi-layer align/distribute, reorder, duplicate, delete, undo/redo stack).
- `CollageRenderer.swift`: Native CoreGraphics 300 DPI renderer for `LayoutDocument` compositions, base64 data-URI artwork decoding with `NSCache`, and CoreImage `CIQRCodeGenerator` QR image rendering.
- `EventAndSessionStore.swift`: Event CRUD (`event.json`), event-scoped and shared template management (`templates/*.json`), completed session saving (`originals/photo_NN.jpg`, `outputs/collage.jpg`, `session.json`), read-only session listing, and comment-preserving INI preference persistence (`StudioPreferencesStore` for `config.ini`).
- `GoogleDriveClient.swift`: Direct Google OAuth 2.0 PKCE loopback sign-in (`127.0.0.1`), multi-account token storage (`gdrive_accounts.json`), OAuth client JSON parsing (`gdrive_oauth_client.json` or bundled `Info.plist`), automatic token refresh, Drive v3 folder listing/creation, and multipart JPEG uploads (`drive.file` scope).
- `SessionWatchUploader.swift`: Watchlist scanner (`SessionWatchlistScanner`) tracking pending final collages and optional `raw/` camera originals against per-event `upload_ledger.json` for deduplicated syncing.
- `StudioTheme.swift`: Four WCAG-checked 60/30/10 palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`) with custom hex accent support and contrast ratio utilities.

### `InfiBoothApp` (`Sources/InfiBoothApp/`)
- `InfiBoothApp.swift`: `InfiBoothMainApp`, `StudioRootView`, unified single-row titlebar (`WindowTitlebarGestureView` for native drag and double-click zoom), centered workspace segmented bar, and global macOS menu/keyboard shortcuts (`⌘1`–`⌘6`, `⇧⌘E`, `⌘,`, `⌘Z`/`⇧⌘Z`, `⌘S`/`⇧⌘S`, `⌘+`/`⌘-`/`⌘0`, `⌘D`).
- `StudioAppState.swift`: Central `@MainActor` observable store coordinating active event, event-scoped frames, capture sequences, sessions archive, Drive multi-account state, Watchlist sync loop, theme, zoom, and persisted operator preferences.
- `EventLauncherView.swift`: Startup event poster grid, search, detail inspector, and new-event starter sheet.
- `FrameEditorView.swift`: Three-pane layout studio (Frames/Layers sidebar, zoomable/scrollable artboard with floating Liquid Glass tool rail & bottom dock, live magenta measurements, and live Properties/Strip inspector).
- `WorkspacesView.swift`: `CaptureWorkspaceView`, `EventsWorkspaceView`, `SessionsWorkspaceView`, and `CameraWorkspaceView`.
- `SharingWorkspaceView.swift`: Multi-account Drive switcher, OAuth setup sheet, interactive Drive folder browser sheet, Watchlist controls, and live Guest QR station.
- `SettingsWorkspaceView.swift`: Palette and accent customization, UI Scale (`90%`–`140%`), panel arrangement, canvas defaults, toolbar toggles, and storage folder shortcuts.
- `StudioLiquidGlass.swift`: Adaptive macOS 26 Liquid Glass wrappers (`AdaptiveGlassContainer`, `adaptiveGlassCapsule`, `adaptiveGlassRoundedRect`) with `accessibilityReduceTransparency` fallbacks, `StudioButtonStyle`, `studioMenuChrome`, and `StudioGridZoomRocker`.

## On-Disk Data Model

- **Events:** `DCIM/events/<event-id>/event.json` holds name, countdown/between-shot timing, branding, and sharing toggle.
- **Event Frames:** `DCIM/events/<event-id>/templates/*.json` isolates frames per event; `templates/*.json` holds shared templates for one-click import.
- **Sessions:** `DCIM/events/<event-id>/sessions/<session-id>/` stores `session.json`, untouched `originals/photo_NN.jpg`, and rendered `outputs/collage.jpg`. Historical sessions stay read-only.
- **Delivery:** `DCIM/events/<event-id>/upload_ledger.json` prevents duplicate Google Drive uploads across restarts.

## Legacy Python Runtime

The `libs/` and `photoboothapp.py` modules from v2.x remain in the repository for archival reference. The embedded Flask web server (`libs/web_server.py`) was removed prior to v3.0.0 in favor of direct local desktop operation and Google Drive sharing.
