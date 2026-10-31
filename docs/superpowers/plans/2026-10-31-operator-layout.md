# Operator layout repair

User: all screens look off. Native macOS Kivy app, always operator-run. Preserve the palette, all camera/session/editor controls and guards, and1.3.4 separate photo exports. No new framework, feature expansion or web UI.

Spatial thesis: stable compact navigation, clear setup controls, the preview as Capture's primary region, a stable-width session/action column, editor canvas separate from property controls. Predictable desktop density; captions11sp, body12.5–13sp, section14–15sp, titles20sp, controls32–36dp, spacing4/8/12/16dp. Secondary status is below navigation rather than squeezed into it. Existing world refined, not replaced.

Evidence: native Capture screenshot and independent source/native-widget assessments. Unanchored KivyCamera defaults(0,0) despite parent pane movement; window-fraction text grows inside fixed control heights in Events/Camera/Sessions; Frames centre tools require428pt in393.6pt pane at1024; session column uses incorrect1:.30 ratio and count label defaults100px. Mechanical Impeccable layout scan returned no findings for Python and cannot establish native geometry correctness.

Ownership: rootCapture/shell/shared opt-inbuttonradius; ux_builder_checkFrames+Events; capture_save_fixesSessions+Camera. Agents use separate newtests, no Git/GUI/camera/userdata. RootownsGit/build/installation. Existing linkedmacos-photobooth worktree is isolation; originalcheckout remains untouched.

Tasks: RED/GREEN geometry/typography/dialog regressions at1024×700 and1280×800, density1/2; implement complete bounded batch; independent code/input review; fullsafe+nativechecks; build1.3.5 once; one batched native inspection across supported desktop views, one fix/confirmation pass maximum. Updateinstalledapp safely with data/session preservation. No physicalshutter needed for layout verification; separate stale/environmental multi-display capture issue from demonstrated widgetbounds errors.

Executed: independent layoutassessments; meaningfulRED/GREEN regressions in3newtestfiles; rootCapture+navigation fix; sourcecombined109native tests passed. Freshreview foundclippedCaptureerrors, fixed withboundedscroll andRED/GREEN all28Capture/navigation/folderchecks. Fullsafe1245passed96skipped beforeartifact; packaging/nativeappearance remain next. Useraskedwrapupforusage: finishcurrentpatch/build/install, noadditionalpolishrounds.
