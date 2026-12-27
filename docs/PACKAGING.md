# Packaging the macOS `.app` and DMG

InfiBooth `v3.0.0` builds a standalone native arm64 macOS `.app` bundle (~27 MB with bundled `gphoto2` runtime, ~8 MB webcam-only) directly from `macos-swift/` with zero Python runtime required.

## One-Command Build & Local Install (Recommended)

From the repository root:

```bash
bash setup.sh
```

`setup.sh` verifies Swift 6, installs `gphoto2` via Homebrew if needed, runs `swift test -Xswiftc -warnings-as-errors`, builds `macos-swift/dist/InfiBooth.app`, installs it into `/Applications/InfiBooth.app` (preserving `~/Library/Application Support/PhotoBooth/`), and opens the app.

## Manual `.app` Build (`macos-swift/build_swift_app.sh`)

```bash
cd macos-swift
bash ./build_swift_app.sh                     # Release app + bundled relocatable gphoto2 runtime
bash ./build_swift_app.sh --no-bundle-gphoto2 # Webcam/capture-card only build
```

What `build_swift_app.sh` does:
1. Reads `APP_VERSION` directly from `Sources/InfiBoothCore/AppPaths.swift` so app UI and `Info.plist` stay in sync.
2. Compiles the arm64 release binary (`swift build -c release --arch arm64`).
3. Copies the binary and `assets/icons/InfiBooth.icns` into `macos-swift/dist/InfiBooth.app`.
4. Bundles a self-contained `gphoto2` binary, `libgphoto2` dylibs, `camlibs`, and `iolibs` under `Contents/Resources/gphoto2/` (rewriting install names with `install_name_tool` for 0 external Homebrew leaks) and runs a live smoke test.
5. If a local gitignored `macos-swift/.oauth.env` exists (`INFIBOOTH_GOOGLE_CLIENT_ID` and optional secret), embeds those keys in `Info.plist` for personal local builds. Remove `.oauth.env` before building any bundle meant for external distribution.
6. Ad-hoc signs all bundled binaries and the `.app` bundle (`codesign --force --deep --sign -`) and verifies with `codesign --verify --deep --strict`.

## Drag-to-Applications DMG (`macos-swift/build_dmg.sh`)

```bash
bash macos-swift/build_dmg.sh
```

Produces `macos-swift/dist/InfiBooth-<version>-arm64.dmg`, a `.zip` archive, and `SHA256SUMS.txt`, mounts the DMG read-only to verify code signing and the bundled `gphoto2` runtime, and detaches cleanly.

Pass `--skip-build` to reuse an existing `macos-swift/dist/InfiBooth.app`, or `--no-bundle-gphoto2` for a webcam-only DMG.

## Code Signing & Data Isolation

- **Signing:** Local builds are ad-hoc signed for integrity on the build Mac. Distributing `InfiBooth.app` or a `.dmg` to other Macs requires Apple Developer ID signing and notarization.
- **Writable data:** All events, frames, sessions, audio cues, and settings live outside the `.app` bundle at `~/Library/Application Support/PhotoBooth/` (or `PHOTOBOOTH_DATA_ROOT`). Replacing `/Applications/InfiBooth.app` preserves existing data.
