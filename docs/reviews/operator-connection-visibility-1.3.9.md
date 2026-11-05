# Camera connection visibility and clean preview — 1.3.9

## Visible connection state

Normal operator launches now build the camera connection after the first UI frame
(verification/check modes keep their previous synchronous path). During startup
and manual reconnects:

- the Capture status line shows `Sony ZV-E10 (Control) · connecting…` in amber,
- the preview centre shows `Connecting to <model>…`,
- the footer says `Connecting to the selected camera…`,
- when complete it switches to the green Connected line and live preview, or a
  red Unavailable message with a short reason,
- the Camera page shows the same Connecting/Ready/Unavailable state.

The placeholder is no longer forced invisible, so camera absence and connection in
progress are both visible. Reconnect completion refreshes the visible view.

## Blurred preview borders removed

`BLUR_CAMERA` was a decorative fill: when the camera aspect ratio did not match the
preview panel, the extra left/right area was filled with a blurred, stretched copy
of the frame. It is now disabled by default and in the operator config
(`BLUR_CAMERA = False`), so the frame is shown contained on the normal panel
background without blurred side bars. The admin setting can re-enable it.

## Verification

- Launch log shows the async connect completing automatically, including the
  macOS PTP recovery path when needed; no camera-stream errors after connection.
- Native screenshot after launch shows the live preview contained without blurred
  side bars and the status line `Sony ZV-E10 (Control) · connected · gphoto2`.
- Suite: **1262 passed, 89 skipped** before the final packaged rebuild.
- Final artifact: InfiBooth 1.3.9, build **ed46a78**; DMG
  `d6716dd56d301c76c4ed7593213d2961597bdae38cc0c76f16e9422a2f99e697`, ZIP
  `bd547a39ff1d71d3fc3aa3387f5b5957e3ac44376063f11d766a4d63624ceb33`; DMG
  read-only self-test passed. Installed at `/Applications/InfiBooth.app` and
  launched; startup log shows automatic PTP release, camera reconnect and
  `camera connected` with no stream errors after connection. Signing remains
  ad-hoc; no Developer ID/notarization.

The transient Connecting state is brief when the camera is already free; its
rendering is covered by the status/placeholder code and real launch logs.
