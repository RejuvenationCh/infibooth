# macOS install, launch, and permissions (Apple Silicon)

This page documents the macOS port of InfiBooth. The Linux/Raspberry Pi
path documented in [INSTALLATION.md](../INSTALLATION.md) is unchanged; this page
only covers the Mac-specific installer, launcher, permissions, and the checks
that were (and were not) actually executed.

> **Honesty note:** the macOS installer and launcher are implemented and covered
> by mocked-command tests, and the installer was also exercised as a real fresh
> install in an isolated temporary copy of the committed tree (see
> "Verification results" below). A packaged local `.app` was built and launched
> as well (see [PACKAGING.md](PACKAGING.md)). Camera, phone, and printer hardware
> were not exercised; "Not verified" below means it still needs a real
> GUI/hardware run.

## Product name and compatibility

The visible product name is **InfiBooth** (window/start label, web titles, packaged
`InfiBooth.app`). Compatibility identifiers are intentionally unchanged: the writable data root is
still `~/Library/Application Support/PhotoBooth`, the `PHOTOBOOTH_DATA_ROOT` override and bundle
identifier `local.photobooth.app` are preserved, and existing config/templates/events/photos remain
discoverable in place (verified with a copied data root; no migration needed). The legacy
Raspberry Pi hotspot SSID remains `PhotoBooth`.

## Verified environment

Recorded from this checkout on 2026-10-30:

| Item | Value |
|---|---|
| Hardware | Apple Silicon (`uname -m` = `arm64`) |
| macOS | 27.0.1 (build 26A434) |
| Homebrew | 7.0.11, prefix `/opt/homebrew` |
| Python | 3.12.14 (`/opt/homebrew/opt/python@3.12/bin/python3.12`), arm64 |
| Project venv | `.venv` (Python 3.12.14, arm64) |
| Installed libraries | Kivy 2.3.1, opencv-contrib-python 5.0.0.93, numpy 2.5.4, Flask 3.1.3, pytest 9.2.0, gphoto2 2.6.4 (bundles libgphoto2 2.5.34 + libusb), qrcode 8.2, Pillow 13.0.0, psutil 7.2.2, lxml 6.1.3 |
| gphoto2 CLI / Homebrew libgphoto2 | **not installed** (not required for the Python tethering route) |
| pycups | **not installed** (optional printing only) |

## What was actually executed

These commands were run in this checkout on the verified Mac:

```bash
bash -n install.sh bootstrap.sh install-macos.sh run-photobooth.command
.venv/bin/python -m pytest test/test_macos_install.py -q
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest --collect-only -q
.venv/bin/python -m pip download --no-deps --only-binary=:all: gphoto2==2.6.4
```

- The mocked-command installer tests pass (see the results section at the bottom).
- The safe pytest suite collects without opening a camera: the interactive
  hardware scripts (`test/test_camera_cv2.py`, `test_camera_gphoto2.py`,
  `test_camera_pi2.py`, `test_gphoto2.py`, `test_ringled.py`,
  `test_collage_strip.py`, `test_countdown_stress.py`) are excluded by
  `test/conftest.py` and remain runnable by hand.
- `gphoto2==2.6.4` resolves to the verified arm64 wheel
  `gphoto2-2.6.4-cp312-cp312-macosx_14_0_arm64.whl`; the bundled libgphoto2 and
  libusb dylibs load on this Mac.
- The pre-existing `.venv` was checked: `import gphoto2`, `import cv2`,
  `import kivy`, `import flask`, `import numpy` all succeed.

## What is not verified (needs a real GUI/hardware run)

- A real fresh command-line install is now **verified** (isolated copy of the
  committed tree, 2026-10-30; see "Verification results" below). The items below
  were not part of that run.
- Launching the Kivy window (Terminal or Finder double-click), fullscreen
  behavior, and clean exit.
- Camera permission prompts and video capture (no camera was opened).
- Sony ZV-E10 tethering, preview, and still capture.
- Phone/LAN QR download and the Local Network permission prompt.
- Printing with a real printer and `pycups` (the PyPI project has no macOS wheel;
  it must build from source).
- Homebrew `gphoto2` CLI (`--gphoto2-cli`) and Intel-Mac installation paths.
- Packaging/signing as a `.app` (out of scope for this installer).

## Prerequisites

- Apple Silicon Mac (the installer supports Intel Homebrew prefixes too, but only
  Apple Silicon was checked).
- Homebrew and a native Python 3.12: `brew install python@3.12`. The installer
  locates `python3.12` on `PATH`, in `/opt/homebrew/bin` or `/usr/local/bin`, or
  through `brew --prefix`. Use `PHOTOBOOTH_PYTHON=/path/to/python3.12` to choose
  one explicitly.
