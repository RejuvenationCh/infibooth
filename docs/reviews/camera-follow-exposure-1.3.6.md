# Camera follows its own exposure — 1.3.6 evidence

## Behaviour

InfiBooth no longer writes shutter speed, aperture or ISO for liveview or still
capture. Both use the exposure currently set on the camera, so Auto/Manual and the
body values remain authoritative. `[DSLR_Liveview]` / `[DSLR_Capture]` exposure
values are applied only when `[Camera] FOLLOW_CAMERA_EXPOSURE = False` is explicitly
set. Existing config files without the option follow the camera. Focus-mode
overrides remain independent. The admin settings include the toggle.

## Unit/source verification

- `Config` with an existing-style config containing `SHUTTERSPEED = 1/125`,
  `APERTURE = 4`, `ISO = 800` and no opt-out returns `FOLLOW_CAMERA_EXPOSURE=True`,
  liveview `{}`, capture `{}`.
- Explicit `FOLLOW_CAMERA_EXPOSURE=False` restores the legacy params.
- Suite: **1254 passed, 89 skipped**.
- Artifact: InfiBooth 1.3.6, build **6e8ddcd**, DMG
  `e4dfe2d6732fda00592ac12d33ed7fa3b48e4546951acbbc9280724cbcba58cc`, ZIP
  `55771dcdde606a1d1cf4c8f50d8526fba5795bc9cb92354ad7bcadab20f1c842`;
  DMG read-only self-test OK; ad-hoc signing (no Developer ID/notarization).

## Physical Sony ZV-E10 verification

Camera: Sony ZV-E10 (Control), PC Remote over USB, M mode. The adapter was exercised
with a real still and the user's existing old-config exposure values still present
but filtered to `{}` by `FOLLOW_CAMERA_EXPOSURE=True`.

- Set/verified test exposure: program `M`, shutter `1/200`, aperture `f/5.6`, ISO `800`.
- Opened `Gphoto2Camera` with `dslr_liveview_params={}` and
  `dslr_capture_params={}`; captured one real JPEG (4,308,541 bytes).
- Exposure after the capture: program `M`, shutter `1/200`, aperture `f/5.6`, ISO `800`
  — unchanged; `setting_diagnostics=[]`.
- Camera settings were then restored to the original `1/125`, `f/4.5`, ISO `800`.
- 1.3.6 was installed at `/Applications/InfiBooth.app`, replacing the running 1.3.5,
  and relaunched against the real data root with the camera connected.

Not claimed: exposure preservation across camera power-cycle/replug, sleep/wake,
Auto-ISO edge behaviour, or human visual brightness QA. The running 1.3.5 was quit
with owner approval before the physical verification and installation.
