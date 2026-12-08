# UX audit, phase B: heuristic findings (2026-11-13)

Plan: [../PLAN_UX_AUDIT.md](../PLAN_UX_AUDIT.md). Evidence: [PHASE_A.md](PHASE_A.md), [inventory.md](inventory.md),
[console_samples.md](console_samples.md), [shots/](shots/). Nothing in the plugin was changed.

**How to read a finding:**

| Field | Values |
| --- | --- |
| Severity (Nielsen) | 4 blocks the task, 3 major, 2 minor, 1 cosmetic |
| Reach | everyone (E), some people or sometimes (S), rare (R) |
| Effort | S < ½ day, M ½–2 days, L > 2 days |
| Confidence | **high** = seen or read in the code; **med** = needs the headset or a person to confirm (phase C) |

Rules cited:
- **N1–N10** = Nielsen's heuristics:

  | | |
  | --- | --- |
  | N1 | visibility of status |
  | N2 | match the user's words |
  | N3 | control and freedom (undo) |
  | N4 | consistency |
  | N5 | error prevention |
  | N6 | recognition over recall |
  | N7 | flexibility |
  | N8 | minimalist design |
  | N9 | error recovery |
  | N10 | help |
- **UE** = Unreal editor conventions.
- **META** = Meta Horizon design guidelines.
- **WCAG** = WCAG 2.2 AA.
- **XAUR** = W3C XR Accessibility User Requirements.
- **NNg-err** = NN/g error-message guidelines.

## Summary

**37 findings**:

| Severity | Count |
| --- | --- |
| 4 | 0 |
| 3 | 8 |
| 2 | 21 |
| 1 | 8 |

Nothing blocks the main jobs for someone who knows the tool. The big themes:

1. **Long tasks happen outside the editor and fail in raw PowerShell** (F02, F03, F15): status, progress and errors
   are not where the user is looking.
2. **The three.js page shows a developer tool to visitors** (F17–F20): debug HUD, dense key help, no phone or touch
   use, keyboard-only use impossible.
3. **VR hand input has two correctness issues**: tracking loss (F34) and the nearest button (F27). There's also
   little feedback: no haptics, no grab highlight, no hand hover (F28, F29, F35).
4. **The panel doesn't hold up when docked narrow** (F01). Wording is inconsistent (F08).

## Top 10 (severity × reach ÷ effort)

| # | Finding | Sev | Reach | Effort |
| --- | --- | --- | --- | --- |
| 1 | F34 Pinch stays "held" when hand tracking is lost | 3 | S | S |
| 2 | F27 Pinch presses the *first* button within 3 cm, not the nearest; 8 mm gaps | 3 | E | S |
| 3 | F17 Debug HUD shown to visitors | 3 | E | S |
| 4 | F01 Narrow panel hides buttons (no wrap) | 3 | S | S |
| 5 | F03 Console failures are PowerShell stack traces (French + English) | 3 | S | S |
| 6 | F21 + F18 "VR NOT SUPPORTED" unreadable; help mixes visitor and debug keys | 2–3 | E | S |
| 7 | F15 No "export is out of date" status (map saved after the export) | 2 | E | S |
| 8 | F08 One concept, three names (VR setup / variants.json / variant set); duplicate buttons | 2 | E | S |
| 9 | F02 Long tasks: no progress or result inside the editor | 3 | E | M |
| 10 | F20 Phone / tablet: page unusable (overlays, no touch) | 3 | S–E (once published) | M |

**Quick wins (S effort):** F01, F03, F05, F08, F09, F10, F14, F15, F16, F17, F18, F21, F22, F23, F24, F27, F28, F31,
F34.

## Findings by surface

### S1 Menu, S2 panel, S3 dialogs (editor)

