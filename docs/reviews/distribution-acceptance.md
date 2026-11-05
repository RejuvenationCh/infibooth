# Distribution/reliability milestone acceptance — InfiBooth 1.2.0

Baseline audited milestone `49b5771`. Final source HEAD at acceptance:
`778fc2f` (docs); the follow-up lock/shutdown fix is `aa276d3`, and final release
artifacts were built from clean HEAD `c4d5078` (docs-only on top of `aa276d3`, no code
difference). Earlier full-acceptance evidence below refers to build `bbc5f1e`. Worktree
`/Users/rejuvenation/py-photobooth-simple-macos`, branch `macos-photobooth`.

## Audited defects fixed (regressions added)

1. **Missing timer cleanup** — `ConfirmCaptureScreen._stop_home_timeout` and
   `ReviewScreen._stop_home_timeout` restored idempotently (`2e8a683`). Regressions:
   `test/test_screen_timers.py`; the opt-in real-widget
   `test/test_session_lifecycle_kivy.py` (`19120ae`) drives real screens/Clock through
   countdown → captures → confirm keep/retake → processing → review → share/done/retake and
   both inactivity timeouts, asserting the timeout/progress Clock events are really cancelled;
   it fails on the pre-fix tree with the audit's AttributeError.
2. **Edit Layout with no selected/assigned layout** — event screen resolves the target safely
   (`dd3de29`), passes `None` to the app callback, which opens a blank native editor via
   `LayoutEditorScreen.open_blank_for_event`; no list/dict crash.
3. **Pending event timing/branding lost across the layout round-trip** — the native event screen
   now flushes/validates pending form fields into the dirty draft before Edit Layout; invalid
   input blocks navigation, and `on_exit`/`on_entry` reload from the draft so values (e.g.
   countdown 11, branding title) survive. Covered by real-widget tests and packaged
   `--desktop-check`.
4. **Legacy relative artwork provenance** — editor model now sets a validated absolute runtime
   `source_filename` inside `templates_dir` for load/save/duplicate/recovery while persisted
   documents keep only portable relative references (`50ce50d`); native proof now equals the
   booth's TemplateCollage final output from a foreign CWD (12 regression tests).
5. **New default-config blocker found during packaged physical testing** — libgphoto2 exposed the
   single Sony under two USB aliases (`usb:000,001`, `usb:001,001`), so shipped blank-PORT config
   refused. `_select_gphoto2` now tries same-model candidate ports and uses the first that opens,
   while distinct models still require explicit selection and no webcam fallback occurs
   (`54185e9`); underlying init errors are surfaced in status/reports.

## Follow-up audit fixes (4c4f0a7) — persistent lock + shutdown ownership

The independent audit at `4c4f0a7` found two distribution-reliability defects, fixed in
`aa276d3`:

1. **Persistent lock file** — `InstanceLock.release()` no longer unlinks the lock pathname.
   Deleting it allowed A to unlock, B to acquire the old inode, A to unlink, then C to create a
   new file and acquire independently while B still owned the old one. The file now persists;
   ownership is exclusively the OS advisory `flock`, stale PID text is informational, and crash/
   kill releases the kernel lock automatically.
2. **Shutdown ownership** — `PhotoboothApp.on_stop()` no longer releases the instance lock before
   cleanup. It runs each protected cleanup step independently (session, ringled, delivery, web
   server, USB transfer, camera), logs a failing step without skipping the rest, is idempotent,
   and retains ownership until process exit.

