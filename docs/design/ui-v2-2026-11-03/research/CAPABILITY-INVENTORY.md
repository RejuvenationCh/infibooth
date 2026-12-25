# InfiBooth operator capability inventory (evidence for UI v2 mockups)

Status: research deliverable for task-1, 2026-11-03.
Scope: the native macOS Kivy app at `/Users/rejuvenation/py-photobooth-simple-macos` (branch `macos-photobooth`, HEAD `03b1d93`), read-only. No product code, config, tests, data or build artefacts were modified. The app, pytest and packaging were not run.
Only production data read: `~/Library/Application Support/PhotoBooth` (read-only; no personal photos copied or opened).
Evidence convention: every behaviour claim cites `path:line` (repo-relative unless the path is absolute data). Where a claim is inferred from code but not executed, it says so. Section 12 lists what I could not verify.

This inventory is deliberately exhaustive about **labels, states, enable/disable rules, shortcuts and editor capabilities**, because the v2 mockups must preserve every operator/session/editor behaviour. It also records **where the implementation and `docs/contracts/OPERATOR-WORKSPACE.md` disagree**, because a mockup that silently \"fixes\" one side would hide a real decision.

---

## 0. One-page orientation

- **Launch state is the operator workspace, not the kiosk.** Normal launch shows `OPERATOR_WORKSPACE` (`photoboothapp.py:293-316`); the old guest START screen is still reachable as the kiosk flow launched from Events → `LAUNCH BOOTH` (`libs/event_editor.py:191-192, 789-800`; `photoboothapp.py:782-786`).
- **Five top tabs:** `Capture`, `Frames`, `Events`, `Sessions`, `Camera` (`libs/operator_workspace.py:1013-1017`). `Frames` and `Events` leave the workspace and open full-screen editors with a `BACK` toolbar (`libs/operator_workspace.py:1082-1126`); `Sessions` and `Camera` are pages inside the workspace shell.
- **One capture model:** a frame has *photo placements*; each placement draws from a *capture source*; a session requires N distinct photos (`libs/layout_editor_model.py:1981-2030`; `libs/operator_capture.py:466-540`). Halloween_Twisted_Grin = 3 placements / 3 sources.
- **Retake creates a new original.** Every retake adds a capture to the manifest; the previous original is preserved byte-for-byte (`libs/operator_capture.py:567-590`; `libs/sessions.py:357-520`). This is why the session rail can read `3 / 3` while Sessions history reads `5 capture(s)`.
- **Exact primary-button vocabulary:** `Start sequence`, `Capture next`, `Capture first photo`, `Finish & next`, `Saving…`, `Retry save` (`libs/operator_workspace.py:702-713`).
- **Exact shell vocabulary:** `InfiBooth`, `Open photos`, tab labels above (`libs/operator_workspace.py:1010, 1021`).
- **Frame editor is a dense professional tool, not a wizard:** 10 toolbar controls, three panes (28 % / 40 % / 32 %), a named layer list, canvas gestures, a contextual inspector, 60-step undo, debounced recovery drafts (`libs/layout_editor.py:1341-1734`, `libs/layout_editor_model.py:739-770`, `libs/editor_recovery.py:283-340`).
- **Real content:** two production events (`Photo Booth`, active `Halloween 2026 - Twisted Grin`), 101 real sessions in the active event (93 completed, 8 abandoned), Halloween frame 1080×1920 with asymmetrical 860×486 photo areas (Section 10).
- **Current camera:** configured `gphoto2` + `Sony ZV-E10 (Control)`; last production log says no tethered camera was detected (Section 10.4).
- **Biggest contract/code mismatches:** the UI never shows `Retaking` (dead snapshot key), never shows a `Cancelling…` state (excluded from the busy tuple), and the layout editor installs a second window-level keyboard binding beside the \"single dispatcher\" (Section 11).

---

## 1. Runtime shell and lifecycle

### 1.1 Launch paths

- Normal launch (and `--operator-check` / `--operator-screenshot`) lands on `OPERATOR_WORKSPACE` (`photoboothapp.py:293-316`). Diagnostics/other check modes open `START`.
- If disk is critically low at launch the app enters maintenance via `ERROR` instead (`photoboothapp.py:481-520` and the launch branch above); message strings come from `translations/en.json`.
- The app never falls back to a webcam when a Sony camera is configured: `get_camera_status()` message says so verbatim (`photoboothapp.py:1913-1960`).
- Window minimum and initial size are enforced by the **workspace**, not globally: `Window.minimum_width = 1024`, `Window.minimum_height = 700`, and the window is enlarged to at least 1024×700 when entering (`libs/operator_workspace.py:1041-1049`). The editor itself does not set minimums (only its layout constants; `libs/layout_editor.py:1341-1400`). Required review sizes: 1024×700 and 1280×800 (`docs/design/UI-UX-HANDOFF.md`).
- Kivy window resize handler: the workspace `__init__` binds `Window.bind(size=self._on_window_resize)` (`libs/operator_workspace.py:1033`), but `on_exit` unbinds it (`:1056-1058`) and `on_entry` does not re-bind. After returning from Frames/Events the workspace no longer tracks live resizes until app restart. Flagged in Section 12.2.

### 1.2 Screen set

`libs/screens.py:137+` defines `ScreenMgr` and these screens: `START`, `READY`, `SELECT_FORMAT`, `ERROR`, `COUNTDOWN`, `CONFIRM_CAPTURE`, `PROCESSING`, `REVIEW`, `PRINTING`, `SUCCESS`, `COPYING`, `DIAGNOSTIC`, `LAYOUT_EDITOR`, `EVENT_EDITOR`, `OPERATOR_WORKSPACE`.

- Legacy kiosk screens still exist and are what `LAUNCH BOOTH` shows; their labels are in `translations/en.json` (flat dictionary of 150 dotted keys, e.g. `start.tap_to_start = 'TAP TO START'`, `review.print = 'PRINT'`, `review.share = 'SHARE'`, `review.retake = 'RETAKE'`, `success.title = 'Awesome !'`). Section 9 summarises them.
- `transition_to()` runs `on_exit`/`on_entry` and abandons an active session when returning to `START` (`photoboothapp.py:457-500`).

### 1.3 Keyboard dispatch (critical for mockups)

- A single `ScreenMgr` binds `Window.on_key_down` / `on_key_up` (`libs/screens.py:181-182`). For `OPERATOR_WORKSPACE`, `LAYOUT_EDITOR`, `EVENT_EDITOR` it suppresses all legacy key behaviour. Only `OPERATOR_WORKSPACE` keys are forwarded to the screen: **Enter (13), Space (32), `r` (114), Esc (27)** (`libs/screens.py:189-208`), with key-repeat suppression via `_operator_keys_down`.
- Legacy screens: Esc → `START` (never quits Kivy); Enter/Space → `screen.on_keyboard_action()` (`libs/screens.py:189-208`).
- `LayoutEditorScreen` also installs its own `Window.bind(on_key_down=...)` / `on_key_up` (`libs/layout_editor.py:1380-1384`). This is a second dispatcher root; it works because `ScreenMgr` returns `False` for editor screens, but it contradicts the contract's single-dispatcher wording (Section 11, item 3).
- `EventEditorScreen` has no keyboard handling at all; Space/Enter do nothing (there is no `_on_key_down`; only buttons act).

### 1.4 Close / Cmd+Q guards

`photoboothapp.py:693-760` is the single loss-prevention boundary for window close and Cmd+Q:

1. If the current screen has `_on_request_close`, delegate.
   - Workspace (`libs/operator_workspace.py:1263-1267`): if a session is unfinished, show the session guard (Finish / Cancel session / Stay); never drops originals.
2. Layout editor: flush inspector edits; if invalid **or** `model.dirty`, show the quit overlay.
3. Event editor: if `has_unsaved_changes()`, show the quit overlay.

Quit overlay labels (exact): title `Unsaved changes`; body `Save your changes before quitting, discard them, or keep working.`; actions `Save & quit`, `Discard & quit`, `Cancel` (`photoboothapp.py:742-747`). Save failure shows `Could not save: {exc}` on the editor status line (`:733-737`).

Session navigation guard (exact; `libs/operator_workspace.py:1186-1206`): title `Session in progress`; body `Finish or cancel this session before leaving. Camera originals are kept.`; actions `Finish session` (only when `can_finish` or `can_retry`), `Cancel session`, `Stay`. While the phase is `saving`/`cancelling`, or another guard action is pending, the header status says `Wait for the current operation to finish before leaving.` and no dialog opens. Failed settle shows `Operation failed; the session is kept. Return to Capture to retry.` (`:1229-1245`).

App shutdown (`photoboothapp.py:481-520, 666-735`): closes the capture controller, waits up to `min(30, SAVE_TIMEOUT)` for an in-flight save, deliberately keeps the single-instance flock (kernel releases it), and skips abandoning the session if a save was in progress. It is not a UI surface, but the mockup must not imply quitting cancels a save.

---

## 2. Operator workspace shell

Built in `OperatorWorkspaceScreen.__init__` / `_build` (`libs/operator_workspace.py:989-1035`):

- Root: padding 8 dp, spacing 6 dp, vertical (`:1001-1003`).
- Header 44 dp, spacing 6 dp (`:1004-1005`):
  - Title label `InfiBooth`, 132 dp wide, bold, sp 20, accent colour (`:1010-1011`).
  - Five nav buttons, each 86×34 dp, sp 13: `Capture`, `Frames`, `Events`, `Sessions`, `Camera` (`:1013-1017`). Current page uses `PRIMARY`; others `SECONDARY` (`:1128-1130`).
  - `Open photos` button, 104×36 dp, sp 12 (`:1021-1023`).
