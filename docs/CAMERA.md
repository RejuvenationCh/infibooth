# Camera support (macOS InfiBooth, branch `macos-photobooth`)

Implementation status for the camera foundation described in
`docs/contracts/IMPLEMENTATION.md` and the camera-foundation plan. Read the
status matrix at the bottom before claiming camera support: **mock-tested** and
**physically verified on the Sony ZV-E10** are different things.

## Chosen route

- **Binding:** `python-gphoto2` 2.6.4 (bundled libgphoto2 2.5.34) behind the
  compatibility facade in `libs/gphoto2.py`. No `ctypes`, no native pointer
  handling, no import-time device access, owned `bytes` before native files are
  released, UTF-8 paths, idempotent `close()`.
- **One physical camera per booth:** the selected tethered camera supplies
  **both** live preview and still capture. The built-in Mac camera is never
  silently substituted for a disconnected/busy selected camera.
- **Webcam/capture card:** explicit OpenCV selection. On Darwin it opens with
  `cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)`, so indices above 2 are
  honored. Negotiated frame size/FPS are read back from the driver, not assumed.
- **Linux/Pi:** unchanged legacy behaviour when no `[Camera]` options are
  configured (`DeviceUtils(..., camera_settings=None)` or `BACKEND=auto` with no
  explicit model/port/index): Picamera2/OpenCV preview plus gPhoto2 stills
  (hybrid), or a single Picamera2/OpenCV/gPhoto2 camera.

## Sony ZV-E10 PC Remote setup

1. Use a **data-capable** USB cable; connect the camera directly to the Mac (no
   unpowered hub).
2. Camera menu: **Smartphone Connection Off**; **PC Remote On**; **PC Remote
   connection method: USB**.
3. Image Quality / File Format: **JPEG** (or JPEG+RAW only when the camera is set
   to transfer a JPEG as well). RAW-only transfer is not a supported still
   source; the app raises a specific JPEG-setting error instead of saving a
   preview frame.
4. Set exposure and focus on the camera. InfiBooth **follows the camera's current
   exposure** (shutter speed, aperture and ISO) for both preview and capture and does
   not change it. `[DSLR_Liveview]` / `[DSLR_Capture]` exposure values are only applied
   after explicitly setting `[Camera] FOLLOW_CAMERA_EXPOSURE = False`; focus-mode
   overrides are separate. Unsupported/read-only widgets are reported as per-setting
   diagnostics and never block capture.
5. Close other software that can hold the camera (Sony Imaging Edge, Photos,
   `PTPCamera`, web-conferencing apps). Do **not** kill OS processes or change
   privacy settings to work around a busy device.
6. USB Streaming is a separate ~720p UVC webcam mode; it does not provide
   full-resolution tethered stills and cannot run at the same time as PC Remote.