- An internet connection for the first dependency download.
- For tethering: a data-capable USB cable and a libgphoto2-supported camera
  (Sony setup: see [CAMERA.md](CAMERA.md)).
- For optional printing: the Xcode command-line tools (to build `pycups`) and a
  working macOS printer queue.

Homebrew itself is only required to install Python 3.12 (if missing) and for the
optional `--gphoto2-cli` tool. The Python `gphoto2` wheel bundles its own
libgphoto2, so Homebrew's libgphoto2 is not needed for tethering.

## Install

From the repository checkout:

```bash
cd /path/to/py-photobooth-simple-macos
bash install.sh
```

`install.sh` detects Darwin and hands off to `install-macos.sh` before any
Linux/Raspberry Pi package, service, or boot-file step. The macOS installer:

1. Finds and verifies Python 3.12, including the interpreter architecture
   (`platform.machine()` must match `uname -m`; a Rosetta/x86_64 interpreter is
   rejected).
2. Reuses a valid project `.venv`, or creates `.venv` with that interpreter. An
   existing `.venv` made with another Python version is reported, never deleted.
3. Installs the base webcam-compatible dependencies from `requirements.txt`.
   The webcam/OpenCV path works without `gphoto2` and without `pycups`.
4. Leaves `config.ini`, `DCIM/`, and existing photos untouched on every run.

Optional components are installed only when explicitly selected:

| Command | Adds |
|---|---|
| `bash install.sh --with-camera` | `gphoto2==2.6.4` from `requirements-camera.txt` (tethered-camera support) |
| `bash install.sh --with-print` | `pycups` from `requirements-print.txt` (optional CUPS printing; may need a source build) |
| `bash install.sh --gphoto2-cli` | Homebrew `gphoto2` command-line tool, for manual diagnostics only |

Options combine, for example:

```bash
bash install.sh --with-camera --with-print
```

The installer never uses administrator rights, changes privacy settings, installs
a system service, replaces macOS CUPS, or modifies boot files. If a prerequisite
is missing or pip fails it stops with an actionable message and leaves the rest of
the checkout alone. Re-running the installer is the supported way to update
dependencies.

## Launch

Double-click `run-photobooth.command` in Finder, or run:

```bash
bash run-photobooth.command
```

The launcher changes into its own repository directory (so `config.ini`,
`assets/`, and `DCIM/` resolve correctly from any working directory) and
`exec`s `.venv/bin/python photoboothapp.py`. It never installs packages on
launch; if `.venv` is missing it prints how to run the installer and exits.

Kivy opens a desktop window. The app deliberately sets Kivy's `exit_on_escape`
to `0` and treats `Esc` as a back-to-start kiosk key, so `Esc` does **not** quit
the app; to stop it, close the Kivy window or terminate the launching process.
The Python/venv route is the development launch path; the packaged `.app` route
is described next and in detail in [PACKAGING.md](PACKAGING.md).

## Packaged `.app`

A self-contained local app can be built without the checkout, the dev `.venv`, or
a Homebrew Python (`InfiBooth.app`, arm64; ad-hoc signed locally, not notarized):

```bash
.venv/bin/python -m pip install -r requirements-packaging.txt
bash packaging/build_app.sh          # -> dist/InfiBooth.app (version/build metadata + icon)
bash packaging/sign_app.sh           # Developer ID if configured, else ad-hoc + honest status
bash packaging/build_dmg.sh          # -> dist/InfiBooth-<version>-arm64.dmg + SHA-256 checksums
open "dist/InfiBooth-<version>-arm64.dmg"
```

Version/build identity come from `libs/version.py` and `git describe`; the DMG
holds `InfiBooth.app`, an `Applications` shortcut and a Read Me, and its
read-only-mounted app is self-tested before the checksums are written. Drag the
app into Applications to install it.

The bundle carries `assets/`, `web/`, `translations/`, the default templates and
`config.ini`, the original InfiBooth icon, Kivy/OpenCV/Flask and, when installed in
the build venv, the optional gphoto2 binding with its libgphoto2/libusb dylibs and
camera drivers. On first launch it seeds
`~/Library/Application Support/PhotoBooth/{config.ini,templates,logs,DCIM}` and
never overwrites later user edits; `PHOTOBOOTH_DATA_ROOT` overrides that root (the
data root name is preserved from before the product rename). The app runs from a
read-only bundle and does not write inside its own Contents directory. A headless
self-test verifies config/template loading plus a synthetic v2 render without
opening a window or camera:

```bash
"dist/InfiBooth.app/Contents/MacOS/InfiBooth" --self-test
```

