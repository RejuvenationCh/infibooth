# Separate visible photo folders

User priority: locate finished shoots, save the framed image and camera files in
separate folders. The existing authoritative per-session outputs/originals remain
unchanged. Copies use a visible Pictures/InfiBooth event library and all camera takes.

Export copies original takes before publishing the framed image, then the app marks
completion. Errors keep the active session and its originals retryable. Files are
staged on the destination filesystem and atomically published without replacing
existing files; identical retries are accepted, different existing contents reported.
The default Mac Pictures filesystem supports hard links; unsupported custom external
filesystems return a save error rather than silently omitting the copies.

The operator header has Open photos on Capture, Sessions and Camera. Test/portable
data-root overrides keep default copies isolated. No source files are moved/deleted,
no session schema migration or browser/sharing expansion is included.

Two preexisting completed sessions were copied, six originals total, and source
SHA256 hashes were verified unchanged. Paths/receipt are in outputs/photo-copy-report.json
of the Codex task. They can be used immediately, before restarting the updated app.

RED/GREEN regressions cover separated byte-preserving copies including retakes,
idempotency, preserving an edited existing output, actual app export failure before
completion and retry, frozen-vs-isolated default roots, and the native folder button
without navigating away from an active session. A separate native regression proves
the corrected chooser background stays inside its own bounds after move/resize.

Final test, package, installation and native evidence will be appended after running.

Before packaging: full safe suite 1245 passed/78 skipped (35.54s); native suite91 passed (28.63s), focused exporter/session/save28 passed and folder/chooser/workspace24 passed. Artifact-gated tests wait for1.3.4. Independent read-only Python/input review found no important issues; hard-link filesystem limitation remains explicit.

## Final artifact and installed-copy evidence

Code/build ed99200, InfiBooth1.3.4 arm64; clean build metadata. Build/sign/DMG
scripts passed; local ad-hoc signature verifies, actual Gatekeeper assessment remains
rejected(exit3), DeveloperID/notarization pending. Later source changes are docs only.

- External copied-artifact harness20/20 checks passed. Packaged operator9/9,
  editor22/22, desktop14/14 and headless self-test passed; normal/read-only/mounted
  bundle checks, existing-data copy, lock/shutdown/crash/relaunch and archive hashes
  passed. The new packaged check verified2 framed files and7 camera originals,
  including one retake, byte-for-byte equal to the session files.
- No real library or Pictures file changed during that isolated harness:81 library
  files and8 preexisting visible-copy files compared. Tests use their own export root.
- Packaging tests24/24 passed after the build. Safe full suite1245 passed/78 skipped
  was before the1.3.4 artifact existed; native suite91 passed. Counts overlap.
- Installed /Applications/InfiBooth.app matches the dist executable/build identity;
  prior1.3.3 app retained for rollback. Comparison to the earlier pre-user-operation
  baseline found41/43 files unchanged; active_event.json and guest_tokens.json had
  changed while the user operated/captured/saved in the app. Those legitimate state
  changes were preserved. No original photo/template bytes were changed or restored.
- Final backfill found3 completed real-library sessions, copied3 framed images and
 9 camera originals, and verified source SHA256 hashes unchanged. Copies are in
  Pictures/InfiBooth; outputs/photo-copy-report.json records all exact paths.
- Actual native installed UI: Open photos was visible in the Capture header; real
  mouse click opened Finder at /Users/rejuvenation/Pictures/InfiBooth. Opening its
  Halloween event folder visibly showed Camera originals and Framed photos. App
  remains installed/open; no shutter release was triggered by this verification.

The camera reported unavailable at final startup; this patch does not claim a new
camera-attached capture run. Prior physical Sony evidence remains tied to1.3.2 and
user-operated completed sessions. Physical Finder artwork dropping remains unverified.
A transient quarter-window capture and an existing preview-thread-count assertion
are documented in frame-import-1.3.3.md; no speculative render change was made.
