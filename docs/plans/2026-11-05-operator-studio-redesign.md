# Implementation plan: approved operator studio redesign
Approved by user on 2026-11-05: implement the five mockups in this chat's outputs folder. Worktree: feat/operator-studio-redesign at work/infibooth-redesign.

## Boundaries
Keep Python/Kivy, camera/capture controllers, stores, schemas, renderer, defaults, recovery, guards and existing actions. No fake production photos/status or speculative controls. Match the approved design using real content and supported controls. Keep native window chrome rather than drawing mock traffic lights. Preserve light-theme compatibility.

## Phases
1. Shared presentation: libs/ui_v2.py and libs/operator_header.py. Apply graphite/periwinkle tokens, stable readable type, rounded compact controls, smaller brand/navigation, truthful camera status. Keep version and photo-folder access discoverable. Low risk; baseline tests first.
2. Frame editor: libs/layout_editor.py. Compact document actions, named layers without per-row button grids, center-dominant artboard, contextual inspector and discoverable existing secondary tools. Preserve all handlers and validation. Medium risk; widget/editor tests and both-size screenshots.
3. Capture: libs/operator_workspace.py. Compact selectors, narrow session rail, large preview, short horizontally scrolling filmstrip, single progress readout and fixed clear primary actions. Preserve every controller callback and state predicate. Medium risk; tests covering compact geometry, capture recovery and navigation.
4. Events: libs/event_editor.py. Event browser plus sectioned detail editor with visible save/use actions, preserving every field, validation and draft guard. Medium risk; event model and widget tests.
5. Sessions/Camera: libs/operator_views.py. Visual archive contact sheet backed only by real outputs, selected detail preview, and preview-led camera setup with advanced disclosure. Preserve read-only archive, sharing and reconnect behavior. Medium risk; archive/camera widget and behavioral tests.
6. Verify and deliver: full safe suite; opt-in widget suite; real Kivy screenshots for all five screens at 1280x800 and 1024x700 with isolated sample data; independent spec review then Python quality review. Address material issues. Record design tokens/docs, build a versioned .app and inspect self-test/package when supported. Save user-facing artifacts in outputs.

## Checks
Use /Users/rejuvenation/py-photobooth-simple-macos/.venv/bin/python and KIVY_NO_FILELOG=1. Isolate PHOTOBOOTH_DATA_ROOT for native screenshot/build smoke tests. No physical-camera claims without hardware testing.
New nontrivial UI behavior gets a focused failing regression first, then the implementation. Do not test constants by mirroring them.
No new dependencies. Existing installed fonts first. No changes to the installed /Applications app or the user's production data.