Build, launch, DMG and self-test evidence, the pending Developer ID/notarization
and permission checks, and troubleshooting are documented in
[PACKAGING.md](PACKAGING.md) and [RELEASE_NOTES.md](RELEASE_NOTES.md).

## Editing layouts and events inside the app (no browser)

Open `EDIT LAYOUT` from the start screen icon, the diagnostics screen, or the camera-error screen.
The layered editor supports photo, image/logo and text layers with name/visibility/lock/opacity,
rotation, aspect-locked resize, direct crop drag/zoom, layer order/multi-select, alignment,
distribution, snapping, keyboard shortcuts (ignored while a text field/modal is focused), Undo/Redo,
recovery drafts and embedded artwork (moving the original artwork file afterwards is safe). It saves
layered v3 JSON into `templates/`; legacy layouts open in memory and are backed up before first save.

Open `EVENTS` from the start screen icon, diagnostics, or the camera-error screen to create,
duplicate, rename and activate events; assign layouts (with EDIT LAYOUT shortcuts), set first/next
countdowns, confirm/review inactivity timeouts, filters and branding, review preflight, then save and
launch the booth. Camera absence blocks launching capture only; all authoring/event setup works
without a camera. While a guest session is running, event edits/activation are blocked so the
session's frozen settings/layouts cannot change mid-shoot. The browser template editor remains for
v1/v2 layouts only and cannot modify layered v3 documents.

## Camera claimed by macOS (`ptpcamerad`)

For `Could not claim the USB device (-53)`, quit Image Capture, Photos and
competing camera utilities. Set Image Capture to open **No application** for
that device, reconnect the cable and retry. Leave `RECLAIM_PTP_DAEMON = False`
unless you have confirmed that other imports can be interrupted. Selection,
preview and capture-only modes are covered in [Camera compatibility](CAMERA-COMPATIBILITY.md).

## Admin and guest access

Keep the built-in HTTP server on a trusted venue LAN. Use an authenticated
HTTPS reverse proxy for remote administration. Set a unique local admin
password. An empty password disables admin access. Rotation invalidates old
cookies. Guest links expire independently. Public gallery settings apply to
legacy files, so keep `PUBLIC_GALLERY = False` for private events.

## macOS permissions

No privacy or network setting is changed automatically. Two prompts matter:

- **Camera:** the first time a video-input backend is opened, macOS attributes
  the request to the process that launched the app (normally Terminal, or the
  launching app for `run-photobooth.command`). Allow it in
  **System Settings → Privacy & Security → Camera**. A denied/absent permission
  means the webcam/AVFoundation capture cannot open; tethering does not use the
  Camera privacy permission but does require USB access.
- **Local Network:** when the Flask share server is reached from a phone, macOS
  may ask whether the app may find/communicate with devices on the local network.
  Allow it in **System Settings → Privacy & Security → Local Network** if phone
  downloads time out. A macOS firewall prompt for incoming connections may also
  appear; the booth only needs the configured `[Sharing] PORT` reachable on the
  local network, not the public internet.

Do not try to work around prompts by disabling security features or force-killing
camera daemons.

## Camera selection

- **Webcam / UVC / HDMI capture:** works right after the base install. Pick it in
  `config.ini`:

  ```ini
  [Camera]
  BACKEND = opencv
  OPENCV_INDEX = -1    ; -1 = automatic; 0, 1, ... select a specific video input
  ```

- **Tethered camera (Sony ZV-E10 etc.):** install with `--with-camera`, then set
  `[Camera] BACKEND = gphoto2`, leave `PORT` blank, and optionally set `MODEL`
  (for example `Sony ZV-E10 (Control)`). The same selected camera should serve
  preview and stills; a missing/busy camera must surface an error instead of
  silently switching to the built-in webcam.

  Sony-specific setup (PC Remote, JPEG transfer, cable, troubleshooting) is
  covered in [CAMERA.md](CAMERA.md); that guide is owned by the camera workstream.

- Sony USB Streaming is a separate 720p webcam mode and cannot run at the same
  time as PC Remote tethering. Use PC Remote for camera-produced stills, or USB
  Streaming as an explicit webcam input; do not expect both simultaneously.

## Sharing configuration

Phones must be on the same network as the Mac. The embedded Flask server serves
the gallery/share pages; the QR payload is built from the configured port and the
active LAN address. Relevant `config.ini` keys:

