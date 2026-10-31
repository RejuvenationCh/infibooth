# InfiBooth 1.3.3 frame import / operator UX

Scope: user reported Finder artwork drops did nothing and frame authoring was confusing.
No camera settings, renderer rewrite, sharing expansion or new dependencies.

## Root causes and changes

- No Window.on_drop_file handler existed. One app-lifetime handler now accepts native
  filesystem paths, routes workspace drops through the existing live-session guard,
  imports into Frames, and leaves other editors in place. Shutdown unbinds it.
- Import frame embeds original PNG/JPEG bytes, uses image dimensions, scales existing
  layers and preserves photo source assignments. True transparency places a locked
  overlay above photos; opaque images become a locked background. Reimport replaces
  full-page locked artwork in one Undo step. Add decoration image retains generic imports.
- Import frame, Add photo area, a persistent Finder-drop/next-step hint, Capture labels,
  Size px and Apply position & size explain the intended sequence in existing styling.
- Locked artwork is skipped by canvas hit-testing but remains selectable/unlockable
  from Layers. Its inspector is disabled and does not block Save or selection changes.
- Artwork is read with a 16 MiB bound before header/decode work; the existing optional
  base64 limit and document validation still apply. Frame preview limit is 12 MP.

## Verification before packaging

Tests were observed failing before fixes: model import missing; window file-drop
handler/actions missing; locked overlay intercepting pointer selection; fresh frame
Save blocked by locked inspector; unbounded payload read. These are now green.

- Focused model/native tests: 52 passed.
- Full safe suite: 1241 passed, 75 skipped (12.15 seconds), before current artifact exists.
- Native-widget suite: 88 passed (23.30 seconds), including Window/EventLoop grab dispatch,
  resize, guarded workspace drop, Unicode/spaces path, invalid-input atomicity and
  empty import -> Save -> Add photo -> replace -> Save.
- Independent read-only Python/input review found the two issues above. They were fixed
  in one pass with RED/GREEN regressions. Review used no camera or real library.

These native tests dispatch Kivy file-drop and mouse events; they are not evidence
that Finder delivered an OS drag. Actual artifact/Finder/installation evidence follows
when performed. This patch does not claim a new physical-camera or notarization run.