| ID | Finding | Evidence | Rule | Sev | Reach | Effort | Conf |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F01 | **Button rows don't wrap when the panel is narrow.** At ~430 px, "Preview on Quest" is clipped and "Web site folder…" / "Edit variants.json" are unreachable. A docked side panel is the normal UE layout. | e03 | N7, UE | 3 | S | S | high |
| F02 | **Long tasks (export 2–8 min, builds 1–15 min) run in external console windows.** The editor shows no progress, no "done / failed" notification and no link to the result. The panel status line polls output files and says nothing on failure. UE convention: a notification with progress and a result link. | e07, `panel.py` status line | N1, UE, NNg (long waits) | 3 | E | M | high |
| F03 | **Script failures end in raw PowerShell stack traces** (`Au caractère… CategoryInfo… FullyQualifiedErrorId`) with French system text mixed in. Only the first line is the message, and none says what to do next. | console_samples | N9, NNg-err | 3 | S | S | high |
| F04 | **Modal dialogs for everything:** 28 in total, 23 OK-only, several of them successes ("Done", "Grabbable: added …"). Instructions use the ⚠ **warning** icon (e05). Modal success messages interrupt; UE uses toasts for results. | inventory, e05 | N8, UE | 2 | E | M | high |
| F05 | **No undo for the grab / variant buttons:** they rewrite variants.json with no Ctrl+Z, no "undo last change" and no backup. | `variants_edit.save_spec` | N3 | 2 | S | S | high |
| F06 | **The menu is long and has no starting point:** 22 entries, 6 sections, grey small-caps headers. Build jargon (Development / Shipping, "doctor"). No "Start here / Show this scene" path. | e01, inventory | N6, N8, N2 | 2 | E | S–M | high |
| F07 | **The panel window is titled "EUW Web Ship"** (asset name) and opens floating over the viewport. At 1080p the Quest / Web cards are below the fold. | e02, e02b | N2, N8 | 2 | E | S | high (title) / med (docking) |
| F08 | **Terminology drifts.** One file is called "VR setup" (13), "variants.json" (11) or "variant set" (2). "Edit VR setup" and "Edit variants.json" are two buttons that open the same file. "18 grabbable" vs "18 grabbable patterns". The three.js card says "Grab and variants (… Quest APK)" while the Quest card has its own VR setup. | inventory terms, e02 | N4, N2 | 2 | E | S | high |
| F09 | **The Build combos ("Shipping") use a much bigger font** than the panel and default to Shipping even when the last APK is Development. | e02b | N4, N8 | 1 | E | S | high |
| F10 | **The headset row shows the raw adb line** (`192.168.0.10:5555 device product:eureka model:Quest_3 …`). | e02 | N2, N8 | 1 | E | S | high |
| F11 | **Setup dots are coloured only**, but each row also says OK or the problem, so meaning isn't by colour alone. Fail rows should also start with a word ("Problem:"). | e02 | WCAG 1.4.1 | 1 | S | S | high |
| F12 | **Renaming variant groups or options, or editing wildcards, still means editing JSON.** Fine as the power path, but there is no form. | `edit_variants` | progressive disclosure, N6 | 2 | S | M | high |
| F13 | **The Twinmotion / SketchUp import (chapter 6) has no panel page.** Its 9 steps are `tm-step.ps1 -Step …` commands. | USER_GUIDE ch. 6, `tm-step.ps1` | N6, N1 | 2 | S | L | high |
| F14 | **The in-panel guide is one long page** (383 lines, 20 headings) with no task index or search, and no "?" link from a card to its section. | e06 | N10 | 1 | S | S | high |
| F15 | **No "out of date" state.** The three.js card shows the last export in green even after the map was saved or re-baked since. The Quest and Web cards have the same gap for builds. | `three.status` (file times only) | N1 | 2 | E | S | high |
| F16 | **Bug:** `export-all.ps1 -Only colision` (typo) answers "No map", because the map is checked before the step names. | console_samples | N9 | 1 | R | S | high |

### S4 Console windows, S5–S6 Twinmotion and config files, S7 docs, S11 setup

| ID | Finding | Evidence | Rule | Sev | Reach | Effort | Conf |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F36 | **The preview console is an HTTP access log.** Harmless "404 File not found" lines (wasm-cache.json, favicon, sw.js) look like failures, and the one useful line ("close this window to stop") scrolls away. | e07 | N1, N8 | 2 | E | S | high |
| F37 | **Some three.js setup steps are manual** (KTX-Software unpacked by hand, `npm ci`). Doctor warns but offers no fix button. | THREE_VIEWER §1, doctor rows | N9, N10 | 2 | R (once per PC) | M | high |

### S8 three.js viewer on desktop and phone

