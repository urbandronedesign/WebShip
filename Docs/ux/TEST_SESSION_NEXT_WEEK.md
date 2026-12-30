# UX test session (planned for the week of 2026-11-16)

Everything from the UX audit (2026-11-13) that needs the user, the headset or a phone, in one session. About 1 h 30.
Background: [../PLAN_UX_AUDIT.md](../PLAN_UX_AUDIT.md), findings and fixes: [PHASE_B_FINDINGS.md](PHASE_B_FINDINGS.md),
partial walkthroughs: [PHASE_C.md](PHASE_C.md).

Write each result in PHASE_C.md (OK / problem + what happened). Claude reads the frame-rate log.

## 0. Before (Claude, 5 min)

- Quest on Wi-Fi adb: `adb connect 192.168.0.10:5555`. The IP may have changed: see USER_GUIDE 4.1. Headset awake,
  charging.
- Start the Quest preview of Vol3, and start the log:
  ```powershell
  $env:ANDROID_SERIAL = "192.168.0.10:5555"
  E:\UE5Projects\WebShip\Tools\three\export-all.ps1 -Project E:\UE5Projects\ArchvizInteriorvol3 -ServeOnly -Quest
  adb logcat -c; adb logcat -v time -s VrApi:I chromium:I > Docs\ux\phaseC_quest_logcat_<date>.txt
  ```
- Summary of the log: FPS / refresh, App ms, Fov, Stale (the PowerShell in HANDOFF_ARCHIVE, "Phase C started").

## 1. Quest frame rate, F38 (Claude + user on the headset, ~30 min)

Baseline (2026-11-13): **62 fps on 90 Hz, App GPU 14.0 ms, foveation off.** Target: no missed frames (Stale ≈ 0)
at the chosen refresh rate.

- **Claude, before the session:** a Quest tier in the viewer, each change behind a URL switch so it can be measured
  alone:
  - `?hz=72` → `XRSession.updateTargetFrameRate`;
  - `?foveation=1` (exists);
  - `?mirrors=0` (exists);
  - `?xrscale=0.9` (exists).
- **User:** stand at the same spot (the start point) for 30 s per URL, looking at the window:
  1. `http://localhost:8960/` (baseline again);
  2. `?hz=72`;
  3. `?hz=72&foveation=1`;
  4. `?hz=72&foveation=1&mirrors=0`;
  5. if still short: add `&xrscale=0.9`.
- Claude reads FPS / App ms for each window, picks the lightest set with no missed frames, and makes it the default
  when the page runs in a headset. The user then checks it looks sharp enough.

## 2. VR checklist (user on the headset, ~15 min)

Fixes made 2026-11-13, written in the code but not confirmed. For each: OK, or what went wrong.

*Controllers*

| # | Check | Finding |
| --- | --- | --- |
| 1 | Right stick forward on a wall or the sofa: **red cross** where the arc lands; on the floor: green ring | F31 |
| 2 | The controller **vibrates**: target becomes valid, teleport, grab, drop, menu hover, menu press, snap turn | F28 |
| 3 | Snap turn 45°: comfortable? | F32 |
| 4 | **X** menu, at the left controller: distance and height comfortable? Smallest text readable? | F26 |

*Hands*

| # | Check | Finding |
| --- | --- | --- |
| 5 | Left palm to the face: round button at the wrist; touching it opens the menu beside the hand. The right index finger **highlights** a button and presses **the one you meant** (also the tabs of a full menu). Do both hands stay tracked? | F35, F27 |
| 6 | Gesturing with the left hand: does the menu open **by accident**? Does the palm gesture work every time it is meant? Is the click on a press right? | F33 |
| 7 | Pinch-grab a vase, **hide the hand behind your back**: it drops; bring the hand back: **no teleport** | F34 |
| 8 | Right pinch away from objects, aim, release: teleports where aimed | |

**Unreal APK, same checks 4–6** (Install and launch on Quest; Shipping APK of 2026-11-13). The two menus differ
(F30). Which feels better? That decides the shared design.

## 3. Editor (user at the PC, ~15 min, Vol3 open)

| # | Check | Finding |
| --- | --- | --- |
| 9 | Dock the WebShip panel narrow (~400 px): the buttons **wrap**, none disappear | F01 |
| 10 | Select a small object → **Make grabbable** → **WebShip > Undo last grab / variant change** → the change is gone. Undo again → it's back | F05 |
| 11 | Save the map → the three.js card says **"Out of date … Export again"** | F15 |
| 12 | Panel **Guide** tab: the contents list links jump to the chapter | F14 |
| 13 | Stop a build or export window halfway (close it): what the panel says; is it clear? | F02 (not fixed) |

## 4. Two timed tasks (user at the PC, Claude notes, ~15 min)

- **J2:** from the open project to the scene on the Quest (Export + preview → Preview on Quest → headset). Count
  steps, windows, waits, hesitations.
- **J7:** recover from a failed export: Claude breaks one on purpose (e.g. a wrong map name). Does the message say what
  to do, and does the user find the fix without help?

## 5. Phone (user, 5 min, needs a published page or the PC's address on the same Wi-Fi)

- Open the viewer on a phone. Expected after the fixes: the help is folded, the VR button is readable. Known gap:
  **no touch controls** (F20, not fixed). Can a visitor do anything?

## After the session

- Claude: fill in PHASE_C.md, re-rate the findings, write **phase E**: `Docs/UX_AUDIT.md` (report, ranked backlog of
  what's left: F02 notifications in the editor, F04 fewer modal dialogs, F12 form for renames, F13 Twinmotion page,
  F19 keyboard access, F20 touch, F29 grab highlight, F30 one menu design, F32 comfort options, F37 setup helper;
  mock-ups for the top 5).
- User: picks what to build next (phase F).
