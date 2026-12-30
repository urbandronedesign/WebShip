# WebShip: handoff / current state

Read this first when resuming; it is loaded in every session, so keep it short (about 25 KB): newest entries on top, and
move an entry to [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md) once it is no longer needed to start work. The archive holds
the history, the measurements and the engine facts already researched: **search it before researching again.**

## Phones and tablets: the page can be walked without VR, 2026-12-30 (0.6.15)

A tap used to ask for a mouse capture phones don't have, and walking needed a keyboard. New `viewer/touch.js`: circle = walk, drag =
look, tap = go there / pick up, buttons Start point, Menu, Put down; menu fitted to the screen (`variants.dock`). Also fixed: the
white dot in the middle swallowed a mouse click exactly on it. Check: `Tools/three/tests/visual/touch_session.mjs` (20 s; server shared
with `xr_session.mjs` in `serve_export.mjs`), PASS on G4_galerie, its packaged site and Vol3. **Not tested: a real phone, Safari on
iPhone / iPad**, memory and frame rate there. Published sites need packaging again (no new export).
`Docs/WORKFLOW.html`: schematic of the whole workflow with what is done per step (a snapshot of 2026-12-30).
Release `v0.6.15-ue5.9.0` (touch controls and the left-hand VR menu): packaged plugin loaded in Unreal, a site made by the packaged toolkit
passed both browser checks, public download checked. Installed in the engine
on this PC (plugin and template only, loaded in Unreal); 0.6.14 is kept in `E:\WebShipData\release\pc_backup_before_0.6.15`.

## VR menu on the left hand, hand tracking checked, 2026-12-30 (0.6.15)

Hand tracking was already in the export, but nothing tested it and **the hands were drawn black** (lit materials, a baked scene has
no live light): now a matcap (`panel_view.js shadeWithoutLights`), controllers too. The menu, hint, messages (`flash`, invisible in VR until
now) and loading progress are attached to the left hand (owner). Opens with the palm to the face + touch of the wrist button (or left pinch
then), X on controllers; buttons by index finger, ray + pinch, or right trigger. New: `panel_layout.js` (pure), `panel_view.js`; `variants.js`
keeps the pages. Design system: `Docs/ux/XR_DESIGN_SYSTEM.html`, made from the code by `Tools/three/design_doc.mjs`.
Check without a headset: `Tools/three/tests/visual/xr_session.mjs` (stand-in WebXR device, 35 s), PASS on G4_galerie and Vol3.
**Not tested: the headset** (comfort, palm gesture, touch accuracy, tracking with both hands close, frame rate), the native app.
Sites already exported need packaging again (no new export).

## Setup window for the school PCs, 2026-12-30 (0.6.13, 0.6.14)

`Tools/install/WebShip-Setup.cmd` (double-click, asks for administrator rights) opens `WebShip-Setup.ps1`, a WPF window: list, tick, one
button that removes and then installs. It only drives `Clean-WebShip.ps1` (new `-Json`, `-PathsFile`) and `Get-WebShip.ps1 -WaitForEpic 240`.
Downloaded alone, the .cmd takes its scripts from the **latest release's assets**: every release must now upload the four files
`make_release.py` writes beside the zips (`SETUP_FILES`), or the link in INSTALL.md breaks. `Tests/test_setup_window.py` runs the real window off
the screen on the stand-in PC. Opened for real here (administrator question
answered, list right, nothing removed). Not tested: a real removal and install through the window, a school PC.
Release `v0.6.13-ue5.9.0` published: packaged plugin loaded in Unreal, public .cmd and toolkit download checked. Installed in the engine
on this PC (plugin and template only, loaded in Unreal); 0.6.12 is kept in `E:\WebShipData\release\pc_backup_before_0.6.13`.
Release `v0.6.14-ue5.9.0` (same checks): on a development PC the window now says so instead of "not ready yet"; nothing else changed. Installed in the engine
here the same way; 0.6.13 is kept in `E:\WebShipData\release\pc_backup_before_0.6.14`.

## Clean-up script for the school PCs, 2026-12-30 (0.6.12)