- Status line under the header: hidden at height 0, grows to 22 dp when text exists, muted sp 12 (`:1024-1028`). It is the workspace-wide message area (photo folder result, guard wait, unavailable views).
- Content area: vertical `BoxLayout` (`:1029-1031`).

Shell behaviours:

- Page switches route through `_guard_action`: if a session is unfinished, the guard overlay appears instead of navigating (`libs/operator_workspace.py:1082-1086`). `Frames` and `Events` also set `app._operator_return_screen = OPERATOR_WORKSPACE` and transition to the editor screen (`:1132-1141`); the editor's `BACK` returns there (`libs/layout_editor.py:2044-2051`; `libs/event_editor.py:930-950`).
- `Sessions` and `Camera` are created inside the workspace content area; if the modern view import fails, inline fallbacks `SessionsWorkspaceView` (`:856-927`) and `CameraWorkspaceView` (`:929-987`) are used. Those fallbacks are simpler and not the intended v2 target, but they exist.
- `Open photos` opens `PHOTO_EXPORT_DIRECTORY` or `app_paths.photo_exports_dir()` (frozen app: `~/Pictures/InfiBooth`; portable/test: `<data_root>/Photos`, `libs/app_paths.py:51-57`), creates it, and launches Finder. Success status: `Photos: Framed photos + Camera originals, grouped by event.`; failure: `Could not open photos: {exc}` (`libs/operator_workspace.py:1072-1081`). Export layout: one folder per event with originals plus the framed JPEG (`libs/photo_exports.py:46-56`).
- Workspace overlays are stacked; Esc closes only the top one (`libs/operator_workspace.py:1147-1180`). `WorkspaceOverlay` is a dark 72 % backdrop card, 64 % × 42 % of the window, accent title, body, 150 dp action buttons (`:101-151`).
- Artwork drag-and-drop from Finder is accepted only in the layout editor and workspace (`photoboothapp.py:_on_drop_file`); from the workspace it goes through the session guard and then imports as frame artwork.
- No inactivity timer, auto-return or hidden navigation exists in the operator workspace (contract requirement; verified by absence of timers in `libs/operator_workspace.py`).

---

## 3. Capture page

Entry: workspace `on_entry` always resets to the Capture page and constructs `CaptureWorkspaceView` (`libs/operator_workspace.py:1041-1054, 1118-1126`).

### 3.1 Geometry (must survive 1024×700)

From `CaptureWorkspaceView._build` (`libs/operator_workspace.py:167-336`):

| Region | Value |
|---|---|
| Setup grid | 3 columns, 54 dp high, 10 dp spacing (`:168`) |
| Setup captions | `Event`, `Frame`, `Capture mode`, muted sp 11, 18 dp high (`:190-194`) |
| Spinners | sp 13, one line, ellipsised right (`:171-180, 189-198`) |
| Preview status row | 34 dp high; camera status label + `Camera setup` button 120×30 dp (`:199-214`) |
| Preview canvas | flexible, live camera `fit_mode='contain'`; review image and overlay stacked (`:216-243`) |
| Preview caption row | 32 dp high; caption left, `Show live preview` button 140×28 dp (`:244-251`) |
| Session column | fixed 320 dp wide, 8 dp spacing, panel padding 12 dp (`:258-263`) |
| Session header | 26 dp high; `Current session` bold sp 15; count label 44 dp right, muted sp 12 (`:264-273`) |
| Thumb strip | `ScrollView` height 104 dp; grid 3 columns, tile 104 dp high, 6 dp spacing (`:274-287`); grid height = 104·rows + 6·(rows−1) (`:649-664`) |
| Retake button | full width, 32 dp, sp 13 (`:281-284`) |
| Note label | 48 dp high, muted sp 12 (`:285-288`) |
| Notice area | height 0 or 56 dp; accent or error colour, markup, scrollable (`:289-299`) |
| Spacer | eats remaining height (`:300`) |
| Primary button | full width, 42 dp, sp 16 (`:300-303`) |
| Cancel button | full width, 30 dp, sp 12, danger colour (`:304-309`) |
| Frame proof panel | 106 dp high, 8 dp spacing; thumbnail 52 dp wide; title sp 13 bold; detail sp 11 muted; `Edit frame` 90×24 dp sp 11 (`:310-335`) |

The editor is verified at 1024×700 and 1280×800 by opt-in widget tests (`test/test_operator_panel_layout.py`, `test/test_operator_workspace_regressions.py`); the capture page has no equivalent geometry test beyond real-widget regression checks. At 1024×700 the capture view's session column (320 dp) + 10 dp gap leaves ≈ 670 dp for the preview; the proof panel sits below the column, not beside it (`:319-335`).

### 3.2 Event / Frame / Capture mode selectors

Exact captions and values: `Event`, `Frame`, `Capture mode`; mode values `Automatic sequence` and `One photo at a time` (`libs/operator_workspace.py:175-198`). The selected mode is persisted to `[Operator] CAPTURE_MODE` in `config.ini` (`libs/operator_preferences.py:9-31`); production config is `CAPTURE_MODE = manual`, so the live booth currently opens on **One photo at a time**. Code default is `auto` (`libs/operator_preferences.py:9`).

- Events: spinner values are event `name` (fallback `id`); active event is preselected, else first event, else text `No events` (`libs/operator_workspace.py:353-401`).
- Frames: values are frame names (fallback filename); duplicate names are disambiguated as `"{name} ({filename})"` (`:385-389`). If a frame has no name, `proof_title` shows `No frame selected`; otherwise proof title is truncated to 26 chars as `name[:23] + '…'` (`:438-464`).
- Restore order for the remembered frame: (1) saved per-event filename (`FRAME_<EVENT_ID>` in config, `libs/operator_preferences.py:86-180`), (2) the frame currently shown, (3) the event's first available frame (`libs/operator_workspace.py:390-412`).
- Changing event calls `app.operator_select_event`, sets `_operator_selected_event_id`, then re-reads options (`:465-483`). Changing frame persists it per event (`:484-500`).
- Locks: all three spinners are disabled while the phase is busy or a session is unfinished (`:637-641`). `set_mode` also refuses while a session exists: `Capture mode is frozen for the running session; finish or cancel it first.` (`libs/operator_capture.py:611-630`). Event selection refuses while an active session exists: `Finish or cancel the current session before changing events.` (`photoboothapp.py:1319-1329`).
- Frame proof detail text: `"{captures} photos · {placements} placements"` (`libs/operator_workspace.py:458-460`). For Halloween_Twisted_Grin this reads `3 photos · 3 placements`.

### 3.3 Camera status and preview states

`CaptureWorkspaceView._refresh` reads `app.get_camera_status()` every refresh (~0.12 s, `libs/operator_workspace.py:535, 905-912`) and renders:

| State | Status label | Preview placeholder | Caption |
|---|---|---|---|
| connecting | `"{model} · connecting…"` (accent) | `"Connecting to\n{model}…"` (accent) | `Connecting to the selected camera…` |
| ready | `"{model} · connected"` + `" · {backend}"` (good) | hidden | `Live camera preview` |
| unavailable | `"{model} · unavailable"` (bad) | `"Camera unavailable\nOpen Camera setup to connect your camera."` + optional `"\n{detail}"` (bad) | `Camera unavailable` |

Exact code: `libs/operator_workspace.py:544-570`. Detail text is truncated to 140 chars (`detail[:137] + '…'`). `model` falls back to `Selected camera`; backend appended only when ready.

Preview layers (`:216-243`): `KivyCamera` fills the area; `review_image` shows the selected still with `fit_mode='contain'`; placeholder is a centred 90 dp label; countdown/busy overlay is a bold sp 36 centred markup label. In review the camera is hidden and the still is shown; `Show live preview` (only meaningful in review) clears selection and returns to the live view (`:800-811`).

State-driven preview rules in `_refresh` (`:589-626`):

- `countdown`: overlay `Photo N\n<countdown>` (see Section 11 for the dead `Retaking` branch); live preview visible (`camera.opacity = 1`), review hidden.
- `capturing`/`saving`: overlay `Capturing…` / `Saving…`; **camera and review are both hidden** (black preview area).
- otherwise: overlay hidden; if `selected_path` exists and is a file, show it and caption `Review · Photo N` and reveal `Show live preview`; else show live camera (if ready) with caption `Live camera preview`, or `No camera preview` when not ready, and hide `Show live preview`.

### 3.4 Session rail and exact strings

- Header `Current session`; count label `"{taken} / {required}"` where `taken` counts **source slots**, not originals (`libs/operator_workspace.py:580`).
- Tiles: one per required source, caption `Photo 1…N` (`libs/operator_workspace.py:68-99`). Selected tile is accent-filled; taken tile caption is good-coloured; image shown contain. Clicking a tile selects that source (`select_source`) → preview becomes that photo.
- **Idle quirk:** when no source is selected, `_refresh` coerces `selected = 0` (`libs/operator_workspace.py:578-579`), so tile `Photo 1` is highlighted even before any capture when a frame is selected.
- `Retake selected photo`: enabled only when camera ready, the selected tile is taken, and not busy (`:583-585`); pressing it captures a **new** original for that source; the previous original remains.
- Note label (context help, exact strings `:715-731`):
  - saving: `Keep this session open until saving finishes.`
  - save_error: `Your captured photos are intact. Retry save; no recapture needed.`
  - all taken: `Select a photo to retake, or finish and prepare the next session.`
  - camera not ready: `Connect your camera to start. Previously captured photos stay available.`
  - countdown/capturing: `Settings are locked while capturing.`
  - auto idle: `One press takes {required} photos with countdowns. Review afterwards.`
  - manual idle: `Trigger each photo when everyone is ready. A countdown runs before each capture.`
