# InfiBooth 1.3.0 operator workspace — implementation evidence

Implements the approved operator UX from
`infibooth-deepseek-handoff/` (APPROVED-SCOPE, UX-DESIGN, IMPLEMENTATION-PLAN,
ACCEPTANCE) in the existing Python/Kivy app. No browser/webview, no simulated
production controls, no framework rewrite.

## Delivered

- **Default native operator shell** (`libs/operator_workspace.py`): Capture / Frames /
  Events / Sessions / Camera navigation; opens as the normal app root even when the
  camera is unavailable. Capture workspace has real event/frame/mode selectors, selected
  camera status + setup path, live preview, per-source thumbnails, selected-shot review,
  retake, renderer frame proof, primary action, cancellation with confirmation, and no
  operator inactivity reset.
- **Session/capture domain** (`33f81c1`): backward-compatible session manifest adds
  per-capture source/take and a logical source→capture `source_selection`; frozen v3
  `layout.json` per session embeds legacy relative artwork (no absolute paths); old
  manifests unchanged. `OperatorCaptureController` supports automatic (default) and
  manual modes with the existing first/subsequent countdowns, selected-source retakes
  that preserve every original and retain the old selection on failure, duplicate/phase
  guards, stale-session/generation rejection, camera-disconnect handling, and retryable
  finish that clears only after a durable completed session.
- **Retryable completion** (app adapter in `photoboothapp.py`): renders the frozen layout
  from the current selections through the real `TemplateCollage`, commits the output
  atomically, registers the output and completes the session; failure keeps the session
  and captures, offers Retry save, and works with the camera disconnected. Duplicate
  finish/save is rejected by controller phase. Staging sidecars are cleaned.
- **Three-pane frame editor** (`00d61fe` + Lead readability adjustments): one toolbar
  row, left named layer list, centre real-renderer canvas, right contextual inspector;
  all existing v3/legacy photo/image/text, crop, rotation, lock/visibility, reorder,
  multi-select, page presets/custom, zoom/pan, snapping, undo/redo, save-copy,
  duplicate/recovery and embedded-artwork features preserved. Save/Save-copy/Save & use
  flush and validate pending inspector values (including Cmd+S while typing). Save & use
  names the target event and reconciles an open event draft without losing unrelated
  fields; a later draft save cannot revert the assignment. Back returns to the operator
  workspace with the existing dirty confirmation.
- **Sessions/Camera views** (`61ae7de`): real read-only session history (event filter,
  honest stored statuses, legacy records, corrupt entries isolated, safe Open in Finder,
  sharing availability honest) and camera page with readiness/retry/Advanced settings
  reusing the existing selected-device policy; no webcam substitution.
- **Focus/close/navigation**: workspace owns focus-aware Space/R/Escape; legacy kiosk
  global ESC/Space no longer hijacks operator/editor screens; app-wide close guard
  prevents closing with unsaved editor changes or an unfinished capture, with
  confirmation/status; persistent OS flock and shutdown ownership preserved; optional
  web-server failure remains non-blocking.
- **Operator capture-mode preference** persisted in `[Operator] CAPTURE_MODE` (default
  automatic) without changing old configs.

## Verification (run at implementation HEAD)

- Full safe suite: **1200 passed, 37 skipped**.
- Opt-in real-widget lifecycle: **3 passed**; opt-in three-pane editor: **7 passed**;
  opt-in operator Sessions/Camera widgets: **12 passed**.
- `--operator-check` (real Kivy workspace + real `OperatorCaptureController` + real
  session/manifest/renderer; **synthetic fake camera**, isolated temp data): exit 0:
  - automatic session: 3 unique captures for a 3-photo/3-placement layered frame;
  - retake source 1: 4 originals on disk, all previous originals byte-identical,
    selection `[0,3,2]`;
  - injected render/save failure: same active session retained, then Retry save succeeds
    **with the camera disconnected**, one completed output `600×1800`, session status
    `completed`;
  - manual mode: exactly one capture per command, 3 captures, completed output;
  - fresh third session starts and cancels through the real modal back to idle.
  All primary/retake/finish/retry/cancel actions were driven through the real widget
  handlers.
