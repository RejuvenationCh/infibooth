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

## Distribution-milestone re-verification (2026-10-30 21:05–21:15, USB `usb:001,001`)

The user reconnected the camera for the distribution milestone. Same worktree/HEAD
`49b5771`, same `config.ini` (`BACKEND=gphoto2`, `MODEL=Sony ZV-E10 (Control)`, blank
`PORT`). USB port changed vs the earlier session (`usb:003,001` -> `usb:001,001`) and the
blank `PORT` + model matching still selected the camera. Commands/outputs:

```
$ .venv/bin/python tools/camera_check.py --backend gphoto2
python-gphoto2: available / libgphoto2: 2.5.34
camera: Sony ZV-E10 (Control) at usb:001,001          (exit 0, no shutter)

$ .venv/bin/python tools/camera_check.py --backend gphoto2       --model "Sony ZV-E10 (Control)" --capture-output "$(mktemp -d)/still.jpg"
captured: /tmp/zve10-verify.16FgEu/still.jpg (1037430 bytes)
selected backend: gphoto2 / model: Sony ZV-E10 (Control) / port: usb:001,001   (exit 0)

$ (same command again on the existing path)          -> exit 3, file unchanged, no shutter
```

Physical evidence from this run:

- USB: `ioreg` reports Sony `ZV-E10`, `idVendor` 1356 (0x054C), `idProduct` 3479 (0x0D97),
  USB serial `D036806FBEB7`, USB 2.0 (480 Mbit/s). PTP summary: `ZV-E10`, Version 2.02,
  serial `00000000000000003285284007323319`, Sony PTP Extensions.
- Raw liveview: 3 consecutive preview JPEGs 63,407 / 63,299 / 63,286 bytes, decoded
  1024x680, `close()` ok (no shutter).
- Still: one shutter release via `tools/camera_check.py`; temp file 1,037,430 bytes,
  baseline JPEG `3008x2000`, SOI/EOI valid, decoded `(2000, 3008, 3) uint8`. Camera
  `imagesize` is `Small` (Large/Medium/Small setting), hence ~6 MP; camera setting not
  changed. This PC-Remote transfer carried 0 EXIF keys (earlier session's still reported
  Make/Model; not re-investigated). One shot was recorded on the camera card by PC Remote
  and not deleted.
- Selection + release through the app stack: explicit config settings and
  `CameraSettings(backend='auto')` both produced `backend=gphoto2`,
  `model=Sony ZV-E10 (Control)`, `port=usb:001,001`, `camera_ok=True`; `close()` ->
  `released=True restart_required=False`; a subsequent reopen succeeded.
- Busy/open-elsewhere (safe, no kill): holder process opened the camera for 8 s; a second
  `DeviceUtils` attempt failed with `CameraBackendError`: "Could not claim the USB device
  (-53). Close other applications using the camera (Sony Imaging Edge, Photos, PTPCamera),
  check the USB cable, then retry. A busy or disconnected selected camera is never replaced
  by the built-in webcam." Holder closed cleanly and a reopen then succeeded.

Tool UX bug found (not a camera-backend bug, no edit made): camera_check errors printed via
`print(..., file=sys.stderr)` are invisible on a CLI because importing the camera stack lets
Kivy replace `sys.stderr` with `kivy.logger.ProcessingStream`; the overwrite refusal still
returns exit 3 and leaves the file untouched, but the `error:` text is swallowed. Reported
to Lead with a one-line fix proposal (`sys.__stderr__`).

Remaining gaps after this run: packaged `dist/InfiBooth.app` detection/release with an
isolated `PHOTOBOOTH_DATA_ROOT` (scheduled with Lead); packaged-app busy message; physical
unplug/replug during preview/capture (requires user coordination, not attempted); phone LAN
QR scan; AVFoundation webcam/UVC + TCC permission; USB export/printer/Intel; soak/thermal.
No product code changed during this re-verification.

