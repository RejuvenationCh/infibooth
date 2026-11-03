# InfiBooth — UI/UX overhaul mockup v1

**Direction: “Darkroom Studio Console.”**
A quiet, tactile operator surface built around the camera image, not around controls. Warm ink-green surfaces, cream paper type, an amber “safelight” for the one action that matters, and a muted green for ready/safe states. The result should feel like a considered hardware console for a photo booth — not a generic settings app.

![Capture — ready](screens/capture-ready-1280.png)
![Capture — review](screens/capture-review-1280.png)
![Frame editor](screens/editor-1280.png)

## Why this direction

The current app works, but the operator has to scan a lot of small chrome to answer three questions: *what event/frame am I shooting, is the camera ready, and what do I press next?* The redesign makes those answers explicit:

- **One clear primary action** — amber, full-width, with its keyboard shortcut shown in place.
- **The camera is the hero** — preview gets the largest area and the least decoration.
- **Setup is secondary** — event/frame/mode collapse into one compact strip of three cards.
- **Session state is a narrative** — “Ready when you are.” → “Review your shots.” → finish/save state, with progress in the same place.
- **The editor is a canvas, not a control panel** — cream page against a dark working surface; the page stays the visual focus while tools live at the edges.
- **Fewer, larger targets** — 27–52px controls, 8pt spacing rhythm, consistent panel radius and borders.

## Screens in this mockup

### Capture — ready state
`screens/capture-ready-1280.png` / `screens/capture-ready-1024.png`

- Left rail: Capture / Frames / Events / Sessions / Camera. Compact, always visible, never competes with the preview.
- Top strip: event, frame + mini proof, capture mode segmented control.
- Preview: live badge, camera model, exposure readout, focus brackets, resolution.
- Filmstrip: three numbered slots — empty slots are calm, not alarming; the selected/next slot is amber.
- Session rail: serif status headline, progress, single primary CTA, disabled retake until there is something to retake, frame proof, save/ready line.
- Footer: camera/storage status left, keyboard hints right.

### Capture — review state
`screens/capture-review-1280.png` / `screens/capture-review-1024.png`

Same geometry, different state: progress 3/3, reviewed thumbnails, selected take, **Finish & next** as the primary action, retake enabled. Nothing jumps around between ready and review.

### Frame editor
`screens/editor-1280.png` / `screens/editor-1024.png`

- Slim toolbar: Back, title/unsaved state, Import frame, Photo area, Text, undo/redo, Save, Save copy, Save & use.
- Left: page identity/size/presets/event assignment + layers, in a fixed-width panel. Layer rows are a single line: grip, type icon, name, visibility, lock. Reorder by drag or contextual actions.
- Centre: cream 600×1800 page on a dark canvas, with selected area handles, frame artwork, caption and page label; zoom/snap/grid/crop toolbar at the bottom.
- Right: contextual inspector with Placement, Appearance, Layer, Source and Arrange groups. One scroll region, so nothing is cut off at 1024×700.
- All existing editor capabilities remain represented: layers, visibility/lock, duplicate/delete/reorder, photo areas, text, import/decorations, sizing, presets, snap/grid/ratio/crop, undo/history, recovery, Save / Save copy / Save & use.

## Design tokens

| Token | Value | Use |
|---|---|---|
| `bg` | `#0b0e0c` | app background |
| `panel` | `#111712` | primary panels |
| `paper` | `#f2e9db` | primary text, page paper |
| `paper-dim` | `#cbbfab` | secondary text |
| `muted` | `#978c7a` | labels, metadata |
| `amber` | `#e9b05c` | selected state, primary action, frame highlight |
| `green` | `#9bb894` | ready/safe/success |
| `red` | `#cf6b55` | destructive only |
| `line` | `rgba(242,233,218,.10)` | hairline dividers |

**Type:** Fraunces (brand/editorial state headlines, optical-size serif) + Manrope (all operational UI, labels, values, buttons). Both are OFL fonts; bundle with licenses if approved.

**Space/radius:** 8pt rhythm; panel radius 12px; control radius 5–8px; 1px hairline borders instead of shadows.

**Motion:** 120–180ms fades on state changes; no bouncing. Countdown uses a single large numeral over the preview, not a modal.

## UX flow

1. Operator sees camera, event/frame/mode, and exactly one action.
2. Start sequence → countdown → capture → thumbnails fill in.
3. Review state: tap a take to inspect, retake any take, finish.
4. Finish → save with status; success advances to the next session, preserving event/frame.
5. If saving fails: keep the session and selections, show retry in the session rail; nothing is lost.

## Compatibility / implementation notes

- The mockups are static HTML/CSS and use bokeh placeholder imagery for the camera feed and captured takes. In the real app these become the live camera texture and actual thumbnails/review images.
- The layout is proven at 1280×800 and 1024×700, the app’s supported operator sizes.
- The design is implementable in Kivy: rail + panel grid, tokenised colours, bundled variable fonts, line-icon atlas, and the same controller/app-adapter behaviour already in place.
- No product code has been changed yet. This is a mockup for approval.

## Questions before implementation

1. **Direction:** Does the darkroom palette + Fraunces/Manrope direction feel right for InfiBooth?
2. **Navigation:** Is the left rail acceptable, or should navigation stay as top tabs?
3. **Scope:** Confirm you want the same system applied to Events, Sessions and Camera as well (currently only Capture and Frames are visualised).
4. **Priority:** Should I implement Capture + frame editor first, or restyle all five screens before shipping?
5. **Any must-keep details** from the current UI (specific labels, brand mark, colour cues) that should not change?