- `--operator-screenshot` generated native screenshots at logical **1280×800** and
  **1024×700** (`docs/screenshots/operator-capture-*.png`). These use the synthetic
  fake camera and are explicitly not physical-camera evidence.
- `--editor-check` and `--desktop-check` pass on the integrated source tree (existing
  editor/event acceptance retained).
- Physical Sony: **not rerun for this milestone artifact** — `tools/camera_check.py`
  reports no camera detected at implementation time. Earlier physical evidence belongs
  to previous builds and does not verify this new orchestration/UX.

## Final packaged artifact (InfiBooth 1.3.0, build `45cc40b`)

- App: `dist/InfiBooth.app` (220 MB, arm64, version 1.3.0, build `45cc40b`,
  commit `45cc40b02e3713ac645096095fcb3015f628539e`, dirty=false).
- DMG: `dist/InfiBooth-1.3.0-arm64.dmg` — 107,436,752 bytes, SHA-256
  `ac88990490a624df8c92e844703c3df5fac7015f448bd13af6f112bc7186db1e`.
- ZIP: `dist/InfiBooth-1.3.0-arm64.zip` — 97,729,967 bytes, SHA-256
  `dd36f0ffa9c15fcfc47e99d92fff11f7c77a0b776572fbbaf04623f9d8ac3f1e`.
- Checksums independently verified with `shasum -a 256 -c`; plist InfiBooth/1.3.0/
  `InfiBoothBuildID=45cc40b`; icon present; bundle id and data root unchanged.
- Signing: ad-hoc local only (only `MacToys Self Signed` exists). `codesign --verify
  --deep --strict` PASS, `Signature=adhoc`, TeamIdentifier unset; actual `spctl --assess
  --type execute` exit 3 "rejected" (recorded, not bypassed). Developer ID/notarization
  remain external pending.
- DMG mounted `-nobrowse -readonly` independently: app + `Applications → /Applications`
  + Read Me, write rejected, mounted `--self-test` exit 0 (`frozen:true`, `ok:true`).
- Packaged acceptance from a copy outside the checkout with isolated temp data:
  - `--operator-check`: exit 0, all 7 steps (auto 3-capture session, retake preserving
    originals/selection [0,3,2], injected save failure + offline Retry save to completed
    600×1800 output, manual 3-capture session, fresh session cancel to idle).
  - `--operator-screenshot`: exit 0, native `operator-capture-1280x800.png` and
    `operator-capture-1024x700.png` (synthetic fake camera, explicitly labelled) copied to
    `docs/screenshots/`.
  - `--editor-check`: exit 0, 22/22; `--desktop-check`: exit 0, 14/14; `--self-test`: exit 0.
  - Read-only bundle (`chmod -R a-w`): `--operator-check` exit 0.
  - Single instance: second launch exit 2 with "already running" while first alive; first
    exit 0; third relaunch exit 0; persistent `.infibooth.lock` remains; SIGKILL relaunch 0.
  - Existing-data copy: upgrade launch exit 0 with zero pre-existing files changed;
    originals/config/templates preserved; `--operator-check` on a fresh existing-data copy
    exit 0 with originals/templates still preserved.
  - Full source suite: **1207 passed, 30 skipped**.
- Physical Sony: **not rerun on this artifact** — `tools/camera_check.py` reports
  `camera: none detected` at acceptance time. Earlier physical evidence belongs to prior
  builds and does not verify this operator UX. No Finder/TCC, unplug/replug, sleep/wake,
  thermal, second-Mac or Intel checks are claimed.
## Remaining limits / not claimed

- No physical Sony operator session, unplug/replug, TCC/Finder permission, sleep/wake,
  thermal, second-Mac or Intel acceptance for this artifact.
- Real Kivy widget checks use synthetic pointer/key events and a fake camera; no human
  trackpad/mouse click-through or Retina visual QA beyond native screenshots.
- `--operator-check` drives the real workspace handlers/controller but uses a synthetic
  camera; it does not prove physical capture latency or hardware behavior.
- Developer ID signing/notarization remain external pending if credentials are absent;
  ad-hoc local signing/Gatekeeper result is recorded with the artifacts.
- Sharing expansion, printing, GIF/video/AI, guest self-service and visual redesign are
  out of scope.
