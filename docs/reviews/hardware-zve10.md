# Physical Sony ZV-E10 verification — 2026-10-30

Environment: Apple Silicon (arm64), macOS 27.0.1, Python 3.12.14 `.venv`, `gphoto2` 2.6.4
(PyPI wheel, bundled libgphoto2 2.5.34), camera **Sony ZV-E10 (Control)** firmware **2.02**,
PC Remote mode, USB `usb:003,001`. Camera configured JPEG; exposure program `M`.
No card files were modified or deleted; test stills were downloaded to `/tmp`.

## Raw binding / adapter results

| Check | Result |
|---|---|
| `python-gphoto2` autodetect | `[('Sony ZV-E10 (Control)', 'usb:003,001')]` |
| Open with explicit model/port (`libs.gphoto2.camera`) | 0.28 s, no error |
| Summary | `Manufacturer: Sony Corporation`, `Model: ZV-E10`, `Version: 2.02`, PTP Sony extensions, "File Download, No File Deletion" |
| Read-only config probe | `/main/status/cameramodel=ZV-E10`, manufacturer Sony, `exposure_program=M`, `iso=400` |
| Preview (raw camera JPEG) | 1024×680, ~63–90 KB, decodes |
| Preview cadence (10 frames) | first frame 1.52 s, steady state **~18.6 fps** (per-frame 13–145 ms) |
| Still capture | 3008×2000 JPEG, 1.2–1.4 MB, 1.3–2.9 s including download |
| Still validity | JPEG SOI marker, decodes, **different bytes from preview**, `max(dim) > 1920` |
| EXIF | `Make=SONY`, `Model=ZV-E10` |
| `close()` twice | safe, idempotent |
| App preview pipeline (`Gphoto2Camera.get_preview`) | 512×340 (reduced decode), upright, `manufacturer_hint=Sony Corporation`, rotation 0° |
| App capture pipeline (`preserve_original_path`) | original 3008×2000 + working copy, `is_healthy()` true |

## Automated test-shutter runs

Three deliberate stills were captured through the binding (one in the first check, two in the
cadence run). The first hardware attempt crashed and produced the fix below; after the fix all
runs completed with exit 0.

## Bugs found by real hardware (fixed)

1. **SIGSEGV opening the camera through the adapter (critical).** The adapter extracted SWIG
   `CameraAbilities`/`GPPortInfo` proxies out of their parent `CameraAbilitiesList`/`PortInfoList`,
   which were then garbage-collected. The proxies pointed into freed native memory and
   `gp_camera_set_abilities()` segfaulted (Python `-X faulthandler`: fatal SIGSEGV). Reproduced in a
   minimal script; keeping the parent lists alive through init/close fixes it. Regression test models
   the native ownership with weakrefs (RED without fix, GREEN with fix). Commit `64c29fe`.
2. **Upside-down Sony preview.** The historical `Gphoto2Camera` preview loop rotated every frame by
   180° (DSLR assumption). Physical ZV-E10 preview frames are upright; verified by the app pipeline
   frame. Rotation is now auto-detected from the camera manufacturer: Sony 0°, other/unknown keeps
   the legacy 180°. Commit `64c29fe`.
3. **Disk guard blocked the booth on this Mac.** `DISK_MAX_USED_PERCENT=90` refused sessions at
   95.8% used despite 38.6 GB free; relaxed to 99.0% (the 2 GB free-space floor still applies).

## Live in-app session (operator driven)

Through `run-photobooth.command` with the Sony attached:

- Startup selected `gPhoto2 camera model='Sony ZV-E10 (Control)' port='usb:003,001'` (no webcam fallback).
- First-run event auto-created; strip layout selected; 3 countdown shots captured in **1.56–1.57 s**
  each; originals preserved (`originals/00..02.jpg`, 3008×2000, 1.43 MB, registered in
  `session.json` captures with `working/00..02.jpg`).
- Real layout render: strip output **600×1800**, print version generated; session completed
  (`status=completed`, `device.backend=gphoto2`, `model=Sony ZV-E10 (Control)`).
- Legacy `DCIM/save/20261030_165737/` contains the 3 captures + `collage.jpg` (existing gallery/USB behavior).
- Guest link generated: `http://192.168.40.19:5000/s/<token>`. From the Mac:
  - `GET /s/<token>` → **200** (rendered page with download/email/WhatsApp actions)
  - `GET /s/<token>/photo` → **200** `image/jpeg` 256,041 bytes (the rendered strip)
  - `GET /s/<token>/download` → **200** attachment
  - QR popup generated in **1.23 s** on the review screen; operator share → done → success → start worked.
- Operator endpoints from the same run: `/admin/login` (302 → session), `/admin/events` 200,
  `/api/events` 200 with the active event, `/api/delivery/jobs` 200, `/stats` 200;
  legacy `/gallery` is admin-gated (302). Guest email POST returned `{"state":"not_configured"}`
  (SMTP not configured, as labelled); guest WhatsApp handoff redirected (LAN link, local-network mode).

## Not yet verified on hardware (remaining acceptance items)

- Phone on the same Wi-Fi actually scanning the booth QR / opening the LAN URL (host-side fetch works).
- Unplug/replug during preview and during capture (health detection + recovery paths are unit-tested).
- Repeated-session soak (one full live session plus scripted captures so far).
- AVFoundation webcam/UVC capture path and macOS Camera permission.
- Sony USB Streaming (UVC) mode — intentionally separate, never used for stills.
- Optional CUPS printing, USB export to a real stick, Intel Mac, packaged `.app`.
- Long preview stability (thermal/USB), sleep/wake, Local Network permission prompts on a fresh launch.