```ini
[Sharing]
MODE = auto              ; auto = LAN on macOS, legacy Pi hotspot on Linux
PORT = 5000              ; change if 5000 is already in use (e.g. 5050)
BASE_URL =               ; optional absolute http(s) public URL, e.g. https://booth.example.com
PUBLIC_GALLERY = False   ; legacy /gallery stays admin-only unless enabled
TOKEN_TTL_HOURS = 24     ; guest download token lifetime
WHATSAPP_ENABLED = True
EMAIL_ENABLED = False    ; requires the SMTP settings below before use
SMTP_HOST =
SMTP_PORT = 587
SMTP_USER =
SMTP_PASSWORD_ENV = PHOTOBOOTH_SMTP_PASSWORD
EMAIL_FROM =
PUBLIC_UPLOAD_URL =
PUBLIC_UPLOAD_TOKEN_ENV = PHOTOBOOTH_UPLOAD_TOKEN

[Events]
DATA_DIRECTORY = ./DCIM/events
ACTIVE_EVENT =
```

If a phone cannot open the shown URL, check that the phone is on the same Wi-Fi,
that `[Sharing] PORT` is not occupied (change it in `config.ini` and restart),
and that the Local Network permission is granted. If no usable LAN route exists
the app should report sharing as unavailable rather than showing a misleading Pi
hotspot QR. `MODE = hotspot` is the legacy Raspberry Pi behaviour and is not for
macOS.

## Printing (optional, disabled by default)

Printing is off unless `[Print] PRINTER` names a real macOS CUPS queue
(`PRINTER = None` by default). The base install does not include `pycups`;
`bash install.sh --with-print` tries to add it. There is no DS620 PPD/system CUPS
installation step on macOS, and no printer was tested. A failed `pycups` build
leaves the booth usable with printing disabled.

## Troubleshooting

| Symptom | Action |
|---|---|
| `Python 3.12 was not found` | `brew install python@3.12`, or set `PHOTOBOOTH_PYTHON` to a 3.12 interpreter |
| Interpreter architecture mismatch | Install native Homebrew Python for your Mac; do not run an x86 Homebrew Python under Rosetta |
| Existing `.venv` cannot be reused | Move it aside (`mv .venv .venv.bak`) and re-run the installer |
| `pip` fails during install | Fix the reported network/certificate error and re-run; nothing outside `.venv` was changed |
| Camera not found | Check the data cable, camera PC Remote mode, close other camera apps, verify `[Camera] BACKEND`/`MODEL`; see [CAMERA.md](CAMERA.md) |
| Webcam permission blocked | Allow Camera access for Terminal in System Settings; relaunch the app |
| Phone cannot download | Same Wi-Fi, correct `[Sharing] PORT`, Local Network permission, firewall prompt |
| App window but no sharing QR | No usable LAN route; set `[Sharing] BASE_URL` or `MODE = lan` after fixing the network |
| Printing does nothing | It is disabled by default; install `--with-print` and configure `[Print] PRINTER` |
| `objc[...]: Class ... is implemented in both ... Kivy ... cv2` lines on startup | Observed non-fatal warning: OpenCV and Kivy bundle separate SDL2 copies, so the duplicate Cocoa/SDL class names are reported; imports finish and exit 0. The Kivy window launch itself is still unverified. |

## Verification results recorded for this port

Results captured on 2026-10-30 on the verified Mac (macOS 27.0.1, arm64,
Python 3.12.14):

- `bash -n install.sh bootstrap.sh install-macos.sh run-photobooth.command` → OK.
- Mocked-command installer/launcher/bootstrap tests → **29 passed**.
- Safe pytest suite → green; no hardware script is collected
  (`--collect-only` shows only safe modules).
- `pip download --only-binary=:all: gphoto2==2.6.4` → resolved the arm64 macOS
  wheel listed above.
- **Real fresh install**, from the committed tree exported to an isolated
  temporary directory (nothing was written to this checkout):
  - first `bash install.sh` → exit 0 (about 16 s): dispatched to the macOS
    installer, created `.venv` with Python 3.12.14, pip-installed the base webcam
    requirements from PyPI, and `pip check` reported no broken requirements;
  - imports succeeded without launching the window or opening a camera:
    `photoboothapp`, `libs.device_utils`, Kivy, OpenCV, Flask and numpy; the
    optional `libs.gphoto2` imported gracefully with the binding absent;
  - second `bash install.sh` → exit 0 (about 1 s): reused the existing `.venv`,
    and `config.ini` plus an existing photo were byte-identical afterwards;
  - `run-photobooth.command` was exercised as an import only (no Kivy window
    launched).
- Full commands, exit codes and evidence:
  [reviews/install-acceptance.md](reviews/install-acceptance.md).
- Still not run: Kivy window launch, permission prompts, camera/tethering,
  phone sharing, printing, and packaging.
