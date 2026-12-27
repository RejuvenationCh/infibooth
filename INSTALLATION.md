# Install InfiBooth

## Native macOS App (v3.0.0, Apple Silicon)

InfiBooth `v3.0.0` is a native Swift 6 / SwiftUI macOS app located in `macos-swift/`.

### Requirements

- Apple Silicon Mac (`arm64`) running macOS 14.0 or later
- Xcode or Swift 6 Command Line Tools (`xcode-select --install`)

### 1. One-Command Setup (Recommended)

Run from the repository root:

```bash
bash setup.sh
```

`setup.sh` handles everything automatically:

1. Verifies macOS and the Swift toolchain.
2. Ensures [Homebrew](https://brew.sh/) and `gphoto2` are installed (non-interactively) so USB DSLR/mirrorless cameras work immediately.
3. Runs `swift test -Xswiftc -warnings-as-errors`.
4. Builds `macos-swift/dist/InfiBooth.app` with a relocatable `gphoto2` binary, `libgphoto2` camera drivers (`camlibs`), port drivers (`iolibs`), and shared libraries bundled inside `InfiBooth.app/Contents/Resources/gphoto2/`.
5. Verifies the bundled runtime, installs to `/Applications/InfiBooth.app` (falling back to `~/Applications` if `/Applications` is not writable), and opens InfiBooth.

Optional flags:

```bash
bash setup.sh --skip-tests            # Skip unit tests during setup
bash setup.sh --no-open               # Install without launching
bash setup.sh --install-dir ~/Desktop # Install into a custom directory
```

### 2. Build a Drag-to-Applications DMG (Optional)

```bash
bash macos-swift/build_dmg.sh
```

This creates `macos-swift/dist/InfiBooth-3.0.0-arm64.dmg`, a `.zip` archive, and `SHA256SUMS.txt`, mounts the DMG read-only to verify code signing and the bundled `gphoto2` runtime, and leaves a clean drag-to-Applications installer.

Pass `--skip-build` to reuse an existing `macos-swift/dist/InfiBooth.app`, or `--no-bundle-gphoto2` for a webcam-only build without bundling `gphoto2`.

Note on code signing: local builds are ad-hoc signed for use on the machine that built them. Distributing `InfiBooth.app` or a `.dmg` to another Mac requires Apple Developer ID signing and notarization (and removing any local `macos-swift/.oauth.env` first).

### 3. Camera Setup

Configure the camera inside the **Camera** tab (persisted under `[Camera]` in `config.ini`):

- **Auto (`BACKEND = auto`, default):** Connects to any tethered USB DSLR or mirrorless camera via a persistent in-process `libgphoto2` handle bundled inside `InfiBooth.app` (falling back to bundled or system `gphoto2` CLI if needed) and releases macOS `PTPCamera` locks automatically. Never silently falls back to the built-in webcam.
- **gPhoto2 (`BACKEND = gphoto2`):** Explicit tethered USB DSLR / mirrorless mode for Sony, Canon, Nikon, or Fujifilm cameras. Keeps a persistent USB session open for ~25 FPS live preview and fast shutter handoff without respawning CLI processes. Requires a data-capable USB cable and the camera set to PC Remote / USB tethering mode.
- **Webcam / Capture Card (`BACKEND = opencv`):** Explicit native macOS `AVFoundation` capture for built-in cameras, USB webcams, and HDMI capture cards. Allow macOS **System Settings -> Privacy & Security -> Camera** when prompted.

See [docs/CAMERA-COMPATIBILITY.md](docs/CAMERA-COMPATIBILITY.md) for camera brand setup details.

### 4. Google Drive OAuth & Guest QR (Optional)

InfiBooth uploads directly from your Mac to Google Drive using OAuth 2.0 PKCE (`drive.file` scope) with no intermediary server.

You can supply your Google Cloud Desktop App OAuth client in either of two ways:

1. **Local build-time `.oauth.env` (personal machine only):** Create a gitignored `macos-swift/.oauth.env` with `INFIBOOTH_GOOGLE_CLIENT_ID` and `INFIBOOTH_GOOGLE_CLIENT_SECRET` before running `bash setup.sh` or `bash macos-swift/build_swift_app.sh`. When bundled this way, **Sharing** goes straight to Google Sign-In with no extra setup screen. Do not distribute an app bundle built with embedded OAuth secrets.
2. **In-app import (when no client is bundled):** Open the **Sharing** tab, click **Configure OAuth Client**, and import your Google Cloud Console `client_secret_*.json` (or enter Client ID and Secret). Credentials are stored locally in `~/Library/Application Support/PhotoBooth/gdrive_oauth_client.json`.

Once signed in, click **Create Event Folder** or **Browse Folders** in **Sharing**, enable Watchlist auto-upload if desired, and export or display the live Guest QR code.

### 5. Where Data Lives and Upgrading

All writable data lives outside the `.app` bundle:

```text
~/Library/Application Support/PhotoBooth/
├── config.ini
├── audio/
├── templates/
├── PhotoExports/
├── gdrive_accounts.json
├── gdrive_oauth_client.json
└── DCIM/events/<event-id>/
```

Replacing `/Applications/InfiBooth.app` preserves all events, frames, sessions, and settings. Back up `~/Library/Application Support/PhotoBooth/` before major upgrades. Set `PHOTOBOOTH_DATA_ROOT` to isolate data for tests or separate gigs.
