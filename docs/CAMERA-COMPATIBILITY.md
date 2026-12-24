# Camera compatibility

The installed python-gphoto2 2.6.4 wheel reports libgphoto2 2.5.34 with
2,797 entries. The driver flags below describe advertised operations.
USB mode, firmware, settings and the actual transfer determine what works.
The current build has no new physical camera results.

| Target | Bundled driver entry and flags | InfiBooth | Mock evidence | Physical evidence |
| --- | --- | --- | --- | --- |
| Sony A7 II | Sony ILCE-7M2 (Control), 57 | Tether | Alias and replug | Pending |
| Sony A7C | Sony ILCE-7C (Control), 57 | Tether | Alias and replug | Pending |
| Sony ZV-E10 | Sony ZV-E10 (Control), 57 | Tether | Model, preview, JPEG, lifecycle | Earlier build only, [2026-10-30](reviews/hardware-zve10.md) |
| Canon DSLR | Canon EOS 5D Mark IV, 57 | Tether | Model and replug | Pending |
| Canon mirrorless | Canon EOS R6, 57 | Tether | Model and replug | Pending |
| Nikon DSLR | Nikon DSC D850, 57 | Tether | Alias and replug | Pending |
| Nikon Z | Nikon Z6, 57 | Tether | Model and replug | Pending |
| Fujifilm | Fuji Fujifilm X-T3, 25 | Tether | Alias and replug | Pending |
| Panasonic Lumix | Panasonic DC-GH5, 57 | Tether | Model and replug | Pending |
| Olympus | Olympus E-M1, 57 | Tether | Model and replug | Pending |
| OM System | Olympus OM-1, 57 | Tether | Alias and replug | Pending |
| Unknown PTP | Device dependent | Require still capability | Generic model selection | Pending |
| Capture-only | Still flag without preview | Explicit opt-in | No preview worker, JPEG transfer | Pending |
| Preview-only | Fuji Fujifilm X-T30, 8 | Reject as still source | Simulated preview-only | Pending |
| Unsupported | Sony ZV-E10 (MTP mode), 0 | Reject | Simulated missing operations | Pending |
| Webcam or capture card | AVFoundation via OpenCV | Explicit video input | Index, negotiated format, capture | Pending |

Flags 1, 8 and 16 advertise image capture, preview and configuration.
The other bits represent optional driver operations. InfiBooth uses native
capture and file download. A successful full JPEG decode confirms transfer.
The app reports writable exposure, focus and storage widgets and reads battery
and serial information where available. Exposure follows the body by default.
Existing overrides use the supported Canon, Nikon and Sony widget plans.

## Setup

Use a data cable, a charged body, reliable media and JPEG transfer. Close
other camera apps. Run `.venv/bin/python tools/camera_check.py --backend gphoto2`
to list model names and USB ports. This lists candidates without firing the shutter.

- Sony Alpha and ZV use PC Remote over USB. Disable smartphone connections
  and choose JPEG transfer. Check the older A7 II's USB connection menu.
- Canon EOS uses USB remote shooting. Disconnect wireless pairing and close EOS Utility.
- Nikon DSLR and Z bodies use USB tethering or PTP where available. Close NX Tether.
- Fujifilm needs USB tether shooting on supported bodies. Check whether the body offers
  automatic or fixed tethering.
- Panasonic Lumix needs the PC tether mode where offered. Close Lumix Tether.
- Olympus and OM System need a remote-control USB mode where offered. Close OM Capture.
- For a webcam or capture card, choose `BACKEND = opencv` and set `OPENCV_INDEX`.
  This records a video frame at the negotiated resolution.

Set `BACKEND = gphoto2` and use the exact detected `MODEL` for a specific camera.
Blank `PORT` permits replug. With identical models select a port or configure
`SERIAL` from the camera's reported serial number. A serial mismatch blocks use.
If the camera lacks live view, set `CAPTURE_ONLY = True` under `[Camera]` and
compose using the camera screen. The existing preview area can remain empty.
Use `PREVIEW_ROTATION = 0`, 90, 180 or 270 for the preview only.
Leave `RECLAIM_PTP_DAEMON = False` unless the operator approves interruption
of other imports. A failed native release requires a restart.

See [Camera diagnostics](CAMERA.md) and [Production checklist](PRODUCTION-CHECKLIST.md).
