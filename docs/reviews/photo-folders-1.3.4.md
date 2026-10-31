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
