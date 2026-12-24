# Cleanup and audit baseline — 2026-12-24

- Source: `37202816af2b0d9c1339643d75afb55bf7c8bcf2` (working tree, not installed binary).
- All 37 modified tracked files from the original checkout and four selected new
  source/instruction/test files were copied. No source behavior was refactored.
- Removed 13 tracked Photoshop PSD source files from the current tree (335.1 MiB);
  retained in the earlier Git history and original checkout. No history rewrite.
- Kept required runtime templates, exported artwork, fonts, docs/contracts,
  historical evidence and installer assets. Excluded actual session photos,
  virtual environment, compiled app/distribution, generated graph and logs.
- Cleared default admin password and private integration target fields from the
  bundled default config; a potentially live-looking FrameDays share-link token
  in a new test file was replaced with an explicitly synthetic fixture. The
  original user's existing config/source remained untouched.
  For fresh deployments configure a strong admin password locally if needed;
  do not commit live URLs, credentials or bearer/share tokens.
- Re-ran **503 selected headless tests**, 503 passed against the clean snapshot in
  4.69 seconds using disposable data root and copied sanitized default config.
  GUI SDL2, full-suite and physical Sony testing are not certified by this run.
- Graphify code graph regenerated (5938 nodes, 13132 edges). HTML graph skipped
  by node limit; local JSON/report generated, not included in commit.
- Remediation plan: [2026-12-24-reliability-hardening.md](../plans/2026-12-24-reliability-hardening.md).
- Repository privacy/push verification is a separate gate. Existing Git history
  is retained; a visibility switch or removing files from HEAD cannot undo
  past public access. Review prior commits and rotate any exposed real secrets.
- Follow-up verification: three non-GUI FrameDays tests passed after fixture
  sanitization (one GUI-dependent test deselected). Latest generated graph:
  5940 nodes, 13134 edges. The source checkout is shallow; this snapshot
  preserves the available 178 source commits and one new cleanup commit, plus
  the shallow boundary. Connectivity check passed. History before that boundary
  was not available to audit. No reachable blob is 100 MiB or larger.
- GitHub Settings independently confirmed the original repository changed to
  private. Remote Git DNS resolution failed in the execution environment;
  remote synchronization was not verified. Do not force-push. Check history
  and remote divergence before merging the cleanup branch.