| ID | Finding | Evidence | Rule | Sev | Reach | Effort | Conf |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F17 | **The HUD is developer debug info shown to visitors:** asset path, triangle counts, foot coordinates, fps, probe counts, rebuilt every frame. Visitors need nothing there, or the scene name. | v02 | N8, N2 | 3 | E | S | high |
| F18 | **The help is 5 dense lines of shortcuts** mixing visitor keys (WASD, F, V) with debug keys (wireframe, normals, `?post=`). It's always on and covers the scene. | v02 | N8, N6 | 2 | E | S | high |
| F19 | **Keyboard-only and assistive use are impossible.** Only the VR button is focusable. The variant menu is a 3D panel that only the mouse can click. No text alternatives. | viewer_measures `focusable` | WCAG 2.1.1, 4.1.2 | 3 | S | M | high |
| F20 | **Phone / tablet are unusable.** The overlays cover ~60% of the screen and the VR button overlaps the HUD. There are no touch controls (look, move, tap to teleport, menu). This matters once a site is published: links get opened on phones. | v08 | N7, WCAG 1.4.10 reflow | 3 | S→E | M | high |
| F21 | **"VR NOT SUPPORTED" is near-invisible** (white on a 10% black button over a bright ceiling) and doesn't say what to do ("open this page in the Quest Browser"). | v02, CSS | WCAG 1.4.3, N9 | 2 | E | S | high |
| F22 | **Feedback is a 2.5 s line of small orange text at the HUD's end** ("no floor to stand on", "holding …"): easy to miss, gone fast. | v05 | N1 | 2 | E | S | high |
| F23 | **The tab title is "WebShip collision viewer"** (outdated) and there is no favicon (404 in the log). | e08, e07 | N2 | 1 | E | S | high |
| F24 | **A variant option missing from the export shows to visitors as "Linen (n/a)"** with no explanation. Visitors should not see it; the author should be warned in the editor (already done when adding). | v06 | N8 | 1 | S | S | high |
| F25 | **Loading** is a text percentage in the HUD corner, with no size or ETA for ~65 MB. Cached loads take 2.6 s, so the first visit is the one at risk. | v01, measures | N1, NNg (long waits) | 2 | E (first visit) | S–M | high |

### S9 three.js in VR, S10 Quest APK

| ID | Finding | Evidence | Rule | Sev | Reach | Effort | Conf |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F34 | **Pinch isn't released when hand tracking is lost.** In `xr.js` a frame without joints is skipped (`continue`), so `pinching` stays true: a held object stays held, and an aim can teleport to an old target when the hand comes back. Meta: the pinch releases on tracking loss. | `xr.js` 182 | META (grab specs), N5 | 3 | S | S | high (code) / med (felt effect) |
| F27 | **Pinching near the menu presses the *first* button within 3 cm, not the nearest.** Buttons in a row are 8 mm apart (three.js) or 2 cm (APK), so a pinch between two buttons can select the wrong option. Meta: ≥ 12 mm between targets. | `variants.js touch()`, measures | META (spacing), N5 | 3 | E (hands) | S | high |
| F26 | **The menu distance doesn't fit either interaction style.** It's at 0.60 m (three.js) and 0.50 m (APK), with the top edge 4 cm above eye level in three.js. That's right for direct touch (within arm's reach), but the ray / trigger use wants 1–1.5 m. Arms held up = fatigue (Meta: elbows near the hips). | measures, `WebShipVariantMenu.cpp` | META (panels, comfort) | 2 | E | S | med (headset) |
| F28 | **No haptics on controllers** for hover, press, grab, teleport-ready or refused. | grep: none | META, N1 | 2 | E (controllers) | S | high |
| F29 | **Grabbable objects aren't discoverable:** no highlight when a hand or controller is in range, so people don't know what can be picked up. | `grab.js`, APK | N6, META | 2 | E | S–M | high |
| F35 | **No hover feedback for hands near menu buttons:** hover is only shown for the controller ray. | `xr.js` (laser hidden for hands; `menu.hover` only from rays) | N1, META | 2 | E (hands) | S | high |
| F30 | **The two VR menus differ:** colour of the chosen option (green in the APK, blue in three.js), layout (one row per group with a left label vs 4 per row), distance, text size (2.2 cm vs canvas text). The same project gives two experiences. | e/v shots, C++ constants | N4 | 2 | S | M | high |
| F31 | **Teleport validity is shown by colour only** (green / red arc). About 8% of men can't tell those apart. Add shape (ring vs cross) and a reason label. | `xr.js` 104 | WCAG 1.4.1, XAUR | 2 | S | S | high |
| F32 | **No comfort or accessibility options:** fixed 45° snap turn, no vignette, no seated mode or height offset, no one-handed mode (the menu needs the left hand or X). | `xr.js` | XAUR, META comfort | 1 | S | M | high |
| F33 | **Any left pinch in the air toggles the menu**, which risks accidental opening while gesturing. Meta's current pattern is a palm-up / wrist button. | `xr.js` 195 | META (wrist buttons), N5 | 2 | S | M | med (headset) |

