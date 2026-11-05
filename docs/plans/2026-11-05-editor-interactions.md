# Frame editor interaction plan

User requests smooth moving, less awkward controls, and both canvas overlap and drag/drop layer ordering; additionally reports persistent red dots and canvas crossing toolbar after middle-click.

Keep Python/Kivy, document format, renderer/export, saving, recovery, validation and one undo entry per gesture. No new dependencies. Work in existing isolated worktree on feat/editor-interaction-smoothness.

1. Profile before edits. Baseline measured strip9layers: render40.397ms + encode16.011 + decode9.888; landscape9layers53.613 +30.620 +18.145ms. Each move currently restarts120ms trailing debounce, freezing image throughcontinuousmotion. UI geometry itself0.468ms median on9layers. Preserve benchmark in work/editor-performance/results.json.
2. RED/GREEN pointer regressions: stationary mouse mustnot drift withsnapping; allow overlap; model coordinates and oneundo authoritative. Cache bounds at gesturestart. Clip canvas usingStencilView. Disable Kivy simulatedmultitouch mousemarkers beforeprovidercreation; preserve middle/rightbutton panning.
3. Cache per-layer preview tiles built off-thread with existing renderer tile helpers. GPU composites cached tiles in true layer order during move/resize/rotate, updating transforms immediately without PNG jobs. Afterrelease render authoritative fullresolution composition. Crop uses coalesced bounded jobs while dragging. Preserve fallback when textures unavailable and reject stalejobresults.
4. Independent controls task: draggable layername withthreshold preserving clickselection/rename/icons andexisting gapmapping/autoscroll; Spaceheld pan (textentry unaffected), fit/100% shortcuts. Tests realWindowgrabdispatch.
5. Re-run benchmark including livepreview no-renderduringmove assert, focused editor suites, fullsuite; native screenshot/interaction verification using disposablefixtures. Independentreview. Bump2.1.1, build/sign/package/selftest. Updatecleanoriginalcheckout; installupdatedapp withbackup whennotrunning, preserveuserdocuments.
