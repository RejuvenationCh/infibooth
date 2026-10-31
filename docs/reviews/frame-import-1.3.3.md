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

## Native inspection and picker follow-up

The first packaged native inspection exposed white file names against the light
picker card. The chooser now has a dark background and a Path / GO row accepting
files and folders, including pasted Unicode paths; errors stay visible in the
picker. Closing releases the field's focus/registration. Independent input review
found a missing-home expansion exception; it was reproduced RED and now reports a
dialog error rather than raising from the Kivy callback. Focused checks: 53 passed.

The first build (595d72b) passed 18 external artifact checks and was temporarily
installed with all43 preexisting library hashes unchanged. It is superseded by the
picker follow-up build; final artifact identity/evidence will be recorded below.

Finder automation failed before beginning its gesture with
windowNotFoundAtPosition; no OS Finder-drop pass is claimed. The real Kivy Window
file-drop dispatch and active-session guard are covered by native tests.

During a native transition one window capture drew only a quarter of its surface;
native window zoom restored the full editor. Read-only debugging could not establish
whether this was SDL drawable sizing, multi-display or capture behavior. No speculative
FadeTransition/geometry fix was made. A subsequent960x494 zoomed state was below the
existing1024x700 layout target. These are reported separately from import correctness.

Final1.3.3 code/build e04a661: full safe1248 passed/69 skipped; native89 passed; packaging24 passed; external copied artifact18 checks passed on repeat. The first same-build editor-check failed at the preexisting live-thread count assertion: a completed worker starts its successor before returning, allowing transient overlap of thread lifetimes. Read-only source review supported a timing-sensitive assertion; it did not prove the failed run's exact cause. No render change was made to hide it. One identical-artifact repeat passed22/22 editor checks and all18 artifact checks. Real library45 files unchanged by the isolated harness.

Native picker inspection then found its dark background double-translated by inherited RelativeLayout. This introduced defect is corrected, with a RED/GREEN global-bounds regression, in1.3.4. User reprioritized photo storage; final separate-copy behavior is documented in photo-folders-1.3.4.md. No physical Finder-drop pass is claimed.
