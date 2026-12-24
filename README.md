# InfiBooth

InfiBooth is a macOS operator photobooth with event-scoped sessions, automatic
or manual sequences, individual retakes, layered frames and separate camera
originals and framed exports. Each session freezes its layout and sharing policy.

[Camera compatibility](docs/CAMERA-COMPATIBILITY.md) · [Production checklist](docs/PRODUCTION-CHECKLIST.md) · [Testing](docs/TESTING.md) · [Architecture](docs/ARCHITECTURE.md)

## Features

- **Multiple Camera Support:** Compatible with Raspberry Pi Camera Module 3, DSLR cameras (via gPhoto2), and USB webcams
- **Camera selection:** One tethered camera or an explicitly selected video input on macOS
- **Direct Printing:** Support for DNP DS620 and other CUPS-compatible printers
- **LED Ring Effects:** Visual feedback with WS2812 LED ring support
- **USB Photo Export:** Automatic photo dump to USB drives
- **Multiple Photo Formats:** Support for different collage layouts
- **Touch Screen Interface:** Optimized for 7" Ingcool touchscreen and above
- **WiFi Sharing:** Share photos via WiFi network (QR code generation)

## Legacy kiosk screens

![Waiting Screen](docs/waiting.jpeg)
![Select Format](docs/select_format.jpeg)
![Capture Screen](docs/capture.jpeg)
![Capture Screen](docs/confirm.jpeg)
![Review Screen](docs/review.jpeg)

## Screen Flow

The photobooth application follows this screen navigation flow:

```
                        ┌─────────────┐
                        │    Start    │◄────────────────┐
                        │   Screen    │                 │
                        └──────┬──────┘                 │
                               │ Touch                  │
                               ▼                        │
                        ┌─────────────┐                 │
                        │   Select    │                 │
                        │   Format    │                 │
                        └──────┬──────┘                 │
                               │ Choose                 │
                               ▼                        │
                        ┌─────────────┐                 │
           ┌───────────►│  Countdown  │                 │
           │            │   Screen    │                 │
           │            └──────┬──────┘                 │
           │ Retake            │ Capture                │
           │                   ▼                        │
           │            ┌─────────────┐                 │
           └────────────┤   Confirm   │                 │
                        │   Capture   │                 │
                        └──────┬──────┘                 │
                               │ Validate               │
                               ▼                        │
                        ┌─────────────┐                 │
                        │ Processing  │                 │
                        │   Screen    │                 │
                        └──────┬──────┘                 │
                               │ Done                   │
                               ▼                        │
                        ┌─────────────┐                 │
                        │   Review    │                 │
                        │   Screen    │                 │
                        └──┬────┬───┬─┘                 │
                           │    │   │                   │
                      Print│    │   │Share              │
                           ▼    │   ▼                   │
                    ┌──────────┐│┌──────────┐           │
                    │  Print   │││ QR Code  │           │
                    │  Popup   │││  Popup   │           │
                    └────┬─────┘│└────┬─────┘           │
                         │Close │Close│                 │
                         └──────┴─────┘                 │
                                │ Home                  │
                                ▼                       │
                         ┌─────────────┐                │
                         │   Success   │────────────────┘
                         └─────────────┘
                                                        │
                                                        │
           ┌─────────────┐                              │
           │    Error    │──────────────────────────────┘
           └─────────────┘

Note: All screens have a "Home" button to return to the Start Screen
```

### Screen Descriptions

- **Start Screen:** Initial screen with "Press to begin" prompt
- **Select Format Screen:** Choose between different photo layouts/formats
- **Countdown Screen:** Live camera preview with countdown timer before capture
- **Confirm Capture Screen:** Review and validate the captured photo
- **Processing Screen:** Collage generation in progress
- **Review Screen:** Final saved-collage screen with available actions: print, share, or go home
- **Print Popup:** Shows print progress and reports print errors while keeping the saved photo available
- **QR Code Popup:** Shows the sharing QR code without leaving the review screen
- **Success Screen:** Final confirmation before returning to start
- **Error Screen:** Displayed when an error occurs during the process
- **Maintenance Screen:** Displayed for operator intervention, such as storage, camera, web server, printer, or USB export issues

## Camera support

On macOS, `auto` discovers tethered cameras. Select `opencv` and a video index
for webcams and capture cards. See [Camera compatibility](docs/CAMERA-COMPATIBILITY.md)
for model selection, capture-only operation and evidence. The following
hardware recommendations describe the legacy Raspberry Pi installation.

