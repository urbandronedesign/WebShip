# UX audit, phase A: inventory (2026-11-13)

Plan: [../PLAN_UX_AUDIT.md](../PLAN_UX_AUDIT.md). Phase A collects the evidence. It doesn't rate anything: severity,
effort and confidence are phase B. Nothing in the plugin was changed.

## Artefacts

| File | What | How to regenerate |
| --- | --- | --- |
| [inventory.md](inventory.md) | **283 user-facing strings** by surface, plus term, jargon and length analysis | `python Tools/ux/inventory.py` |
| [console_samples.md](console_samples.md) | Real console output: 4 failure cases + Check setup | commands inside the file |
| [shots/](shots/) | Viewer states v01–v08 (desktop 1280×720, a VR-like eye view at 97° FOV, phone 390×844) | `node Tools/ux/ux_shots.mjs <url> <outdir>` (needs puppeteer-core: in the session scratchpad, not in `Tools/three/package.json`) |
| [shots/viewer_measures.json](shots/viewer_measures.json) | Overlay styles, VR menu geometry, focusable elements, page errors | same |
| shots/e01–e08 | **Editor screenshots** (taken by Claude driving the editor, Vol3, 1920×1080): menu e01, menu tooltip e01b, panel e02, scrolled e02b, narrow e03, tooltip e04, variant dialog e05, Guide e06, preview console e07, browser e08 | by hand / UI automation (`ui.ps1` in the session scratchpad) |

## Key numbers

- **Menu:** 22 entries in 6 sections. Tooltips: median 119 characters, max 279.
- **Dialogs:** 28 modal (5 Yes/No, 23 OK-only, including success messages).
- **Panel:** 76 strings (texts, status lines, tooltips / disabled reasons).
- **Console:** 68 messages from scripts.
- **Viewer (desktop):** the HUD is rebuilt every frame. The help is 5 lines of shortcuts. Only **1** element can be
  reached with the keyboard (the VR button).
- **VR menu as placed in XR** (measured on Vol3, 3 groups, 11 buttons), compared with Meta's guidelines (the full
  check is phase B):

  | Measure | WebShip | Meta guideline |
  | --- | --- | --- |
  | Distance | 0.60 m | 1–1.5 m for panels |
  | Panel position | 0.56 × 0.33 m, top edge 4 cm **above** eye level | |
  | Buttons | ≥ 124 × 48 mm (4.6° tall) | ≥ 22 mm hit target |
  | Gap between buttons in a row | **8 mm** | ≥ 12 mm |
  | Pinch press | any button within 3 cm, first match wins | |
- **Wording:** one concept, several names:
  - the setup file is called "VR setup" (13), "variants.json" (11) or "variant set" (2);
  - the headset is called "Quest" (33), "headset" (6) or "device" (1);
  - "JSON" appears 13 times in UI text; "adb" 7 times; "junction" 5 times; "stage" or "never-cook" in console text.
- **Language:** all 283 strings are English. The console errors are **French** (PowerShell system messages), mixed
  with English.

## Observations to rate in phase B (first look, not findings yet)

1. **Viewer HUD = developer debug info shown to visitors:** asset path, triangle counts, foot coordinates, fps,
   probe counts (v02).
2. **Help line mixes visitor keys and debug keys** (wireframe, normals, `?post=` effects) in 5 dense lines (v02).
3. **Phone / tablet:** the overlays cover most of the screen and the VR button overlaps the HUD. There are no touch
   controls (v08).
4. **"VR NOT SUPPORTED" has very low contrast** (white text on a 10% black button over the scene) and gives no hint
   (v02).
5. **Variant menu (desktop):** clear selected state (blue). "Linen (n/a)" is greyed with no explanation. It can only
   be used with the mouse (v06).
6. **Feedback messages are small orange text at the bottom of the HUD** ("no floor to stand on", v05) and gone after
   2.5 s.
7. **VR menu** is closer than recommended. Its top edge is above the eyes. Its 8 mm row gap plus the 3 cm pinch
   radius invites pressing the wrong button (v07, measures).
8. **Console failures end in raw PowerShell stack traces** (`Au caractère ... CategoryInfo ...`). The French system
   text sits next to English messages. The useful sentence is the first line only (console_samples).
9. **Bug found while sampling:** `export-all.ps1 -Only colision` (typo) reports "No map" instead of "unknown step",
   because the map check runs first.
10. **Dialogs:** 23 OK-only messages, several of them successes, which could be toasts. The longest confirmation is
    507 characters ("Set up for Quest").
11. **The menu exposes build vocabulary** (Development / Shipping, "doctor", "VR setup (variants.json)").
12. **Desktop F grab in the scripted test** didn't pick the vase when aimed with `camera.lookAt`. This is most likely
    the test (the walker resets the view every frame), not the UI. Re-check by hand in phase C.

### From the editor screenshots

13. **The panel's window title is "EUW Web Ship"** (the asset name), not "WebShip" (e02).
14. **The panel opens as a floating window** over the viewport. At 1080p the Quest / Web cards and their buttons are
    below the fold, so you have to scroll (e02, e02b).
15. **Narrow panel (~430 px):** the button rows don't wrap. "Preview on Quest" is clipped, and "Web site folder…" and
    "Edit variants.json" are off-screen and unreachable (e03).
16. **The "Shipping" combo boxes use a much bigger font** than the rest of the panel (e02b). The default is Shipping
    while the last APK is Development.
17. **Duplicated or uneven actions:**
    - "Edit VR setup" (Quest card) and "Edit variants.json" (three.js card) open the same file.
    - "18 grabbable" vs "18 grabbable patterns".
    - The Setup row "Quest headset" shows raw adb output ("product:eureka model:Quest_3 device:eureka transport_id:7").
18. **The instruction dialog uses a ⚠ warning icon** for help text ("Select: 1. in the viewport…"). It's modal, with
    a single OK button (e05).
19. **The menu is long (e01).** Section headers are small grey capitals, and there is no "start here".
    The Twinmotion import is in the menu but has no panel card.
20. **The preview console is a raw HTTP access log.** The harmless `404 File not found` lines (wasm-cache.json,
    favicon, sw.js) look like errors. The useful line ("Close this window to stop the server") scrolls away (e07).
21. **The browser tab is titled "WebShip collision viewer"** (outdated) and has no favicon (e08).
22. Good: the tooltips explain what to select (e04). The Guide renders well inside the panel (e06). Setup is a short
    status list with OK.

## Editor screenshots: done (2026-11-13)

The list below was the request to the user; Claude took them instead.

`Win+Shift+S` and save into `Docs\ux\shots\` with these names (Vol3 open):

| Name | What |
| --- | --- |
| `e01_menu.png` | The **WebShip** menu opened |
| `e02_panel.png` | The whole WebShip panel (Ship page) |
| `e03_panel_narrow.png` | The panel docked narrow (~400 px wide) |
| `e04_tooltip_disabled.png` | Hover on a grayed button (its tooltip) |
| `e05_dialog_variant.png` | **Add variant group** with nothing selected (its dialog) |
| `e06_guide.png` | The panel's Guide page |
| `e07_build_window.png` | Any build or export window at its end |

If you prefer, allow me to take them by screen capture of the editor window. I'd then open each state with a `py`
command that you paste into the editor.