- Notice area (accent or error, markup) shows `snapshot.error` or `snapshot.save_error`; when phase is `save_error` and no text: `Session could not be saved. Your photos are still here; Retry save.`; when idle after a successful save: `Saved: framed photo + camera originals.\nUse Open photos above.` (`libs/operator_workspace.py:617-632`).
- Primary button text (`:702-713`): `Saving…` (saving), `Retry save` (save_error), `Finish & next` (all taken), else idle/None: `Start sequence` in auto or `Capture first photo` in manual; otherwise `Capture next`.
- Primary enabled (`:689-701`): false for countdown/capturing/saving/cancelling; save_error → `can_retry`; all taken → `can_finish`; idle → camera ready and a frame is selected and `layout_capture_ready(index)`; otherwise camera ready and (`can_capture` or `can_start`).
- Cancel button disabled unless `can_cancel` (`:583-586`); `can_cancel` is true for any session phase except `saving`/`cancelling`, including `save_error` (`libs/operator_capture.py:917-921`).
- `Edit frame` opens the layout editor through the workspace guard (`libs/operator_workspace.py:813-815`), so an unfinished session blocks it.

### 3.5 Action/phase truth table

Controller truth is `snapshot()` (`libs/operator_capture.py:870-936`). UI mapping is in `CaptureWorkspaceView`. This table is the one a designer should design against:

| Phase / situation | Count | Tiles | Preview | Caption | Primary | Retake | Cancel | Note / notice |
|---|---|---|---|---|---|---|---|---|
| idle, no events | 0 / 0 | none | camera or placeholder | live/`No camera preview` | `Start sequence` (disabled: no frame) | disabled | disabled | event spinner `No events`, frame `No frames`; proof `No frame selected` |
| idle, frame not capture-ready | 0 / 0 (fallback 0) | none | camera or placeholder | as above | `Start sequence` (disabled) | disabled | disabled | no explicit error; proof say `0 photos · 0 placements` |
| idle, frame ready, camera ready | 0 / 3 | 3 tiles | live | `Live camera preview` | `Start sequence` (auto) / `Capture first photo` (manual), enabled | disabled | disabled | auto/manual idle note |
| idle, camera unavailable | 0 / 3 | 3 tiles | placeholder + detail | `Camera unavailable` | disabled | disabled | disabled | `Connect your camera to start…` |
| countdown | n / 3 | taken tiles filled | live + `Photo N\nk` overlay | `Live camera preview` | `Capture next` (disabled) | disabled | enabled | `Settings are locked while capturing.` |
| capturing | n / 3 | … | black + `Capturing…` | `Live camera preview` | `Capture next` (disabled) | disabled | enabled | `Settings are locked while capturing.` |
| manual_wait | n / 3 | … | live | `Live camera preview` | `Capture next` (enabled if camera ready and remaining) | disabled | enabled | manual note |
| review (all taken) | 3 / 3 | all filled, selected source | selected still | `Review · Photo N` | `Finish & next` (enabled) | enabled | enabled | all-taken note |
| review with live preview (selection −1) | 3 / 3 | … | live | `Live camera preview` | `Finish & next` | disabled (no selection) | enabled | all-taken note |
| saving | 3 / 3 | … | black + `Saving…` | previous caption | `Saving…` disabled | disabled | disabled | `Keep this session open until saving finishes.` |
| save_error | 3 / 3 | … | review still (selected path) | `Review · Photo N` | `Retry save` enabled | disabled (`can_retake` is only true in review/manual_wait) | enabled | `Your captured photos are intact…` + error notice |
| cancelling | n / 3 | … | review/live (no busy overlay) | review/live | disabled; text falls through to `Capture next`/`Finish & next` | disabled | disabled | no dedicated cancelling label (Section 11) |
| reconnecting (camera lost) | n / 3 | … | placeholder | `Camera unavailable` | `Capture next`/`Start sequence` disabled unless camera returns | disabled | enabled | `Connect your camera to start…` |
| just saved (idle) | 0 / 0 | none | live | `Live camera preview` | `Start sequence` enabled if frame ready | disabled | disabled | green notice `Saved: framed photo + camera originals.` |

Controller phase list: `idle`, `countdown`, `capturing`, `manual_wait`, `review`, `reconnecting`, `saving`, `save_error`, `cancelling` (`libs/operator_capture.py:29-39`). `busy` covers `countdown`, `capturing`, `saving`, `cancelling` (`:41`).

### 3.6 Start / capture / retake semantics

- `begin(format_idx, mode)`: requires idle and no session (`A session is already active.`); loads the frozen... (for the UI, the frame already has `capture_count` placements); 0 placements → `This frame has no photo placements to capture. Choose a frame with at least one photo layer.`; phase becomes `manual_wait` (manual) or `review` (auto) before any capture (`libs/operator_capture.py:466-540`).
- Auto sequence: after each successful capture, next countdown starts automatically while photos remain; the countdown for shot 0 is `get_countdown(0)` (event `countdown_first`), later shots use `countdown_next` (`libs/operator_capture.py:234-300`; `photoboothapp.py:1124-1132`).
- Manual: one command per shot (`capture_next`); allowed phases `manual_wait`/`review`/`reconnecting` (`libs/operator_capture.py:554-566`).
- Retake: allowed in `review`/`manual_wait`; requires the selected source to be taken and to have an image; creates a new capture and re-points that source; `can_retake` also requires camera readiness (`:567-590, 900-907`). Errors: `That photo has not been captured yet.`, `That photo has no captured image to retake.`
- Duplicate key-repeat is rejected by phase guards; no per-photo confirmation exists.
- Finish: only in `review` and all taken (`Capture all required photos before finishing.`); one save at a time (`A save is already in progress.`); save runs on a named background thread `operator-save-{session_id}` (`:631-686`). On failure the UI stays in `save_error` with the same session; `retry_save` reruns without recapture (`:642-648`).
- Cancel: opens the confirmation overlay; confirming runs the controller cancel, which settles a live camera operation, marks the session abandoned, keeps originals, and clears the session; while saving it is rejected (`Wait for the save to finish before cancelling the session.`); cancel is idempotent (`:760-834`). Messages: `The camera operation did not settle; restart the booth before capturing again. The session and original photos are preserved.` and `The camera could not be released; restart the booth. The session and original photos are preserved.`

### 3.7 Keyboard shortcuts on Capture

Exact handler `handle_key` (`libs/operator_workspace.py:1159-1180`):

- If any overlay is open: Esc closes only the top overlay; every other key is ignored.
- If a `TextInput` has focus or a `Spinner` is open, all shortcuts are ignored.
- Shortcuts work only on the Capture page.
- **Enter (13) / Space (32)** → primary button action, unless disabled (`on_keyboard_action`, `:1247-1261`).
- **`r` (114)** → retake (`Retake selected photo`) if enabled.
- **Esc (27)** → cancel-session confirmation if a session is unfinished.

---

## 4. Sessions page (`libs/operator_views.py:246-686`)

Toolbar: title `Sessions` (accent bold sp 20, 120 dp); event filter `Spinner` 220 dp with default `All events`; `REFRESH` button; status label. Body splits list 48 % / details 52 % (`:275-330`).

List rows (height 36 dp, sp 11, left aligned, selected accent vs home colour): label is two lines,

```
{created_at truncated to 19 chars}  |  {status_label}
{N} capture(s)   |   legacy
```

(`:444-458`). Status labels: `Active`, `Completed`, `Abandoned (interrupted)`, `Unknown status`/`Unknown status: {status}`, `Legacy session (read-only)` (`:20-40`). Empty text: `No sessions yet.` (or the first read diagnostic) (`:460-467`). `REFRESH` re-reads and re-selects the first row.

Details lines (`:475-561`), all real data, no invented fields:

```
Session: {id}
Created: {created_at or 'unknown'}
Status: {status_label}
Event: {event_id or 'unknown'}
Captures: {capture_count or 'unknown'}
Recorded outputs: {output_count}
Outputs: {up to 6 output filenames} | Outputs: none recorded for this session.
Final collage: {name} (available) | Final collage: not recorded (no completed output claimed).
Source selection: {n} photo(s)          # when the manifest exposes selection_paths
Frozen layout: {name}                   # when layout_path exists
```

Legacy rows instead show:

```
Legacy session (read-only). Browsing never renames or deletes files.
Folder: {name | missing}
```

Unreadable/missing manifests add `This session manifest is missing; only the list entry remains.` or `This session cannot be read ({exc}); it was not modified.` (`:505-520`). The details area is a scroll view with `details_status` (`Read-only history view.` or blank when diagnostics exist) (`:501-515`).

`OPEN IN FINDER` (110 dp-ish action in details) is disabled until an existing target path exists (completed collage, or session folder, or legacy folder); success status `Revealed {name} in Finder.`; failures `Nothing existing to reveal for this session.` / `Could not open Finder: {exc}` (`:563-586`).

`SHOW QR / SHARING` is enabled only when the sharing status returns both `available` and a callable action (`:587-663`). Its label is the status text, including honest unavailable states: `Select a completed session to view sharing.`, `Sharing is available only for completed sessions.`, `Sharing is disabled on this booth.`, `This session has no saved guest link.`, `Sharing unavailable: guest access store is unavailable.`, `This session guest link is {expired|revoked|unknown}.`, `Saved guest link does not match this session and event.`, `Sharing unavailable: guest web server is not running.`, `Sharing base URL is not configured or available.`, or `Public link (QR available)` / `Same Wi-Fi only (QR available)` (`libs/operator_sharing.py`). Clicking revalidates and opens `screens.QRCodePopup` in a modal; failures go to `details_status` (`Sharing action failed: {exc}`) (`:621-662`).