If macOS's Image Capture/PTP service holds the camera (`Could not claim the USB
device`), 1.3.8 automatically releases that service, waits through USB
re-enumeration and retries the configured camera. Disable with
`[Camera] RECLAIM_PTP_DAEMON = False` only if another app must keep the camera.

USB ports are not stable identities on macOS. Leave `[Camera] PORT` blank so the
configured model is matched automatically; `PORT = 0`, `auto`, `none`, `default`
and `null` are treated as automatic. If a saved port disappears after a replug,
restart or PTP reset, 1.3.7 resolves the configured model against the detected
camera(s) and never substitutes a different camera or the built-in webcam.

If the camera is not detected, run `tools/camera_check.py` first (below) and
check macOS Camera permission for the terminal/launcher used to start the booth.

## Selection policy

`libs/camera_settings.py`:

```python
CameraSettings(backend='auto', model=None, port=None, opencv_index=-1)
```

`libs/config.py` reads `[Camera] BACKEND`, `MODEL`, `PORT`, `OPENCV_INDEX` and
passes one `CameraSettings` object through startup, reconnect and
`reset_devices`, so a replugged camera keeps the operator's selection.

| Configured | Behaviour (Darwin) |
|---|---|
| `auto`, no model/port/index | Prefer the one tethered gPhoto2 camera for preview **and** capture. If none is detected (or `python-gphoto2` is not installed) use the default AVFoundation webcam. Multiple tethered cameras require `MODEL`/`PORT`; a present-but-busy/failing tethered camera raises an actionable error and never falls back. |
| `auto` + `MODEL`/`PORT` | Select that camera; failures never fall back to the webcam. A blank `PORT` follows the camera when macOS assigns a new USB port after replug. |
| `gphoto2` (+ optional model/port) | Tethered camera only; no webcam fallback. |
| `opencv` (+ `OPENCV_INDEX`) | Only this video input. `-1` selects the default input; `OPENCV_INDEX >= 0` is passed to AVFoundation as-is (including `> 2`). |
| `picamera2` | Raspberry Pi only; on macOS this reports a clear configuration error. |

`DeviceUtils.get_diagnostic_status()` keeps the legacy keys and adds
`backend`, `model` and `port` for the kiosk/admin UI.

## Capture, originals and errors

- `DeviceUtils.capture(..., preserve_original_path=...)` writes the untouched
  camera output first (gPhoto2: the exact downloaded JPEG bytes; webcam/Pi: the
  raw frame before crop/zoom), then continues with crop/zoom/processing exactly
  as before. A write failure raises a clear error instead of silently dropping
  the original.
- A still must decode as a camera JPEG. Non-JPEG/RAW-only data raises a
  specific "set the camera to JPEG" error; the live preview frame is never saved
  in its place.
- The camera owns exposure. By default no shutter speed, aperture or ISO is written
  before preview/capture, so the value currently set on the camera body is the one used.
  An explicit opt-out (`[Camera] FOLLOW_CAMERA_EXPOSURE = False`) restores the advanced
  per-setting override path; those overrides are capability-checked against the actual
  config tree for Sony/Canon/Nikon. Missing, read-only, unknown-choice or unsupported
  widgets become diagnostics, and settings never block capture.
- A corrupt preview frame is dropped (and logged), not shown or saved.

## Lifecycle

- Preview and capture are serialized by a camera lock; a late capture result
  from a closed/replaced camera is discarded and cannot be written into the next
  session.
- A gPhoto camera reports unhealthy to diagnostics after a bounded number of
  consecutive preview failures (default 5, no extra device probing), which is
  how an unplugged camera is surfaced while idle. A successful preview (or
  capture) clears that state. Idle-preview unplug is therefore detected by the
  health check but is **not** magically rebuilt: recovery happens through the
  app's capture-failure path or a manual device reset, which re-run device
  construction with the same `CameraSettings` (so the selected model/port/
  backend survives). Preview itself is not re-opened in place.
- `Gphoto2Camera.close()` is idempotent and waits for an in-flight native call
  before releasing the handle. Python cannot cancel a blocked C call, so a
  camera stuck inside libgphoto2 raises `CameraReleaseError` (a
  `CameraBackendError` with `.restart_required`) instead of pretending the
  handle was released. That limitation is unchanged: the health check detects
  preview failures, it does not force-cancel a blocked native call.
- `DeviceUtils.close()` is best-effort and never raises. It records `released`
  (True only when every managed camera handle was released) and the sticky
  `restart_required` flag (True when a close failed as restart-required, i.e. a
  native call may still own the camera). App reset/recovery code must check
  `restart_required` and refuse to build a second camera owner; retry the close
  later instead.

## Diagnostics tool

```bash
# List versions and detected cameras/ports; does not release the shutter.
.venv/bin/python tools/camera_check.py --backend gphoto2
.venv/bin/python tools/camera_check.py --backend auto
.venv/bin/python tools/camera_check.py --backend gphoto2 --model "Sony ZV-E10 (Control)"

# Explicitly check one AVFoundation video input (opens it, then releases it).
.venv/bin/python tools/camera_check.py --backend opencv --index 3