## Packaged app physical camera-check (2026-10-30 21:42–21:44, GO phase)

App copy: `/tmp/infibooth-1.2.0/InfiBooth.app` (Lead-provided canonical test copy,
binary SHA-256 `3aeb3afc86f7ede8d644ec01a6be9c1da65eb1b2ea2659007ff5cbb832e8b865`,
identical to `dist/InfiBooth.app`; frozen/infrastructure `data_root` reported by the app).
Invocation used isolated writable roots and the Lead's `--camera-check <output_dir>` mode.

### Run A — Lead's prescribed invocation (bundled blank-PORT seed)

`PHOTOBOOTH_DATA_ROOT=$(mktemp -d) .../InfiBooth --camera-check "$(mktemp -d)"` ->
**exit 1**, `camera-check.json`: `ok=false`, step `camera_unavailable`,
`backend/model/port = null`, `data_root` = the temp dir, `frozen=true`, outputs only temp.
The app log shows the real cause:

```
camera initialization failed: Multiple cameras match MODEL='Sony ZV-E10 (Control)':
usb:000,001, usb:001,001. Set [Camera] PORT to choose one.
```

This is the explicit-selection safety working (no webcam fallback, no arbitrary camera),
but the packaged camera-check report's generic "not available" message hides the
underlying init error. Environment finding: libgphoto2 autodetects the single physical
Sony ZV-E10 twice (one IOKit USB device; both `usb:000,001` and `usb:001,001`), so the
shipped blank-`PORT` + `MODEL` config is ambiguous on this Mac. Both ports were verified
claimable sequentially with the same camera (`ZV-E10`, version 2.02), so this is a port
duplication/alternate-interface issue, not a second camera.

### Run B — same packaged app + temp config `[Camera] PORT=usb:001,001`

Only the isolated temp data-root `config.ini` was edited (no product/bundle change):
`PHOTOBOOTH_DATA_ROOT=<temp> <app> --camera-check <temp>` -> **exit 0**, `ok=true`,
`released=true`:

- `preview`: shape `[340, 512, 3]`, PNG 512x340 at `<temp>/camera-preview.png`
- `capture`: shape `[2000, 3008, 3]`, 746,980-byte JPEG `3008x2000` at `<temp>/camera-still.jpg`
  (valid `file`/`sips` output; camera-produced still)
- `diagnostics`: `camera_ok=true`, `camera_name=Gphoto2Camera`, `backend=gphoto2`,
  `model=Sony ZV-E10 (Control)`, `port=usb:001,001`
- `camera_status.available=true` with backend/model/port; `frozen=true`;
  `data_root` = the temp directory (not `~/Library/Application Support/PhotoBooth`)
- `released=true` written in `finally`; app exited 0; no lingering InfiBooth process;
  camera reopened successfully afterwards (no shutter) and autodetect list unchanged.

### Busy-while-packaged check (one safe check, no kill)

While Run B owned the camera, one short-lived second-opener probe targeted the same
explicit port (no capture, no app interaction): `attempts=1`,
`CameraBackendError: ... Could not claim the USB device (-53). Close other applications
using the camera (Sony Imaging Edge, Photos, PTPCamera), check the USB cable, then retry.
A busy or disconnected selected camera is never replaced by the built-in webcam.`
=> `observed_busy=true`. The app kept ownership and completed Run B normally; the probe
exited on its own.

### Isolation / data safety for both runs

Real `~/Library/Application Support/PhotoBooth` was never modified: file count stayed 17,
directory mtime unchanged (17:47:42), and `find -newer` marker checks found no files
created during either run. All preview/still/report/log outputs were under the two
`/tmp/infibooth-*` temp roots. No unplug/replug, no process killing, no product code edit.
Total shutter count in this whole milestone: phase 1 = 1 still, Run B = 1 still; no card
files deleted.

### Decision needed from Lead