`Tools/install/Clean-WebShip.ps1` works alone: lists old installs, projects, Twinmotion exports and the install in use, deletes what is
chosen after typing DELETE (INSTALL.md section 7). "Made by WebShip" = `WebShip/template.json`; a project with only an `intake.json` source goes by
number only. `Tests/test_clean.py` runs it on a stand-in PC (`WEBSHIP_CLEAN_ROOT`): links never followed, a folder in use stays whole.
On this PC run in list mode only. Not tested: a real administrator run on a school PC, other accounts' folders, a network drive.
Release `v0.6.12-ue5.9.0` published: packaged plugin loaded in Unreal, packaged script tested, public download checked. Installed in
the engine on this PC (plugin and template only, loaded in Unreal); 0.6.11 is kept in `E:\WebShipData\release\pc_backup_before_0.6.12`. **Test trap:** Unreal crashes on a project under `%TEMP%` here (its path is the short
`ATELIE~1`, `FilenameToLongPackageName`): use a folder on `E:`.

## Student scene checked, full run passed, 2026-12-30

Students get one link: release `g4-gallery-scene-1` (`G4_gallery.zip`, and since today `Guide_etudiants_WebShip.pdf`; the page and the
guide ask for 0.6.11 and Optimized). **Don't hand out `G4_galerie_students.tm`:** it holds personal paths and 177 hidden trees.
Full run on the zip downloaded from GitHub, with the installed 0.6.11 (repo scripts, Production bake): export and import 1 min 57 s, Prepare 10 min 59 s,
web export 3 min 46 s; every step PASS, area 40 x 39 m from the marker, lamps at 25, 0.0 % pure white, 46.5 MB site.
Not covered: the panel's buttons, a Player Start placed by hand, the headset, a school PC.

## Install scripts: five more faults fixed, 2026-12-30 (0.6.11)

- `Get-WebShip.ps1` downloads, checks and unpacks first, then swaps the folders; a failed download, a damaged file or a folder in
  use leaves the old toolkit as it was. It works from inside the toolkit folder, and without `-Dest` goes to `machine.json`'s
  `webship_root` (then its own toolkit, then `C:\WebShip`): on this PC that is the repo, so it stops and says git pull.
- `-Role` has no default any more: a build node stays one.
- Run as administrator, KTX-Software and Open Image Denoise go into `%ProgramFiles%\WebShip\tools` and the Blender add-on into
  Blender's `extensions\system`, for every account; each other account ticks the add-on once. Lookups: `Tools/three/tool_paths.mjs`,
  `three.tool_roots`. `WEBSHIP_SHARED_TOOLS` moves that folder and stands in for the administrator in tests.

Tested: `test_install.py` (the new tests fail on the old scripts), the real 0.6.10 download, the changed installer in a sandbox with
real Blender 5.3 and a second empty account. **Not tested: a real administrator run, a real second account.** Known, not fixed:
winget may put FFmpeg and adb in the installing account's folder (both optional).

Release `v0.6.11-ue5.9.0` published: packaged plugin loaded in Unreal, 0.6.10 -> 0.6.11 update run in a sandbox, public download
checked. Installed in the engine on this PC
(plugin and template only, loaded in Unreal); 0.6.10 is kept in `E:\WebShipData\release\pc_backup_before_0.6.11`.

## 0.6.10 released, installed here, full gallery run passed, 2026-12-30

Release `v0.6.10-ue5.9.0`; 0.6.9 plugin and template kept in `E:\WebShipData\release\pc_backup_before_0.6.10`. On this PC copy only the
plugin and the template from a release: the full installer run from an unzipped release repoints `machine.json` to it.
Full run on `G4_galerie_students.tm` with the installed 0.6.10, scripts started the way the panel does: Twinmotion export and
import 1 min 46 s, Prepare with a Production bake 10 min 23 s (materials 4.2), web export 3 min 46 s; every step PASS, lamps at 25,
0.0 % pure white, 46.4 MB site. Not covered: the panel's own buttons and questions, the headset, Serre.
After the release: `prepare.ps1` also starts with `powershell -File` (the panel was not affected).

## Twinmotion lamps no longer burn out, 2026-12-30 (0.6.10)

