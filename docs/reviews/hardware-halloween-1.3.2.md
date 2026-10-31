# Sony / Halloween physical acceptance — 2026-10-31

User authorized camera testing after connecting the Sony. No camera settings or
card files changed; all shutter captures are preserved. Google Drive remains deferred.

## Baseline physical test: packaged 1.3.1 build 01c17bf

- Read-only discovery: Sony ZV-E10 (Control), USB usb:000,001.
- Delivered self-contained app `--camera-check` with isolated data: frozen true,
  preview 512x340, still 3008x2000 (792033 bytes), released true, exit 0.
- Native app keyboard and real mouse controls: automatic sequence 3 photos,
  retake third photo; original three hashes unchanged, selection [0,1,3],
  status completed, real renderer collage 1080x1920.
- Second session: manual mode remained paused after each shot; three deliberate
  triggers, selection [0,1,2], status completed, collage saved.
- Native Sessions view and QR popup opened for the selected completed session.
  Host-side LAN page/photo/download all HTTP 200; download bytes equal collage.
  No phone scan or remote network access is claimed.
- Eight physical shutter releases: camera-check one, auto three plus one retake,
  manual three. No additional shutter release came from opening the editor.
- Original PNG is 1080x1920 RGB, with opaque white photo spaces, SHA256
  `0d3d9601e78469458c12df8d4eac83b946261321bdf777bdb2a4dba42f953b89`.
  Embedded unchanged as a locked background; 3 independent photo layers
  860x486 at (52,271), (166,797), (52,1323). Decorative objects crossing the
  white rectangles are covered by photos; correct foreground overlap requires
  a transparent artwork export. This is an explicitly labelled background test.
- Photos are dark with current camera/lighting conditions. No exposure or
  autofocus/quality settings were changed and no auto-exposure fix is claimed.

## UI defects exposed and fixed for 1.3.2

Clicking Edit frame after saving caused an uncaught TypeError because the bound
method did not accept Kivy's button instance. The same binding defect was
reproduced for Retake and Cancel session. All three now accept event arguments;
shared session protection is preserved.

The countdown intentionally set camera opacity to zero, hiding the live feed.
It now retains the feed under the existing countdown. The controller selects
the upcoming source at countdown start so the photo number matches the shot,
including retakes.

The default 800x600 window let fixed-height controls overlap setup. Workspace
entry expands to at least 1024x700 and sets that native minimum; larger window
sizes remain unchanged. These sizes were the existing verified layout target.

Eight native regressions were observed failing first (three button handlers,
including idle/active Edit frame; countdown preview, upcoming number and
minimum window, plus Retina re-entry). They passed after the scoped fixes. Independent narrow
review found no actionable issues; 70 focused tests passed, 7 artifact-gated skipped.

A first 1.3.2 native run exposed a Retina sizing error in the minimum-size fix:
Kivy reads drawable pixels through width/height but accepts native points through
the size setter. The policy now reads system_size (native points), preserving
larger windows across re-entry. A density2 regression was observed RED (1280
points grew to 5120 after two entries) before the fix. The intermediate build
f1072ad is superseded; only the corrected build is delivered.

## Camera repeat with UI fixes (build 0d422f8)

Real mouse input passed: normal startup 1024x700 native points, Edit frame opens
without crashing, editor return does not grow the Retina window; auto sequence
three shots, select second thumbnail, Retake button, selection [0,3,2], save;
manual three separately triggered shots and save. All original hashes unchanged.
Live preview remains visible during countdown, including Photo3 while count is 2/3.
Cancel button opens confirmation and returns to idle. One shot settled while the
confirmation was visible; the abandoned session preserves it and has no collage.
Camera Retry connection released/reopened the same Sony; logs reported reconnected
and Capture showed live Sony preview afterward. The Camera page retry banner
remains until leaving/reopening that page (minor status refresh limitation).
Total shutter count at this point: 16, all downloaded originals preserved.

