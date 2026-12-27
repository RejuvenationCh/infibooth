# InfiBooth Architecture

InfiBooth `v3.0.0` is a native Swift 6 / SwiftUI macOS application under `macos-swift/`, split into a pure testable core library (`InfiBoothCore`) and a SwiftUI desktop app (`InfiBoothApp`). It reads and writes the same `~/Library/Application Support/PhotoBooth/` library layout as earlier v2.x releases (`PHOTOBOOTH_DATA_ROOT` overrides the root for tests or portable runs).

## Swift Package Structure (`macos-swift/`)

### `InfiBoothCore` (`Sources/InfiBoothCore/`)
- `AppPaths.swift`: Resolves the writable data root (`~/Library/Application Support/PhotoBooth/` or `PHOTOBOOTH_DATA_ROOT`), config file, custom audio folder (`audio/`), shared templates, `DCIM/events/`, and `PhotoExports/`.
- `LibGPhotoSession.swift`: Dynamically loads `libgphoto2.6.dylib` via `dlopen` (bundled inside `InfiBooth.app/Contents/Resources/gphoto2/lib/` or Homebrew) to hold a persistent USB session across ~25 FPS live view and ~1.4s full-resolution shutter captures with PTP event draining and transient-busy retry.
- `CameraEngine.swift`: `@MainActor` hardware controller supporting `auto` (DSLR first, never silently swaps to webcam), `gphoto2` (persistent `LibGPhotoSession` primary path with CLI `gphoto2` fallback, automatic macOS `PTPCamera` lock release, USB disconnect auto-reconnect, and pre-shutter live-motion ring buffer), and `webcam` (`AVFoundation` capture session).
- `PhotoProcessing.swift`: Thread-safe CoreImage + Vision + ImageIO pipeline (`Photo -> Beauty -> Color`) with throttled `BeautyFaceCache` for live preview and video clips, EXIF-aware orientation handling, WYSIWYG mirroring, visual filter swatch generation, and looping GIF export.
- `LiveVideoExporter.swift`: MJPEG stream splitter, rolling `LiveMotionRingBuffer`, native hardware-accelerated `AVAssetWriter` H.264 clip encoder, and `MotionPhotoPacker` (packs dual Motion Photo 1.0 + MicroVideo XMP and appended MP4 inside standard `.jpg` files, with fast extraction and temp preview cleanup).
- `AudioCueEngine.swift`: Countdown audio timing modes (`perSecond`, `oncePerShot`, `oncePerSequence`), custom sound cue storage under `AppPaths.audioDir`, and `AVAudioPlayer` / `NSSound` playback.
- `LayoutDocument.swift`: Versioned v3 layered layout schema (`LayoutPage`, `LayoutLayer`, `LayoutAsset`, `LayoutCrop`) and pure undoable `LayoutEditorEngine` (add photo/artwork/text layers, single- and multi-layer align/distribute, reorder, duplicate, delete, undo/redo stack).
- `FrameCutoutDetector.swift`: Detects transparent openings in PNG frame overlays for 1-click photo slot auto-placement with configurable bleed.
- `CollageRenderer.swift`: Native CoreGraphics 300 DPI renderer for `LayoutDocument` compositions, base64 data-URI artwork decoding with `NSCache`, template thumbnail caching, and CoreImage `CIQRCodeGenerator` QR image rendering.
- `EventAndSessionStore.swift`: Event CRUD (`event.json`), event-scoped and shared template management (`templates/*.json`), atomic completed session saving (`originals/photo_NN.jpg`, `outputs/collage.jpg`, optional `outputs/animated.gif`, `session.json` with persisted `has_motion_photo`), read-only session listing, client export, and comment-preserving INI preference persistence (`StudioPreferencesStore` for `config.ini`).
- `GoogleDriveClient.swift`: Direct Google OAuth 2.0 PKCE loopback sign-in (`127.0.0.1`), multi-account token storage (`gdrive_accounts.json`), OAuth client JSON parsing (`gdrive_oauth_client.json` or bundled `Info.plist`), automatic token refresh, Drive v3 folder listing/creation, and multipart uploads (`drive.file` scope).
- `SessionWatchUploader.swift`: Watchlist scanner (`SessionWatchlistScanner`) tracking pending collages, `MVIMG_` Motion Photos, GIFs, and optional `raw/` camera originals across configurable Drive folder layouts against per-event `upload_ledger.json`.
- `StudioTheme.swift`: Four WCAG-checked 60/30/10 palettes (`Studio Stone`, `Archival Print`, `Darkroom Olive`, `Smoked Graphite`) with custom hex accent support and contrast ratio utilities.