## Quick wins fixed (2026-11-13, user: "go")

| ID | Fix | Verified |
| --- | --- | --- |
| F34 | `xr.js`: losing hand tracking ends the pinch: drops what's held, cancels the aim (no stale teleport) | syntax only; needs the headset |
| F27 | `variants.js`: a pinch presses the **nearest** button within 3 cm; gaps 8 → 12 mm | measured: 12 mm |
| F35 | hand near a button (6 cm) highlights it | syntax only; headset |
| F28 | controller vibration: grab, drop, menu hover + press, valid target, teleport, snap turn | syntax only; headset |
| F31 | refused teleport target: red **cross** where the arc lands (shape, not only colour) | syntax only; headset |
| F17, F18 | visitor mode by default: no HUD, short "Controls (?)" box, debug view with `?debug=1` or the <code>`</code> key | screenshots `shots/after/` |
| F21 | VR button readable ("VR: open this page in the Quest Browser" + tooltip) | shots/after v02 |
| F22 | messages as a 4 s toast at the bottom centre (role=status); "Can't go there: …" | shots/after v05 |
| F23 | tab title "WebShip viewer" + inline favicon (no 404) | |
| F24 | options missing from the export (and empty groups) hidden for visitors, shown in debug | 10 buttons instead of 11 |
| F36 | `serve.py`: quiet console (header with URL + "close to stop"; only real problems; `--verbose` for the access log); clear message for a busy port | |
| F03 | the 5 user-facing scripts print `WebShip: <one English line>` + where, no stack trace; project path checked in English | 4 failure cases re-run |
| F16 | `export-all.ps1` checks step names first | "Unknown step 'colision'" |
| F08 | one name: **variants.json** (file), **grab and variants** (concept); "VR setup" and "variant set" gone from the UI | inventory: variants.json ×20, VR setup ×0 |
| F05 | grab / variant buttons keep `variants.json.bak`; new menu entry **Undo last grab / variant change** (again = redo) | `test_variants_edit.py` PASS |
| F15 | three.js card: "Out of date: the map was saved after this export" (map .umap / _BuiltData newer than the export) | `three.status` on Vol3 |
| F10 | headset row: "Quest 3 over Wi-Fi (192.168.0.10)" instead of the adb line | unit check |
| F11 | problem rows in Setup start with "Blocks builds:" / "Warning:" | |
| F09 | Build combos: panel font size; start on the configuration built last | **panel rebuild pending** |
| F01 | button rows are WrapBoxes (wrap when narrow) | **panel rebuild pending** |
| F07 | tab title "WebShip" (`tab_display_name`) | **panel rebuild pending** |
| F14 | the in-panel guide starts with a contents list (links to each chapter) | HTML checked |

**Panel rebuild pending:** the panel asset is locked while an editor has the panel open. `panel_build.build()` now
detects that and keeps the old layout with a log warning, instead of failing. A layout marker (`LayoutV2`) makes the
asset rebuild itself the next time the panel is opened with no other editor holding it.

## Added in phase C

| ID | Finding | Evidence | Rule | Sev | Reach | Effort | Conf |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F38 | **three.js on the Quest misses a third of its frames:** 62 fps on a 90 Hz display, App GPU 14.0 ms (budget 11.1), foveation off. That gives judder (comfort). | [PHASE_C.md](PHASE_C.md), VrApi log | META (WebXR performance), comfort | 3 | E (VR) | S–M | high |

## Positive findings (keep)

- Tooltips say what to select before clicking (e04). Grayed buttons give their reason.
- Setup is a short status list with plain "OK" and a Details button (e02).
- The same actions are available from the UI and the command line, as current dev-tool practice recommends.
- The variant menu has a clear selected state (v06). The teleport refuses bad targets and gives a reason (v05).
- Scripts write a report next to the output (ExportReport.txt, WebShipReport.txt).

## For phase C (walkthroughs, needs you or the headset)

- **F26, F27, F33, F34, F35:** try on the Quest with hands (menu reach, wrong-button rate, tracking loss while
  holding).
- **F02, F15:** walk J2 (open project → Quest preview) and time every step and window switch.
- **F20:** open a published page on a phone.
- **Language: decided by the user on 2026-11-13: English only.** Consequence for F03: script failures must print
  WebShip's own English message instead of the system's localised (French) PowerShell error text.