## Recommended Hardware Components
| Product                              | Links                                                                                                             |
|--------------------------------------|-------------------------------------------------------------------------------------------------------------------|
| Raspberry Pi 5                       | https://www.raspberrypi.com/products/raspberry-pi-5/                                                              |
| Pi camera module 3                   | https://www.raspberrypi.com/products/camera-module-3/                                                             |
| Led Ring 5V - 12 bits                | https://www.az-delivery.de/en/products/rgb-led-ring-ws2812-mit-12-rgb-leds-5v-fuer-arduino?variant=18912609108064 |
| DNP DS620 printer                    | https://www.dnpphoto.eu/en/product-range/photo-printers/item/120-ds620                                            |
| Canon EOS 2000D (EU) / Rebel T7 (US) | https://global.canon/en/c-museum/product/dslr873.html                                                             |
| Ingcool 7" touchscreen               | http://www.ingcool.com/wiki/7DP-CAPLCD                                                                            |
| Godox Flash MS300V                   | https://store.godox.eu/en/flash-lamps/5732-godox-ms300-v-studio-flash-6952344225646.html                          |
| Godox BDR-W420 Beauty Dish 42cm      | https://store.godox.eu/en/beauty-dish/101-godox-bdr-w420-beauty-dish-420mm-white-bounce-6952344206126.html        |
| Pixel TF-321 Hot Shoe                |                                                                                                                   |

## Installation

For detailed installation instructions, please see [INSTALLATION.md](INSTALLATION.md).

### macOS quick start

From the checkout, run `bash install.sh --with-camera` and launch with
`bash run-photobooth.command`. Use `bash install.sh` for an OpenCV-only setup.
Keep your writable library separate from the source and back it up before an
upgrade. See [macOS setup](docs/MACOS.md) and [Packaging](docs/PACKAGING.md).

## Customization

### Configuration File

You can edit `config.ini` to change various parameters such as:
 - **FULLSCREEN:** Full screen window mode
 - **SHARE:** Enable/disable share buttons using a QRCode
 - **RINGLED:** Enable/disable RingLed functionality (set to `False` if you don't have RingLed hardware)
 - **COUNTDOWN:** Countdown time before photo capture
 - **DCIM_DIRECTORY:** Directory where photos and collages are stored
 - **PRINTER:** Printer's name in CUPS
 - **CALIBRATION:** Calibration matrix for hybrid mode (DSLR + piCamera or DSLR + webcam) from `tools/calibrate_zoom.py`

### Web server

The web server uses the fixed port `5000`. Guests use their session QR link. Keep administrative access on a trusted LAN.

### Template Editor

The legacy kiosk includes a **visual template editor** - a browser-based tool for creating and customizing photo layouts without coding.
The editor is reachable from `<localip>:5000/admin/editor` after admin authentication.
A web instance is also available directly on this page: https://iarchi.github.io/py-photobooth-simple/

- **Visual Canvas:** Interactive canvas with grid snapping for precise positioning
- **Photo Frames:** Add, move, resize, and delete photo placeholders
- **Background/Foreground Layers:** Import decorative backgrounds and overlay frames
- **Multiple Formats:** Support for various print formats (10x15 cm, 5x15 cm strips, custom sizes)
- **Duplication Support:** Automatically duplicate templates horizontally or vertically for strip printing
- **Import/Export:** Save templates as JSON files and import existing templates
- **Live Preview:** Real-time preview with scaling and duplication visualization

![Template Editor](docs/template_editor.png)

## Legacy USB Photo Export

A dedicated background thread monitors for USB drives and automatically exports all photos:

- Insert a FAT32-formatted USB drive
- The application will automatically copy all photos from the `DCIM_DIRECTORY` to the USB drive
- A progress screen is displayed during the copy process
- Safely remove the USB drive when the process completes

**Important:** USB drives must be formatted as FAT32 for compatibility.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is open source and available under the MIT License.

## Support

For detailed installation instructions, troubleshooting, and configuration options, please refer to [INSTALLATION.md](INSTALLATION.md).

## macOS (Apple Silicon)

The macOS port keeps the same application and the same Linux/Raspberry Pi
installation path described above; only the install and launch entry points are
platform-aware. Detailed, honest status (what was executed vs. what still needs a
real camera/phone/printer) is in [docs/MACOS.md](docs/MACOS.md).

```bash
cd /path/to/py-photobooth-simple-macos

# Webcam/OpenCV-only install (works without gphoto2/pycups)
bash install.sh

# Optional: tethered-camera support (gphoto2), optional CUPS printing,
# optional gphoto2 command-line diagnostics
bash install.sh --with-camera
bash install.sh --with-print
bash install.sh --gphoto2-cli
```

`install.sh` detects macOS and runs `install-macos.sh`, which creates/updates a
project-local `.venv` with Homebrew's Python 3.12, verifies the interpreter
architecture, and never modifies `config.ini`, `DCIM/`, system services, or
privacy settings. Re-running it is the supported update path.

Launch the booth from Finder by double-clicking `run-photobooth.command`, or:

```bash
bash run-photobooth.command
```

The launcher works from any working directory, uses `.venv/bin/python
photoboothapp.py`, and never installs packages on launch. Camera selection uses
the `[Camera]` section of `config.ini` (webcam vs. tethered); see
[docs/MACOS.md](docs/MACOS.md) and [docs/CAMERA.md](docs/CAMERA.md) for tethered
setup. Camera and Local Network permission prompts are described there; the
installer does not change them.