Twinmotion exports lamps in real lumens (gallery: 750) beside a 100,000 lux sun; WebShip's sun is 3.14 lux and the lamps were
left as they were. The lighting step now gives them 1/30 (`webship/lamps.py`, intake `lighting.lamp_scale`): 750 -> 25, the value
set by hand in G4_galerie. A lamp changed by hand is kept (compared with the Datasmith file, then with an actor tag);
without that file nothing changes and the report warns. Gallery, fresh import, day preset, baked and exported: pure white in
the start view 10.1 % -> 0.0 %, viewer exposure 1.08 -> 8.12 (hand-tuned G4_galerie: 0.0 %, 5.81). Repeat run and
`lamp_scale` 1 checked. 1/30 comes from one scene; it puts Serre's lamps at 1.2 to 3.7 cd, Vol3's range (not baked). Not
tested: Serre, night preset, a headset. Scenes already prepared change at their next lighting run and bake.
**Test trap:** a project made by `tm_intake.py` uses the WebShip installed in the engine, not this repo: run
`install-into-project.ps1` on it first. The Optimized / Standard comparison below therefore ran with the installed 0.6.9 editor code
(driver, `tm-step.ps1` and export scripts from the repo).

## Optimize step: random Unreal crash fixed, 2026-12-30 (0.6.10)