Status line at the bottom of the toolbar: diagnostics first, else `No sessions yet.`, else `{n} shown` + ` of {total}` when limited + ` - {k} read problem(s)` (`:432-442`). Diagnostics are real store errors (event missing, unreadable sessions, legacy read errors) (`:356-404`), never invented statuses.

Data source: `SessionStore.list_sessions(event_id, limit=50)` newest first by `(created_at, id)` (`libs/sessions.py:669-780`), plus `legacy_sessions(save_directory)` for legacy folders. The view collects all events when the filter is `All events` and appends legacy rows, sorting by `(created_at, id)` descending (`libs/operator_views.py:356-404`). Browsing is read-only; nothing is renamed/deleted.

States a mockup needs here: loading (initial label `Loading sessions...`), empty library, populated + first row selected, selected completed session with collage available, sharing disabled/unconfigured, sharing configured (QR), legacy read-only, unreadable manifest, and a long-message diagnostic.

---

## 5. Camera page (`libs/operator_views.py:688-912`)

Toolbar: `Camera` title; status label (`Camera ready` / `Camera not available`); `RETRY CONNECTION` (180 dp) and `ADVANCED` (120 dp) (`:703-760`).

Normal panel:

- `Selected camera: {model}` (or `Selected camera: not selected`; sp 14).
- Details line (sp 12.5): backend plus port when present, plus the status-specific guidance from `describe_camera_status()` (`libs/operator_views.py:135-170`):
  - ready: `Camera ready: {model}` with backend/port; detail `Preview and still capture use this selected camera. No webcam substitution.`
  - unavailable: `Camera not available`; detail is the real message plus `Authoring, sessions and saving existing photos remain available; connect/select the camera and retry for new captures.`
- `ADVANCED` toggles an advanced panel (`:827-836`): heading `Advanced selection`; note `Advanced selection (used for preview AND capture; never falls back to a webcam):`; fields `Backend` spinner (`gphoto2` default, also `auto`, `opencv`, `picamera2`), `Model` input, `USB port` input, `Webcam index` input; `SAVE + RECONNECT` (`:853-890`).
- Actions: `RETRY CONNECTION` calls the app's retry; statuses `Retrying camera connection...`, `Retry failed: ...`, `Retry is not available from the app.` (`:837-852`). `SAVE + RECONNECT` validates and applies; statuses `Invalid camera selection: ...`, `Camera selection failed: ...` (`:862-890`). Hiding the advanced panel preserves typed field text (verified by `test/test_operator_panel_layout.py`).
- Layout: normal panel content is vertically sized to its minimum height so the advanced panel reclaims space when hidden; the body is a scroll view so long camera messages wrap inside it rather than clipping (`test/test_operator_panel_layout.py`).

Camera status source (`photoboothapp.py:1913-1960`) returns `available`, `connecting`/`state`, `backend`, `model`, `port`, `name`, `message`; the long unavailable message names the selected Sony camera and explicitly refuses webcam substitution. When a camera thread is still connecting it returns `connecting: True` and `Connecting to {model}…`.

---

## 6. Events editor (`libs/event_editor.py`)

Toolbar (46 dp): `BACK`; title `EVENTS`; active-state label `Active: {name}` with `(none)` / `(missing)` / `(unavailable)`; `SAVE`; `ACTIVATE`; `LAUNCH BOOTH` (`:143-193`). There are no keyboard shortcuts in this screen.

Left panel (34 %): heading `EVENTS`; scrollable event rows (`name`, plus `  [ACTIVE]`, selected row prefixed `> ` and accent-coloured); actions `NEW` (90 dp), `DUPLICATE` (110 dp), `RENAME` (100 dp); hint label shows `Event storage is unavailable.`, `No events yet. Create one to begin.`, or an error (`:201-230`).

Right panel (66 %, scroll): headings `SETTINGS`, `TIMING`, `BRANDING`, `LAYOUTS`, `PREFLIGHT` (`:230-290`).

- SETTINGS: `Name` input; `Filters` row + toggle `FILTERS: ON` / `FILTERS: OFF`.
- TIMING: `First countdown (s)`, `Next countdown (s)`, `Confirm timeout (s)`, `Review timeout (s)` (integer fields; bounds in `libs/events.py`; defaults confirm 30 s, review 60 s, countdown falls back to 5 s when unset).
- BRANDING: `Title`, `Subtitle`, `Accent color`, `Logo asset`.
- LAYOUTS: rows `[x] {filename}  (OK|ISSUE, {n} capture(s))`; clicking toggles assignment; colour confirms assigned; empty text `No layout files found. Create one in the layout editor.`; `EDIT LAYOUT` (150 dp) (`:513-539`).
- PREFLIGHT: first line `READY TO LAUNCH` / `AUTHORING OK - fix launch blockers before capturing:` / `NOT READY`, then `ERROR: …` / `WARN: …` lines, `All checks passed.` when none, then always `Timing: first {n}s, next {n}s, confirm {n}s, review {n}s` (`:541-565`). Real preflight conditions include missing event, invalid settings, no assigned layouts, invalid/missing artwork, missing fonts, storage unavailable, camera status (warning only when unchecked), printer enabled without printer (`libs/event_editor_model.py:699-760`).
- Status label bottom (`Ready` initially; errors red `#ff6b6b`).

Actions and exact statuses:

- `SAVE` → validate form → save; `Event saved`.
- `ACTIVATE` → requires an event (`Select an event first.`), saves and activates; `Active event: {name}`.
- `LAUNCH BOOTH` → apply form; if preflight blocks, status is the first blocker; otherwise saves, activates and transitions to the legacy `START` screen (`libs/event_editor.py:789-830`; `photoboothapp.py:782-786`).
- `NEW` → overlay `NEW EVENT` with `Event name` input and `CREATE`/`CANCEL`; status `Event created`.
- `DUPLICATE` → `Duplicated as {name}`; `RENAME` → `Event renamed and settings saved`.
- Selecting another event when unsaved: overlay `UNSAVED CHANGES`, `Discard unsaved event changes?`, `DISCARD`/`CANCEL` (`:600-620`).
- `EDIT LAYOUT` flushes the form first; statuses `Editing layout {filename}; event changes are kept.` / `Creating a new layout; event changes are kept.`; errors `Select or create an event before editing its layout.`, `Layout editor callback is not configured.`, `Could not open the layout editor: {exc}`.
- `BACK` with unsaved changes: `Discard unsaved event changes and return to the previous screen?`; returns to workspace when opened from there, else START (`:930-950`).
- Editing/activating is blocked while a capture session is active: `change_blocked_reason` in `libs/event_editor_model.py` (message from the model).

States: storage unavailable; no events; event selected; event active; unsaved changes; preflight READY/AUTHORING OK/NOT READY; new-event overlay; blocked-by-active-session.

---

## 7. Frame editor (`libs/layout_editor.py`, `libs/layout_editor_model.py`)

This is the largest surface and the one most at risk of losing capability in a mockup. The editor is a single full screen: toolbar on top, then a horizontal body of left page/layer pane (28 %), centre canvas (40 %), right inspector (32 %), spacing 8 dp (`:1422-1444`). Toolbar and panes are described below with the exact labels the mockup should use.

### 7.1 Toolbar (single row, `:1393-1420`)

| Order | Label | Action |
|---|---|---|
| 1 | `BACK` (60 dp) | flush + discard confirmation if dirty, else return |
| 2 | `FRAMES` (84 dp, accent bold) | static title |
| 3 | `Import frame...` (120 dp) | artwork picker, imports full-page frame |
| 4 | `Add photo area` (116 dp) | add photo layer |
| 5 | `Add text` (70 dp) | add text layer |
| 6 | `UNDO` (58 dp) | undo (60-step history) |
| 7 | `REDO` (58 dp) | redo |
| 8 | `SAVE` (64 dp) | save (flush + validate) |
| 9 | `SAVE COPY` (84 dp) | save-as-copy |
| 10 | `SAVE & USE` (98 dp, purple tint) | save + assign to an event |

### 7.2 Left pane (`_build_left_pane`, `:1445-1614`)

Scrollable header (220 dp) with:

- `state_label` (36 dp, tiny): `"{filename|unsaved}{' *' if dirty}"` (`:3349-3350`) — this is the only dirty indicator.
- `page_info_label`: `Page {w}×{h} px`.
- Layout name row: input + `SET` (42 dp); status `Layout name updated`.
- Page size row: label `Size px`, two 54 dp inputs (width, height) + `SET`; statuses `Page width/height must be numbers` (via model) and `Page size updated`; validation range 100–10000 px (`libs/layout_editor_model.py:385-407`, `libs/layout_document.py` bounds).
- Preset grid, 2 columns: `STRIP 2x6` → 600×1800, `FULL PAGE` → 1800×1200 (`libs/layout_editor_model.py:380-384`; `libs/layout_editor.py:1503-1512`). These are generic presets; the real Halloween frame is 1080×1920, not a preset.
- Duplicate flags: `DUP H OFF/ON`, `DUP V OFF/ON` (share colour).
- Event target button: `USE: {event name truncated to 26}`, `USE: choose event`, or `USE: no events yet` (`:1513-1530`, `:2268-2307`).

Layers block:

