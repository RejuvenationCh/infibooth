# Operator workspace implementation contract (1.3.0)

Authoritative for the approved operator UX. Read `APPROVED-SCOPE.md`,
`prototype/UX-DESIGN.md`, `IMPLEMENTATION-PLAN.md` and `ACCEPTANCE.md` in
`/Users/rejuvenation/Data C (General)/Projects/Personal/Photobooth/infibooth-deepseek-handoff/`.
Domain rules override prototype shortcuts. Keep Kivy and existing subsystems; no browser/webview.

## Session manifest additions (owner: sessions-eng; backward compatible)

Existing `libs/sessions.py` schema stays `SESSION_SCHEMA_VERSION = 1`. Add optional fields,
absent on old manifests and preserved without rewriting until an operator session changes them:

- `captures[i]` may additionally contain `source` (non-negative int) and `take` (positive int).
  Physical capture history remains append-only; never overwrite an original.
- `source_selection`: list[int] where index is the logical source (0..capture_count-1) and the
  value is an index into `captures`. Missing for legacy manifests => identity selection
  `[0, 1, ..., min(captures)-1]` for the captures that exist. Invalid indexes are rejected by
  validation; selection never changes required capture count.
- `layout_file`: optional safe relative filename inside the session directory (e.g. `layout.json`)
  pointing at the frozen v3 layout snapshot. Absent for legacy manifests. Never an absolute path.
- Validation must accept old manifests unchanged and reject path traversal/bad indexes. No bulk
  migration.

`Session` methods (exact names for the controller/UI):
`source_selection` property, `set_source_selection(source, capture_index)`,
`selected_capture(source) -> dict|None`, `selection_paths() -> list[str]` (working image path per
source, ordered by source), `set_layout_file(filename)`, `layout_path() -> Path|None`.
Persist through the existing atomic `save()`.

`libs/operator_session.py` (new, owner: sessions-eng): `freeze_layout_for_session(session,
template_path)` converts the live template through `layout_document.load_document(
source_filename=<absolute template path>)`, embeds any referenced legacy artwork bytes into v3
assets (no absolute paths in stored JSON), writes a canonical v3 `layout.json` atomically inside the
session directory, calls `session.set_layout_file('layout.json')`, and returns the document. This
freezes event + exact layout contents, including legacy relative artwork. Keep embedded data URIs
and v3 docs unchanged except canonical storage. Missing artwork must surface a clear error rather
than silently freezing a blank frame.

`render_frozen_collage(session, output_path, for_print=True)` renders `layout_path()` with
`selection_paths()` through the real `TemplateCollage` (same renderer as final output) and returns
the output path. No second renderer.

## OperatorCaptureController (new `libs/operator_capture.py`, owner: sessions-eng)

`OperatorCaptureController(app, clock)`; `clock` is Kivy Clock in production, deterministic in tests
(`schedule_once(callback, delay)`, `unschedule(event)`). Ordinary class, no framework/event bus.

Public methods: `begin(format_idx, mode='auto')`, `start_sequence()`, `capture_next()`,
`retake(source)`, `select_source(source)`, `set_mode(mode)`, `finish()`, `retry_save()`,
`cancel()`, `close()`, `snapshot()`.

`snapshot()` returns a plain dict:
`phase` (`idle|countdown|capturing|manual_wait|review|reconnecting|saving|save_error|cancelling`),
`mode` (`auto|manual`), `event_id`, `event_name`, `format_idx`, `format_filename`, `required_captures`,
`source_selection`, `taken` (list bool), `selected_source`, `selected_path`, `countdown`,
`camera_ready`, `camera_message`, `error`, `save_error`, `saved_session_id`, `outputs`, plus action
booleans (`can_start`, `can_capture`, `can_retake`, `can_finish`, `can_retry`, `can_cancel`) and
`busy`. `taken`/selection reflect durable capture registration only, never a UI placeholder.

Modes: auto is default; auto takes exactly required captures sequentially with `get_countdown(0)`
then `get_countdown(1..)` (existing bounds/fallbacks); manual takes exactly one per command with the
same countdown semantics. No per-photo confirmation. Duplicate/key-repeat commands are rejected by
phase guard. No inactivity reset.

Retake: requires selected/taken source; preserves previous selection until the new capture is
durably registered, updates only that source and every linked placement via the frozen layout;
all old originals stay byte-identical. Failure keeps previous selection and enters a clear error
state. A late/stale worker cannot promote into another session (use session generation/process
token; do not kill threads).