### `InfiBoothApp` (`Sources/InfiBoothApp/`)
- `InfiBoothApp.swift`: `InfiBoothMainApp`, `StudioRootView`, unified single-row titlebar (`WindowTitlebarGestureView` for native drag and double-click zoom), centered workspace segmented bar, clean termination hook, and global macOS menu/keyboard shortcuts (`⌘1` to `⌘6`, `⇧⌘E`, `⌘,`, `⌘Z`/`⇧⌘Z`, `⌘S`/`⇧⌘S`, `⌘+`/`⌘-`/`⌘0`, `⌘D`).
- `StudioAppState.swift` (+ `+Capture`, `+Library`, `+Sharing`, `+Audio`): Central `@MainActor` observable store coordinating active event, event-scoped frames, single-pass capture/save pipeline, sessions archive, Drive multi-account state, Watchlist sync loop, audio cues, theme, zoom, and persisted operator preferences.
- `EventLauncherView.swift`: Startup event poster grid, search, detail inspector, and new-event starter sheet.
- `FrameEditorView.swift` (+ `+Sidebar`, `+Canvas`, `+Inspector`, `FrameEditorComponents.swift`): Three-pane layout studio (Frames/Layers sidebar, zoomable/scrollable artboard with floating Liquid Glass tool rail & bottom dock, live magenta measurements, auto-cutout placement, and Properties/Strip inspector).
- `CaptureWorkspaceView.swift`: Live camera viewfinder, vector countdown overlay, filmstrip retakes, inline filter/beauty controls, and distraction-free `VisitorFilterReviewSheet`.
- `EventsWorkspaceView.swift`: Event configuration, branding, pacing timeline, Beauty and Color strength sliders, Motion Photo mode selector, and event-scoped frame picker.
- `SessionsWorkspaceView.swift`: Session archive grid, inline `LIVE` Motion Photo and GIF playback, Finder reveal, share sheet, per-session QR, and client export.
- `CameraWorkspaceView.swift`: Backend mode selector, USB DSLR status and setup checklist, AVFoundation device picker, WYSIWYG mirror toggle, filter/beauty preview, and Dry Run test shot.
- `WorkspaceSharedViews.swift`: Shared visual helpers (`AsyncTemplateCanvasThumb`, `LiveFilterSwatchGrid`).
- `SharingWorkspaceView.swift`: Multi-account Drive switcher, interactive Drive folder browser sheet, folder layout picker, Watchlist controls, and live Guest QR station.
- `SettingsWorkspaceView.swift`: Palette and accent customization, UI Scale (`90%` to `140%`), per-cue audio configuration, panel arrangement, canvas defaults, toolbar toggles, and storage folder shortcuts.
- `StudioLiquidGlass.swift`: Adaptive macOS 26 Liquid Glass wrappers (`AdaptiveGlassContainer`, `adaptiveGlassCapsule`, `adaptiveGlassRoundedRect`) with `accessibilityReduceTransparency` fallbacks, `StudioButtonStyle`, `studioMenuChrome`, and `StudioGridZoomRocker`.

## On-Disk Data Model

- **Events:** `DCIM/events/<event-id>/event.json` holds name, countdown/between-shot timing, branding, Beauty/Color strengths, GIF and Motion Photo settings, and sharing toggle.
- **Event Frames:** `DCIM/events/<event-id>/templates/*.json` isolates frames per event; `templates/*.json` holds shared templates for one-click import.
- **Sessions:** `DCIM/events/<event-id>/sessions/<session-id>/` stores `session.json` (including `has_motion_photo`), `originals/photo_NN.jpg`, rendered `outputs/collage.jpg` (standard JPEG or embedded Motion Photo), and optional `outputs/animated.gif`. Historical sessions stay read-only.
- **Audio Cues:** `audio/` stores user-imported custom sound files referenced by `[Audio]` keys in `config.ini`.
- **Delivery:** `DCIM/events/<event-id>/upload_ledger.json` prevents duplicate Google Drive uploads across restarts.

## Retired Python Runtime

The earlier v2.x Python/Kivy runtime was retired from `main` in favor of the native Swift macOS app and remains available in git history.
