# Automatic camera-claim recovery — 1.3.8

## Symptom

After the booth quit/restarted or the USB camera re-enumerated, macOS's
`/usr/libexec/ptpcamerad` kept the Sony claimed. libgphoto2 reported
`Could not claim the USB device (-53)` and the app stayed on its camera-error
screen even though `tools/camera_check.py` could list the camera.

## Fix

When an explicitly selected gPhoto2 camera fails with claim/busy diagnostics,
InfiBooth:

1. releases the macOS PTPCamera service (only that service),
2. waits for the USB camera to re-enumerate,
3. rediscovers candidates and retries the configured model for up to 10 seconds,
   repeating the release if the daemon reclaims the device.

It never substitutes a different camera model or the built-in webcam. Enabled by
default for the app (`[Camera] RECLAIM_PTP_DAEMON = True`); can be disabled when
another application must keep the camera. Direct `DeviceUtils` users and tests do
not perform recovery unless they pass `reclaim_ptp_daemon=True`.

## Verification

- Unit tests: claim failure triggers release + retry, recovery is opt-in, stale
  ports and placeholder ports still handled, non-claim failures do not release
  the daemon. Suite: **1262 passed, 89 skipped** before the versioned artifact;
  final suite after build re-run.
- Physical Sony ZV-E10: with no booth app running and `ptpcamerad` holding the
  camera, `DeviceUtils(reclaim_ptp_daemon=True)` logged two releases, re-enumerated
  `usb:000,001`, connected with `camera_ok=True`, and closed cleanly.
- Artifact: InfiBooth 1.3.8 (build id reported with the release artifacts).
