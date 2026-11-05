# Camera reconnects after USB re-enumeration — 1.3.7

## Root cause

The production `[Camera]` section had `PORT = 0` while macOS had re-enumerated the
same Sony under another USB port. Selection required both MODEL and PORT to match,
so the app refused a camera that `tools/camera_check.py` could still see. Clearing
PORT fixed the immediate incident; this release fixes the class of failure.

## Fix

- A saved `PORT` is a hint. If no candidate matches it, resolve the configured
  `MODEL` against detected candidates and try same-model macOS USB aliases.
- If MODEL is blank, only the sole detected tethered camera is used.
- A different camera model or the built-in webcam is never substituted.
- Placeholder ports (`0`, `auto`, `none`, `default`, `null`) are normalized to
  automatic matching during config load/save.
- Existing config with `PORT = 0` now starts automatically; camera setup may still
  pin a real port when needed.

## Verification

- New tests cover stale-port recovery, multiple same-model aliases, refusal to
  substitute a different model, placeholder normalization, and config loading.
- Suite: **1259 passed, 89 skipped**.
- Artifact: InfiBooth **1.3.7**, build **0c1d330**, DMG
  `a126a999982d62e49e35605c2d8e15ec28f0ee0b3e7ef1e99fd416accaab6afb`, ZIP
  `39b238c5f417f3c3a86199b77de94f119ed158b42a68f17fcce4e57d1393ce4a`;
  read-only DMG self-test OK; ad-hoc signature (no Developer ID/notarization).
- Installed at `/Applications/InfiBooth.app` and relaunched.

At the time of writing macOS reports **no camera detected**, so physical reconnect
of 1.3.7 was not possible; the stale-port behavior is covered by fake-selection
tests. Reconnect the USB cable/full PC Remote mode and press **Retry camera**.
