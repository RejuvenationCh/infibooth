# InfiBooth operator studio design
User approved 5 November 2026. Targets release 2.1.0. The prior 2.0.1 specification is preserved in reference-2.0.1.md.

## Visual system
Restrained photographic workstation: compact chrome, dominant photographs/artboard, short toolbars, clear selection, one primary action per task.
| Role | Value |
|---|---|
| Chrome | #1D1E20 |
| Workspace | #242529 |
| Panel | #2A2B30 |
| Input | #32343A |
| Dividers | #3B3D43 |
| Text | #F3F4F6 |
| Secondary | #AEB2BC |
| Action/selection | #92A4FF |
| Ready | #7DC49C |

Errors use the separate semantic error token. Pastel actions use dark type; dark controls use light type. Bundled Barlow regular/semibold supplies operator typography; existing document fonts stay unchanged. Use logical point sizes with the explicit scale override retained. Standard controls approximately 34pt with 5–6pt corners and 12–20pt gutters. Native window controls are not drawn inside the app.

## Shared shell
Use OperatorHeader everywhere: restrained wordmark, five text destinations, friendly actual camera status, compact version and photo-folder access. Hide the persistent clock. Preserve all leave/dirty guards.

## Workspaces
- Capture: compact Event/Frame/Mode selectors, large letterboxed preview, short horizontal fixed-size filmstrip, right proof/session rail with visible primary/retake/cancel actions. Preserve dynamic counts and controller action predicates.
- Frames: one document/tool/action row, compact named layers with visibility/lock, selected-layer reorder/duplicate/delete, dominant artboard and contextual inspector. Secondary page/file/recovery controls remain discoverable in Document settings. Status always visible.
- Events: searchable browser, persistent General/Capture/Frames/Branding sections, real event heading, explicit Save changes/Use event/Open in Capture. Switching sections never reloads draft fields. Keep preflight and every current setting. No unsupported concept-only date/banner/path fields.
- Sessions: real output contact sheet, selected output, metadata and existing safe actions. Missing media stays missing. Historical sessions stay read-only.
- Camera: real preview when available, clear unavailable/reconnecting states, friendly connection information, reconnect/apply actions and advanced disclosure. No speculative unsupported controls.

## Validation
Check 1280x800 and 1024x700 logical points. Use dp() for Retina comparisons. Native screenshots/checks use isolated data and explicitly labelled synthetic acceptance cameras. Production never shows mock photos/status. Domain, renderer and loss-prevention regressions remain authoritative.

## Direct editor interactions (2.1.1)
The user requested smoother moving, familiar controls, overlap and drag/drop layer order. Layer names and grips drag with a 6pt threshold; the list retains wheel/bar scrolling and drag auto-scroll. Space + left drag pans without editing a layer. Command + 0 fits, Command + 1 shows document pixels at scale 1, Command + +/- zooms. Text fields keep normal typing.

Canvas geometry updates the existing validated model and keeps one undo per gesture. Cached RGBA tiles reuse the authoritative renderer rasterizers; the GPU moves them immediately in document order. Resize temporarily scales the cached raster, then the original full-resolution render refreshes crop and text after release. A 16 million pixel cache budget falls back to bounded rendered previews. Both the workspace and page clip drawing; middle/right clicks use normal desktop mouse input without simulated-touch markers. Export, saving and document formats are unchanged.