1. Packaged camera pipeline is proven (Run B), but the shipped blank-`PORT` default fails
   safely on this Mac due to the duplicate-port autodetect. Options: (a) document
   "if the Sony is listed twice, set `[Camera] PORT` to the working port"; (b) app-side
   disambiguation/dedupe for identical model entries (needs Lead decision/product edit);
   (c) surface `_camera_init_error` in the packaged camera-check report so operators see
   the real reason instead of the generic unavailable message. No edit made pending Lead.
2. `PORT` is not durable across reconnect (it worked before the camera re-enumerated on a
   new port), so a dedupe/heuristic or clearer guidance is preferable to a hardcoded port.

## Packaged re-run after duplicate-port fix (2026-10-30 21:54, build 54185e9 / 6ddfd8b)

New canonical test copy `/tmp/infibooth-1.2.0/InfiBooth.app` (binary SHA-256
`ec61a6ffdfcb19ba91f881100d75db1dc3f2d13bd2faa19881a4f24b12436e5e`, identical to
`dist/InfiBooth.app`, built from HEAD `54185e9` "resolve duplicate same-model USB port
aliases; surface underlying init error"). Camera free; duplicated USB aliases still
present in autodetect (`usb:000,001`, `usb:001,001`).

Lead's exact blank-`PORT` invocation with isolated roots:

```
PHOTOBOOTH_DATA_ROOT=/tmp/infibooth-data3.MASuXx   /tmp/infibooth-1.2.0/InfiBooth.app/Contents/MacOS/InfiBooth   --camera-check /tmp/infibooth-check3.M9ZYEN
```

Result: **exit 0**, `ok=true`, `released=true`, `frozen=true`,
`data_root=/tmp/infibooth-data3.MASuXx` (temp, not App Support). Log shows the fix:

```
[DeviceUtils] resolved duplicate same-model gPhoto2 candidates by opening
'Sony ZV-E10 (Control)' at 'usb:000,001' (tried usb:000,001, usb:001,001)
[DeviceUtils] switch to gPhoto2 camera model='Sony ZV-E10 (Control)' port='usb:000,001'
```

Report contents:

- preview `[340, 512, 3]` PNG 512x340 (`/tmp/infibooth-check3.M9ZYEN/camera-preview.png`)
- capture `[2000, 3008, 3]`, 791,801-byte JPEG 3008x2000
  (`/tmp/infibooth-check3.M9ZYEN/camera-still.jpg`)
- diagnostics `camera_ok=true`, `camera_name=Gphoto2Camera`, `backend=gphoto2`,
  `model=Sony ZV-E10 (Control)`, `port=usb:000,001`; `camera_status.available=true`
- blank `[Camera] PORT` in the bundled seed: **auto-resolved**, no webcam fallback

Busy-while-owned check (same run, no kill): one short-lived probe targeting the other
alias `usb:001,001` while the packaged app owned the camera -> attempts=1,
`CameraBackendError ... Could not claim the USB device (-53). Close other applications
using the camera ... never replaced by the built-in webcam` -> `observed_busy=true`; the
app finished normally.

Release/isolation: app exited 0, no lingering `InfiBooth` process, camera reopened
afterwards without a shutter (version 2.02) and autodetect list unchanged. Real
`~/Library/Application Support/PhotoBooth` untouched (17 files, mtime still 17:47:42, no
files newer than the pre-run marker). All outputs/logs under temp roots. No unplug/replug,
no process killed, no card deletions. One shutter in this run (total milestone now 3).

The SDL2 duplicate-class warnings from Kivy's and OpenCV's bundled SDL2 libraries appeared
on packaged launch as expected (previously assessed cosmetic; the app ran to completion).

Packaged camera acceptance now passes with the shipped blank-PORT default; the earlier
Run A/B ambiguity is resolved by the fix above. Remaining gaps are unchanged (physical
unplug/replug during preview/capture, phone QR, AVFoundation/TCC, printing/USB export/
Intel, soak/thermal) and this evidence does not claim them.
