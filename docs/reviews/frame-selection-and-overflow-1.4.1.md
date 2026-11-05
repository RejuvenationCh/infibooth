# Frame selection memory + overflow repair — 1.4.1

## Frame selector

The Capture frame choice is now persisted per event in the existing operator
section of `config.ini`:

```ini
[Operator]
FRAME_<event id> = <layout filename>
```

Restore order: remembered filename for the selected event → still-available
current selection → the event's first assigned frame → first available frame.
The choice survives Finish & next, leaving/re-entering the workspace, event
switches and app restarts. A saved name that no longer exists is ignored.

## UI overflow / geometry repair

- Frame editor at 1024×700 and 1280×800: left pane split into a scrollable
  header (document/page/presets/event), fixed LAYERS header/hint, a LAYERS list
  with a 200dp minimum and its own scroll, and a scrollable footer (rename,
  visibility/lock/duplicate/delete, file actions). Right inspector and status
  are inside one scroll; every field/button is reachable.
- Missing-glyph labels replaced with readable `UP`, `DN`, and `::` drag grip.
- Capture workspace long labels now truncate instead of spilling.
- Drag/drop, drop feedback, auto-scroll, double-click rename, selection, history,
  Save/Save copy/Save & use, validation and shortcuts remain.

## Verification

- Full safe suite: **1263 passed, 98 skipped**.
- Opt-in editor widgets: **15 passed**; workspace regression including frame
  persistence: passed.
- Real-Kivy editor screenshots (fake app, no camera/data):
  `/tmp/editor-fixed-1024x700.png`, `/tmp/editor-fixed-1280x800.png`,
  `/tmp/editor-fixed-1024x700-scrolled.png`.
- Artifact: InfiBooth 1.4.1, build `6fa011a`; DMG
  `3d81f4033092b55a38b63e47948d7431d4d9d79ff424fe79faaff52838a3c98e`, ZIP
  `5d952f088bccfab2f5a394bba981687e546d6c25a39ab61aa0ef2cc2e575083f`;
  DMG read-only self-test passed; ad-hoc signing only.
- Camera was not detected at final install time (selected Sony unavailable); no
  physical camera behavior is claimed for this artifact.
