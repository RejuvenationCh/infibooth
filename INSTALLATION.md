# Install InfiBooth

## Native macOS App (v3.0.0, Apple Silicon)

InfiBooth `v3.0.0` is a native Swift 6 / SwiftUI macOS app located in `macos-swift/`.

### Requirements

- Apple Silicon Mac (`arm64`) running macOS 14.0 or later
- Xcode or Swift 6 Command Line Tools (`xcode-select --install`)
- Optional for tethered DSLR / mirrorless cameras: [Homebrew](https://brew.sh/) and `gphoto2` (`brew install gphoto2`)

### 1. Build and Test

```bash
cd macos-swift
swift test -Xswiftc -warnings-as-errors
bash ./build_swift_app.sh
```

The script compiles the arm64 release binary, bundles `assets/icons/InfiBooth.icns` and `Info.plist` into `macos-swift/dist/InfiBooth.app`, and applies a local ad-hoc signature.

### 2. Install to Applications

```bash
rm -rf /Applications/InfiBooth.app
cp -R macos-swift/dist/InfiBooth.app /Applications/InfiBooth.app
open /Applications/InfiBooth.app
```

Note on code signing: local builds are ad-hoc signed for use on the machine that built them. Distributing `InfiBooth.app` to another Mac requires Apple Developer ID signing and notarization.

### 3. Camera Setup

Configure the camera inside the **Camera** tab (persisted under `[Camera]` in `config.ini`):

- **Auto (`BACKEND = auto`, default):** Connects to any tethered USB DSLR or mirrorless camera via `gphoto2` and releases macOS `PTPCamera` locks automatically when needed. Never silently falls back to the built-in webcam.
- **gPhoto2 (`BACKEND = gphoto2`):** Explicit tethered USB DSLR / mirrorless mode for Sony, Canon, Nikon, or Fujifilm cameras. Requires `brew install gphoto2`, a data-capable USB cable, and the camera set to PC Remote / USB tethering mode.
- **Webcam / Capture Card (`BACKEND = opencv`):** Explicit native macOS `AVFoundation` capture for built-in cameras, USB webcams, and HDMI capture cards. Allow macOS **System Settings -> Privacy & Security -> Camera** when prompted.

See [docs/CAMERA-COMPATIBILITY.md](docs/CAMERA-COMPATIBILITY.md) for camera brand setup details.

### 4. Google Drive OAuth & Guest QR (Optional)

InfiBooth uploads directly from your Mac to Google Drive using OAuth 2.0 PKCE (`drive.file` scope) with no intermediary server.

You can supply your Google Cloud Desktop App OAuth client in either of two ways:

1. **In-app (recommended):** Open the **Sharing** tab, click **OAuth Setup**, and import your Google Cloud Console `client_secret_*.json` (or enter Client ID and Secret). Credentials are stored locally in `~/Library/Application Support/PhotoBooth/gdrive_oauth_client.json`.
2. **Local build-time `.oauth.env` (personal machine only):** Create a gitignored `macos-swift/.oauth.env` with `INFIBOOTH_GOOGLE_CLIENT_ID` and `INFIBOOTH_GOOGLE_CLIENT_SECRET` before running `bash ./build_swift_app.sh`. Do not distribute an app bundle built with embedded OAuth secrets.

Once signed in, click **Create Event Folder** or **Browse Folders** in **Sharing**, enable Watchlist auto-upload if desired, and export or display the live Guest QR code.

### 5. Where Data Lives and Upgrading

All writable data lives outside the `.app` bundle:

```text
~/Library/Application Support/PhotoBooth/
├── config.ini
├── templates/
├── PhotoExports/
├── gdrive_accounts.json
├── gdrive_oauth_client.json
└── DCIM/events/<event-id>/
```

Replacing `/Applications/InfiBooth.app` preserves all events, frames, sessions, and settings. Back up `~/Library/Application Support/PhotoBooth/` before major upgrades. Set `PHOTOBOOTH_DATA_ROOT` to isolate data for tests or separate gigs.

---

## Legacy Python / Kivy Installation (v2.x Reference)

The repository still retains the earlier Python 3.12 / Kivy runtime (`photoboothapp.py`, `libs/`, `install.sh`) for historical reference. If you specifically need to run the legacy Python checkout on Apple Silicon:

```bash
brew install python@3.12
bash install.sh --with-camera
bash run-photobooth.command --self-test
bash run-photobooth.command
```

See [docs/MACOS.md](docs/MACOS.md) and [docs/PACKAGING.md](docs/PACKAGING.md) for historical Python/PyInstaller packaging details.