Deterministic regressions (new tests fail on baseline `4c4f0a7`, pass on the fix):
`test/test_instance_lock.py` real-flock A/B/C handoff with a hook around the actual unlock (B
acquires before A's release returns, C stays blocked, path persists), persistent/stale-PID
relaunch, killed-subprocess relaunch; `test/test_shutdown.py` actual `on_stop` ordering with fake
camera/session/services, a cleanup-error continuation case, repeated shutdown, and proof that a
contender cannot acquire during any protected cleanup step until process exit. Packaged
verification of the rebuilt artifact is recorded below.

For maintainers: the unlocked `.infibooth.lock` file in the data root is expected and harmless;
do not delete it or use its contents to decide whether the app is running.

## Release artifacts

- `dist/InfiBooth.app` — 220 MB, arm64, InfiBooth 1.2.0, build `c4d5078`.
- `dist/InfiBooth-1.2.0-arm64.dmg` — 107,363,270 bytes, SHA-256
  `011ff494301d514c07f40fb58e1ed828650f64a287df70f3aa43888ed73e53bb`.
- `dist/InfiBooth-1.2.0-arm64.zip` — 97,618,670 bytes, SHA-256
  `7ed9827180e2e9cf9bbf61fbe5c483477f601f450b658912925df9dbcf21c05f`.
- Checksums in `dist/InfiBooth-1.2.0-arm64-SHA256SUMS.txt` / `dist/SHA256SUMS`;
  `shasum -a 256 -c` independently verified.
- `dist/build-metadata.json` (+ versioned copy) and
  `dist/InfiBooth-1.2.0-arm64-signing.txt` record version/build id/git commit and signing state.
- Plist: `CFBundleName/DisplayName/Executable = InfiBooth`, identifier
  `local.photobooth.app`, `CFBundleShortVersionString = CFBundleVersion = 1.2.0`,
  `InfiBoothBuildID = c4d5078`, original `InfiBooth.icns` present. Data root stays
  `~/Library/Application Support/PhotoBooth`; `PHOTOBOOTH_DATA_ROOT` honored.
- DMG: `InfiBooth.app` + `Applications -> /Applications` symlink + Read Me; mounted
  `-nobrowse -readonly` independently, write rejected ("Read-only file system"), detached
  cleanly; packaged `--self-test` from the mounted read-only image exited 0 (`frozen: true`,
  `render_shape [900,300,3]`, `ok: true`).
- Security: no real photos, DCIM/logs, tests/docs, venv or private config in the bundle; no
  checkout dylib links or embedded checkout paths; no Gatekeeper/quarantine/permission changes.

## Follow-up artifact `c4d5078` packaged verification (independently run)

- Artifact checksums independently verified (`shasum -a 256 -c`); plist build id
  `c4d5078`; metadata commit `c4d5078acaf01149fb593dd7eb21d06e6f840819`, dirty=false.
- `codesign --verify --deep --strict` PASS; `Signature=adhoc`; actual
  `spctl --assess --type execute` exit 3 "rejected" (recorded, not bypassed); notarization
  remains pending (no Developer ID/notary profile).
- Packaged second-launch refusal while first app running: exit 2 with "already running".
- Packaged shutdown ownership: first app entered shutdown with
  `PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS=8`; second launch was refused (exit 2) while the first
  process was still alive in shutdown; first then exited 0. The lock file persisted.
- Relaunch after normal exit: exit 0; persistent `.infibooth.lock` still present.
- Crash recovery: first app SIGKILLed while running; persistent lock file remained; immediate
  relaunch exited 0 (kernel released the flock; stale PID text did not block).
- DMG independently mounted `-nobrowse -readonly`; write rejected; packaged `--self-test` from
  the mounted image with fresh data root exited 0 (`frozen: true`, `ok: true`).
- Focused regressions: `test/test_instance_lock.py` + `test/test_shutdown.py` 8 passed (all new
  tests fail on baseline `4c4f0a7`). Full safe suite **1138 passed, 11 skipped**; opt-in
  real-widget lifecycle **3 passed**.
- Real App Support library unchanged (17 files, directory mtime unchanged); all acceptance
  roots were temporary. Physical Sony acceptance was **not rerun for this artifact**; earlier
  physical evidence remains tied to builds `54185e9`/`bbc5f1e` and is not claimed as this build's.

## Previous full acceptance (build `bbc5f1e`)


Source `macos-photobooth`:
- `.venv/bin/python -m pytest` → **1133 passed, 11 skipped**.
- Opt-in `PHOTOBOOTH_KIVY_WIDGET_TESTS=1 pytest test/test_session_lifecycle_kivy.py` → 3 passed.
- Physical Sony source live-session check (`--live-session-check`): 3 captures, full-frame
  originals, layered 600×1800 collage mean |diff| 0.283 vs renderer proof (JPEG), saved session,
  camera released/reopened.

Packaged final artifact, isolated temp `PHOTOBOOTH_DATA_ROOT`:
- `--editor-check` → exit 0, **22/22** steps (layered editor, preview==final, v3 save/reopen,
  legacy backup, recovery draft, asset portability, empty-draft guards).
- `--desktop-check` → exit 0, **15/15** steps (event create/configure/activate, timing snapshot,
  no-layout Edit Layout + pending settings preserved, camera setup path, camera-absent vs
  physical preflight, session-edit block, end-to-end event→layout→activation→render match).
- `--live-session-check` with the physical Sony → exit 0: camera gphoto2/Sony (blank PORT
  auto-resolved), frozen event snapshot, 3 captures [2000,3008,3], 3 full-frame originals,
  layered 600×1800 output, session completed/saved, camera released and reopened.
- `--recovery-check-write` then a fresh-process `--recovery-check-read` on the same data root →
  exit 0 both; interrupted draft restored/validated (2 layers) via the real editor model.
- Single instance: first app running (auto-quit 14 s), second launch same data root exited **2**
  with "already running" while first stayed alive; first exited 0; third launch exited 0.
  The lock file is intentionally persistent after shutdown (ownership is the OS `flock`, not
  file existence or PID text).
- Read-only bundle (`chmod -R a-w` copy): editor-check 22/22 and desktop-check 15/15 exit 0;
  bundle stayed unwritable (proof: write attempt denied).
- Existing-data copy (real App Support copy + existing DCIM/templates/config): normal upgrade
  launch exit 0 with **zero pre-existing files changed**, originals/config/templates preserved;
  a recovery draft survived a subsequent launch; `--desktop-check` on that copy exit 0, 15/15,
  originals/templates still unchanged.
- Finder/LaunchServices launch: `open -n` on the app with isolated `PHOTOBOOTH_DATA_ROOT`/
  auto-quit (via `launchctl setenv`, unset afterwards) exited 0, used the isolated data root,
  reached the start screen and quit cleanly; real App Support data unchanged.
- Optional sharing failure: occupied configured web port → app exit 0, logged
  "Web server failed to start … local photos and authoring continue", reached start screen
  (no error takeover, no web error screen).
- Physical camera: previous packaged blank-PORT `--camera-check` on build `54185e9` passed
  (preview 512×340, still 3008×2000, backend gphoto2/model Sony, released; busy-while-owned probe
  returned actionable -53 without webcam fallback, isolation verified against real App Support).
  Build `bbc5f1e` then passed the full live-session check above. No real DCIM writes were
  made by verification; all test data and stills stayed under `/tmp`.

## Signing / Gatekeeper

- No Developer ID Application identity is installed (only `MacToys Self Signed`), and no
  notarytool keychain profile is configured. The app and DMG are **ad-hoc signed locally**:
  `codesign --verify --deep --strict` PASS; `codesign -dv` shows `Signature=adhoc`,
  `TeamIdentifier=not set`; `spctl --assess --type execute` exits 3 rejected (recorded, not
  bypassed). **Developer ID signing and notarization remain external pending steps.** No
  Gatekeeper, quarantine, sudo or privacy-setting changes were made; nothing was published.

## Remaining limits (not claimed)

- Physical unplug/replug during preview/capture and sleep/wake/thermal soak not performed.
- AVFoundation/webcam TCC permission-denial path not exercised (selected backend is the Sony);
  Finder/LaunchServices launch was exercised, physical pointer/mouse clicking was not.
- Phone LAN/QR sharing, printing, USB export and Intel Macs remain untested/outside this scope.
- Live-session acceptance was driven through the app's real session/capture/collage APIs in a
  packaged acceptance mode, not by a human clicking through the kiosk; synthetic editor/event
  pointer checks are as documented in the prior milestone evidence.
- Camera image-quality assessment, external distribution, notarization and code-signing trust on
  other Macs are not claimed.