- Header: `LAYERS`, count label `"{n} layers"`; hint `Top = front · drag :: or use UP/DN to reorder`.
- `LayerListPanel` 240 dp high: rows show drag handle, name, visibility/lock state, per-row up/down arrows; click selects, Shift-click toggles multi-selection, double-click renames; drag reorder with drop indicator and auto-scroll (`:1032-1340`; `:2539-2702`).
- Footer (scroll 150 dp): rename row (input + `RENAME` 64 dp); action row `SHOW/HIDE`, `LOCK`, `DUP`, `DELETE` (equal widths, 32 dp); file ops grid (2 columns): `NEW`, `OPEN`, `DUPLICATE`, `RECOVERY`; full-width `Add decoration image...` (`:1540-1614`).

Exact action statuses:

- visibility `Layer visibility toggled`; locked layer rename → `Unlock the layer before renaming it`; duplicate selection → `Duplicated layer(s)`; delete → `Deleted layer(s)`; rename → model/status.
- copy/paste: `Copied N layer(s)`, `Nothing to paste`, `Pasted N layer(s)`.
- select-none → `No layer selected`.
- `NEW`: confirm if dirty (`Discard unsaved layout changes?` with `CANCEL`/`DISCARD`), then `New layered layout created`.
- `OPEN`: overlay `OPEN LAYOUT`, rows `OPEN  {name}[  [vN]]`, unreadable suffix ` (unreadable)`, empty `No saved layouts yet - create one with NEW.`, `CANCEL`; status `Opened {filename}`.
- `DUPLICATE`: `Duplicated to {filename}`.
- `RECOVERY`: no drafts → `No recovery drafts found`; overlay `RECOVERY DRAFTS FOUND` with `{source}  ({when})` rows and `RECOVER`/`DISCARD`/`CLOSE`; recovered status `Recovered unsaved draft (save to keep it)` or `Recovered unsaved changes for this layout`; discarded `Discarded recovery draft`.
- On entry, if the document is new/empty/clean and drafts exist, the `DraftPromptOverlay` appears automatically: `RECOVER UNSAVED CHANGES?` with body `A recovery draft for {source} was found ({when}).\nThe saved layout file is untouched until you save.` and `DISCARD`/`RECOVER` (`:382-404`, `:2387-2425`).

### 7.3 Canvas pane (`_build_canvas_pane`, `:1615-1679`)

- Info row: `canvas_info_label` = `"{name}  ·  {w}×{h}"`; right `capture_info_label` = `"{placements} placement(s) · {captures} photo(s)"` (`:3358-3364`).
- Hint label 42 dp: `Drop a PNG/JPG from Finder here, or click Import frame...` plus either `Then click Add photo area and place it over each photo opening.` when there are no placements, or `Drag photo areas or their corner handles. Finish with Save & use.` (`:3365-3370`).
- `EditorCanvas` (`:486-982`): preview image + interactive overlay. Supports mouse/touch selection, move, resize with corner handles, rotation handle, crop pan/zoom, multi-select, zoom/pan with middle or simple touch, grid overlay, snapping.
- Tool row: `FIT`; `-` / `+` (zoom steps 1/1.25 and ×1.25); `SNAP ON/OFF` (default on); `GRID OFF/ON` (default off); `LOCK RATIO`/`LOCK RATIO ON`; `FG PEEK`/`PEEK ON`; `CROP`/`CROP ON` (`:1650-1678`; `:2309-2374`, `:3335-3373`).
- Crop mode requires exactly one selected photo layer (`Select one photo layer to crop`), unlocked (`Unlock the layer to crop it`); status `Crop mode: drag the photo to pan, wheel/+/- to zoom`; leaving `Crop mode off`; `FG PEEK` status `Foreground peek: preview only (saved visibility unchanged)`.
- 1024×700 note: at that size the fixed page/event controls previously starved the layer list; header and footer are now scrollable and the layer panel is 240 dp (`:1448`). A v2 mockup must keep the three-pane editor usable at 1024×700; there is no automated editor-at-1024 test in this repo (the opt-in Kivy editor test exercises behaviour, not geometry).

### 7.4 Right inspector (`_build_right_pane`, `:1680-1734`; builders `:2780-3038`)

Header: when nothing is selected, `No layer selected` plus body `Select a layer on the canvas or in Layers to edit its properties (geometry, rotation, artwork/text).`; otherwise `"{TYPE}  {name shortened to 30}"` in accent (`:2780-2800`).

Groups and exact labels:

1. Geometry grid (4 columns): `Left`, `Top`, `Width`, `Height` inputs; buttons `Apply position & size` (158 dp) and `RESET`. Statuses `Layer geometry updated` / `No geometry change`; validation `Layer X/Y/W/H must be numbers`.
2. Rotation: label `Rotation`; row `APPLY`, `-90`, `+90`. Statuses `Rotation updated`/`No rotation change`; validation `Rotation must be a number`.
3. Opacity: label `Opacity`; row `APPLY`; visibility button `VISIBLE`/`HIDDEN` (home colour); lock button `LOCKED`/`EDITABLE` (danger colour when locked). Statuses `Opacity updated`/`No opacity change`; `Opacity must be a number`.
4. Photo (only for photo layers): row label `Photo` + spinner `Photo 1…Photo N` + `NEW` (adds a capture source); fields `Crop X`, `Crop Y`, `Zoom`; buttons `APPLY CROP`, `RESET`, `ZOOM -`, `ZOOM +`; large button `CROP MODE (drag to pan, wheel to zoom)`. Statuses `Crop updated`/`No crop change`/`Crop reset`; validation `Crop X/Y/Zoom must be numbers`.
5. Image (only for image layers): label `Artwork: {filename shortened to 30}`; `Fit` spinner (`contain`, `cover`, `stretch`); `REPLACE ARTWORK` button.
6. Text (only for text layers): multiline text input 60 dp; `Font` spinner from bundled fonts (fallback `Montserrat`); `Size`; `Color`; `Line spacing`; `Align` spinner (`left`, `center`, `right`); `BOLD` and `ITALIC` toggles; `APPLY TEXT`.
7. `ARRANGE` heading: alignment row `L`, `C`, `R`, `T`, `M`, `B`; distribute row `DIST H`, `DIST V`; statuses `Aligned selection ({edge})`, `Distributed selection ({axis})`.
8. Status label `Ready` inside the scroll view, so it cannot be clipped (`:1729-1733`).

Locked-layer rule: if the primary selected layer is locked, the entire inspector container is disabled (`self.inspector_container.disabled = bool(primary and primary.locked)`, `:3040`) and the selection label appends ` (locked; unlock in Layers)` (`:3330-3335`). Locked layers cannot be renamed, deleted, cropped or edited; model errors surface as `Layer {name!r} is locked; unlock it to edit.`

Selection model: multi-select via Shift-click in the layer list; canvas click selects. Inspector edits always target `_primary_layer` (first selected). `flush_inspector_edits` applies geometry, rotation, opacity, crop, all text fields, layer name, layout name and page size (`:3047-3075`), and is called before Save / Save copy / Back / other durable actions.

### 7.5 Save, validation, dirty and recovery

- `SAVE` calls `save_layout` → `_flush_before_durable_action` (invalid fields abort with a visible status and **do not save stale geometry**) → applies the name field → `model.save` → `app.reload_layouts` → status `Saved {filename}` (`:2106-2136`).
- `SAVE COPY` → `save_as_copy`; status `Saved copy {filename}` (`:2137-2150`).
- Blank filename saves use the sanitised document name; collisions create unique names; overwriting a legacy/unreadable file first backs it up into `editor-recovery/legacy-backups` (`libs/layout_editor_model.py:517-600`).
- Dirty: `model.dirty` is a content hash comparison (`libs/layout_editor_model.py:303-310`); the only visible marker is ` *` after the filename in `state_label` (`libs/layout_editor.py:3349-3350`). `SAVE` is never disabled.
- Recovery: drafts are written atomically and debounced (0.75 s, max delay 3 s) to `<data root>/editor-recovery/drafts`, keyed by document id + source filename (`libs/editor_recovery.py:283-340`). Recovery restores into the editor; it never overwrites the saved layout until an explicit save. Real production dirs `editor-recovery/drafts` and `editor-recovery/legacy-backups` currently exist and are empty.
- History: 60 undo steps (`libs/layout_editor_model.py:HISTORY_LIMIT`); `UNDO`/`REDO` statuses `Undo`/`Redo`.
- Save and use: requires a target event (`Choose the event this frame should be used for`), at least one visible photo layer (`Add at least one visible photo layer before using this frame for capture.`), saves, then assigns. On success `Saved {filename} and assigned it to {name}`; partial failure `Frame saved but could not be assigned: {exc}` (`libs/layout_editor.py:2268-2307`). The event-side reconcile only touches `settings.templates`, preserving unrelated pending form edits (`libs/event_editor_model.py:332-380`; `libs/event_editor.py:699-718`).

### 7.6 Editor keyboard shortcuts

`_on_key_down` (`libs/layout_editor.py:1876-1955`) is active only while the editor is current. While a text field is focused it handles only Cmd+S / Shift+Cmd+S; otherwise:

| Shortcut | Action |
|---|---|
| `Cmd+S` | Save |
| `Shift+Cmd+S` | Save copy |
| `Cmd+Z` | Undo |
| `Shift+Cmd+Z` or `Cmd+Y` | Redo |
| `Cmd+C` / `Cmd+V` / `Cmd+D` | Copy / paste / duplicate |
| `Cmd+A` | Select all |
| `Cmd+N` / `Cmd+O` | New layout / open picker |
| `Delete` / `Backspace` | Delete selection |
| Arrow keys | Nudge 1 px |
| `Shift`+arrows | Nudge 10 px |
| `Esc` | Leave crop mode; close top overlay when overlays are open |

