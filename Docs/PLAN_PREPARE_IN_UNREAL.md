# Plan: prepare a scene from inside Unreal, with no PowerShell

**Status (2026-12-23):** built on top of 0.6.4 and tested on a new project with the G4 gallery (results below).
In 0.6.5. Builds steps 5 and 6 of
[PLAN_AUTOPREP.md](PLAN_AUTOPREP.md) (Prepare runner, Import page), which were planned and never done.

## Goal

A student with a Datasmith export gets to the web visit with buttons only: import, check the best-quality area,
Prepare, check the look, export. No PowerShell and no JSON editing.

## What exists in 0.6.4

| Need | In Unreal today | Missing |
| --- | --- | --- |
| Import a `.udatasmith` | Yes: menu Setup, `firstrun.import_datasmith_here` | It ends without offering the next step |
| Best-quality area (`zones` in `intake.json`) | No: guessed by `zones.propose`, or edited by hand | A control, and a way to see the area |
| Prepare (plan to bakereport) | No: only `tm-step.ps1 -Step all`, with the editor closed | A button, its progress, its result, a resume |
| Sky, sun, exposure | Yes: Lighting card | - |
| Bake again | Yes: Bake lighting card | - |
| Web export and preview | Yes: menu and WebXR tab | - |
| Quest preview over the network | No: the menu only does the USB cable | A button for `export-all.ps1 -ServeOnly -Lan` |

## Design

### 1. Best-quality area

`zones.play` in `intake.json` stays the only source of truth: every step already reads it, and `tm_plan.py` keeps a
zone that is already there. Three ways to set it, in this order:

1. **A box made in Twinmotion.** An object named `WebShip_Area_15m` drawn around the building. At import, WebShip reads
   its bounds, adds the margin in its name (none in the name = 0 m), writes the zone, then deletes the object from the
   Unreal map so that it is never rendered, baked or exported. One box in the `.tm` gives every group the same limit.
2. **From the selection.** Select the building, type a margin (15 m by default), press **Use selection**.
3. **Automatic**, as today, when neither is given.

**Show area** draws the box in the viewport with its size in metres. Bounds are horizontal only (X and Y), as `zones.py`
uses them. The outer ring (`mid_radius_m`) is a second field, 50 m for an interior.

**Order matters.** Optimize reduces meshes outside the area, so changing the area after Prepare does not bring them back.
Once Optimize has run, the card is locked and says to import the scene again into a new project.

### 2. Prepare button

The steps run headless and need the map closed. The button reuses the way **Bake lighting** already reopens the editor
(`gpuopen`), not a second implementation inside the editor:

1. Checks: scene imported, area shown in the dialog, free disk space, no other WebShip step running.
2. Asks once, saves, writes `WebShip/prepare.json`, starts `Tools/prepare.ps1` in its own window, quits Unreal.
3. `prepare.ps1` waits for the editor to close, runs `tm-step.ps1 -Step all`, and records each step in `prepare.json`.
4. It opens Unreal again on the map, after a success **and** after a failure.
5. At start, the panel shows the result: done, or the step that failed, its reason, its report and a **Resume** button.

Bake choice on the Start tab: Preview, Medium, High or Production.

Rejected: running the steps inside the open editor. They are written and tested headless, they load and save the map
themselves, and a GPU bake may need a restart anyway.

### 3. One guided page

A first tab, **Start**, with a status dot and one button per row: Import, Area, Prepare, Look and light, Web export,
Headset. A row is enabled when the one before it is done. After an import the panel opens on this tab. The other tabs
do not change.

**Headset** runs the network preview and shows the address to type in the Quest.

## Changes

| File | Change |
| --- | --- |
| `webship/area.py` (new) | Marker name, bounds + margin to `zones`, lock rule. Pure functions apart from the thin Unreal layer |
| `webship/prepare.py` (new) | Checks, `prepare.json`, start, result at editor start, resume |
| `Tools/prepare.ps1` (new) | Wait for the editor, run `tm-step.ps1 -Step all`, record, reopen. `tm-step.ps1` is unchanged |
| `webship/firstrun.py` | Read the marker after the import; open the Start tab; stop recommending the automatic `.tm` import for Twinmotion 2027.1 |
| `webship/panel_spec.py`, `panel.py`, `menu.py` | Start tab, area controls, menu entries (Prepare, Quest over the network) |
| Guides (English, French), `USER_GUIDE.md` | Buttons first, PowerShell as the alternative |

No change to the file formats: 0.6.4 projects keep working.

## Order

1. **Area**: `area.py`, marker, selection, show, lock. Unit tests.
2. **Prepare**: `prepare.py`, `prepare.ps1`, result, resume. Unit tests, then a small scene.
3. **Start tab** and network preview.
4. **Full test on the G4 gallery**, guides, version 0.6.5.

## Tests that decide if it is done

1. The gallery with a `WebShip_Area_15m` box gives the zone set by hand in the G4 project (min -1515, -2441; max 2472,
   1500) within 10 cm, and the box is absent from the map and the web export.
2. A new WebXR (WebShip) project goes from `.udatasmith` to a web export that passes every check, buttons only.
3. A step made to fail: Unreal reopens, names the step, and Resume finishes from there.
4. Cancelling at the save dialog changes nothing.
5. The panel in a project made with 0.6.4 still opens and works after the update.
6. All existing tests pass.

### Results (2026-12-23, G4 gallery, Preview bake)

| Test | Result |
| --- | --- |
| 1. Area from the box | Pass. Same zone as the one set by hand; no marker in the map or in the export |
| 2. New project, buttons only | Pass. Import 39 s, prepare about 20 min, bake 11 s, export with all steps PASS (56 MB site) |
| 3. A step made to fail (bake) | Pass. Unreal reopened, named the step; Resume ran only the bake and its report |
| 4. Cancel the save | Pass in `Tests/test_prepare.py` (stand-in editor), not tried by hand |
| 5. A project made with 0.6.4 | Pass for the panel's checks on the files of G4_galerie; that project was not opened |
| 6. Existing tests | The 52 tests that need no Unreal and `test_m5_panel` pass. See below for two others |

- `Tools/test-ui.ps1`: one click out of 44 (Bake lighting's Run) misses the first time its page opens; 0.6.4 does the same.
  It also needs the WebShip tab docked: with the tab in the editor's sidebar, nothing is drawn and the test stops, in 0.6.4
  too.
- `test_m5_menu` fails on "last quest config, last web config" (the test project has no builds); same in 0.6.4.
- Not tested: a Production bake through the button, and the network preview in a real headset (the server answers on the PC).

## Risks

- **Prepare closes Unreal** for the whole run (22 minutes from plan to audit on the gallery, plus the bake). The dialog
  and the window title must say so.
- **The WebXR template with a Datasmith import has not been run with the gallery scene.** Test 2 covers it.
- **Object names from Twinmotion:** the gallery's `.udatasmith` keeps them as labels. To confirm for a Twinmotion box,
  including a suffix added to its name.
- **The panel is a generated asset** (`EUW_WebShip`): an update must ship it rebuilt.

## Not included

- Driving Twinmotion's export. It stays one manual action.
- Lamp brightness: the gallery spots needed 25 lm by hand. Since 2026-12-30 the lighting step does it (`webship/lamps.py`,
  intake `lighting.lamp_scale`); there is no field for it in the panel.