Capture adapter methods expected on `app` (Lead implements; tests use fake app):
`operator_begin_session(format_idx) -> session` (start_session + freeze_layout_for_session + snapshot
timing/mode), `operator_capture(session, source) -> None` (starts one async capture; unique physical
output path; records source/take; must not mark success until manifest registration succeeds),
`operator_capture_state() -> {'running','error','capture_index'}` (poll), `operator_finish_session(
session, output_paths) -> {'session_id','outputs'}` (retryable, no clearing on failure),
`operator_cancel_session(session)`, `get_countdown(shot_idx)`, `get_camera_status()`,
`operator_select_paths(session)` (delegates `session.selection_paths()`), and the existing event/session
stores. Controller may call `app.operator_reload_layouts()` after success.

Finish: one save operation at a time; render from frozen layout + current selections through
`render_frozen_collage` into a staging path, commit outputs atomically, complete session, only then
clear/advance. Failure => `save_error`, same session/selections, `retry_save()` retries without
recapture; duplicate finish rejected. Save works without camera. Successful finish reports
committed session id/outputs; no premature "next".
Cancel: confirms in UI, settles/serializes the native operation, preserves originals, marks session
abandoned; never delete originals.

## App lifecycle integration (owner: Lead; narrow edits in photoboothapp.py/screens.py)

- Default app launch opens `OPERATOR_WORKSPACE` even when camera is unavailable; camera absence
  blocks new capture/retake only, not authoring/history/saving existing photos.
- App adapter methods above, using existing `trigger_shot`/`_capture_shot` machinery; unique
  per-capture output names; manifest registration failure must surface as capture failure.
- Freeze event snapshot + layout at begin; session retains exact layout path. Later template edits/
  deletion do not affect running session.
- Retryable finish must not use `_complete_active_session()`'s failure-clearing path; successful
  commit only clears `_active_session`. Preserve `on_stop` lock ownership and existing stale guards.
- `OperatorWorkspaceScreen` owns Capture/Frames/Events/Sessions/Camera navigation. Frames/Events may
  host/reuse the existing native editors; Sessions/Camera are native views. No browser.
- One focus-aware keyboard dispatcher; Space primary capture only outside text/select/modal/editor;
  Cmd+S flush in editor; close/Cmd+Q uses common Save/Discard/Cancel and Finish/Cancel/Stay guards.
- No inactivity timers for operator capture/editor. No auto-return home.

## Frame editor (owner: editor-eng)

Recompose existing `libs/layout_editor.py` into one toolbar + left named layer list + centre
EditorCanvas + right contextual inspector. Preserve every existing v3/legacy capability
(photo/image/text, source reuse, rotation, lock/visibility, reorder, multi-select, page presets/custom,
zoom/pan, snap/grid, history, save-copy, duplicate, recovery, artwork import/transparency). Flush and
validate pending inspector values before Save/Save-copy/Apply, including Cmd+S while a field is
focused; invalid values must not save old geometry. `Save & use for event` flushes, saves, then
reconciles an open event draft's assignment without losing unrelated pending fields; saving that
draft later must not revert it. Keep proof from the real renderer.

## Sessions/Camera views and navigation (owner: web-eng, files new `libs/operator_views.py`)

Native Kivy widgets/views only; no app lifecycle edits.
- Sessions: real `SessionStore.list_sessions/get` (plus legacy records if exposed), newest first,
  event filter, status (active/completed/abandoned), finished collage/original count, read-only
  browse, safe "Open in Finder" for existing paths; corrupt/absent records isolated, browsing never
  mutates/renames/deletes. Show genuine errors, no invented statuses. Existing sharing/QR reachable
  via current app state when configured, honest unavailable state otherwise.
- Camera: friendly selected model/backend/status, Retry connection, Advanced settings (backend/
  model/port/OpenCV index) reusing `camera_setup`/app methods; selected device never replaced by
  webcam; camera absence does not block authoring/history/save.
- Navigation guard helper: one loss-prevention decision API for dirty frame/event and unfinished
  session, usable by workspace close/Cmd+Q. No duplicate global keyboard roots.

## Packaging (owner: installer-eng; Lead final GO)

Version 1.3.0 (unless project versioning objects), build id = clean source commit, bundle identity
and data root unchanged, hidden imports for new modules, no prototype/test/user data in bundle,
DMG/ZIP/checksums/metadata refreshed, ad-hoc signing unless real Developer ID/notary credentials are
configured. Evidence must distinguish synthetic/real hardware and signing state.