Cmd includes Ctrl/Meta/Super (`modifiers & (ctrl|meta|super|cmd)`), so the mockup can present macOS `⌘` symbols.

### 7.7 Editor overlays

All overlays share the dim backdrop + light card pattern (`libs/layout_editor.py:155-203`):

- `OPEN LAYOUT` list (card 0.78×0.82).
- `IMPORT FRAME (PNG/JPEG)` / `IMPORT IMAGE (PNG/JPEG)`: Path row + `GO`, `FileChooserListView` filtered to png/jpg/jpeg (upper and lower case), selection label `Select an image file`, `CANCEL`/`IMPORT`; errors `Cannot open path: {exc}`, `File or folder not found`, `Select a PNG/JPEG file in this folder` (`:205-313`).
- `DISCARD` confirmations: `Discard unsaved layout changes?` (CANCEL + DISCARD).
- `RECOVER UNSAVED CHANGES?` and `RECOVERY DRAFTS FOUND`.
- `SAVE & USE FOR WHICH EVENT?`: rows `SAVE & USE FOR  {name}[  [ACTIVE]]  ({N} frame(s))`; empty `No events yet. Create an event in the Events workspace first.`; `CANCEL` (`:446-485`).

### 7.8 Editor capability checklist (must not be lost)

Preserve all of these in any v2 frame editor, even if the visual form changes:

- [ ] toolbar: back, import frame, add photo area, add text, undo, redo, save, save copy, save & use.
- [ ] layout identity: name, page size, page presets, DPI handling, duplicate H/V flags (v3 schema).
- [ ] layers: add photo/text/decoration image, select, multi-select, rename, duplicate, delete, reorder (drag + arrows), visibility, lock, opacity, rotation.
- [ ] geometry: x/y/w/h inspector, canvas drag/resize, rotation handle, corner handles, aspect lock, snapping toggle, grid toggle, align left/centre/right/top/middle/bottom, distribute horizontal/vertical, nudge, undo/redo.
- [ ] photo layers: capture source per placement, add capture source, crop pan/zoom, crop reset, fit contain/cover/stretch for artwork.
- [ ] image layers: embedded artwork, replace, fit modes, foreground peek.
- [ ] text layers: content, font, size, colour, line spacing, align, bold, italic.
- [ ] canvas: zoom in/out/fit, pan, crop mode, live artwork preview, page frame rendering.
- [ ] layout file ops: new, open, duplicate, recovery drafts, discard/recover, save, save copy, save & use.
- [ ] legacy import: legacy layouts open in v3 with reference artwork embedded as data URIs; original saved file only rewritten on explicit save, legacy backup kept.
- [ ] dirty guard on back/quit; invalid fields never silently saved.
- [ ] 1024×700 usable: scrollable left header/footer, 240 dp layer list, inspector scroll, three panes.

---

## 8. Events ↔ Frame editor connection

- Event `LAYOUTS` rows assign/unassign filenames; the frame editor's `SAVE & USE FOR WHICH EVENT?` assigns the same way.
- `EDIT LAYOUT` in Events flushes the event form first (invalid timing/branding blocks navigation with the value left intact) and opens the assigned frame or a blank layout (`libs/event_editor.py:720-780`).
- `Frames` tab opens the layout editor without an event context; `SAVE & USE` then asks for the event via the overlay.
- Capturing uses the active event's timing (first/next countdown, confirm/review timeouts — the latter two for the legacy kiosk), not the frame file (`libs/events.py`, `photoboothapp.py:1124-1132`).

---

## 9. Guest kiosk boundary (legacy screens)

The operator app launches the old kiosk from Events → `LAUNCH BOOTH` (`photoboothapp.py:782-786`). These screens are not part of the operator workspace redesign, but a v2 prototype should not accidentally imply they were replaced.

- `START` (`libs/screens.py:300-480`): event branding title (fallback `InfiBooth`), optional subtitle, pulsing `TAP TO START`, version bottom-right, diagnostic icon top-right, QR/layout icon top-left (opens the frame editor), shot-count/events icon next to it. Tap anywhere or Enter/Space → `SELECT_FORMAT`.
- Selection/countdown/confirm/processing screens use translated labels (`translations/en.json`): `{count} photo(s)`, countdown numbers, `PRINT`, `SHARE`, `RETAKE`, processing errors like `Collage creation took too long. Please call an operator.`
- Review (`libs/screens.py:2621-2907`): preview, `RETAKE`, `PRINT` (only when a printer is configured), `SHARE` (only when `app.SHARE`), auto-return progress (default 60 s).
- Success: `Awesome !`, feedback prompt, thumbs up/down, auto-home after 5 s (`:2907-3026`).
- Share popup: `SHARE YOUR PHOTO`, public vs local-network label, QR, `COPY LINK`, honest `SHARING NOT CONFIGURED` (`:3107+`).
- Copying (USB): progress/success/error strings from `copying.*` keys.
- No operator-return control exists on these screens; the kiosk is left by quitting/restarting, and `Esc` only returns toward `START` (`libs/screens.py:189-208`). Do not add a hidden operator escape in the mockup without a product decision.

---

## 10. Real content facts (read-only production data)

Data root: `~/Library/Application Support/PhotoBooth`. It contains `.infibooth.lock`, `config.ini`, `DCIM/`, `editor-recovery/`, `logs/`, `templates/`. `DCIM/events` holds `active_event.json` and two event folders; `DCIM/save/.stats.json`; `DCIM/tmp` has 103 entries.

### 10.1 Events (exact names and settings)

`active_event.json` points at `a61798149c33428d96b5d9041b94ba9f`, updated `2026-10-31T02:50:55Z`.

| Field | `Photo Booth` (`9ecb9e0325df4da7a2412be5a66fe403`) | `Halloween 2026 - Twisted Grin` (`a61798149c33428d96b5d9041b94ba9f`, ACTIVE) |
|---|---|---|
| templates | `fullpage.json`, `strip.json` | `Halloween_Twisted_Grin.json`, `Mantai_Haloween_Strip_Photobooth_Fixed.json` |
| countdown | 5 | 5 |
| filters | false | false |
| share_enabled | true | true |
| print_enabled | false | false |
| public_gallery | false | false |
| branding title | `Photo Booth` | `Halloween 2026 - Twisted Grin` |
| accent | `#007bff` | `#007bff` |

Both events have empty subtitles and no logo. Their authored `templates` order is what the workspace uses for the \"first assigned frame\" fallback; the active event therefore opens on Halloween_Twisted_Grin when no per-event frame is remembered.

Production `config.ini` (excerpt): `[Operator] CAPTURE_MODE = manual`; `[Camera] BACKEND = gphoto2`, `MODEL = Sony ZV-E10 (Control)`, `PORT =` empty, `OPENCV_INDEX = -1`; `COUNTDOWN = 5`; `CAPTURE_TIMEOUT = 15`; `SAVE_TIMEOUT = 30`; `SHARE = True`; `[Sharing] MODE = auto`, `PUBLIC_GALLERY = False`, `WHATSAPP_ENABLED = True`, `EMAIL_ENABLED = False`; `[Events] DATA_DIRECTORY = ./DCIM/events`.

### 10.2 Frames (real files)

| File | Schema | Page | Layers / geometry |
|---|---|---|---|
| `templates/Halloween_Twisted_Grin.json` | v3 | 1080×1920 @300 dpi | 4 layers (below) |
| `templates/Mantai_Haloween_Strip_Photobooth_Fixed.json` | v3 | 1080×1920 | photo `Photo 1` at 52,271; photo **`Photo 3`** at 166,797; photo **`Photo 3`** at 52,1323 (duplicate name in real data); full-page locked `Frame artwork` |
| `templates/Untitled_Layout.json` | v3 | 1080×1920 | 0 layers |
| `templates/fullpage.json` | legacy | 1800×1200 | 1 photo area (90,60,1620,1080); description `Single photo full page format` |
| `templates/strip.json` | legacy | 600×1800 | 3 photo areas (30,30,540,520), (30,583,540,520), (30,1135,540,520); description `Three photos strip format` |

### 10.3 Halloween_Twisted_Grin geometry (must be reproduced exactly)

File: `templates/Halloween_Twisted_Grin.json`; name `Halloween - Twisted Grin (background)`; id `6b549ea0a5f34b4d9dbd78d1f5157eb5`; page `{"width":1080,"height":1920,"dpi":300}`; print flags `duplicate_horizontal=false`, `duplicate_vertical=false`; one embedded artwork asset `0d3d9601e7846945`.

| Layer | Type | Name | x | y | w | h | Notes |
|---|---|---|---|---|---|---|---|
| 0 | image | `Original Halloween artwork` | 0 | 0 | 1080 | 1920 | visible, locked, fit `stretch`, embedded asset |
| 1 | photo | `Photo 1` | 52 | 271 | 860 | 486 | source 0, crop `{x:0.5,y:0.5,zoom:1}` |
| 2 | photo | `Photo 2` | 166 | 797 | 860 | 486 | source 1, same crop |
| 3 | photo | `Photo 3` | 52 | 1323 | 860 | 486 | source 2, same crop |

Facts a mockup should honour: 3 photo areas, all 860×486 (≈79.6 % × 25.3 % of the page); the middle opening is offset 114 px right of the other two; the artwork is a locked full-bleed background layer; the file embeds its artwork, so it opens without external asset paths.

### 10.4 Sessions in the active event

`DCIM/events/a61798149c33428d96b5d9041b94ba9f/sessions` has **101** session directories:

- status: **93 completed, 8 abandoned**;
- frames: **55** `Halloween_Twisted_Grin.json`, **46** `Mantai_Haloween_Strip_Photobooth_Fixed.json`;
- captures per session (retakes included): 3 → 65 sessions, 4 → 19, 5 → 9, 2 → 3, 6 → 2, 1 → 1, 7 → 1, 0 → 1.

This is real evidence that \"N capture(s)\" in Sessions is **total originals including retakes**, while `3 / 3` is the source completion count. A representative completed manifest (`sessions/038a22a176a541a694abb88e5fc1542f/session.json`) has: `schema_version 1`, `id`, `event_id`, `event_snapshot`, `created_at`/`updated_at` UTC ISO, `status: completed`, `format: Halloween_Twisted_Grin.json`, `device: {"backend":"gphoto2","model":"Sony ZV-E10 (Control)","port":"usb:001,001"}`, three captures `{original: originals/0N.jpg, working: working/0N.jpg, source: N, take: N+1}`, `outputs: [{kind: collage, path: outputs/collage.jpg}]`, `generation: 7`, `share: {token, created_at, expires_at: null, revoked: false}`, `deliveries: []`, `layout_file: layout.json`, `source_selection: [0,1,2]`. Session folders also contain `layout.json` (the frozen frame), `originals/`, `working/`, `outputs/`.

### 10.5 Camera state (current)

Configured: backend `gphoto2`, model `Sony ZV-E10 (Control)`, empty port. The latest production log (`logs/photobooth_26-11-01_2.txt:59-73`) records:

```
camera initialization failed: No tethered camera matches MODEL='Sony ZV-E10 (Control)' PORT=None. Detected cameras: none.
camera unavailable: … Detected cameras: none. Clear [Camera] PORT (recommended after replugging) or set the current port/model; the built-in webcam is not used when a tethered camera is selected.
```

So the UI's realistic default today is **camera unavailable**, with capture blocked but Frames/Events/Sessions/saving still usable. Camera hardware behaviour (capture, retake, live preview) was not re-verified in this task.

---

## 11. Contract vs implementation mismatches

Binding contract: `docs/contracts/OPERATOR-WORKSPACE.md` (1.3.0). The following are the places where the code (or the shipped UI) does not match it. These matter because the mockup should show the contract's intent **or** deliberately expose the gap — not silently pick one.

| # | Contract expectation | Implementation reality | Evidence | Designer implication |
|---|---|---|---|---|
| 1 | Countdown/retake should distinguish a retake (`Photo N` vs retaking). | The UI reads `snapshot.get("retaking")`, but `snapshot()` never returns a `retaking` key. The branch is dead: overlay always says `Photo N`. | `libs/operator_workspace.py:593` vs `libs/operator_capture.py:910-936` | If v2 shows `Retaking 2`, it is a product change or must be paired with a controller key. Flag it, don't hide it. |
| 2 | Contract phase list includes `cancelling` as a visible state. | `busy` excludes `cancelling` (`phase in ('countdown','capturing','saving')`), so no `Cancelling…` overlay; the primary text falls through to `Capture next` / `Finish & next`; the preview shows review/live while cancellation settles. Cancel/retake are disabled. | `libs/operator_workspace.py:589-604`; `libs/operator_capture.py:41, 760-834` | v2 needs an explicit \"Cancelling…\" feedback state (or the operator sees a stale-looking screen). |
| 3 | \"One focus-aware keyboard dispatcher\" for the app. | The layout editor installs its own `Window.bind(on_key_down/on_key_up)` in addition to `ScreenMgr`'s binding. It works only because `ScreenMgr` returns False for editors; it is a second root. | `libs/screens.py:181-182`; `libs/layout_editor.py:1380-1384` | Keep the visual shortcut hints, but don't claim a single dispatcher unless the code is consolidated. |
| 4 | Close/Cmd+Q uses the common `Save / Discard / Cancel` labels. | The quit overlay is titled `Unsaved changes` and uses `Save & quit / Discard & quit / Cancel`; the session guard uses `Finish session / Cancel session / Stay`. | `photoboothapp.py:742-747`; `libs/operator_workspace.py:1196-1204` | The session guard matches the contract; the document quit dialog's labels differ (semantics match). |
| 5 | Sessions shows the finished collage/original count. | It shows `Captures: N`, `Recorded outputs: N`, `Outputs:`, `Final collage: … (available)`; it does not label a count of camera originals. Rows show `N capture(s)`, which includes retakes. | `libs/operator_views.py:485-561`; real session stats in 10.4 | If v2 adds \"3 photos / 5 originals\", that is new information design, not just a reskin. |
| 6 | App launch opens the operator workspace even without camera. | Code does (`photoboothapp.py:293-316`), but the installed app is 1.4.1 build `6fa011a`; this checkout includes post-1.4.1 mockup docs (commit `03b1d93`). I could not verify the installed binary's launch screen. | Handoff; `photoboothapp.py` | Prototype against source-of-truth code, not the installed build, unless the Lead confirms they match. |
| 7 | Frame editor must keep every v3/legacy capability at 1024×700. | Code comments confirm the 1024×700 fix (scrollable header/footer, 240 dp layers) but there is no automated editor-at-1024 geometry test; only behaviour tests. | `libs/layout_editor.py:1448`; `test/test_layout_editor_kivy.py` | Mockups must show the 1024×700 editor explicitly; verification gap remains. |
| 8 | Snapshot contract keys. | All documented keys are present (phase, mode, event id/name, format idx/filename, required captures, selection, taken, selected source/path, countdown, camera ready/message, error, save_error, saved session id, outputs, can_*, busy). | `libs/operator_capture.py:910-936` | Safe to build mock data from the snapshot schema. |

Additional code/UI quirks worth knowing (not contract disputes):

- Idle highlights `Photo 1` because `selected` defaults to 0 (`libs/operator_workspace.py:578-579`).
- After a successful save the rail collapses to `0 / 0` with no tiles (controller clears `required_captures`), while the notice says photos were saved (`libs/operator_capture.py:834-850`).
- The cancel confirmation repeats its title in the body: `Cancel this session?` / `Cancel this session? Camera originals are preserved; …` (`libs/operator_workspace.py:816-829`).
- The workspace `Window.bind(size=...)` handler is removed on exit and never rebound; after returning from an editor the workspace may not resize correctly (`libs/operator_workspace.py:1033, 1056-1058, 1041-1049`).
- The Event editor has no keyboard shortcut for Save/Launch (buttons only), unlike the frame editor.
- `SAVE` is never disabled even when the document is clean; pressing it writes the file again.

---

## 12. Gaps, uncertainties and things not verified

### 12.1 Verified by evidence

- All strings/labels/line numbers above were read from source at HEAD.
- Controller phase rules, booleans, retake/finish/cancel semantics: source + real session manifests + opt-in widget tests (`test/test_operator_workspace_regressions.py`, `test/test_operator_views_kivy.py`, `test/test_operator_panel_layout.py`, `test/test_session_lifecycle_kivy.py`, `test/test_operator_capture.py`).
- Real event names, frame files/geometry, session counts/statuses, production camera configuration: read-only data under `~/Library/Application Support/PhotoBooth`.
- Last-launch camera failure: production log quoted in 10.5.

### 12.2 Not verified / cannot verify without running the app

- Current visual rendering: colours are constants and layout values are dp/sp numbers, but no screenshots of the current UI were taken, and no app launch was permitted.
- Live camera behaviour: no ZV-E10 was attached; capture/retake/live-preview flows are code- and test-inferred. The last production log shows no camera detected.
- Installed 1.4.1 build (`6fa011a`) versus HEAD: cannot confirm the installed app matches this source; the checkout contains newer docs-only commits. Treat source as the design target but confirm with the Lead.
- macOS-specific behaviour: Cmd+Q path, Gatekeeper/signing, Retina scaling (the code notes the Kivy size getter uses drawable pixels on Retina, `libs/operator_workspace.py:1044-1046`), actual font availability/rendering.
- Printing and sharing end-to-end: `SHARE = True` but `PUBLIC_GALLERY = False`, and no guest server was running; QR/sharing flows are code-inferred.
- Behaviour of the app at window sizes below 1024×700 (minimum is only enforced when entering the workspace).
- Exact timing of the 0.12 s refresh and draft debounce under load.
- No destructive or packaging commands were run; no test suite was executed.

### 12.3 Things a designer may reasonably ask that the code cannot answer

- Whether the operator wants a visible \"session saved\" confirmation beyond the green notice (code stops at the notice).
- Whether the kiosk should remain reachable from the operator shell (currently only Events → Launch Booth; no return).
- Whether legacy sessions should support QR/share (code disables sharing for non-completed/legacy).
- Whether the `Frames` tab should be a library rather than jumping straight into the editor (currently it jumps).

---

## 13. What a designer must show (minimum state set)

Each item should exist as a designed state or an explicitly annotated omission. Grouped by surface; \"real content\" means use the Halloween frame/event from Section 10 rather than lorem ipsum.

### 13.1 Workspace shell

1. Default workspace, Capture tab active, real event `Halloween 2026 - Twisted Grin`, frame `Halloween - Twisted Grin (background)`, mode `One photo at a time` (production) or `Automatic sequence` (code default), camera **unavailable** (current reality).
2. Header status message visible (e.g. `Photos: Framed photos + Camera originals, grouped by event.`), then collapsed.
3. Session guard overlay: `Session in progress` with `Finish session` / `Cancel session` / `Stay`, reachable from a tab click during an unfinished session.
4. Quit overlay: `Unsaved changes` with `Save & quit` / `Discard & quit` / `Cancel`.

### 13.2 Capture page