Unreal builds Lumen mesh cards in the background from meshes the step is changing: access violation in `MeshUtilities` under
`FCardRepresentationAsyncQueue` (addresses matched to the engine's exports; same stack in G4_methode_A3 on 2026-12-23).
`tm-step.ps1` now runs its headless steps with `r.MeshCardRepresentation=0`; the engine then creates no such task.
Optimize repeated on the G4 gallery with an empty cache: 4 crashes in 38 runs without it, 0 in 30 with it. It depends on timing
(0 in 18 with four at once), so the engine source is the stronger proof. **Not covered:** the import (`tm_intake.py`)
and Optimize run from the panel in an open editor.

## Twinmotion export: Optimized instead of Standard, 2026-12-30 (0.6.10)

Owner's choice. The driver goes through the submenu (step `submenu`, on Standard, no click) and clicks `optimized`, 25 px lower;
2027.1 has a crop for it. The assisted message, the intake texts and the manuals say Optimized too.
Measured on `G4_galerie_students.tm` (trees hidden) against a Standard export: the same 170 objects, positions, 10 lights, 50
textures and byte-identical asset files; 57 materials instead of 58; 75 and 90 s against 93 and 105 s (too few runs to call it
faster). **No real gain there: the scene has no copied objects.** The 1.7 GB is Twinmotion's `Content` library, the same either way.
Identical materials become one and keep **one** of the names (`ile_rouge_inner_wall` now uses `floor_joint_dark`): rules by
material name (`materials.assign`, the wood roughness check) can hit other objects than before.
Imported into Unreal beside the Standard export (two new projects, `tm_intake.py`): the same 169 objects, 201,906 triangles,
lightmap settings, 10 lights and material parameters, no error; the materials step passes on the Optimized one (57 converted).
Then both all the way (`tm-step.ps1 -Step all`, `export-all.ps1`, same settings): 155 of 169 objects lightmapped, 46.4 MB site,
start screenshot the same (mean difference 0.21 of 255). Not tested: a scene with copies, the click in 2025.2 and 2026.2.

## Materials step: unchanged masters are kept, 2026-12-30 (0.6.10)

Every run rebuilt the eight `M_WS_*` masters. A rebuild gives a material a new StateId, part of the shader cache key, so 346
shader maps compiled again with nothing changed. `materials.build_masters` now keeps a master whose `WebShipMaster` tag
matches `master_stamp()` (the builder's source, its tables, the engine build); the tag is written only after the masters
compiled. Measured on a copy of G4_methode_A3, whole step on a converted scene: 55 to 76 s rebuilt (105 s the first time),
44 to 47 s kept. **The first Prepare of a scene gains nothing**: SerreBatch3's 27 min was a first run.
A master edited by hand now survives a repeat run; `WEBSHIP_REBUILD_MASTERS=1` rebuilds it.

The wood roughness, foliage and glass checks no longer open Twinmotion's library (`materials._instances` skips
`/Game/Twinmotion`): it compiled 141 shader maps on every run. Same copy, repeat run: 43 and 44 s before, 30 and 29 s after;
the same 9 wood and 6 glass instances selected. No instance in that folder is on a WebShip master in Serre_GRP01, Desert
or SUITE_1 (SUITE_1 is not converted, so it proves little). The gain on a first run is not measured.

## Collision export: a repeat takes half the time, 2026-12-30 (0.6.10)

The collision step tried up to four tolerances per object and repeated the failed ones on every export. It now keeps the
one that worked in `<Project>\Saved\WebShip\collision_hints.json` and starts there; the result is still checked, and a
changed object, another tolerance or a deleted file means the full sequence (`collision_export.simplify_checked`).
Measured on Serre_GRP01, old code / first run / repeat: 271 / 273 / 126 s, the three `.glb` files byte-identical. The first
export gains nothing. Stopping early on a large error was measured and rejected: the objects that fail every attempt
cost 3 s of 259 s in all, and the rule made up to 69 others heavier. What is left in a repeat is the one
simplification per object and reading the points to check (26 s).
Not tested: through `export-all.ps1` or the panel, or on another scene.

## Wrong area, black export, 2026-12-23 (0.6.9)

G4_methode_A3 was prepared for the wrong building: the `WebShip_Area_15m` box was read at import, then **Use selection** with
`roof_north_building` selected replaced it without a word. The visit started in a closed unlit room, the viewer took its exposure
there (20.3 instead of 5.8), and the export said PASS on black shots.

- `area.py`: **Use selection** and **Automatic** ask before a Twinmotion box's area is replaced (`from_marker`, `_save(confirm)`).
- `shots.mjs` measures the near-black share of each view; from 0.70 it is a warning (`WEBSHIP_SHOTS_WARN`, `WARN` in
  `ExportReport.txt`, the Export row of the Start tab), never a failure. Measured limit: the darkest good shot of 58 is 0.51.
- A PlayerStart placed by the user is now the start (`start._take_hand_start`, tag `WebShipByHand`); it was ignored before.
  Prepare asks when it is outside the area. Without an area or cameras: 15 m around it.

Tested: unit tests, the shots step on copies of the bad and a good export, the start step in a headless editor. Not tested: the
new questions clicked in the panel, a full Prepare. Open: the gallery's lamps look yellower and stronger in G4_methode_A3 than in
G4_galerie, cause not looked for.

## Install scripts: three faults fixed, 2026-12-23 (0.6.8)

- Node.js minimum is 22.12 (was 20): puppeteer-core asks for it. Same number in `Install-WebShip.ps1`, `setup-pc.ps1`,
  `machine_report.py`; `test_install.py` compares them with the lock file.
- `Get-WebShip.ps1` always runs the installer with `-Update`: after an update stopped by an open Unreal, the second run found the
  new toolkit already there, left the old engine plugin and said PASS.
- `Install-WebShip.ps1` compares the toolkit plugin's build id with the engine's (`UnrealEditor.modules`) before it copies: another
  build of 5.9 is a FAIL and nothing is replaced. An Epic hotfix of 5.9 therefore needs a new WebShip release.
- The G4 gallery scene (release `g4-gallery-scene-1`, never marked Latest: Get-WebShip.ps1 downloads the latest release) is linked
  from README, INSTALL and both manuals.

Tested with stand-in engines and releases in temp folders. Not tested: a real install on a fresh PC.

## Heavy scene warning before an import, 2026-12-23 (0.6.7)

The G4 gallery with its 145 street trees shown imported in 200 s, was saved, then Unreal closed: out of memory (115 GB in use,
limit 134 GB). `webship/import_memory.py` compares the export with the free memory (about 1 GB per million triangles of mesh,
measured, table in the file) and `firstrun._fits_in_memory` asks before the import, naming the groups to hide in Twinmotion
(`check._heavy_groups`). The command-line intake prints it. Datasmith only: not the Blender/USD import. The Lumen mesh cards in
the crash log are not the cause: same peak with `r.MeshCardRepresentation=0`.
**"Missing files" pop-up** (G4_methode_A2: the click was refused, VS Code covered Twinmotion, and the export waited for a
person). Two causes, both fixed in `Tools/twinmotion/driver.py`: the target was checked before Windows had drawn Twinmotion in
front (now up to 2 s, and a pop-up's button is retried for 60 s, also while someone uses the PC), and the work copy left the
scene's `<Project>/...` images behind, which is why the pop-up came at all (`copy_project_files`). Before a click with
no menu open the driver also waits up to 60 s for someone using the mouse (it used to give up at once). Tested with Twinmotion
2027.1 on copies of the G4 gallery, all trees hidden: the pop-up answered by the driver (image removed), then the whole way from
Unreal with the installed plugin (no pop-up, 83 s to the imported map).
**Export window closed:** the editor said an export was running for 3 h; `firstrun._watch` now sees the program end and says so.

## Set up project for Quest does everything, 2026-12-23 (0.6.7)

Found on a template project with WebShip installed in the engine: `three.webship_root()` ignored machine.json, so the Setup tab
said `npm ci` was missing and **Web site folder...** refused to package; `config` looked for WebShipXR beside the engine's copy,
so **Set up project for Quest...** failed. Both fixed (`test_projectsetup.py` runs a copy laid out as in the engine).
New: `webship/projectsetup.py` + `Tools/setup-project.ps1` (editor closed: C++ module, Wasm + Android platforms, Quest and web
profiles, compile, editor opened again; everything put back after a failure, or Unreal could not open the project),
**Install missing tools...** (`setup-pc.ps1`), Setup rows by purpose (`panel.setup_groups`; grey, not red, when the project was
never set up for the Unreal builds). The panel asset was regenerated. Tested in a real editor on a template project (compile
50 s, reopened, no error). Not tested: an APK or Wasm build of such a project, a PC without Visual Studio, a student PC.

## Automatic .tm export drives Twinmotion 2027.1, 2026-12-23 (0.6.6)

`Tools/twinmotion/profiles/2027.1.json`, calibrated on AN-5090-1 (2027.1.0, English UI, 1920x1080, 100 %): every position is
where 2025.2 has it. It is the first profile with reference crops (16 px, tolerance 9: at the default 24 px / 18 a missing Home
panel passed for its X, 14.1). Two driver bugs came out: `_verified` read the crop before Twinmotion was in front (it compared
VS Code), and the exe's version came from its folder name (a 2027.1 updated in place in Twinmotion2026.2 was refused; now
`install_version`). Tested on a copy of the G4 gallery: attached, and the full run (launch, Home panel, export, proof, close).
Not tested: another UI language, display scaling other than 100 %, the missing-images pop-up in 2027.1.
**From the menu** (Setup > Import Twinmotion project into this project...), tested in the editor on G4_prepare_test: refused
with a plain message while Twinmotion is open; a repeated export goes to `<name>_2`, a repeated import (Datasmith file or .tm)
to a new map `<name>_2` (both used to fail), and the import copies only new or changed shared Twinmotion files (the open
editor holds some: WinError 32). With the 145 street trees shown the export took 5.5 min and 5.2 GB; hidden, 1 min and 2.3 GB.

## Prepare from inside Unreal, 0.6.5, 2026-12-23

The Start tab (first tab of the panel): import, best-quality area, prepare and bake, look, web export, headset, with buttons
only. Design, tests and what was not tested: [PLAN_PREPARE_IN_UNREAL.md](PLAN_PREPARE_IN_UNREAL.md). New: `webship/area.py`
(the `WebShip_Area_15m` marker made in Twinmotion, the selection, Show area), `prepare.py` + `Tools/prepare.ps1` (runs
`tm-step.ps1 -Step all` with the editor closed, then opens it again; Resume after a failure), `guided.py` (the tab's texts).
A thin slab under the floor works as the marker: only its width and depth count (a cube around the building hides it in
Twinmotion). Installer: stops when Unreal is open during a plugin update (robocopy retried a locked DLL for ever), checks the
scripts the panel's buttons start, ends with the next step.
**`Tools/test-ui.ps1` needs the WebShip tab docked:** in the editor's sidebar nothing is drawn and it stops.

## Open work (as of 2026-12-30)

Collected from the archived entries; the archive has each one's detail. Check the code first: an item may be done.

**Needs the headset**
1. A Quest session on a Twinmotion scene: script in [ux/TEST_SESSION_NEXT_WEEK.md](ux/TEST_SESSION_NEXT_WEEK.md). Frame rate
   (last logged: 62 fps on a 90 Hz display, Vol3, 2026-11-13), foveation, the vegetation work (`?grassthin=0`, `?imp=0`
   against the defaults), HDRI backdrop, light switches, the VR fixes F26 to F35.
2. Quest pendants and bedroom mirror of Vol3 against Cycles: the owner weighs look against cost.

**Needs an editor or another PC**
3. The panel's newer questions and dialogs clicked by hand; the Poly Haven gallery and the photo-ground backdrop.
4. A real install on a fresh PC and on a student PC; a Twinmotion copied from the share starting on a PC that never had it.
5. An APK or Wasm build of a project made by "Set up project for Quest".

**Quality**
6. The gallery looks yellower in G4_methode_A3 than in G4_galerie: its preset is golden hour (sun 3200 K), G4_galerie's
   sun is white; probably that, not confirmed. Twinmotion's lamps stay on in a full bake with every preset (owner, 2026-12-30:
   presets say `auto`, the menu text too); fast, quest and final bakes switch them off, except with the night preset.
7. Interiors with no exported lamps come out dark: the lighting step should say so or add light.
8. Blender route: pool water, polished metal, multi-room texel density ([PLAN_BLENDER_BAKE.md](PLAN_BLENDER_BAKE.md)).
9. GPU Lightmass atlas packing (about 65 % of texels empty on SUITE_1).

**Speed (assessed 2026-12-30)**
10. Materials: a first run on a large scene (SerreBatch3, 27 min) is not profiled.
11. Optimize (13.5 min) and audit (13 min) on SerreBatch3: not profiled yet.
12. Old Twinmotion exports pile up (`twinmotion_export\<name>_2`, `_3`...: 5.1 GB in G4_methode_A3): a clean-up action
    that asks first.

## Facts needed often

- **Engine:** UE 5.9 at CL 61469031 (hotfix of 2026-12-14; read `Engine\Build\Build.version`, not the launcher's list).
  Its Python is `Binaries\ThirdParty\Python3\3.13\Win64\python.exe`. GPU Lightmass's VoxelizeScene crash is fixed there:
  no patched plugin copy any more. A new Epic hotfix needs the C++ rebuilt and a new WebShip release.
- **Twinmotion:** 2027.1 is required; on AN-5090-1 it sits in the folder `Twinmotion2026.2` (updated in place), so
  read the version from the install, not the folder name. The studio has no Epic Developer Portal organization: no
  offline installers.
- **Every scene type bakes**, exteriors included (owner, 2026-12-22); `"exterior_mode": "dynamic"` in the intake opts out.
  GPU Lightmass first, CPU as the fallback.
- **Rooms were removed** after measurement (owner, 2026-12-22): not stable from one run to the next. Don't rebuild them.
- **Lighting on SUITE_1 is the owner's, by hand:** don't re-run the lighting or HDRI steps there.
- **Marketplace scenes (Vol3) can't be published:** anything on the site can be downloaded.
- **Tests:** `Tools\test.ps1` runs everything that needs no Unreal, Blender or headset.
- **Data on this PC, not in the repo:** `E:\WebShipData\` (`sources\blender\` with the Cycles references, `exports\`,
  `jobs\`, `release\`). The first Cycles bake spike (2026-12-13, never committed) is in
  `archive\spike_cycles_bake_2026-12-13`.

## Where to look in the archive

| Subject | Section of [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md) |
| --- | --- |
| Installer, machine self-test, Twinmotion share copy, template tile | "Installer, 2026-12-20", "Installer self-test isolated" |
| 0.6.2 fixes (site, shots, denoise), Rooms removal | "G4 galerie batch report" |
| Engine hotfix, plugin rebuilds | "Read first too: the UE 5.9 hotfix" |
| Blender / Cycles route, scores against Cycles | the three "Read first" sections of 2026-12-14 and 15 |
| GPU bake, HDRI backdrop, Poly Haven, native parity | the "2026-12-12" sections |
| Bake audit, lightmap density, panel buttons, Niagara effects | "State on 2026-12-11", "bake audit v2" |
| What the `.tm` file contains | "Twinmotion fidelity survey", "plan item 9" |
| Android toolchain, Quest APK, web isolation (M0 to M5) | "Status (2026-11-12)", "Next steps" |
| Android config, why not WebXR in UE, collision, glTF lightmaps, compression, reflections, toolsets | "Facts found so far" |
| Twinmotion intake, materials, headless limits | "M6: Twinmotion intake" |
| Planner, SketchUp, SUITE_1, merging, ship map | "M7: AutoPrep" |
| WebXR controls, grab, variants, publishing | "three.js app for web + Quest" |
| UX audit findings, headset measurements | "UI / UX audit" |

## Goal (one line)

An internal, **Python-first, editor-only** UE 5.9 plugin, **WebShip**, that turns one project into both a **web
build (no VR)** and a **standalone Meta Quest 3 VR APK** (Android + OpenXR): a walkthrough with controllers, hand
tracking and interaction. ~~The Quest APK comes first.~~ The first APK target is
`E:\UE5Projects\ArchvizInteriorvol3`, map `/Game/ArchVizInteriorVol3/Maps/Interior`.

> **Direction change (user, 2026-11-13 evening): "the WebXR version is way better than this implementation".**
> The native UE Quest APK work is **stopped**. The **three.js / WebXR viewer** (section "three.js app for web +
> Quest", [THREE_VIEWER.md](THREE_VIEWER.md)) is now the Quest route. Unreal stays the authoring and export tool
> (scene.glb, collision, lights, probes, variants). The APK pipeline is kept as it is (it builds and installs), but
> it isn't being developed further. Where it stopped: see "Native Quest APK: state when stopped" under Next steps.

> **2026-12-07: WebXR runs on the Quest 3 without adb.** The headset never showed "Allow USB debugging" (stayed
> `unauthorized`), so `-Quest` (`adb reverse` → `http://localhost`) was unusable. New `Tools\three\serve_https.py`
> (serve.py's Handler over HTTPS on 0.0.0.0, per-PC self-signed cert in `%LOCALAPPDATA%\WebShip\cert` made with
> Git's openssl) + `export-all.ps1 -ServeOnly -Lan`. User opened `https://192.168.0.20:<port>/` in the Quest
> Browser, passed the warning, ENTER VR: Vol3 works in VR. Not yet measured: VrApi fps, controls/hands pass. Not in
> the editor menu yet (USER_GUIDE lists the command). Doc: THREE_VIEWER.md section 2.

## Decisions made with the user

- Folder: `E:\UE5Projects\WebShip` (plugin in `Plugins\WebShip`, plus a host project `WebShipHost` to be created).
- Internal tool, not for Fab.
- Strategy: **Python-first**. Scene preparation is editor Python, also exposed as MCP toolsets. Builds are a headless
  `Tools\webship.ps1`. VR content comes from `TP_VirtualRealityBP`. Chosen over a C++ subsystem after an audit.
- Quest: ~~**standalone APK** (native), **not** WebXR and not Pixel Streaming.~~ **Superseded 2026-11-13:** Quest
  = the three.js WebXR viewer (user preferred it after testing both on the headset). Native APK paused.
- VR scope: walkthrough (teleport/turn) + **hand tracking** + **interaction** (grab/select, variant menu). Mixed
  reality is not in scope.
- Meta XR plugin: preferred if it runs on 5.9 (**decision gate in M1**). Order: official 5.9 build → recompile the
  5.8 source → engine OpenXR + OpenXRHandTracking as the fallback.
- Order of milestones: M0 skeleton → **M1 Android toolchain + gate + first APK** → M2 VR walkthrough → M3 Quest
  performance → M4 web pipeline port → M5 panel / docs / tests.

## Working conventions (from earlier sessions)

- The user runs editor-side scripts (Output Log > Cmd > `py "<path>"`). Don't edit maps or assets from outside while
  the editor has them open. Syntax-check scripts with the engine Python before handing them over.
- Builds: `$env:EMSDK = [Environment]::GetEnvironmentVariable("EMSDK","User")`. Use `-nocompileeditor` while the
  editor is open. Run builds in the background; check for `BUILD SUCCESSFUL`.
- Don't open game or editor windows on the user's screen without asking.
- Report measured numbers, and say so when an estimate was wrong.
