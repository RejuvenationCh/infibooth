# InfiBooth 2.0 — Phase 0 audit

Date: 2026-11-04
Source of truth: `design.md`, `restrictions.md`, `deepseek_prompt.md` (copied to the repo root).

## 1. Framework and runtime

- Native Python/Kivy desktop app; entry point `photoboothapp.py`, `ScreenMgr` in `libs/screens.py`.
- macOS packaging in `packaging/`; bundle id `local.photobooth.app`; ad-hoc signing only.
- Existing fonts: Montserrat (UI), Hugeicons (icon font). Kivy widget construction is imperative; no React/browser layer.
- Supported operator layouts today: 1024×700 minimum and 1280×800; window minimum is set by `OperatorWorkspaceScreen`. Fullscreen support now exists via `libs/display_settings.py`, `photoboothapp.py`, and F11.

## 2. Screen ownership and state

| Area | Screen/view | State owner / entry point |
|---|---|---|
| Shell | `OperatorWorkspaceScreen` in `libs/operator_workspace.py` | `ScreenMgr`, active event from `EventsStore` |
| Capture | `CaptureWorkspaceView` in `libs/operator_workspace.py` | `libs/operator_capture.py` (`OperatorCaptureController`), `libs/sessions.py` |
| Frame Editor | `LayoutEditorScreen` in `libs/layout_editor.py` | `libs/layout_editor_model.py`, `libs/layout_document.py` |
| Events | `EventEditorScreen` in `libs/event_editor.py` | `libs/event_editor_model.py`, `libs/events.py` |
| Sessions | `SessionsView` in `libs/operator_views.py` | `libs/sessions.py` (read-only) |
| Camera | `CameraView` in `libs/operator_views.py` | `libs/camera_settings.py`, `libs/camera_setup.py`, app camera backend |
| Theme/display | `libs/ui_v2.py`, `libs/display_settings.py` | `config.ini` `[Operator] THEME`, `[Global] FULLSCREEN` |

Camera backend, gphoto2 transport, model/port matching and capture commands stay untouched. Rendering stays in `libs/layer_renderer.py` / `libs/template_collage.py`; session persistence stays in `libs/sessions.py` / `libs/operator_session.py`.

## 3. Reusable UI inventory

`libs/ui_v2.py` now contains a themeable token set, OFL fonts, `PaperButton`, `TabButton`, `Panel`, spinner/input styling and type scaling. It was created for the previous visual direction; it is being retained only as a primitive layer and re-pointed at the InfiBooth 2.0 dark tokens. Paper-specific styling and copy are being removed from page code.

Existing widgets in `libs/kivywidgets.py` (`RoundedButton`, labels, text inputs) remain compatible. No new dependency is needed.

## 4. Test and evidence baseline

- Default suite (before this spec): 1263–1266 passed, 98 skipped.
- Opt-in Kivy widget suite: 1360–1363 passed, 1 skipped, including capture geometry at 1024×700/1280×800 and both densities.
- Native screenshot modes: `photoboothapp.py --operator-screenshot` (real shell + synthetic camera in an isolated data root), `libs/operator_screenshot_mode.py`, plus temporary harnesses for editor/pages.
- Physical Sony ZV-E10 capture is **not verified**: the camera is not currently detected. Disconnected UI is testable; physical capture remains an explicit unverified item.

## 5. Risk register

1. **Domain drift while restyling** — highest risk. Mitigation: only touch view/theme modules; keep controller, session, renderer and store APIs intact; run targeted tests after each page.
2. **Tiny-type regressions** — the current tree still contains many 6–9 px captions. Mitigation: enforce 12 px floor for functional text, 13–14 px controls, 20–24 px headings; audit screenshots at 1024/1280.
3. **Editor fixed pane geometry** — the editor has three dense panes and a 10-control toolbar. A tool rail and larger type can overflow. Mitigation: resizable/scrollable panes, compact context bar, test at 1024 and 1280.
4. **Events IA gap** — current Events is a three-column editor, not a project launcher. Mitigation: add a launcher/landing with real event data before the workspace form; do not invent covers.
5. **Fullscreen/display scaling** — the host display is 1280×800, so 1512×982/1920×1080 windows cannot be captured locally. Mitigation: scale typography from the real window height and validate layout math; report the host limitation honestly.
6. **Synthetic camera in screenshots** — only screenshot mode uses `FakeOperatorCamera`. Production never fakes a feed. Mitigation: keep `FakeOperatorCamera` isolated, label every screenshot as synthetic.
7. **Read-only archive** — never write or regenerate session outputs. Mitigation: Sessions work stays presentation-only; no store mutations.
8. **Theme switch** — current implementation requires restart. Acceptable for Phase 1 if copy says so; revisit live re-theme only if safe.

## 6. Implementation plan (bounded phases)

1. **Foundation** — dark neutral tokens matching the spec, Montserrat/Plex Mono type roles, readable 12–14 px control scale, dark default; shell/nav with real active-event and camera context; fullscreen. Remove paper-theme signatures from shared chrome.
2. **Frame Editor** — dark Photoshop-style workspace: document bar, compact context bar, left tool/layer region, central artboard, layers + contextual properties, readable numeric fields. Preserve every existing action and shortcut.
3. **Capture** — camera-first dark workspace: live view dominant, real camera state, dynamic N-of-N progress, large primary action, retake/finish/cancel semantics, error/disconnected states, filmstrip. No fake feed in production.
4. **Events + Camera** — project-style event launcher/workspace using real events and frames; Camera connection summary with collapsible diagnostics and honest unavailable state.
5. **Sessions** — image-first read-only contact sheet + large preview + details; preserve statuses, timestamps, frozen layouts, share-expired state.
6. **Verification + delivery** — targeted widget tests, full suite, native screenshots, packaging/install, phase report with deferred items.

## 7. What is explicitly deferred

- Guest/Booth mode (optional Phase 6 in the brief).
- Live theme switching without restart.
- Any camera backend, capture protocol, renderer, schema or archive mutation.
- 1512×982/1920×1080 pixel screenshots on this host; layout scaling is verified at the host size and with simulated scales.
