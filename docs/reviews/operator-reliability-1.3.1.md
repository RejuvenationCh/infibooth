# InfiBooth 1.3.1 — operator reliability acceptance

Fixes the six integration defects audited at source70f7838: common controller-based
navigation/quit protection; automatic resume; offline final-shot completion;
selected-session QR sharing; event frame availability; nonblocking durable save.
Independent review also caught pending frame/layer names and page fields on quit,
and native typing-repeat handling; dedicated real-widget regressions cover them.

## Source verification before packaging

- The original six defects were independently reproduced at baseline.
- Controller red/green regressions cover final-shot disconnect callback ordering,
  timeout settlement, async save responsiveness, failed-save retry, stale callbacks
  and original hashes. Worker success applies UI/lifecycle state on the Kivy clock.
- Native root regressions reproduce navigation via Sessions/Camera, detached-view
  quit, guarded cancellation, auto resume, filtered frame indices/event changes,
  focus/typing and pending-editor metadata.
- Sharing regressions use real temporary session/token stores, actual QR texture
  generation, distinct selected A/B URLs and invalid/expired/revoked/wrong-owner
  tokens. No network messages or Google Drive calls.
- Expanded `--operator-check DIR` uses the actual app root, real stores/renderer
  and a synthetic camera: auto failure/resume, navigation/quit guards, disconnect
  before consuming final shot, retake [0,3,2] with old originals unchanged,
  barrier-blocked saving with a live UI clock, offline failure/retry, manual mode
  and cancellation. Source run exited0 with all9 steps.

Packaged screenshot inspection also exposed an inherited upside-down preview.
The Kivy camera texture now flips its vertical coordinates once per allocation;
a native red/green regression checks new, reused and resized preview textures.
Saved original/collage bytes are unaffected.

## Packaging and final evidence

Final code/build commit: `01c17bf31c2fa22aeb04da2295ca499ddf084aa1`
(`git_dirty=false`), version 1.3.1, arm64. Subsequent source changes recording this
report are documentation only; the embedded build identity remains `01c17bf`.

Freshly observed on 2026-10-31:

- Full safe suite: **1241 passed, 47 skipped** (37.01s). Skipped opt-in/hardware
  tests are not treated as evidence of their behavior.
- Explicit native-widget run: **67 passed** (23.47s), covering camera texture,
  guest lifecycle, workspace guards, frame editor, session views/sharing and
  asynchronous saving. This separate run overlaps the full suite.
- Packaging test file after the final build: **24 passed** (8.97s).
- `build_app.sh`, `sign_app.sh`, `build_dmg.sh` all exited 0. The final copied app
  outside the checkout passed `--operator-check` **9/9**, `--editor-check`
  **22/22**, `--desktop-check` **14/14**, and `--self-test` (`frozen:true, ok:true`).
- The same copied app passed the 9-step operator lifecycle with its bundle made
  read-only. Synthetic capture includes responsive blocked-save/retry and
  originals-preserving retake; it does not establish physical Sony operation.
- A copy of the existing library launched normally with all **17** preexisting
  files hash-unchanged. The actual Application Support library also remained
  hash-unchanged across acceptance (17 files). Camera/port fixture changes were
  made only to the copied/temporary roots before their baselines were taken.
- Actual second processes were refused (exit 2) while running and during normal
  shutdown. Persistent lock survived normal exit/SIGKILL and both relaunches
  exited 0; the OS lock, not stale PID text, controls ownership.
- DMG mounted read-only with app, Applications symlink and Read Me present;
  mounted `--self-test` passed. Both archive SHA-256 values verified.
- Native packaged screenshots at logical 1280x800 and 1024x700 were inspected:
  preview text is upright and capture controls remain visible. Synthetic camera
  screenshots are not physical camera or human mouse/trackpad acceptance.
- `codesign --verify --deep --strict` passed for dist and delivered app copies.
  Signature is **ad-hoc**, with no Developer ID/notarization; actual Gatekeeper
  assessment returned **3, rejected**. No security/quarantine/privacy changes.
- Read-only Sony detection reported **none detected**. No physical shutter test
  was performed for this build.

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| `InfiBooth-1.3.1-arm64.dmg` | 108,483,125 | `0b13810994a1303eaa805cda002df9e70354b51970ad75b2d89ee727206f63bd` |
| `InfiBooth-1.3.1-arm64.zip` | 97,739,901 | `518d4c30f4da954522ef98c7c6413de33f1461acb1d3a5534e37031bb3ac0a99` |

Machine-readable external-artifact evidence is delivered as `acceptance.json`
(18 checks passed) beside the artifacts, screenshots and `START-HERE.md`. The
reproducible in-app acceptance flags are bundled; raw temporary logs are removed.
Original upstream checkout is still `43e696c`; branch/worktree preserved.
No merge, push, external publication or Google Drive action was performed.

## Limits

Physical Sony capture, real unplug/replug, TCC/Finder permission denial, human mouse
click-through, sleep/wake/thermal, clean second Mac and Intel compatibility are
separate checks and are not established by synthetic tests. Developer ID signing
and notarization remain pending unless configured credentials are actually used.