# Take exactly one still to a new file; refuses to overwrite; always releases the camera.
.venv/bin/python tools/camera_check.py --backend gphoto2 \
    --capture-output ~/Desktop/photobooth_check/original.jpg
```

Exit codes: `0` ok, `1` dependency/device/capture failure, `2` invalid
configuration, `3` refused to overwrite the capture output. The tool imports the
same adapter and `DeviceUtils` selection policy as the app; with
`--capture-output` it writes the cropped/processed still (the preserved original
is an event-session feature of the app).

## Test evidence

Mocked, no USB/webcam access:

```bash
.venv/bin/python -m pytest test/test_gphoto_adapter.py test/test_camera_settings.py \
    test/test_camera_selection.py test/test_camera_lifecycle.py \
    test/test_camera_check.py test/test_device_utils.py -q
.venv/bin/python -m pytest -q   # safe baseline
```

The adapter tests use a fake `gphoto2` binding (including a native file that
fails if used after release); selection tests fake the camera classes and assert
preview/capture identity, no webcam fallback, ambiguity/busy errors and
AVFoundation opening; lifecycle tests use barriers/events (not sleeps) for
serialization, in-flight close and stale-result rejection.

## Status matrix (honest)

| Item | Status |
|---|---|
| python-gphoto2 adapter (discovery/model/port/preview/still/config/close, owned bytes, UTF-8) | Implemented, mock-tested |
| explicit same-camera selection + no silent webcam fallback + reconnect retention | Implemented, mock-tested |
| AVFoundation explicit index (incl. > 2), negotiated dims/FPS read-back | Implemented, mock-tested |
| Sony/Canon/Nikon capability-safe settings; RAW-only JPEG error | Implemented, mock-tested |
| preview/capture serialization, close safety, stale-result rejection | Implemented, mock-tested |
| `DeviceUtils.released` / `restart_required` accounting + `CameraReleaseError` (no second owner after a failed close) | Implemented, mock-tested |
| gPhoto preview-failure health detection (idle unplug surfaced to diagnostics) | Implemented, mock-tested |
| `tools/camera_check.py` listing/capture/refusal/release | Implemented, mock-tested; gPhoto2 version/candidate discovery smoke-run on this Mac with no camera attached |
| **Sony ZV-E10 PC Remote preview + camera-produced still from the same camera** | **Unverified — no camera attached** |
| Actual preview/still dimensions, exposure/focus setting values on the ZV-E10 | **Unverified — no camera attached** |
| Unplug/replug during preview and during capture on real hardware | **Unverified — no camera attached** |
| Real AVFoundation built-in/UVC capture and Camera permission prompts | **Unverified — no hardware opened in the test environment** |
| Linux/Pi hybrid path, Picamera2, SPI LED, hotspot | Code retained; mock/legacy tests only (no Pi hardware) |

Until the physical checks are performed, describe this as "implemented and
mock-tested; hardware acceptance gate pending", not as verified camera support.

## Physical verification on this Mac (2026-10-30)

Sony ZV-E10 (Control), firmware 2.02, PC Remote, macOS 27 arm64: autodetect, explicit open,
read-only config, live preview (steady-state ~18.6 fps raw 1024x680; app reduced-decode
512x340), one camera JPEG still per shutter (3008x2000, ~1.3 s), originals preserved, twice-safe
close, and a full in-app strip session (3 shots -> 600x1800 render -> session saved -> LAN guest
page/photo/download all HTTP 200, QR shown on review). Two hardware-only defects were found and
fixed: a SIGSEGV from SWIG selection proxies outliving their parent lists (commit `64c29fe`) and
an upside-down preview caused by the legacy 180-degree gPhoto rotation (Sony frames are upright;
rotation now auto-detected per manufacturer). Details, dimensions and remaining checks:
`docs/reviews/hardware-zve10.md`.

macOS claim note: if opening fails with `Could not claim the USB device (-53)`, quit
Image Capture/Photos/Sony Imaging Edge and run `killall PTPCamera ptpcamerad` (sudo if needed),
then reconnect. The booth itself never kills camera processes automatically.