5. Ready / empty session: `0 / 3`, three tiles, live preview, `Start sequence` (auto) or `Capture first photo` (manual).
6. Camera unavailable: placeholder text + detail, disabled primary, note `Connect your camera to start…`.
7. Countdown: live preview visible, overlay `Photo 1` + countdown, disabled primary, cancel available.
8. Capturing: `Capturing…` overlay, black preview area, disabled primary.
9. Manual wait after one shot: `1 / 3`, `Capture next`.
10. Review all taken: `3 / 3`, selected still (`Review · Photo 3`), `Finish & next`, retake enabled, `Show live preview` visible.
11. Review with live preview (no tile selected): `3 / 3`, live preview, retake disabled, `Finish & next`.
12. Saving: `Saving…` overlay, disabled primary/cancel, note about keeping the session open.
13. Save error: `Retry save`, intact-photos note, error notice, cancel still available.
14. Cancel confirmation: title `Cancel this session?`, body with originals preserved, actions `Cancel session` / `Keep session`.
15. Saved: green notice `Saved: framed photo + camera originals.` and `0 / 0` (current code) — decide whether v2 keeps the reset rail.
16. Reconnecting/camera-lost mid-session.
17. No events / no frames (empty data) and a frame with 0 placements (disabled primary, `No frame selected`).

### 13.3 Sessions page

18. Empty: `No sessions yet.`
19. Populated: rows with `created  |  status` and capture counts, first row selected, details pane, finder enabled, sharing disabled (`Sharing is disabled on this booth.` in this config).
20. Sharing configured: `SHOW QR / SHARING` enabled + QR popup (`SHARE YOUR PHOTO`).
21. Legacy session selected: read-only notice, folder name.
22. Read problem/diagnostic: `{n} shown - {k} read problem(s)`.
23. Long details scrolled (collage available, source selection, frozen layout).

### 13.4 Camera page

24. Connecting (`Connecting to {model}…`).
25. Ready with model/backend/port (use `Sony ZV-E10 (Control) · gphoto2`).
26. Unavailable with long message wrap and `RETRY CONNECTION`; current real state.
27. Advanced expanded with `Backend`, `Model`, `USB port`, `Webcam index`, `SAVE + RECONNECT`.

### 13.5 Events editor

28. No events / storage unavailable.
29. Event selected with real `Halloween 2026 - Twisted Grin`, layouts assigned `[x]`, preflight `READY TO LAUNCH` (or `AUTHORING OK …` if camera unchecked).
30. Unsaved changes + `UNSAVED CHANGES` discard overlay.
31. `NEW EVENT` overlay.
32. Blocked editing during an active session (status message).

### 13.6 Frame editor

33. Default: new 600×1800 strip, 0 layers, empty canvas, `No layer selected`, `Ready`.
34. Real Halloween frame opened: artwork background + three 860×486 photo layers, no selection.
35. Selected photo area: selection handles, inspector photo group (`Photo 3`, crop fields, `CROP MODE`).
36. Multi-select: two layers, align/distribute active.
37. Dirty: `Halloween_Twisted_Grin.json *` in state label, back discard confirm.
38. Locked layer selected: inspector disabled, `(locked; unlock in Layers)`.
39. Crop mode: `CROP ON`, crop overlay, wheel/zoom hint.
40. Import frame overlay and recovery prompt (`RECOVER UNSAVED CHANGES?`), event target overlay (`SAVE & USE FOR WHICH EVENT?`).
41. Editor at 1024×700 and 1280×800 (three panes, scrollable left header/footer, 240 dp layer list, inspector scroll).
42. Legacy frame opened (`fullpage.json` or `strip.json`) and converted in-memory; save backs up original.

### 13.7 Kiosk (only if the prototype covers the launch destination)

43. Start screen with real branding, `TAP TO START`, version, operator icons.
44. Review screen `RETAKE` / `PRINT` / `SHARE` (print disabled in this config, share enabled).

---

## 14. Quick reference: labels and shortcuts

### 14.1 Labels that must be exact

- Shell: `InfiBooth`, `Capture`, `Frames`, `Events`, `Sessions`, `Camera`, `Open photos`, `Current session`, `Frame`, `Edit frame`, `Photo 1…N`.
- Capture: `Event`, `Frame`, `Capture mode`, `Automatic sequence`, `One photo at a time`, `Camera setup`, `Show live preview`, `Live camera preview`, `Camera unavailable`, `Connecting to the selected camera…`, `Start sequence`, `Capture first photo`, `Capture next`, `Finish & next`, `Saving…`, `Retry save`, `Retake selected photo`, `Cancel session`, `Cancel this session?`, `Keep session`, `Session in progress`, `Finish session`, `Stay`.
- Sessions: `Sessions`, `All events`, `REFRESH`, `OPEN IN FINDER`, `SHOW QR / SHARING`, `Active`, `Completed`, `Abandoned (interrupted)`, `Legacy session (read-only)`.
- Camera: `Camera`, `Camera ready`, `Camera not available`, `RETRY CONNECTION`, `ADVANCED`, `Selected camera:`, `SAVE + RECONNECT`, `Advanced selection`.
- Events: `EVENTS`, `BACK`, `SAVE`, `ACTIVATE`, `LAUNCH BOOTH`, `NEW`, `DUPLICATE`, `RENAME`, `SETTINGS`, `TIMING`, `BRANDING`, `LAYOUTS`, `PREFLIGHT`, `READY TO LAUNCH`, `AUTHORING OK - fix launch blockers before capturing:`, `NOT READY`, `EDIT LAYOUT`, `FILTERS: ON/OFF`.
- Editor: `FRAMES`, `Import frame...`, `Add photo area`, `Add text`, `UNDO`, `REDO`, `SAVE`, `SAVE COPY`, `SAVE & USE`, `STRIP 2x6`, `FULL PAGE`, `LAYERS`, `SHOW/HIDE`, `LOCK`, `DUP`, `DELETE`, `NEW`, `OPEN`, `DUPLICATE`, `RECOVERY`, `SNAP ON`, `GRID OFF`, `LOCK RATIO`, `FG PEEK`, `CROP`, `ARRANGE`, `No layer selected`, `Apply position & size`, `APPLY CROP`, `CROP MODE (drag to pan, wheel to zoom)`, `APPLY TEXT`, `OPEN LAYOUT`, `RECOVER UNSAVED CHANGES?`, `SAVE & USE FOR WHICH EVENT?`.
- Dialogs: `Unsaved changes`, `Save & quit`, `Discard & quit`, `Discard unsaved layout changes?`, `Discard unsaved event changes?`.

### 14.2 Shortcuts

| Context | Keys |
|---|---|
| Capture page | Enter/Space primary; `r` retake; Esc cancel confirmation; Esc closes overlay |
| Editor | ⌘S save; ⇧⌘S save copy; ⌘Z undo; ⇧⌘Z or ⌘Y redo; ⌘C/⌘V/⌘D copy/paste/duplicate; ⌘A select all; ⌘N new; ⌘O open; Delete/Backspace delete; arrows nudge 1 px; Shift+arrows nudge 10 px; Esc leaves crop/overlay |
| Guest kiosk | Enter/Space advance; Esc toward START |
| Event editor | none |

---

## 15. Evidence index (primary sources)

Code:

- `libs/operator_capture.py` — controller, phases, countdown, capture/retake/finish/cancel, snapshot.
- `libs/operator_workspace.py` — workspace shell, capture view, overlays, guard, keyboard.
- `libs/operator_views.py` — sessions and camera views, sharing status, navigation guard.
- `libs/sessions.py` — session manifest and store.
- `libs/operator_session.py` — frozen layout + real collage render.
- `libs/operator_preferences.py` — capture mode and per-event frame memory.
- `libs/layout_editor.py` / `libs/layout_editor_model.py` / `libs/editor_recovery.py` — frame editor.
- `libs/event_editor.py` / `libs/event_editor_model.py` — events editor.
- `libs/screens.py` — kiosk screens, screen manager, keyboard dispatch.
- `photoboothapp.py` — launch, quit guards, operator adapters, camera/share status.
- `libs/app_paths.py`, `libs/photo_exports.py`, `libs/events.py` — data paths, export, event defaults.
- `translations/en.json` — flat 150-key dictionary for kiosk labels.

Contract/docs:

- `docs/contracts/OPERATOR-WORKSPACE.md` (binding, 1.3.0).
- `docs/design/UI-UX-HANDOFF.md` (brief, invariants, rejected v1 diagnosis).
- `docs/design/ui-overhaul-2026-11-03/` (rejected v1 mockups).

Data:

- `~/Library/Application Support/PhotoBooth/config.ini`
- `~/Library/Application Support/PhotoBooth/DCIM/events/active_event.json`
- `~/Library/Application Support/PhotoBooth/DCIM/events/<event>/event.json`
- `~/Library/Application Support/PhotoBooth/DCIM/events/<event>/sessions/<id>/session.json`
- `~/Library/Application Support/PhotoBooth/templates/*.json`
- `~/Library/Application Support/PhotoBooth/logs/photobooth_26-11-01_2.txt`

Tests consulted (opt-in Kivy tests are skipped by default):

- `test/test_operator_workspace_regressions.py`
- `test/test_operator_views_kivy.py`
- `test/test_operator_panel_layout.py`
- `test/test_operator_capture.py`
- `test/test_session_lifecycle_kivy.py`
- `test/test_layout_editor_kivy.py`
- `test/test_layout_editor_model.py`, `test/test_layout_document.py`, `test/test_layout_backcompat.py`

---

*Prepared as read-only research. No product files were changed. The only written file is this inventory.*