Real editor entry then exposed an inherited displacement: the fitted preview drew
over the left pane. EditorCanvas had no anchor in its FloatLayout wrapper and
used local graphics coordinates without translation. The scoped fix anchors it,
uses RelativeLayout and a dedicated overlay Canvas so redraw does not delete
RelativeLayout's matrix restoration. Scripted local-to-window conversions now
explicitly include the canvas transform. Four offset-pane/real-touch regressions
were observed RED then GREEN. Independent review and root native suite passed
79 tests; final packaged visual/pointer verification is below once performed.

## Final 1.3.2 artifact evidence

Final code/build: `94efe1f`, version 1.3.2, arm64, clean build metadata. Subsequent
source commits are documentation-only acceptance records.

- Fresh root full suite: **1241 passed, 59 skipped** (21.32s).
- Fresh root native widget suite: **79 passed** (22.60s), including four new
  canvas coordinate cases and eight new operator/Retina cases. These runs overlap.
- All build/sign/DMG scripts exited 0. External copied app passed operator 9/9,
  editor 22/22, desktop 14/14, frozen self-test; read-only bundle operator 9/9.
- External-artifact harness **18 checks passed**, including existing-library copy,
  actual running/shutdown/crash lock/relaunch checks and read-only mounted-DMG
  self-test. Both archive hashes verified. Expected mutable PID text in the
  persistent `.infibooth.lock` is excluded from user-data snapshots; the first
  harness attempt included it and falsely flagged that sole expected change.
  No photo/config/event file was excluded to make a failure disappear.
- Installed `/Applications/InfiBooth.app`; its signature/build identity verified
  against dist. Normal LaunchServices launch opened the real library. Added one
  self-contained Halloween template and a separate Halloween event, activated it,
  printing/filters disabled, automatic 3-photo sequence selected. Prior event kept.
- Installed native editor: opened the saved Halloween layout, visible centred
  preview, photo2 selection, X166→180 +Apply Geometry, Undo→166, Save and Back.
  Saved slot geometry is exact and embedded original PNG hash unchanged.
  CUA drag attempts selected the correct slot but did not produce a confirmed
  movement. Synthetic parent-dispatched gesture regressions pass, while a human
  mouse/trackpad drag check remains open. Numeric editing is verified.
- First final installed camera-check attempt exited 1 because the Sony had
  disappeared from the macOS USB tree, independently confirmed by discovery and
  ioreg. Explicit missing-Sony behavior worked, with no webcam substitution.
  User reconnected it; the installed app's Retry Connection restored real Sony
  preview. No settings or privacy/security changes were used to recover it.
- **Exact installed build 94efe1f** then completed an actual automatic session:
  `49803b76c3ca44989b3f04809f48b65f`, 3 camera originals 3008x2000, selection
  [0,1,2], completed manifest and final 1080x1920 collage using this frame.
  Host-side page/photo/download HTTP 200; downloaded bytes equal saved collage.
  This final check used the new Halloween event in the real library, isolated in
  its own new session, and is labelled a test. All previous originals/templates/
  config stayed hash-unchanged; only the active-event pointer changed among
  preexisting files. App left open on Capture with Sony connected.
- Total physical stills in this task: **19**, including the deliberately cancelled
  session's 1 settled shot; originals preserved. No camera-card deletion or camera
  exposure/quality/autofocus changes. Current scene photos are dark; lighting and
  camera exposure need operator adjustment before an event.
- Local ad-hoc signature integrity passes; actual Gatekeeper assessment 3/rejected.
  Developer ID/notarization, clean second Mac, phone QR scanning, physical pull
  during a shutter operation, human drag acceptance and soak/thermal remain open.

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| `InfiBooth-1.3.2-arm64.dmg` | 108,482,051 | `69c8d37c231265d049fa4f11759011a4fb797d622333969179fe1532ea3da3e3` |
| `InfiBooth-1.3.2-arm64.zip` | 97,740,247 | `d5ed318ec3114d561e34139556dee0c7de335b25f2d69a62577a2745d9599663` |

Reports delivered beside archives: `acceptance.json`, `START-HERE.md`; physical
installation evidence and test JPEG in `Sony-Halloween-Test/`. Original art and
prior user data preserved. Google Drive remains deferred. No merge/push/publish.

