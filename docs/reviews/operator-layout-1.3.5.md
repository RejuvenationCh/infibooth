# Operator layout repair1.3.5

User requested fixes across all screens, preserving practical operator UX and native
Kivy. The palette, camera/renderer/session logic and1.3.4 photo folders remain intact.

Concrete reproduced defects: camera/review images defaulted to(0,0) outside their
preview pane; Sessions->Camera retained both panels; Events/Camera text grew with
window dimensions inside fixed-height controls; Frames canvas tools exceeded pane
width; long identifiers and hidden Advanced content consumed/missed available space.

Repairs: anchored preview/review, centered absent-camera state, fixed320dp session
column, bounded scrolling thumbnails, fixed desktop text sizes,32–36dp controls,
compact6dp operator corners(default legacyradius20 unchanged), separate navigation
and status, replacement of previous panels, wrapping Frames tools, scrolling long
Camera/session/dialog details, readable confirmation/recovery text and bounded names.
All event/editor/camera selection and navigation guards remain.

Tests were observed RED then GREEN for these cases. Fresh-density probes cover
1024x700 and1280x800 at densities1/2. Frames layer list retains137dp/237dp at those
sizes; left controls stay within their pane. Combined native suite109 passed;
safe suite1245 passed/96 skipped before current artifact exists. Independent Python
review found one important remaining Capture error-clipping issue; it was reproduced
RED and fixed with a bounded scrolling notice. Capture/navigation/folder regressions
then passed28 tests including long error details at both sizes/densities.

No new physical shutter capture or OS Finder artwork-drop pass is claimed. Earlier
multi-display screenshot/viewport uncertainty is not resolved by guessing at a render
change. Packaged/install evidence is appended after verification. Signing remains
local ad-hoc; DeveloperID/notarization pending.
