# WebShip: handoff / current state

Read this first when resuming. The approved plan is in [PLAN.md](PLAN.md). Background knowledge from the earlier
manual work is in `E:\UE5Projects\webproject\RUNBOOK.md` (§1–13) and `E:\UE5Projects\webproject\CLAUDE.md`.

## Wrong area, black export, 2026-12-23 (after 0.6.8, not released)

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

## Twinmotion version read from the install, 2026-12-22 night (uncommitted, after 0.6.3)

AN-5090-1 "had no 2027.1" for two days: the Launcher had updated C:\Program Files\Epic Games\Twinmotion2026.2 IN PLACE
to 2027.1 on 2026-12-20 (Twinmotion.log AppVersion="2027.1.0"; no Launcher manifests on this PC, per-user Launcher).
Every install carries `Twinmotion\Binaries\Win64\StaticConfig\online.cloudpublishing` = "2027.1.0" (the exe and
Build.version do not: engine 5.8.4 CL 61585418). Install-WebShip.ps1 (Get-TwinmotionVersion), machine_report.py
(twinmotion_folder_version, also for the machine.json exe hint) and Copy-Twinmotion.ps1 read it first, then the
Launcher's list, then the folder name. -CheckOnly here: WEBSHIP_INSTALL PASS, Twinmotion 2027.1 OK. Consequence: the
.tm export line now WARNs "no driver profile for 2027.1"; machine.json still pins twinmotion_version 2026.2, so
driver.py drives the 2027.1 app with the 2026.2 step table, as it has since 2026-12-20 unnoticed. **Open: calibrate a
2027.1 profile, or confirm the 2026.2 table still matches 2027.1's UI.** Twinmotion's MCP server (localhost:8100/mcp,
this build) is an alternative to UI driving worth evaluating.

## Installer self-test isolated, 2026-12-22 evening (uncommitted, after 0.6.2)

0.6.2 installed on AN-5090-1 (`Install-WebShip.ps1 -Update -SelfTest`, elevated, from the git checkout): steps 1-8 OK
(only FAIL: Twinmotion 2027.1 missing). Step 9 vanished: the installer, the self-test and export-all all ended at
16:48:12, one second after the gltf export editor exited. No error, no Application crash event; the Windows PowerShell
log shows the installer + self-test engines stopped and export-all with no stop event = a console control event (Ctrl+C,
Ctrl+Break or close) reaching every process of that console. Cause NOT found: the self-test deleted the run's logs at
the next run, an unelevated rerun and a fresh-console rerun both PASS, an elevated rerun was declined at UAC. A window
closed by hand is not ruled out. Fix (cause-independent): step 9 starts the test in its OWN hidden console
(Start-Process -WindowStyle Hidden, stdout/stderr to `<DataRoot>\machines\selftest\<host>\selftest-run.log`), streams
the log while it runs, and reports `FAIL ... ended with no result line ... see selftest-run.log` when the test dies.
Verified with a harness running the exact step-9 block in a fresh console: PASS (own conhost, streamed), and the test
tree killed mid-export -> the FAIL line, installer carried on, no editor left. Also fixed: the bake backend printed
`(?)` / `@{bake=}`: intake.json keeps it as `bake_backend.bake.used` (Test-WebShipMachine + machine_report read it).
**Still to do: one elevated `-SelfTest` run on a tester PC** to see whether the vanish repeats there (now it would
leave a log and a FAIL).

## G4 galerie batch report, 2026-12-22: the web stage fixed, Rooms removed, every profile bakes (uncommitted)

A tester ran one Blender scene (G4 galerie, 159 MB compressed, 142 files) on 7 machines with 0.6.1: bake PASS
everywhere, web stage FAIL everywhere. Fixed, each reproduced first:
- **site** crashed on `three\probes_blender` when blenderprobes placed but did not bake: the dir's marker
  `../probes_blender.json` sits BESIDE it, `isfile(dir/../x)` is True on Windows with no dir (same in Node: path.join
  folds it). three.py make_site + publish_files.mjs copyScene check the folder itself. The `.webship-site` marker is
  written FIRST now (a crash left an unmarked folder and the retry refused it); `_half_made_site` accepts a 0.6.1
  leftover (only scene/, .git and viewer files). Tests: test_three_publish.py, publish_files.test.mjs.
- **shots REQFAIL**: serve.py = ThreadingHTTPServer with Python's listen backlog 5 and HTTP/1.0 (a connection per
  file): 334/507 texture GETs refused at 64 concurrent sockets; Chrome retried, PNGs looked right. Now backlog 512,
  HTTP/1.1 keep-alive, daemon threads: 507/507 at 6, 64, 256 sockets. REQFAIL lines carry the errorText now.
- **shots protocolTimeout**: waitForFunction is one CDP call; 240 s wait > puppeteer's 180 s protocol timeout. shots
  waits for the viewer's `window.__ready` (`--ready-min`, default 15, env WEBSHIP_SHOTS_READY_MIN), protocolTimeout
  above it, a pageerror ends the wait, then network idle, then 10 s.
- **denoise/audit FAIL on dynamic lighting**: fb996e2 wrote the skips but never set `$dynamicLit`. Set in export-all
  from steps.lighting_setup.kind "exterior-dynamic", EXCEPT lighting.baker "cycles" (BlendPavilion: Unreal-dynamic with
  10302 Cycles lightmapped nodes, audited).
- **Every profile bakes** (owner): exterior + large_site "lighting" "baked", DEFAULTS exterior_mode "baked".
  `lighting.lighting_mode()`: intake "lighting" "exterior_mode": "dynamic" keeps an open-air scene unbaked and beats the
  profile. Docs (manuals EN/FR, USER_GUIDE, READMEs) say so.
- **Rooms REMOVED** (owner, after measurement): same input = same rooms, but a 10 % cell change gave 3-6 rooms on
  BlendVol3 (4 real), a 5 cm grid shift split the living room, the cell came from the scene bounds; G4 gave 1-32 on 7
  machines. Gone: rooms_export.mjs, rooms_plan.mjs, viewer/rooms.js, tests/rooms.test.mjs, the export step, rooms.json
  in publish_files, the R list / VR Rooms tab (R = back to start again, checked). The VR menu hint moved to
  viewer/menu_hint.js. The Blender probe placer keeps its own room flood (probes only).
- Not fixed: the profile guesser took the gallery (12 lamps) for an exterior; with exteriors baked it matters less.

## Installer, 2026-12-20: Twinmotion 2027.1, Blender latest, Get-WebShip.ps1, the WebShip tile (uncommitted)

The owner asked the installation script to install Twinmotion 2027 (2027.1, released 2026-12-15), Unreal 5.9, WebShip and
the latest Blender, and to make the template visible in Unreal. What changed (Docs/INSTALL.md section 3 has the detail):

- **Step 1 installs instead of only checking.** An offline installer given (`-UnrealInstaller` /
  `-TwinmotionInstaller`, or left in `<DataRoot>\installers\UE_5.9` / `Twinmotion2027.1`) runs: `.msi` silent, `.exe`
  waited for. Epic documents the unattended route for the engine only (UnrealEngineInstaller.msi, Developer Portal,
  organization admins). Otherwise the Epic Games Launcher is installed (winget) and opened, with a [TODO] line saying
  what to click; `-WaitForEpic <min>` waits for `LauncherInstalled.dat` to list the install. **Not run for real yet**
  (would open the Launcher on this PC); the msiexec and launcher-URI routes are unproven on a machine.
- **Twinmotion 2027.1 has no driver profile.** machine.json now gets `twinmotion_exe` + `twinmotion_version` of the
  newest installed Twinmotion that HAS `Tools\twinmotion\profiles\<v>.json` (here: 2026.2). Before, it took the newest
  exe while the version stayed 2026.2, which would have driven 2027.1 with the 2026.2 click table. **Next:** install
  2027.1, then calibrate a `2027.1.json` profile (`driver.py calibrate`). A .tm saved in 2027.1 does not open in 2026.2.
- **Blender:** an installed one is `winget upgrade`d; machine.json `blender_exe` follows the newest in Program Files (a
  pin outside it stays).
- **Get-WebShip.ps1** (Tools/install): latest release toolkit from GitHub, SHA-256 against the asset digest AND
  SHA256SUMS.txt, an older toolkit renamed (never deleted), a git checkout refused, then Install-WebShip.ps1 (`-Update`
  after an upgrade).
- **The WebShip tile:** `Plugins/WebShip/Templates/TemplateCategories.ini` + `Media/WebShip_2x.png` (600x200, from
  `Tools/template/category.svg` via `render_category.mjs`). Unreal reads a category file from every DISCOVERED plugin's
  Templates folder (GameProjectGenerationModule.cpp), enabled or not; Epic's Templates folder can hold only its own.
  The template lists `Categories=WebShip` beside AEC; the installer refreshes an installed template's TemplateDefs.ini.
  Needs the engine plugin copy, so this PC needs `Install-WebShip.ps1 -Update` (elevated) to show it. **Not yet seen in
  Unreal's Project Browser.**
- Tests: test_install.py (versions in step with machine_report, tile files, Get-WebShip checks), test_guide_manual, test_machine: PASS.
- **Already installed = next** (owner, same day): any UE 5.9 is kept; an installed Blender is kept (`-UpgradeBlender` to
  update it). **Then the owner ENFORCED Twinmotion 2027.1**: only 2027.1 counts (older ones stay, untouched), missing =
  FAIL for every role; machine_report REQUIRED_TWINMOTION + a "Twinmotion 2027.1 (required)" line. The .tm export driver
  still runs the newest version WITH a profile (2026.2) until profiles/2027.1.json is calibrated.
- **Twinmotion with no click** (the studio has NO Epic Developer Portal organization: no offline installers for UE or
  Twinmotion): `Tools/install/Copy-Twinmotion.ps1` Publish (a Launcher install -> `<data_root>\installers\Twinmotion2027.1`,
  /MIR without .egstore, share.json counts) / Install (share -> Program Files, /E never deletes, share checked BEFORE
  copying, every file checked after, vc_redist /quiet, Start menu shortcut, `.webship-copied`). Install-WebShip.ps1
  `-ShareTwinmotion` publishes; step 1 installs a missing 2027.1 from the share. Tested on temp folders
  (test_copy_twinmotion); **not yet with a real 2027.1** (needs one Launcher install first; does a copied Twinmotion
  start on a PC that never had it? first thing to check). Unreal has the same problem (no portal): a share copy would
  work for WebShip's scripts (machine.json engine_dir) but the Launcher and .uproject double-click would not know it.
- **Template test scene + machine self-test** (owner: "a very basic scene with a HDRI backdrop to trigger a test on every
  machine"): make_start_map.py builds a pavilion of /Engine/BasicShapes (slab, 4 columns, 2 walls, roof, sphere, cylinder,
  cone) on the 50 m floor, intake "backdrop_mode" "on" before the day preset: WS_HDRISky with M_WS_HDRIBackdrop (the
  map fails without it). Template rebuilt here: WEBSHIP_TEMPLATE PASS (backdrop.plan says "no enclosed building": it
  centres on the player start; fine). build_template.py now strips Content/Developers + Collections and scans folder
  NAMES: **the 0.5.0 template shipped Content/Developers/<the build machine's Windows user name>** (empty folders) in
  the public release. `Tools/install/Test-WebShipMachine.ps1`: project from the installed template ->
  `<data_root>\machines\selftest\<host>\WSSelfTest`, tm-step bake (Preview, GPU first), export-all, bakereport,
  selftest.json + WEBSHIP_SELFTEST; `Install-WebShip.ps1 -SelfTest` runs it as step 9; machine_report shows a "Machine
  self-test" line and a fleet column.
- **First real run, AN-5090-1, 2026-12-21 (0.6.0 as released): FAIL, three bugs, fixed in 0.6.1.** (1) GPU Lightmass
  asserted 1 s after editor start on the fresh project (LightmapGBuffer.h:223 TryGetShaders; material shaders still
  compiling), CPU fallback baked: tm_bake_gpu.py now has a "shaders" phase (AutomationLibrary
  .finish_loading_before_screenshot in rounds until one is idle) before configure/launch; covers bake, testbake and
  bakelayers. (2) the open pavilion is an "exterior" -> exterior_mode dynamic -> Movable sun/sky, no lightmaps, export
  denoise + audit FAIL: make_start_map.py writes lighting "exterior_mode": "baked" and fails a Movable sun. (3) no
  "sky" in lights.json: the template's HDRI records its import source as Z:/HDRI (build_template's deliberate subst),
  missing elsewhere: lights_export falls back to the same file name in WebShip/hdri or the plugin's Templates/HDRI.
  Rerun on a COLD DDC (UE-LocalDataCachePath = empty folder): WEBSHIP_SELFTEST PASS, GPU bake 12/12 lightmapped,
  backdrop yes, export all PASS (SHADERS ready: 2 rounds, 2.0 s). No control run of the old code on a cold DDC.
  Install still FAILs here only for Twinmotion 2027.1 (not installed).

## Read first too: the UE 5.9 hotfix of 2026-12-14 (engine state, afternoon)

The Epic launcher patched UE 5.9 from **CL 60351404 to CL 61469031** (installed 13:13). The launcher's
`LauncherInstalled.dat` still lists the old version for it: read `Engine\Build\Build.version` instead. What it changed
for WebShip, and where things stand (pushed: main 8e4baa7 and 20c392f):

- **GPU Lightmass is fixed upstream.** The hotfix ships Epic's own fix for the VoxelizeScene crash
  (`FReferenceViewStorage` in LightmapRenderer.cpp); apart from that the plugin only gained a licence line per file. Our
  `gpu_bake.PATCHES` no longer apply, and the old patched copy no longer compiles against this engine.
  `gpu_bake.upstream_fixed` detects the fix; auto, the panel, the machine report and the installer then use the engine's
  plugin (no copy, no build, no MSVC), and `tm-step` removes a project's `Plugins\GPULightmass` junction. Older 5.9
  installs keep the patch route. **Proven:** a GPU-only Preview bake of a copy of BlendSpike (Classroom), 11.5 s,
  248/248 components lightmapped, verified from disk, no crash report (the copy was deleted afterwards).
- **The `Plugins\GPULightmass` junctions are gone** from ArchvizInteriorvol3, BlendClassroom, BlendCycles, BlendSpike,
  SerreBatch3 and Serre_GRP01 (only the links; two pointed into agent worktrees). The old patched copy is still in
  `Intermediate\WebShipGPULightmass` (gitignored, unused on this engine).
- **The engine Python moved from 3.11 to 3.13:** `Binaries\ThirdParty\Python3\3.13\Win64\python.exe`. The old
  `Python3\Win64` holds only stale 3.11 `__pycache__`. Every script finds either layout: `Get-EnginePython`
  (Tools\install\machine.ps1), `webship.machine.engine_python`, `stages.engine_python` (batch), `enginePython`
  (Tools/three/tests/visual/shots.mjs). All 191 WebShip .py files compile under 3.13.17; the docs give the new path.
- **C++ rebuilt for 61469031:** WebShipHost (with WebShip + WebShipXR) and ArchVizInteriorVol3. The **engine plugin**
  (`Engine\Plugins\Marketplace\WebShip`) was 0.3.0 built for the old engine and refused to load ("module
  'WebShipEditor' could not be found": every project that takes WebShip from the engine, e.g. the Blend* projects); the
  owner ran `Install-WebShip.ps1 -Update` (elevated), now 0.4.0 for 61469031, identical to the toolkit.
- **Installer fix:** step 4 used to skip a same-version engine plugin. Now a build-id or file mismatch is a WARN, and
  `-Update` re-mirrors it. End state: `WEBSHIP_INSTALL PASS` (0 warnings), `WEBSHIP_MACHINE_REPORT PASS`.
- **Also rebuilt (evening):** the other UE projects with their own C++ module, Desert, RealtimeArchviz, Serre_GRP01,
  SUITE_1, TMSpike and webproject: all Succeeded for 61469031, no compiler warning. Every 5.9 project here is on the
  new build.

## Read first: the Quest lightmap set (2026-12-15, branch of agent a7dea545, not merged)

Owner's option (b): one Cycles export carries both lightmap sets (each entry's `webshipQuest`, lightmap_quest.mjs), the
viewer picks by the device tier (`?lmset=`) and downloads only its own; the Quest tier is held under its 64 MB cap by
halving its floors when needed (Pavilion: 72 -> 64 MB). Per-tier MB and scores: PLAN_BLENDER_BAKE.md "The Quest
lightmap set". Lightmass / older exports unchanged.

## Read first: Vol3 with the owner's render settings (2026-12-15, branch of agent a7dea545, not merged)

The owner: "i want my rendering prefs for the baking and they should be exposed in the plugin". Done and measured on
Vol3; everything is in PLAN_BLENDER_BAKE.md "Vol3 with the owner's render settings" (steps 1-6). In short: the bake uses
the scene's render settings (preset "scene", the default, shown in the add-on panel); the over-bright bounces were the bake
copies losing every face's material slot; the lavender table was the material bake clearing a shared texture; glTF meshes
are welded in from_webship.py and Unreal's lightmap channel is used; an automatic per-tier lightmap budget; specular
occlusion off with Cycles panoramas; mirrors found (planar reflection on the desktop tier, -0.16 stop against Cycles); a stale-bake
fix when the export's UV layouts change. Vol3 Cycles route now closer than Lightmass on all four cameras (whole -0.09 to
+0.14 stop, SSIM 0.78-0.83). Pendants (desktop kitchen +0.24, living -0.36) and the Blender
planar mirror fixed 2026-12-15 (PLAN_BLENDER_BAKE.md "Pendants, mirror, probes: verification"). Open: the Quest tier's
pendants (UE look, -1.0 / -1.6) and bedroom mirror (probe, -2.0; a planar costs one more scene render), owner to weigh;
the metals' reflections; the Pavilion .blend changed after X1 (hedges gone).

## Read first: state at the end of 2026-12-14 (Blender scenes baked in Cycles)

The Blender route is the current work. Its plan, decisions and every measured step are in
[PLAN_BLENDER_BAKE.md](PLAN_BLENDER_BAKE.md) (progress notes from C1 to W + G, section 8 = the owner's decisions).
**Goal (owner, 2026-12-13):** the web viewer and the Quest look as close as possible to a Cycles camera render of the
Blender scene, proven on an interior (Classroom) and an exterior (Barcelona Pavilion + garden). Every result is scored
against a Cycles render, by region (`Tools/three/score_regions.mjs`), on the desktop and the Quest tier.

**Pushed (main a6f9520, 2026-12-14):** C4 directional lightmaps + SH specular, the viewer fidelity pass (instanced world
position, SH specular gate), the Pavilion baseline's 8 pipeline fixes, X2 vegetation (Cycles irradiance volume, vertex
sky occlusion, foliage material bake), X3 sky (Blender world turn -> Unreal dome, a quarter turn), L3 importance-driven
texel density, W + G (Cycles glass and water, particle instancers, glazing in the light bake).

**Scores (median stops / SSIM vs Cycles, desktop; Quest tier within ~0.01 unless noted):**

| Scene / camera | Start of the route | Now (integrated run, main) | With X1 (branch, unreviewed) |
| --- | --- | --- | --- |
| Classroom renderCam | -0.20 / 0.757 (spike) | -0.078 / 0.7895 | unchanged (interior: no sun mask) |
| Pavilion approach | -0.01 / 0.676 (baseline) | +0.03 / 0.784 | +0.03 / 0.791 |
| Pavilion garden | +0.19 / 0.665 | +0.01 / 0.784 | +0.01 / 0.797 |
| Pavilion terrace | +0.44 / 0.703 | +0.01 / 0.866 | +0.02 / 0.876 |
| Pavilion pool view | +0.89 / 0.674 | +0.10 / 0.725 (Quest 0.663) | +0.10 / 0.726 |

**Unfinished: branch `wip/x1-sun-shadowmask` (28ebb93, on a6f9520).** X1 sun shadowmask and the integrated-run note, stopped
by the owner just before its report, so **unreviewed and untested by me**. What it holds (its notes at the end of
PLAN_BLENDER_BAKE section 6): the sun baked alone as a visibility mask at 2x the atlas, subtracted from the lightmap and
its MonoSH direction, added back live in the viewer (Quest +0.03 ms, download +8.6 MB, BAKE_REV "X1"); a near real-time
shadow map tried and kept only as `?sunnear=`. Gate misses: terrace shaded ground -0.28 stop (the tree's root mound drawn by
the vegetation path), approach shaded ground -0.10. It also touched `Tests/test_three_publish.py` (that test fails on main
on `SCENE_DIRS`, already before this work).

**Waiting on the owner:**
- Desktop glass/water through the transmission pass costs about +1.7 ms GPU and doubles draw calls (still under 4 ms on
  the RTX 5090); Quest keeps the blended UE glass because it scored better. Kept as is unless the owner says otherwise.
- The Quest pass (6e item Q) needs the headset: frame time at 72/90 Hz, framebuffer scale, foveation, MSAA, the
  154-173 MB Pavilion download, the 25 probes, bicubic lightmaps.
- The owner is trying the add-on in Blender (2026-12-14). Their Blender profile has an older "WebShip Export" installed
  (export button only); the current add-on is loaded per session from the repo (`Tools/blender`, `import webship_export;
  webship_export.register()`), or installed from a zip (Tools/blender/README.md, "Install in Blender").

**Next session, in order:**
1. Owner's feedback on the add-on in Blender (UX, errors, timings); fix what they hit.
2. Review `wip/x1-sun-shadowmask`: private-path scan, py_compile with the engine Python, `node --test tests/` in
   Tools/three, Blender tests (`--python-exit-code 1`, incl. the new `test_sun_mask_blender.py`), then merge `--no-ff`.
3. Remaining Pavilion gaps: the pool water (+0.58: reflected sky at the right edge, the bed without its 20,000 pebbles);
   the island tree's root mound in the vegetation path; the lily leaves' 12 colour maps as one tint (-10 MB).
4. Q, with the owner and the headset.
5. Smaller: lightmap UASTC LogL quantisation (~0.03 stop), polished-metal highlight lines lost to specular AA, L3 demand
   without occlusion (multi-room interiors), a world Mapping node of type TEXTURE (turns the other way), the export's
   lightmap-UV step scaling with object count, `test_three_publish.py`.

**Data on this PC (not in the repo), under `E:\WebShipData\`:** sources `sources\blender\pavilion_garden\` (the .blend,
`build_garden.py`, `reference\` = the four Cycles renders + `reference.json`) and `sources\blender\classroom\`; regions
`exports\PavilionBaseline\regions\`, Classroom reference `exports\ClassroomCompare\cycles\cycles_render.png` (+ regions);
the latest full exports `exports\PavilionAll\` (integrated, main) and `exports\PavilionX1\` (the WIP branch), Classroom
`exports\ClassroomAll\`. Serve one with `python Tools\three\serve.py --project <project folder> --port <port>` (the
Unreal project folder inside, e.g. `exports\PavilionAll\BlendPavilion`). Unreal projects: `E:\UE5Projects\BlendC1`
(Classroom), `E:\UE5Projects\BlendPavilion` (the Pavilion's first run; its sky is a quarter turn off until re-run).

**Leftover worktrees:** `agent-a6290ddec08b19e76` (spike, uncommitted code, kept), `agent-ace326d8d55309663` (holds a
`Tools\three\node_modules` junction: remove it with `cmd /c rmdir` before removing the worktree), `agent-a9e6b701c8e5aa80b`
(Pavilion baseline, merged; locked), `agent-ae31512a6035cfd4d` (X1, saved as the branch above).

## State at the end of 2026-12-12

Everything below is merged; the late vegetation work (after 2bb9b36) is merged locally and waits for a push. Two editor runs, one owner decision
and the vegetation plan are what is left.

**Shipped on 2026-12-11 / 12, by area (details in the dated entries below and in the linked docs):**
- **Panel (UI.md):** one tab per workflow (LayoutV4), buttons that no longer die at the first GC + `Tools/test-ui.ps1`
  (30 buttons, 4 rounds), a Lighting card (LayoutV5: sky, sun, exposure, rotation), a **Bake lighting** card (LayoutV6:
  CPU / GPU Lightmass at a quality, baked in the open editor; `tm-step -Step gpuopen` reopens an editor with GPU Lightmass).
- **Baking (PLAN_BAKE_AUDIT.md):** GPU Lightmass backend (`lighting.backend gpu`; the 5.9 VoxelizeScene crash fixed in
  a patched project-level plugin copy), density equalisation (`-Step density`, menu entry: every lightmapped object to the
  Lightmap Density view's green band; SUITE_1 blue 259 -> 23, red 2 -> 0), lightmaps-only export for the test bake.
- **Twinmotion fidelity (TWINMOTION_FIDELITY.md):** the `.tm` read (Oodle + protobuf), sun from date and site, exposure /
  white balance per image, images as tour stops, CC-BY credits, the authored HDRI sky extracted (BC6H cube).
- **Effects (USER_GUIDE "Effects in Unreal"):** the Niagara library (13 systems, copied into each project).
- **Web export (THREE_VIEWER.md, VEGETATION.md):** materials baked once (SIMPLE), meshes no longer lose their scale +
  `scale_check.mjs` in every compress, foliage colour (light through the leaf, sky reflection reduced), leaf cut-outs from
  the colour alpha (`UseColorAlpha` on M_WS_Foliage), Serre 283 -> 200 MB (texture ranking, normal sizing, packed collision,
  lazy light layers).
- **Thin-wall glass (UE_TO_WEBXR.md section 9):** M_WS_Glass is now a clear dielectric. It uses Surface ForwardShading
  and SSR, has no refraction, and its opacity rises with Fresnel in real time only. Lightmass sees
  `OpacityAmount x (1 - lum(tint))`. The Materials step's glass rule (`webship/glass.py`) makes single-sheet panes
  two-sided per instance and raises opacity 0 to 0.05. The export writes `extras.webship_glass` v1, `doubleSided` and
  `KHR_materials_ior` (the viewer contract and the precedence rule are in that section). On a Serre scratch copy:
  `plastic_serre6` became two-sided (89 % single-faced), the other 26 glass instances stayed one-sided, and opacity
  0 -> 0.05 on 7 of them. The viewer does not read the marker yet. **Re-run Materials, then bake and export,** on
  projects made before this change.

**Waiting on the owner:**
- Serre's lamp start state on the web: lamps on (as now; 200 MB at start) or as baked (`?lights=baked`; 165 MB at start,
  layers on the first switch). Either way Serre's light layers predate today's lightmaps: re-run `-Step bakelayers`.

**Open (in order):**
1. Vegetation plan (VEGETATION.md): **all nine items done 2026-12-12** (desktop-measured; nothing on a Quest). Late
   additions: per-plant ambient from the baked floor + UE capture mixing (item 2 and its follow-up), canopy normals (4),
   web impostors + instance clusters (7: on for trees / palms / ferns / shrubs, off for grass), Quest grass thinning +
   `?overdraw` (8), UE reference views `tm-step -Step refshots` (9), the 47 impostor cards re-captured
   (`WEBSHIP_IMPOSTORS_FORCE=1`). **Lightmap bug found by item 9:** UE's glTF exporter writes the atlas RGB sRGB-encoded;
   the viewer read it as linear (every baked surface 1.2-1.6x too bright, too red). Fixed in the viewer, the denoiser, the
   audit, compress's lightmap KTX2 (sRGB, linear-light mips) and the layer extractor; Serre re-exported and its layers
   re-packed. Floor UE/viewer now 0.96-1.04. Owner checks on a Quest: `?grassthin=0` vs default, `?imp=0` vs default,
   the thinned grass band, foveation. Other projects: the UE colour-temperature formula brightens warm live lights
   (1.76x at 3200 K), re-export any project to get the lightmap fix in its KTX2 (the viewer fix applies at once).
2. SUITE_1 furniture with collapsed lightmap UVs (sofa, bed, cushions: 0.1-0.5 % coverage): fix in the source model.
3. GPU Lightmass: atlas packing (32 nodes per 1024 atlas, 65 % of texels empty), testbake / bakelayers on GPU not run.
4. New web defaults (`near_colour_mb` 60, `normal_px_per_m` 256) apply to every project: look at an interior up close at
   its next export.
5. Unverified in a render or on a device: the sky-turn sign, the Twinmotion sky angle, the Niagara look, the custom .hdr
   picker, the headset menu, everything Quest.

**Scratch on this PC (not in the repo):** `E:\UE5Projects\_webship_scratch\SUITE_1_gpu` (the GPU-baked, density-equalised
SUITE_1 copy the owner looks at), `results\`, `logs\`, `density_shots\`. Serre_GRP01's material backup from the cut-out
fix is in the session scratchpad only.

## 2026-12-12: GPU Lightmass settings in the panel (branch `feat/gpu-settings`, not merged, no editor run)

The owner: "I need the most important parameters of GPU Lightmass exposed in the plugin". The Bake lighting card has a
**GPU Lightmass settings** section: GI samples, shadow samples, irradiance cache on/off, cache quality, cache cell size,
corner rejection, leak prevention (backface detection, new `BASE` key, off), ray guiding, denoiser (OIDN / firefly /
none), volumetric quality, volumetric cell (blank = the world's), compress (Auto / On / Off). It is a front for intake
`"lighting" "gpu"` (gpu_bake.resolve's owner layer), nothing new downstream. Pins: sample counts per quality
(`"quality": {"<Q>": {...}}`), the rest flat; the quality's own value never pins; engine clamp ranges, one message and
nothing written on a bad entry; Reset removes these pins only. The size preflight's `REDUCED` keys are now ceilings
(`gpu_bake.apply_reduced`): a hand-pinned tile pool above them is lowered and that is printed (tm-step, the bake session,
the panel). Code: `webship/panel_gpu.py`, `panel.py` (`_gpu_*`, `gpu_save`, `gpu_reset`), `panel_spec.py` (`GPU_FIELDS`,
`Gpu*` in NAMES). Tests: `Tests/test_panel_gpu.py`, `test_panel_enable.py` (a stateful fake panel: load, quality switch,
Save, bad entry, CPU grey, Reset), `test_ui_lint.py` (fixture rewritten, still LayoutV6). Docs: USER_GUIDE "GPU
Lightmass settings", PLAN_BAKE_AUDIT "GPU Lightmass settings in the panel", UI.md.
**Needs the editor:** WebShip ▸ Rebuild panel (reset design) once, then check: the rows fill on bind and on a Quality
change, the section greys on CPU, a typed value survives the per-tick refresh, Save / Bake write the intake, the bake's settings line carries the pinned
values (`WEBSHIP_GPU_BAKE SETTINGS` from tm-step, `WebShip Bake lighting: GPU settings` from the panel), `use_irradiance_cache_backface_detection` is accepted by
`set_editor_property` (the 5.9 Python name of `bUseIrradianceCacheBackfaceDetection`, not yet seen in a session).
## 2026-12-12: native APK one to one with the WebXR page (branch `feat/native-parity`, not merged, no headset run)

The owner: "The APK build must be one to one with the WebXR build." (Docs/THREE_NATIVE.md section 7.)
- **One file list**: `Tools/three/publish_files.json` (+ `publish_files.mjs` for Node). make_site, `native/build.mjs`,
  `serve.py` (fallbacks, optional 404s) and `shots.mjs` read it; `tests/publish_files.test.mjs` scans the viewer for
  path literals and fails on one the list lacks. The old native build missed tour / effects / credits / glass presets /
  site.json and the project's variants.json; the site missed glass_presets.json.
- **Native mode** (`viewer/native.js`): webxr-to-native's UA already looks like the Quest Browser's, so the device tests
  agree; added: Quest 2 framebuffer scale from the GPU (the host always says Quest 3), Touch Plus models on a Quest 3,
  controller / hand models bundled (`dist/profiles/`, the CDN was unreachable in the app: controllers were invisible),
  the VRButton's session features shared, `host.json` `web.canvasText` (menu text was blank) and `--query`.
- **Parity check** `native/parity.mjs`: web (Quest UA) vs `dist/` (host UA) in one Chrome. Serre: SSIM 1.0 on both
  views, same draw calls / exposure / 17 decisions; `--web-ua desktop` fails it (control).
- Tests: 302 (`native.test.mjs`, `publish_files.test.mjs`) + `Tests/test_three_publish.py`.
- **Headset only**: shader compile on Adreno without the browser's validator, 72 Hz default, foveation steps, multiview
  in the projection layer, canvas fonts, input-profile models, Quest Pro (gets the Quest 2's scale), the APK build.

## 2026-12-12: HDRI backdrop for any sky + Poly Haven in the panel (branch `feat/hdri-backdrop`, not merged, no editor run)

The owner: "I want a HDRI backdrop and I want to be able to select HDRI Haven (Poly Haven) files inside my plugin".
- **Poly Haven gallery** (`webship/polyhaven.py` pure: list + 12 h disk cache with its time stamp, search / category
  filter, download plan, `.part` download checked against the API's size + md5, CC0 credit in `credits.json`;
  `webship/polyhaven_gallery.py`: a local page + `ThreadingHTTPServer` on 127.0.0.1 with a random token). Sky ▸
  **Poly Haven...** + Apply lighting shows it in the panel's existing WebBrowser (the Guide tab's), else the system
  browser. Chosen because a page cannot call editor Python, but it can fetch from localhost; the download, md5 and the
  sun analysis (`hdri.ensure_sidecar`, pure Python) run in a worker thread, and only the intake + lighting run go to the
  game thread (a Slate tick, `panel._polyhaven_tick`). No new widget for it. `credits.write` (tm_intake's Sketchfab
  rewrite) now keeps entries with a `"source"`.
- **Backdrop for any HDRI**: intake `"lighting" "backdrop_mode"` auto / on / off (`backdrop.decide`); auto = a photo
  ground (Poly Haven not "pure skies", a custom file without `puresky`) projected as photographed (`hdri.PHOTO_GROUND`:
  the same graph, desaturation 0, white tint, mip 0), sky-only / presets / the Twinmotion sky plain; the automatic
  backdrop unchanged. Panel: a **Backdrop** combo row (`LightBackdrop`, in NAMES; three states, so not a check box):
  **an existing panel needs Rebuild panel** (it warns about the missing name meanwhile; the intake key works without it).
  `lighting.setup` now writes the `"backdrop"` record for any projected sky and `"backdrop_applied"`.
- **Viewer**: `lights.json` `sky.backdrop` (`lights_export._backdrop_of` reads GroundZ / ProjectionCenter /
  GroundDesaturation and the dome's scale) -> `viewer/backdrop.js` + three's `GroundedSkybox` (photo grounds only;
  `?backdrop=0|1`); radius kept under 0.9 x the far plane (2 km). Headset resolution 64 (16 k triangles), not measured.
- Tests: `Tests/test_polyhaven.py` (recorded API JSON), `test_backdrop.py`, `test_panel_lighting.py`, `test_ui_lint.py`
  (fixture rewritten, still LayoutV6), viewer `tests/backdrop.test.mjs` (286 tests).
- **Not verified (no editor run):** the gallery in the 5.9 WebBrowser widget (CEF fetch to 127.0.0.1, `load_url`),
  `register_slate_post_tick_callback` applying from the tick, `MaterialEditingLibrary.get_scalar_parameter_names` in
  lights_export, the photo-ground material compile, the look of a projected Poly Haven ground in UE and in the viewer, the
  Quest cost of the mesh, a real 4k download + sun analysis time.

## 2026-12-12: GPU first (branch `feat/gpu-auto-backend`, not merged, not run in an editor)

The owner: "GPU in priority; if the project is very big we need a solution". `"lighting" "backend"` absent / `"auto"` is
now the default: GPU Lightmass when the PC can (RTX card, the fixed plugin built or MSVC to build it), a size preflight
(the map's triangles, instances and volumetric lightmap against the card's free memory: fits, fits with a smaller tile
pool, or CPU), and a CPU re-bake of the same map and quality when the GPU bake fails (out of video memory, device lost,
crash, timeout, no proof). `"gpu"` / `"cpu"` force one; forced GPU never falls back. What baked is in `intake.json`
`"bake_backend"` and Bake report. The panel's Bake card gained **Auto (GPU first)** (added at run time to the built panel).
Read in the engine source and written down in PLAN_BAKE_AUDIT "GPU first": surface lightmaps do not scale video memory
(a fixed tile pool, read back to the CPU), the irradiance cache is a fixed 576 MB whether it is on or not, the volumetric
lightmap and the ray-tracing geometry are what grows; splitting a bake per sub-level would leave light leaks at the
seams and overwrite the one volumetric lightmap, so it is not built. **Next:** run it on SUITE_1 and Serre_GRP01 (auto,
a forced TOOBIG, a forced failure), then calibrate the model's constants from `WebShip/reports/gpu_vram.jsonl` (tm-step
logs every GPU bake's peak video memory there).

## 2026-12-12: the automatic HDRI backdrop (branch work, not merged)

A scene with no HDRI (no Twinmotion sky extracted, no preset, no custom `.hdr`, not `"sky": "engine"`) now gets a
ground-projected HDRI backdrop from the lighting step. Owner's decisions: automatic by default with the choice kept in the
panel; centred on the main building and big enough for the whole site; projected from the eye height where people stand.
- `webship/backdrop.py` (pure; `Tests/test_backdrop.py`): the preset matched to the sun (night / golden hour under 15
  degrees / overcast from the `.tm` cloud cover or rain / clear / day), the main building (largest enclosed structure a
  viewpoint stands in, then one in the play zone; terrain, backdrops, props, plants, low or narrow structures left out;
  none on a landscape: then the viewpoints' centre), the ground, the projection height (weighted median of standing eye
  heights: the player start twice, each tour camera as a visitor on the floor under it), the radius, the intake overrides.
- `hdri.py`: `apply(backdrop=...)` keeps the `WS_HDRISky` actor and the single sky light but uses `M_WS_HDRIBackdrop`
  (ray / ground-plane projection, camera-relative; ground = the cube 6 mips down, desaturated and warmed). `_house_box`
  is the main building now (portals); the view-direction dome keeps sizing on every mesh (`_scene_box`). `scene_facts`.
  UE's HDRIBackdrop Blueprint was NOT used: it brings a second sky light and the pipeline keys on `WS_HDRISky`
  (TWINMOTION_FIDELITY.md item 9 says why).
- `lighting.py`: `settings()` resolves the automatic sky (precedence owner > Twinmotion > automatic > engine);
  `setup()` writes `"hdri_source": "auto"`, `"hdri_auto"`, `"backdrop"` (values, why, auto) and removes them for another
  sky. `panel_lighting.py`: **Automatic backdrop (<preset>)** first in the Sky combo, **Engine sky** writes
  `"sky": "engine"`; no layout change (still LayoutV6).
- Proof on scratch copies (SUITE_1, Desert, Serre with test cameras on its upper slabs): see TWINMOTION_FIDELITY.md item 9.
- **Behaviour change**: every project that had only the engine sky gets the backdrop at its next lighting run.
- **Open**: the web viewer shows `sky.hdr` as an infinite background (no ground projection, untinted lower half):
  three's `GroundedSkybox` + the projection values in `lights.json` would match. The bundled skies are "puresky" (no
  real ground); a ground-bearing CC0 HDRI per preset would look better from close. Lighting scenarios (light layers)
  keep their view-direction dome. A Twinmotion backdrop's own projection settings are still not used.

## State on 2026-12-12

**Reflections and glass on the web viewer (branch, not merged).** Owner decision "Desktop SSR, Quest probes": screen-space
reflections on the desktop WebGL path (`ssr.js`, `?ssr=0|1`, `?ssrq=half|full`; the march runs inside the lit materials and
replaces the probe's radiance where it hits, the probe stays the base) and glass fixes everywhere (`transparency.js`,
`?glass=old` = before: double-sided panes, Fresnel dimming, the glass rule, the world-distance sort). Serre shots before /
after in `shots\20261212-ssr\`; cost and look in THREE_VIEWER.md section 8. Not checked on a Quest (the glass part applies
there).

**Serre web size 283 -> 200 MB.** Committed 0dc381c. Near colour ranked by near meshes x world size, `near_colour_mb` default 60
(Serre 20); normal maps capped by size (`normal_px_per_m` 256 default, Serre 128); `collision.glb` packed by compress
(`collision_pack.mjs`, 37 -> 4.8 MB, walk test PASS) and the collision tolerance ladder now starts at the requested
tolerance; light layers load on the first switch only when the switches start as baked (Serre: lamps off in the bake,
switches at 1, so still at start; `?lights=baked` = 165 MB initial). Serre's layer base no longer matches its scene
lightmaps (SSIM 0.93 palm view): re-run bakelayers after the next bake. THREE_VIEWER.md keys.

**Foliage cut-out fixed (VEGETATION.md cause 3).** `M_WS_Foliage` masks with the colour map's alpha when
`UseColorAlpha` is on; the materials step sets it (`materials.color_alpha`, `webship/foliage_alpha.py`, idempotent).
Serre re-run (materials step + export): 124 instances on; scene.glb MASK materials with alpha 0 -> 124 of 197, scene_c
0 -> 50 (UASTC, `"web" alpha_uastc`); scene_c 242.8 -> 252.9 MB. Next: impostors step on Serre (cards were captured
with the old mask), coverage-preserving alpha mips (far grass thins).

## State on 2026-12-11

**Lightmap density equalisation (2026-12-12, committed 5afdfeb).** `webship/lightmap_density.py`, step `density` (not in `all`, after audit), menu Light baking > Equalise lightmap density: measures each component as the Lightmap Density view colours it (engine formula, validated 9/9 + 4/4 against the view's pixels), solves resolutions for the ideal (20 texels/m), repacks, budget loop, flags collapsed / uneven UVs (regen offered), then sets intake `lighting.density_sizing: "view"` so audit / lighting keep the sizes. SUITE_1 copy after audit: 591 components blue 258 / green 331 / red 2 -> 22 / 569 / 0, CPU Preview bake Success. The GPU "lighting needs rebuild" was the lighting preset re-applied after the bake, not the runner. PLAN_BAKE_AUDIT "Density equalisation".

**Scale bug in scene_c fixed (Serre: socket props 15-20x too big).** The draw-call merge's partial path put the SAME
primitive into a copy mesh per node; quantize() rescales a shared primitive for its first mesh only. Fixed in
`merge_static.mjs` (clones, one copy per shared mesh) + `unsharePrimitives` before meshopt; guard `scale_check.mjs`, run
by export-all's compress step (`WEBSHIP_SCALECHECK`); test `tests/scale_check.test.mjs`. Serre's scene_c needs a
re-export (Export + preview, or `export-all.ps1 -Only compress`).

**GPU Lightmass backend (committed 3d0a178; testbake / bakelayers on GPU wired, not run).** `intake.json` `"lighting": {"backend": "gpu"}` bakes with GPU
Lightmass (bake, testbake, bakelayers); default CPU unchanged. The recorded VoxelizeScene crash is a 5.9 engine bug
(dangling view family), fixed by WebShip's patched project-level copy of the plugin (`gpu_bake.PATCHES`, built and
junctioned by tm-step; the engine install untouched). Proof: SUITE_1 copy, Production GPU bake 5:28 min, 2672/2672
components lightmapped and reloaded from disk (`_BuiltData` 231 MB against CPU's 25.6 MB: more atlas area, same DXT
compression; open). **The lightmap scores of that GPU bake** (measured 22:51 with the lightmaps-only export, 15 s): 2672/2673 nodes, 83 atlases, 65 % of the allocated texels empty (GPU Lightmass packs 32 nodes per 1024 atlas: the 9x BuiltData), medians black **1** / noise 0 / blockiness 1. The black median of 1 also came out of this copy's CPU test bake, while Serre scores 0.108: either SUITE_1's exported lightmaps are black or the scorer mis-decodes this scene. Check first in the viewer before judging GPU quality. Kept copy with the GPU bake: `E:\UE5Projects\_webship_scratch\SUITE_1_gpu` (its plugin junctions now point at the main checkout). Changed after the measured runs and NOT yet run in an editor (no
editor allowed at review time): the end-of-bake decision (`gpu_bake.bake_end`: a stop at 99 % between two polls is
saved, not failed), the save of the map + `_BuiltData` only with the plugin's settings actor deleted first, and the
patch stamp that rebuilds the plugin when the patch changes. The next GPU bake rebuilds the plugin once (no stamp yet).
Numbers, traps and open items: PLAN_BAKE_AUDIT "GPU Lightmass backend";
operator: USER_GUIDE 6.2. Tests: `Tests/test_gpu_bake.py`.
**glTF export cost (materials baked once; lightmaps-only for the test bake).** SUITE_1 (2,673 mesh nodes, 140 unique
materials + the master instances): the exporter's per-mesh material baking ran 40+ minutes (1,367 evaluations for 140 materials);
`gltf_scene.options` now sets `GLTFMaterialBakeMode.SIMPLE` (12 min, each material evaluated once), and the test bake
exports with `--lightmaps-only` / `WEBSHIP_GLTF_LIGHTMAPS_ONLY=1` (`DISABLED`: 9 s in the exporter). Code
`webship/gltf_bake.py`, test `Tests/test_gltf_options.py`. Not measured: Serre (Twinmotion) after the change; its
scene_raw.glb must stay equal within noise, check before relying on it (`WEBSHIP_GLTF_BAKE=mesh` is the old mode).
Docs/PLAN_BAKE_AUDIT.md "Export cost".

**Panel buttons died at the first garbage collection; fixed, and the button test proves it.** The owner's "Preview in
browser did nothing" was every panel button: `add_callable` proxies are kept alive only by a live Python wrapper of the
button, and `panel._bind` dropped them, so the editor's GC (about once a minute) unbound every click silently. `_bind`
keeps the wrappers (`_S["bound"]`); the tick re-checks with `contains_callable` and counts repairs in `_S["rebinds"]`.
Proof: `Tools\test-ui.ps1` clicks all 28 (21 actions + 7 tabs, each on its own page) through Slate
(`WebShipUiTestLibrary`, C++) in 4 rounds around two GCs and a tab reopen: 112/112, rebinds 0, no binding lost right
after either GC. With the wrappers dropped: 28/28, then 0/28 after the GC. Docs/UI.md "Button test".

**UI-2 (menu, dialogs, guide on the editor's design system).** `webship/menu.py`: every entry has an editor icon
(`ICONS`, verified names), a toolbar button (`LevelEditor.LevelEditorToolBar.User`) opens the panel, `_say(kind, title,
text, modal=False)` makes information a toast and keeps errors modal, `_title()` is the one place that prefixes
"WebShip: ", and `_progress()` wraps the blocking actions in a `ScopedSlowTask`. `webship/style.py` is the minimal
wrapper over the C++ `WebShipEditorStyle` (UI-0) with the engine's Dark colours as fallback; `guide_html.css()` takes
its colours from it. Docs/UI.md "Menu and dialogs". Test: `python Tests/test_menu_style.py`. Not run in a real editor:
the menu needs a restart to show the icons and the toolbar button.

Closes the bake audit v2 plan ([PLAN_BAKE_AUDIT.md](PLAN_BAKE_AUDIT.md), status table at its top) and its Phase 2. The
section below it ("2026-12-11: bake audit v2") is the Phase 1 write-up; its "Not built" list is partly out of date: the
measured gate exists since `fd9ee51`. Usage: USER_GUIDE 6.2, 6.3 and "What the viewer can do"; the path end to end:
UE_TO_WEBXR; the viewer: THREE_VIEWER.

**Shipped today (commit, one line each):**
- Lighting card on the Audits & Baking tab, `LayoutV5` (owner: "choose HDRI lighting in the interface"): Sky / Sun combos, Exposure, Sky rotation, **Apply lighting**, a Current row; `panel_lighting.py` (pure: choices to intake keys and back, sun rules asked of `sun.resolve`), `lighting_presets.apply_lighting` (the shared save-and-run), `Tests/test_panel_lighting.py`, fixture `ui_layout_v5.json`. The Sun combo writes the explicit `lighting.sun` key (`sun.resolve` honours it after a hand-set `sun_rotation`), Engine sky now removes the dome (`hdri.remove`), a custom .hdr gets its sun file made (`hdri.ensure_sidecar`); proof `Tools/editor/ws_panel_lighting_check.py`. Any configured HDRI now also shows on a dynamic exterior (`lighting.hdri_applies`; portals stay baked-only). `panel_build.build(force=True)` unloads and collects the panel before deleting it (deleting a loaded EUW asserted); headless regen: `Tools/editor/ws_panel_regen.py`. The Custom .hdr picker is a ctypes Open dialog, not yet clicked in a real editor.
- Panel as tabs, `LayoutV4` (Setup, WebXR, Quest APK, Web, VR interaction, Audits & Baking, Guide; owner's request): `panel_spec.TABS`, `panel._show_page` (selected tab = PrimaryButton, remembered in `_S["tab"]`); the Bake tab also shows oracle warnings left, BuiltData MB, Lightmass minutes and the gate verdict. The committed `EUW_WebShip.uasset` is regenerated; an editor with an older copy needs **WebShip > Rebuild panel** (`build()` only warns, it never rebuilds). Fixture `ui_layout_v4.json`. Not looked at in a real editor window.
- Bake audit v2, Phase 1: bake log + `bakereport` `d126fa6`; rule engine `6ad4714`; UV rules, xatlas regeneration `95a0e18`,
  generator by resolution `1f9809b`; scene rules `b8044a9`; density bands and texel budget `4cb60f9`; `audit` in `all`,
  menu, toolsets `43fcece`; panel Bake card `34ade8f`; test bake saved and checked `f61e033`, `dd1849f`; measured loop
  `d28eee1`; `lightmap_audit.mjs` `5ae1300`; Fab plugin off in headless runs `00106ec`.
- Audit outcomes: a collapsed mesh goes volumetric instead of stopping the run `ef21785`; `regen_uvs` rejects overlapping
  layouts, "not fixed" is a "Fix in the source" row `6afdafb`; Blueprint-built components get no write `4d37918`,
  `78c0047`.
- Measured gate: `bake_gate.py`, step `testbake_gate`, opt-in `lighting.bake_gate: measured` `fd9ee51`; the bake fallback
  carries the final presets `cc4ebac`.
- Lighting: "final" bake mode with per-profile Lightmass presets `f4728da`; light layers (`bakelayers`, viewer switches)
  `8343185`; lighting scenarios (golden hour, night) `8f58fe9`.
- Lightmaps: directional term in the export (editor-only C++ module `WebShipEditor`) `fcea10f`; directional decode,
  probe irradiance `f8d0d47`; specular occlusion, room-sized probe grid, probe tiers `acf5afb`; denoising with Open Image
  Denoise and chart dilation `617a190`.
- Compression and scene size: texture encoding by distance to the visitor `1ff9da2`; draw-call merge `6238525`; distance
  culling of small props `105380e`; quality tiers and web budgets `af1ebcb`.
- Viewer: adaptive quality + perf HUD `4a4ba20`; guided tour `47217de`, tour fix for cameras outside the scene
  `5852f10`; loading screen, QR code `445f3bc`; GPU particles `fefbed8`; clear coat, cloth, glass IOR `2903944`; photo mode
  and glass tints `2c4170b`; foliage wind and contact shadow `9ea1f90`.
- Twinmotion effects: anchors classified and placed `2786133`, catalog spike `743613d`.
- Tooling: visual regression gate (headless shots, SSIM / PSNR) `1b5cf9d`, `c0d4cf1`; viewer smoke notes `61018f1`.
- Native Quest app from the viewer (webxr-to-native), work in progress committed as-is `af3de67`.

**Verified:**
- Node unit tests: 145 (`node --test Tools/three/tests/`).
- Python suites in `Tests/` (bake rules, scene rules, UV, budget, log, gate, test bake, light layers, materials features,
  lightmap library, tour, effects, particles catalog, menu, panel); they run in the editor's Python, not here.
- Unreal runs on Serre_GRP01: the audit (123 fixes in one run, collapsed meshes to volumetric), the test bake end to end
  (about 8 min), `bakelayers` (21 min).
- Headless viewer smokes (puppeteer-core) on Serre_GRP01 after wave 1 (notes `61018f1`); two runs of the same export
  compare at SSIM 1.000.

**NOT verified yet:**
- **In a browser:** light layers and scenarios, merged meshes, distance culling, photo mode, glass tints, foliage wind,
  quality tiers. Unit tests and headless smokes only.
- **On the headset:** everything of Phase 2 (adaptive quality, tour, loading screen, light switches, photo in VR, tiers).
- **Niagara effects (library built 2026-12-11, look unverified):** 13 systems in the plugin content
  (`Plugins/WebShip/Content/FX`, `/WebShip/FX/NS_<Type>`, ~4.5 MB) plus two translucent material instances
  (`FX/Materials`), scripted by `webship/fx_library.py` from the engine's template emitters (Fountain: fire, candle,
  smoke, steam, water jet, fountain, waterfall, rain; HangingParticulates: fog, dust, snow; ConfettiBurst switched to
  CPU and to a spawn rate: confetti, leaves). Python reaches Niagara stacks only through the engine's experimental
  **NiagaraToolsets** plugin (`unreal.ToolsetRegistry.execute_tool("NiagaraToolsets.NiagaraToolset_System", ...)`);
  the plain API cannot (`NiagaraSystem`/`NiagaraEmitter` have no stack UFUNCTIONs, `NiagaraEmitterHandle` hides the
  emitter). `WebShip.uplugin` lists it Editor-only and `"Optional": true`: an optional dependency is enabled only when
  the project's editor target was BUILT with it (UBT receipt, `AllowedOptionalDependencies`), so each project needs one
  editor-target build after this change, else `fx_library.toolset_ready()` says it is missing.
  **The plugin library is the source, never the runtime home:** WebShip is `TargetAllowList ["Editor"]` in every
  project, so `/WebShip/` is not in a packaged APK or web build. `effects.place` copies each system it uses and its
  material instance to `/Game/WebShip/FX` (+ `/Materials`), re-points the copy's renderer at the project material
  (re-read after the save), tags the copies `WebShipFXCopy=<LIBRARY_VERSION>`, and places the copy; an untagged asset
  there is the project's own override and is never touched; an older-version copy is replaced. The rebuild menu refuses
  when the open map is dirty or anything outside `/WebShip/FX` references the library (`delete_asset` is a force
  delete that would null them). User parameters `User.Colour/SpawnRate/Size/Speed` set from the catalog (saved as
  per-instance overrides), a point light for fire/candle (`FX_<type>_<n>_Light`, tag `webship-fx`, skipped by
  lights_export, lighting, hdri, light_layers, lighting_presets and the bake audit), spawn rate capped at
  `quest.max_particles / longest lifetime` (a rate limit, not a hard count cap). Proven headless on the host:
  `Tools/editor/ws_fx_library.py` and `Tools/editor/ws_fx_check.py` as a ticking editor (CPU, user params, ceilings,
  material and a Size/Speed input read back, 14 anchors placed as project copies, place twice idempotent, map saved +
  reloaded with user values intact, library and copies compiled UpToDate). **Not verified:** the look in a viewport,
  a real Twinmotion map (Serre) through the Effects step, a Quest or web cook/package with the copies, a headset run.
- The `fix_mirrored` action is a stub: its rows are reported, nothing runs. `lod_uv_copy` is built (step 3f): gated on
  copies only (Rock_5, Cabinet_028, DishCabinet01Washer: their LODs follow LOD0 after it, re-read after a reload;
  Kids_Game_P7Z refused, its LOD0 is collapsed; a forced failure undone by a reload from disk); **not verified**: a
  bake after it (does Lightmass stop warning on the LODs?), the settings-only path for LODs the build reduces from
  LOD0 (none met), and a full audit applying it to Serre_GRP01's ~69 meshes.
- The Twinmotion cameras of Serre_GRP01 lie outside the scene (150-200 m); the tour skips them and lists them in `tour.json`.
- `Rope_3D_Model_01` goes to the volumetric lightmap (no layout xatlas or PatchBuilder could give it).
- The owner's visual check of a re-baked Serre_GRP01 (still open from Phase 1).

**Open doubts the authors raised:**
- **HD tier size:** 438 MB on Serre_GRP01 with 1024 normal maps (site 613 of 1024 MB); with 2048 normals it was 685 MB (site 859 of 1024 MB), close to the GitHub Pages limit. Opt-in only.
- **Web budgets** (interior 250 MB / 900 draw calls / 300 Mpix, etc.; interior's Mpix raised from 120 on 2026-12-13, Serre is 257-259 at the Quest caps) are starting points calibrated on one scene.
- **Black-share limit 0.15** of the measured gate is calibrated on Serre_GRP01 only (capped black share 0.095 Preview,
  0.108 Production, judged good by eye; uncapped 0.27 would have failed it).
- **A Preview test bake reports noise 0**, so `noise_max` 0.08 bites only at Medium quality or above.
- **Blockiness** on small-tile atlases (1.3-1.5) is the tile and gutter pattern, not compression; the earlier reading of
  Serre's 1.59 / 1.41 as DXT evidence is not conclusive on its own (UE_TO_WEBXR, "Known caveat").
- Foliage wind does not move merged foliage or WebGPU (`?post=`) materials; a live shadow light sees the resting pose.

**Found after the first full run (2026-12-11, `tm-step all -From audit` on Serre_GRP01: audit PASS 4 fixes + 3 fallbacks,
Production bake 7 min 53 s, 1070 meshes, 24 atlases, `_BuiltData` 85.6 MB against 555 MB before):**
- The four overlap warnings the plan started from (Rock_5, Rock_3, Kids_Game_P7Z, Bridge_01) are gone from the bake log.
- Three new ones: DishCabinet01Washer 32 %, Cabinet_028 22 %, Kitchen_Trolley_MHP 8 % (Rock_5 is down to 1.6 %). The audit
  listed all three, but only as `uv-islands-tiny` information ("its lightmap size is the density rule's"): their saved
  PatchBuilder layouts are 85-100 % sub-texel charts at 32, and the engine's overlap measure counts adjacent sub-texel
  charts as overlap where ours does not. Next step (3e, not started): a tiny share over 50 % at the baked resolution must
  act (regenerate at a higher packing resolution, else the volumetric fallback), and `bakereport` should assert zero
  overlap warnings as the plan says instead of only counting them.
- **Second full run, after 3e + 3f (2026-12-11 evening, audit 68 fixes = LOD lightmap-UV copies, Production bake 7 min 46 s,
  `_BuiltData` 85.0 MB):** warnings 22 -> 17; Rock_5 gone; Cabinet_028 21.7 -> 12.9 % (two mapping lines instead of nine);
  DishCabinet01Washer 32.3 -> 24.7 %; Kitchen_Trolley_MHP 8.0 % unchanged; new small ones Wooden_monkey_bars_1 6.0 %,
  Adobe_Props_16 3.7 %, Rock_8 1.2 %. The bake report's oracle line lists them. The engine's measure cannot be matched
  (3e), so what is left is LOD0 layouts the engine itself generated; the next lever is a source re-export, not the audit.

## 2026-12-11 (night): plan item 9, the Twinmotion HDRI sky (committed 023b1ea)

The embedded HDRI is a **BC6H cube map** (six 512 x 512 faces, UE face order; a second record has the sun removed),
not an image file: `webship\tm_hdri.py` decodes it in pure Python, rebuilds the 2048 x 1024 equirectangular with UE's
own mapping and writes `<project>\WebShip\hdri\<name>.hdr` + `.json` (hdri_sun.py keys). Serre (scratch copy, forced:
its HDRI is unused): sun 0.1 degree from the stored direction, the beach image as Poly Haven's; the stored average colour
is only matched to 2-8 %. `tm_intake.py` / `tm_survey.py --project` record intake `"twinmotion"."inventory"."hdri"` and
set `"lighting"` (`hdri`, `hdri_exposure` = 1.5 + log2 intensity, `twinmotion_sky_angle_deg`, `hdri_sun_matching`,
`hdri_source`) unless the user chose a sky. Merged with item 1's sky turn: `hdri.rotation_for` is the one place
(hand-set `hdri_rotation_deg` > Twinmotion angle > sun alignment > 0); the sky light now gets `-turn` (UE's copy
shader turns the other way: with the same number it turned against the dome); with sun matching on, the sun follows
the image (`sun_source` `twinmotion_hdri`). Open: no scene uses an HDRI yet (mode values and angle sense are guesses), the backdrop's
ground projection is not reproduced. Evidence: [TWINMOTION_FIDELITY.md](TWINMOTION_FIDELITY.md) item 9. Test:
`python Tests\test_tm_hdri.py`.

## 2026-12-11 (evening): Twinmotion fidelity survey, first rung

The particle method (read the `.tm` for what Datasmith drops, put an equivalent on both sides) applied to everything
Twinmotion authors. Matrix, `.tm` format, public-doc cross-check and the ranked plan: [TWINMOTION_FIDELITY.md](TWINMOTION_FIDELITY.md).

**What the survey records.**
- `Tools\tm_survey.py` (plain Python, no editor; `tm-step.ps1 -Step survey` runs it before the editor survey). It writes
  `reports\tm_survey.json` + `.md`: every .udatasmith element, attribute, metadata key and material parameter
  (counts, 3 examples), plus the `.tm` inventory.
- The `.tm` inventory (`tmfile.inventory`): object classes, hidden objects, library items by category, animated
  people, trees, HDRIs, media (images with their camera pose).
- The settings decoded **by name** from the images' property tracks: weather, sun, date, location, exposure, white
  balance, camera look, ocean.
- `intake.json`: `"twinmotion"."inventory"` (summary; dropped when the `.tm` is unreadable), `"check"."tm_lost"`, and
  `"check"."tm_error"` (class + fixed reason, never a path).
- `check.py` lists one info issue per lost feature (`tm-lost-<feature>`); `tm-unreadable` when the `.tm` fails.
- Serre: 12 features: animated-people 4 (empty Actors), weather, sun-time, hdri 2, camera-look 7, ies 10 (the
  `IES_xx` profiles the lights reference are not in the export), media 2 (Image6 and Image7 are not cameras),
  vegetation-wind 244, material-animation 5, uv-projection 9, water 2, hidden 7.

**Decoding.**
- Compressed objects are Oodle Kraken, in chunks of at most 256 KiB, read through the `oo2core_9_win64.dll` the
  Twinmotion / UE installs ship (found at run time, fuzz-safe; `WEBSHIP_OODLE_DLL` overrides, `none` turns it off).
- Every size read from the file is capped (chunk, body, nesting); a bad blob is counted, never a hang or a crash.
- A missing source or a survey bug is a notice; only an unparsable `.udatasmith` fails the step.

**First-rung files.**
- New: `webship\fidelity.py`, `Tools\tm_survey.py`, `Tests\test_tm_survey.py`, `Docs\TWINMOTION_FIDELITY.md`.
- Changed: `webship\tmfile.py`, `webship\check.py`, `Tools\tm_intake.py`, `Tools\tm-step.ps1`, USER_GUIDE (survey
  row).
- Tests: `python Tests\test_tm_survey.py` (synthetic .udatasmith + SQLite .tm; an Oodle round trip where a DLL exists).

**Not built.** Every recovery step (sun from date/location, missing images as tour stops, exposure per image,
credits from the Sketchfab CC-BY metadata, weather, IES library, animated people, water, and item 9 the backdrop HDRI
translation, owner's request): plan section of the doc.

**Not decoded.**
- The environment object's bare fields beyond 4 (coordinates) and 5 (date).
- The animated people's animation choice (`1070` fields 2 and 4).
- Classes `1054` (unnamed media, videos or panoramas?), `1097`, `1011`, `1118`-`1120`, `1128`, `1162`, `1802`,
  `1808`.
- The `F8 0D 59 00` binary archives and the `TMDA` payloads. The embedded HDRI's container is read (a protobuf with
  two 1024 x 1024 texture records, pixel format 55, from a 2048 x 1024 source, plus the sun direction); its pixels
  are not (plan item 9).
- Per-instance particle sliders.
- Every class id is measured on Serre only; phasing, section cuts, notes, vehicles and paths were not in it.

## 2026-12-11: Phase 3, UI-3: the headset menu as UMG (untested on a device, not compiled)

- `UWebShipMenuWidget` (WebShipXR, builds its tree in code) replaces the cube + text-render buttons of
  `AWebShipVariantMenu`; shown by a world-space `UWidgetComponent`, 1 px = 0.05 cm. Colours: `FWebShipPalette`
  (copy of the editor theme; `Tests/test_xr_palette.py` holds it equal to the table in UI.md "Headset menu").
- Pointer: the hand interaction keeps its own line trace and feeds it to a `UWidgetInteractionComponent` (source
  Custom, `SetCustomHitResult`, left-click press/release), so hover and click are Slate's. `AWebShipVariantMenu`
  lost `IsButton/SetHovered/Press`, gained `IsMenuComponent`. `FWebShipXRVisuals` lost Cube/TextMaterial/TextFont
  and `vr.py` stops assigning them (an existing BP_WebShipXRGameMode keeps harmless stale data).
- Ray colours: valid = AccentGreen, invalid = AccentRed; chosen = Primary blue (F30).
- To check on first build/device: compile (RoundedBox outline fields, `UWrapBox` wrap size API), the widget's front
  side faces the viewer (else yaw +0 instead of +180 in `Toggle`), hover + click through the Custom source on
  Android/OpenXR, text size at 50 cm, DrawSize estimate fits the content.

## 2026-12-11: Phase 3, UI-1: the panel on the editor's design system (LayoutV3)

Plan: Phase 3 of the plan file (owner, 2026-12-11). Usage and rules: [UI.md](UI.md); USER_GUIDE "The WebShip panel".
- **Layout as data:** `webship/panel_spec.py` (pure Python) describes `EUW_WebShip` and five User Widgets
  `/WebShip/UI/WBP_WS_{Card,SectionHeader,StatusRow,KeyValue,ButtonRow}` (Editor Utility Widgets: editor-only).
  `panel_build.py` builds them with `add_source_widget`; the same spec drives the lint and the per-open restyle.
- **The panel is composed of primitives, not of WBP_WS_* instances:** `AddSourceWidget` only takes a UPanelWidget
  parent (`EditorUtilityLibrary.cpp`) and `UUserWidget::SetContentForSlot` is not a UFUNCTION, so a NamedSlot can't
  be filled from Python; and `FindChildWidgetByName` doesn't see inside a child User Widget. Same names pattern and
  spacing as the library pieces (same functions).
- **8 px grid** (outer 16, card 12, gaps 8, rows 4); card titles NormalText bold 10 (`*_Bold`), project name
  HeadingExtraSmall 15, body NormalText 10, details SmallText 8 (the UI-0 probe: HeadingSmall is 21, too big);
  primary buttons with editor icons on Export + preview / Run bake audit / Build APK / Build web; status colours
  AccentGreen / AccentYellow / AccentRed / Foreground at 60 %, resolved through `webship.style` on every open.
- **`panel_build.NAMES`: 55** (was 56): `BtnThreeEditVr` removed (one Edit variants.json button, `BtnEditVr`, in the
  three.js card's second row), `LayoutV2` -> `LayoutV3`. Non-contract widgets renamed with style suffixes
  (`Three_Card`, `ThreeTitle_Bold`, `Root_Background`...).
- **No automatic rebuild:** `build()` returns the asset as it is and logs the missing widgets; `build(force=True)`
  (`panel.rebuild_panel`, menu entry "Rebuild panel (reset design)" to be added by UI-2 in menu.py) is the only rebuild.
- **Style pass on every open:** `panel.open_panel` (and a tab restored by the layout) runs `style.apply(root)` and
  then re-applies the contract widgets' roles (`panel_build.restyle`); colours via `style.color`, `panel.COLORS` gone
  (`STATE_COLORS` maps a state to a token).
- **Style lint:** `webship/ui_lint.py`; the build records the tree in `Plugins/WebShip/Content/UI/EUW_WebShip.layout.json`
  and lints it. `python Tests/test_ui_lint.py` PASS (fixture `Tests/fixtures/ui_layout_v3.json` + a wrong tree).
- **Not run yet:** the generation in Unreal (`Tests/test_m5_panel.py` with `WEBSHIP_TEST_REBUILD=1`), the panel in a
  real editor. The committed `EUW_WebShip.uasset` is still LayoutV2 until that run.

## 2026-12-11: bake audit v2

Plan: [PLAN_BAKE_AUDIT.md](PLAN_BAKE_AUDIT.md) (context, decisions, findings). Usage: USER_GUIDE section 6.2 and 6.3.
Owner decisions: **gate + auto-fix**, **measured loop**, **WebXR first** (APK rules are reported, not tuned).

**Merged (Phase 1, steps 0 to 6):**
- `tm-step.ps1`: new steps `audit` (after `lighting` in `all`: applies every safe fix, fails only on "Fix in the source"),
  `bakereport` (after `bake`: reads the bake's editor log, scores the lightmaps when the three.js export is newer than
  the bake) and `testbake` (not in `all`: a copy of the map baked at Preview, exported, scored; numbered runs;
  `-Compare a,b`). `export-all.ps1` has an `audit` step after `gltf` (`lightmap_audit.mjs`).
- Rule engine: `bake_rules.py` (engine, UV rules, actions), `bake_rules_scene.py` (geometry, lights, materials,
  settings, web), `bake_budget.py` (density bands per class, texel budget). Thresholds in the profiles' `"bake"` key.
- Reports: `reports\bake_audit.md`, `bake_report.md`, `bake_quality.md`, `testbake\<n>.md`, `compare_a_b.md`; intake keys
  `steps.audit` and `bake_last`. Menu: Light baking section (six bake entries); panel: a Bake card.
- Headless runs pass `-DisablePlugins=Fab` (the launcher rewrote the Fab DLLs with a wrong BuildId; the editor exited
  before any script).

**What the Serre_GRP01 runs showed:**
- The `audit` step applied **123 fixes** in one run.
- The density rule raised **233 structure components** (the quest sizing had left them near 10 texels per metre, under
  the interior band of 16 to 40).
- **compress_lightmaps** was on: the web lightmaps scored blockiness 1.59 and 1.41; the audit turns it off.
- `lod-uv-follow` fired on **212** components when it checked LOD1 of every multi-LOD mesh; restricted to the meshes the
  web trim really swaps (and the LOD it picks) it fires on **2**. Step 3f widened it again, on purpose: Lightmass bakes
  and rates every LOD, so every lightmapped mesh with a LOD that does not follow LOD0 now gets a row and `lod_uv_copy`
  (one row per mesh; Serre_GRP01, read-only, first version of the measure: 69 of 71 such meshes, 217 components;
  notes "3f").
- The four meshes Lightmass logged as 12 to 33 % overlapping are collapsed layouts; `uv-islands-tiny` flags all four
  before the bake and `regen_uvs` repairs them. The Lightmass percentage itself cannot be reproduced (PLAN, "Key findings").
- A Blueprint-built component (`DatasmithAreaLight_C`) reverted a two-sided-lighting write on save: rows on such
  components now carry no action.
- The test bake on **SUITE_1**: the Preview bake is 2 min 40 s, but the glTF export of its **2,238 SketchUp materials takes
  over 40 minutes**. Lever: `dedupe_materials` (Plan / Optimize). `duplicate_asset` made an in-memory copy only: the map
  copy is saved and its `.umap` checked.

**Open:**
- **The owner's visual check** of a re-baked Serre_GRP01 in the viewer and on the headset (after the audit's fixes and
  regenerated lightmap UVs, the map needs a new bake). Nothing visual has been judged yet.
- **The editor must be restarted** to get the new menu entries; the panel asset `EUW_WebShip` was regenerated with the
  Bake card (`panel_build.build` on the host project).
- Not built: the `fix_mirrored` action (its rows are reported, nothing runs; `lod_uv_copy` landed in 3f); the texel-budget
  rule only reports its plan; the profile's `test_bake` thresholds (`black_share_max`, `noise_max`) are recorded and not
  checked; the test bake quality comes from `intake.json` `"lighting": {"test_quality"}`, not from the profile.
- **Phase 2** (professional quality on Quest and the web): viewer (directional lightmaps, probe irradiance, adaptive
  quality, texture encoding by distance to the visitor), lighting scenarios, Twinmotion effects; some are merged
  (adaptive quality, texture encoding, effects spike). The ranked track list and the order are in the plan file
  `i-need-an-automated-stateless-moonbeam-of-c3be708a-1437-4d46-b2b7-9e312ca1564c.md` (session plans folder),
  section "Phase 2"; do not copy them here.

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

## Status (2026-11-12)

- [x] Plan approved (`Docs\PLAN.md`).
- [x] Folder skeleton created: `Docs`, `Tools`, `Tests`, `Plugins\WebShip\{Content\Python\webship, Templates, Skills, Docs}`.
- [x] **M0 (2026-11-12):** `WebShipHost.uproject` + `Source\WebShipHost` (editor target builds), `WebShip.uplugin`
  (content only, deps editor-only), `init_unreal.py`, `webship\{doctor,project,toolsets}.py`, `Skills\webship\SKILL.md`,
  `Tools\install-into-project.ps1` (junction + editor-only entry, `-Uninstall`), `Tests\test_m0.py`.
  `test_m0.py` headless on the host: **PASS** (toolset registered, `doctor` returns JSON). `project.py` add/remove
  tested on a copy of the Vol3 `.uproject`. Live editor (host): MCP `list_toolsets` shows
  `webship.toolsets.WebShipTools`, and `call_tool(toolset_name="webship.toolsets.WebShipTools", tool_name="doctor")`
  returns the report. **Installed into Vol3** (junction + editor-only entry; `.uproject` backup in the session
  scratchpad). `doctor --project Vol3`: OK (JDK 25 warn only).
- [x] Working folder set up for new sessions: `CLAUDE.md` (imports this file), `.mcp.json`,
  `Docs\ANDROID_QUEST_SETUP.md`. Open `E:\UE5Projects\WebShip` in VS Code to continue.
- [x] Android toolchain verified 2026-11-12: `ANDROID_HOME`, `NDKROOT` (27.2.12479018) and `JAVA_HOME`
  (Android Studio `jbr`) are set. Installed: NDK 27.2.12479018, build-tools 36.0.0 (+36.1.0), android-36 (+37.0),
  cmake 3.22.1, cmdline-tools latest, adb works. **Open risk:** the bundled JBR is **JDK 25.0.4**, and UBT uses AGP
  `8.13.0` (`UEDeployAndroid.cs:30`). The Gradle wrapper version wasn't found yet, and Gradle 8.x may not run on
  JDK 25. If the first APK build fails in Gradle, install JDK 21 and point `JAVA_HOME` at it.
- [~] **M1 (2026-11-12, in progress):**
  - **Meta XR gate:** no official 5.9 build (latest Interaction SDK v207 supports 5.7–5.8). First APK uses
    **engine OpenXR** (head tracking + controllers need nothing more). Recompiling Meta's 5.8 source stays an option
    for M2 if OpenXRHandTracking isn't enough for hands/interaction. Not attempted yet.
  - `webship\config.py` `apply_quest_profile()` (+ toolset `apply_quest_profile`, CLI `config.py quest <project>`):
    OpenXR + OpenXRHandTracking with `PlatformAllowList [Win64, Android]`; `Config\Android\AndroidEngine.ini` /
    `AndroidGame.ini` from `Plugins\WebShip\Templates\Android` (`webship-managed` marker; refuses to overwrite foreign
    files); copies VR template packs XRFramework + XRMannequins to `Content\` (= `/Game/XRFramework`, `/Game/XRMannequins`).
    **Applied to Vol3** (package `com.webship.archvizinteriorvol3`, app name "Archviz Interior").
  - `Tools\webship.ps1 -Target Quest` (BuildCookRun Android ASTC, data inside the APK, `-Install`, `-InstallOnly`,
    `-Launch`; logs in `<Project>\Saved\WebShip\Logs`, APK in `<Project>\Saved\WebShip\Quest-<Config>`).
  - First APK build, three blockers found and fixed:
    1. The Launcher engine had no Android component (`Engine\Binaries\Android\UnrealGame.target`). The user installed
       it; `doctor` checks it ("engine Android component").
    2. **JDK 25 fails** in Gradle 8.13 ("Unsupported class file major version 69"); C++ build, cook and stage were
       fine. Installed Microsoft OpenJDK 21 (portable zip, SHA-256 checked) at
       `%LOCALAPPDATA%\WebShip\jdk-21.0.13.0.2+1`; **user `JAVA_HOME` now points there** (was Android Studio `jbr`).
       `doctor` fails JDK > 23. `webship.ps1` always takes ANDROID_HOME/NDKROOT/JAVA_HOME from the user env.
    3. The `[AndroidRuntimeSettings]` keys in `Config/Android` were ignored by the cook (GL ES shaders were compiled
       despite `bBuildForES31=False`). It now goes in `DefaultEngine.ini` via `config.set_ini_keys` (only those keys;
       Vol3 backup in the session scratchpad). `r.MobileHDR=False` was removed from the Android ini (see facts).
  - **First APK BUILT (2026-11-12 14:41, Development):**
    `Vol3\Saved\WebShip\Quest-Development\Android_ASTC\ArchVizInteriorVol3-arm64.apk`, **423 MB**
    (`libUnreal.so` 458 MB uncompressed). Rebuild with a warm cache took a few minutes; Gradle 1m26s.
    Shaders: **Vulkan only** (0 GL ES). Cook: 880 packages, 0 errors, 5 harmless warnings.
    Cooked asset registry contains BP_XRGameMode, BP_XRPawn, MannequinsXR hands, IMC_Default; it doesn't contain
    the unreferenced BP_Pistol or L_XRTemplate. Cooked packages are in the Zen store, not loose files: check
    `Saved\Cooked\Android_ASTC\<Project>\AssetRegistry.bin`.
  - **Not done yet:** install and test on the Quest 3 (`webship.ps1 ... -InstallOnly -Launch`); confirm the web cook
    still has no XR content (rule in CLAUDE.md).
- [~] **M2 (2026-11-12, in progress; M1 not yet tested on the headset):**
  - **Decided with the user:** VR logic lives in a 2nd plugin, **`Plugins\WebShipXR`** (runtime C++, module
    `PlatformAllowList [Win64, Android]`, `.uproject` entry likewise, shared by junction). This replaces "VR logic
    in template BPs". Variants = **material sets**.
  - `AWebShipXRGameMode`: spawns `DefaultPawnClass` (template BP_XRPawn) **on the floor** below the PlayerStart
    (trace down; the XR pawn uses a floor tracking origin), prefers a PlayerStart tagged `VR`, adds
    `UWebShipHandInteraction` and spawns `AWebShipVariantMenu`.
  - `UWebShipHandInteraction`: OpenXR hand tracking through `IHandTracker` (world-space keypoints). Pinch
    thumb-index < 1.5 cm / > 3.0 cm. Right hand: shoulder-to-knuckle ray; pinch on a button selects, pinch-hold
    elsewhere aims a teleport (floor normal > 0.7, projected on the NavMesh), release teleports. Left pinch or the
    left X button toggles the menu. Controllers: right trigger selects while the menu is open; the template keeps
    teleport/turn/grab.
  - `AWebShipVariantMenu` + `UWebShipVariantSet` (data asset): the menu is built at runtime from engine basic shapes
    and TextRender, and swaps every slot that uses a group's target materials (no map edits).
  - Quest manifest: UE already adds hand-tracking feature + permission when `bPackageForMetaQuest`
    (`UEDeployAndroid.cs:3401`).
  - Python: `webship\vr.py` (survey_materials, ensure_variant_set, ensure_game_mode, ensure_navmesh_bounds);
    `Tools\editor\quest_vr_setup.py` reads `<Project>\WebShip\variants.json`; `Tools\editor\quest_vr_survey.py`
    (read-only). `apply_quest_profile` now also links WebShipXR, sets `GlobalDefaultGameMode` to
    `/Game/WebShip/BP_WebShipXRGameMode` and `RecastNavMesh RuntimeGeneration=Dynamic` (Android only).
  - **Vol3 results:** survey top materials: M_Floor 155 m², M_Wall_White 87 m², ... (mostly standalone materials, no
    MI siblings). variants.json: Floor (Oak/Kitchen wood/Marble), Walls (White/Marble/Wood/Dark), Sofa
    (Original/Linen/Bed fabric/Ottoman). Setup PASS; `Tests\test_m2_assets.py` PASS (fresh process). The map gained
    a `WebShip_NavMeshBounds` volume (10.5 × 11 × 4.9 m), +6 KB, no baked nav data (map backup in the session scratchpad).
  - **Desktop smoke test** (`UnrealEditor-Cmd <uproject> "<map>?game=/Game/WebShip/BP_WebShipXRGameMode.BP_WebShipXRGameMode_C" -game -nullrhi`):
    pawn at Z=2.5 instead of the PlayerStart's 129.8; menu 3 groups / 11 buttons; camera, right aim and hand tracker
    found; the NavMesh is built at runtime.
  - **M2 APK built** (423 MB, 0 errors; WebShipXR compiled for arm64). The cooked registry contains
    BP_WebShipXRGameMode, DA_WebShipVariants, BP_XRPawn, the engine shape material and font, and the variant
    materials. **Next: headset test** (`webship.ps1 ... -InstallOnly -Launch`), then hand grab of props.
  - **Grab (user: continue without a headset test):** `AWebShipXRGameMode::GrabbableMeshes` (static mesh name
    wildcards, from `"grabbable"` in variants.json) → components found at start. Hands: pinch within 5 cm of the
    bounds box grabs (takes priority over teleport and the menu). Controllers: grip within 10 cm. The held object
    follows the pinch point / grip pose. Release drops it with physics (if it has a body). The object turns Movable
    only when first grabbed. Vol3: 17 patterns → **41 components** (survey via `Tools\editor\quest_grab_survey.py`:
    45 small meshes; lamps, sockets, tables and the ottoman excluded). Smoke test: grips found on both hands.
    APK with grab built (423 MB, 0 errors). **All M2 features done; none tested on the headset yet.**
- [x] **Web isolation check (2026-11-12, Vol3 Interior, Wasm Development, RUNBOOK §13.7 command):**
  - Code: only the project module compiled for Wasm (no WebShipXR, no OpenXR). OK.
  - **Leak found:** `/OpenXR/Devices/*` (controller meshes/materials, 28 MB source, + web shaders) and
    `/Game/XRFramework/VFX/NPC_VRTemplate` were cooked for the web. Cause: the cooker's per-platform exclusion
    only reads the plugin's **own** `.uplugin` SupportedTargetPlatforms (`CookOnTheFlyServer.cpp`
    DiscoverPlatformSpecificNeverCookPackages ~11280); a `.uproject` PlatformAllowList keeps code out, not content.
  - **Fix:** `Plugins\WebShip\Templates\Web\NeverCook.txt` (/OpenXR, /OpenXRHandTracking, /WebShipXR,
    /Game/XRFramework, /Game/XRMannequins, /Game/WebShip), passed to the **web cook only** with
    `-AdditionalCookerOptions=-NeverCookListFile=<file>` (5.9 cooker switch, `CookCommandlet.cpp:389`).
    Result: 757 → 721 packages, `.ucas` 219.5 → 212.5 MB, 0 errors, no XR paths in the cooked registry, 0 OpenXR
    shadermaps. **M4: the web part of webship.ps1 must always pass this list.**
  - Also seen in the web registry (unrelated to WebShip, it comes from the engine-wide ToolsetRegistry plugin):
    `/ToolsetRegistry/ToolsetManifestSeed`. The cook didn't crash. Not excluded yet (untested).
  - Lesson: don't run two UBT-invoking processes at once (a `-game` launch + UAT raced on `Trace.uba`).
- [~] **M3 offline part (2026-11-12; the headset part waits for the Quest):**
  - `Tools\webship_report.py apk <apk> --pak-list <UnrealPak.exe>` (expands the OBB embedded as
    `assets/main.obb.png`). Development APK (423 MB): content 293 MB (textures 181 MB, meshes 36 MB, map+lightmaps
    18 MB, OpenXR 8.7 MB), `libUnreal.so` 104 MB (260 MB unpacked), Vulkan validation layer 7.7 MB (Development only).
    The biggest textures are ~9 MB each (4K sources): T_Fabric_N/R, T_Wood_5_a/n, T_WoodFlooring_A/N...
  - **Texture caps (Android only):** World 2048, WorldNormalMap 2048, WorldSpecular 1024, others 1024/512, Skybox
    2048; lightmaps/UI uncapped. Body in `Templates\Android\AndroidTextureCaps.ini`, written by apply_quest_profile
    into **`Config\DefaultDeviceProfiles.ini` `[Android DeviceProfile]`** (`config.set_ini_section`).
    **Two failed attempts first (measured: textures still 181.4 MB):** `Config/Android/AndroidDeviceProfiles.ini`
    and an `[Android_ASTC DeviceProfile]`. Cause: `DeviceProfileManager::LoadProfiles` (~1268) builds each profile
    from the config of the **first platform listing it, starting with the editor's (Windows)**; `Android` is listed
    in BaseDeviceProfiles, so its profile comes from the Windows hierarchy and never reads Config/Android. (Wasm works
    from Config/Wasm because only the Wasm platform lists it.)
  - **Shipping APK measured (Vol3 Interior):** Development 423 MB → Shipping 379 MB (libUnreal.so 104 → 69 MB in the
    APK, no validation layer) → **Shipping + caps 275 MB** (textures 181.4 → 77.2 MB; content 293 → 189 MB).
    Cook 0 errors, 1 harmless warning (OpenXR MaxViewportRenderingResolution).
    `<Project>\Saved\WebShip\Quest-Shipping\Android_ASTC\ArchVizInteriorVol3-Android-Shipping-arm64.apk`.
  - **AFS off for Android** (`bEnablePlugin=False` in Config/Android): with AFS on, Shipping compiles a separate
    AFS project that fails ("'gradlew.bat' n'est pas reconnu", task ueAFSProjectAssembleDebug).
  - **Mistake fixed:** the variant target `M_Sofa` (the parent material; nothing in the map uses it directly) made the
    cook compile it alone, and it fails on Quest ("Sampler type is Virtual Normal" for VT texture T_Sofa_n). This
    gave a cook warning from the M2 setup on; the sofa itself (MI_Sofa) was fine. Targets now only MI_Sofa. Rule:
    **variant targets = the materials the meshes actually use.**
  - Meshes (`Tools\editor\quest_mesh_survey.py`): 79 meshes, **1.1 M LOD0 triangles placed**, 0 Nanite, 0 LODs.
    Heaviest: SM_Bed 115k, SM_Kitchen 71k, SM_Plant_2 69k×2, SM_Sofa 48k, SM_Plant_1 41k. LODs only if the headset
    measurement needs them (they're project assets the web shares).
  - Still for the headset: frame rate / GPU (OVR Metrics), HDR on/off (`r.MobileHDR` is host-config, see facts),
    bundled PSO cache recording, visual check of the texture caps.
- [x] **Quest 3 connection: SOLVED 2026-11-13** (developer mode via the phone app; installs over **Wi-Fi adb**
  because USB stalls on large transfers: see Next steps 00 and USER_GUIDE 4.1). History below.
- [x] ~~Quest 3 connection: BLOCKED on developer mode (end of 2026-11-12).~~
  - USB works: Windows sees the headset as `USB\VID_2833&PID_5010` (serial `<headset-serial>`) with 3 interfaces
    (Highwind, XRSP, Commlib). The Meta Horizon Link PC app (v208.0.0.84.535) installed their drivers (all OK).
  - **No ADB interface** → `adb devices` is empty. With developer mode on, an ADB interface is added (or `adb`
    shows `unauthorized`); neither happens, so **developer mode is not active on the headset**.
  - Done: developer account **verified** (2FA) and **organization exists** ("<your-org>"; the account is
    **"<your-account>"** as shown on developers.meta.com 2026-11-13; "<your-account>" earlier was a typo). Organization
    *verification* (business documents) is NOT done and not needed for developer mode (only for Store publishing).
    The account page's "Oculus Platform Utility token" is for store uploads (`ovr-platform-util`), not needed. Don't create a second org: names are permanent. The Link app's Settings → Développeur tab
    (runtime features, passthrough, eye tracking) is NOT headset developer mode.
  - Oculus ADB driver 2.0 installed (`oem247.inf`, signed Oculus VR, LLC, UAC accepted); Meta's newer ADB driver
    `oem242.inf` was already there from the Link app.
  - **The user has no phone.** The headset has no "USB debugging" item in its menus. Next try: in the headset,
    Settings → search "développeur"/"developer" for a Developer mode toggle; otherwise the Meta Horizon app on any
    phone (borrowed or the Pixel 8), signed in as <your-account>: Devices → Quest 3 → Headset settings → Developer mode.
    Then reboot the headset, replug without Link, accept "Autoriser le débogage USB".
  - **Latest (end of session):** the user turned developer mode **on**, but the PC still saw `PID_5010` with no ADB
    interface (checked with `Tools\quest-check.cmd`). Next: **restart the headset**, make sure Quest Link is off,
    replug, accept USB debugging, then run `Tools\quest-check.cmd` (expects an ADB interface + `device` in adb).
  - After that: `Tools\webship.ps1 -Target Quest -Project E:\UE5Projects\ArchvizInteriorvol3 -Config Shipping -InstallOnly -Launch`
    (Shipping APK 275 MB, already built), then the headset checklist below.
- [x] **Web build launched (2026-11-12):** today's Development web build (`Vol3\Saved\WebShip\Web-Development`,
  with the never-cook list) served with the engine's `serve.py` on http://127.0.0.1:8978/; it loads the desktop tier
  (SP_WEBGPU_SM5). The delivered Shipping web build in `Vol3\Build\Web` (11/11) is unchanged.
- [x] **Usable without Claude (2026-11-12, evening; M4 build part + M5 menu/guide):**
  - `webship.ps1 -Target Web` (`-Serve`, `-ServeOnly`, `-Port`, `-OutDir`): sets EMSDK from the user env, stops old
    `serve.py` servers for that output, empties the output (refuses a folder that isn't a web build), **always**
    passes NeverCook.txt, then runs the engine `check_stage.py` and `webship_report.py web` (fails on any never-cook
    content in the containers). Both targets write `WebShipReport.txt` next to the output. Default `-Map` is now the
    project's `GameDefaultMap`. **Fixed:** `-Launch` read `PackageName` from `Config/Android/AndroidEngine.ini`,
    where it no longer is; it now reads `DefaultEngine.ini`.
    Tested on Vol3 Interior, Development: BUILD SUCCESSFUL in 54 s, check_stage all passed, **298.2 MB downloaded**
    (content 223.9, code 39.3, shaders 34.8), no VR content. The leak check was also tested on fake XR paths.
  - `webship_report.py web <stage>/Wasm [--pak-list UnrealPak] [--never-cook NeverCook.txt]`.
  - **WebShip menu** in the Level Editor menu bar (`webship\menu.py`, registered by `init_unreal.py`): Check setup,
    Set up project for Quest, Edit VR setup (writes a `variants.json` draft from the open map if missing), Set up VR
    for this map, Build Quest APK (Dev/Shipping), Install and launch, Check Quest connection, Build web (Dev + play /
    Shipping), Play last web build, Open output folder, Open guide. Builds open a PowerShell window running
    `webship.ps1` (save dialog first); dialogs via `EditorDialog`. `vr.setup_from_spec` is shared by the menu and
    `quest_vr_setup.py`. `survey_materials` now skips huge meshes (sky sphere) and dynamic material instances.
  - `Docs\USER_GUIDE.md` (for teammates, no Claude). `Tests\test_m5_menu.py` PASS on Vol3 (menu registers on a
    stand-in parent, entries, junction → WebShip root, draft: Floor / Wall_Glow / Wall_White + 37 small meshes).
    `quest_vr_setup.py` (refactored) PASS, `test_m2_assets.py` PASS, map untouched.
  - **Real editor (Vol3, 17:53):** "WebShip: menu added"; **Check setup** dialog OK; **Set up VR** ran (confirm +
    done dialogs, assets saved). User: **Open guide "didn't open"**: no error in the log. On this PC `.md` opens
    with VS Code (per-user association), so it most likely opened as a tab in the running VS Code. `open_text_file`
    now logs what it opens with and falls back to VS Code / Notepad when a type has no app (os.startfile then shows
    the "pick an app" dialog instead of failing). Still to check: Edit VR setup, Play last web build, Open output
    folder, the build windows. Web Shipping through the new script not run yet.
- [~] **WebShip panel (2026-11-12 evening, user asked for a UMG widget, option A: asset + Python logic):**
  - Asset `/WebShip/EUW_WebShip` (Editor Utility Widget in `Plugins\WebShip\Content`), **generated by
    `webship\panel_build.py`** with `EditorUtilityLibrary.add_source_widget` (5.9: adds named widgets to a widget
    blueprint's tree, the first one becomes the root). Restylable in the UMG designer; `panel_build.NAMES` (38 then;
    55 since LayoutV3, 2026-12-11) is the contract with the code. `build(force=True)` throws designer edits away.
    **Since LayoutV3 the layout is data (`panel_spec.py`) and `build()` never rebuilds on its own** (see "Phase 3,
    UI-1" at the top).
  - Logic `webship\panel.py`: `collect_files()` (files only), `summarize()` (doctor → 4 rows), doctor and adb in
    threads, `register_slate_post_tick_callback` tick (finds the tab every 1 s, also when restored by the layout;
    files every 2 s; adb every 10 s), buttons bound with `on_clicked.add_callable`, widgets found with
    `EditorUtilityWidget.find_child_widget_by_name` (not on UserWidget). Guide page: `WebBrowser.load_string` of
    `guide_html.markdown_to_html(USER_GUIDE.md)` (own small converter: the engine Python has no markdown).
  - `WebShip.uplugin` now depends on **WebBrowserWidget** (`TargetAllowList [Editor]`; engine plugin, off by
    default, no content). Menu: **Open WebShip panel** first; **Open WebShip guide** opens the panel's Guide page.
    `menu._build/_open_console` return the Popen (the panel tracks the running build). `webship.ps1` web: appends
    `check_stage.py: passed|FAILED` to WebShipReport.txt.
  - Headless (WebShipHost): asset builds, compiles 0 errors; `Tests\test_m5_panel.py` PASS (38 names, actions ⊂
    names, collect_files on Vol3, doctor summary, guide HTML). A widget instance can't be created headless, so
    **binding/visuals are untested until the user opens it in the editor** (needs an editor restart: new plugin dep).
  - **Leak found and fixed:** WebBrowserWidget's own config (`Config/DefaultWebBrowserWidget.ini`) always-cooks
    `/Engine/WebBrowser/` (3 assets + a material) into every build. Fix: `/Engine/WebBrowser` in the web
    NeverCook.txt and a new **`Templates/Android/NeverCook.txt`**, now passed to the **Quest** cook too; the APK report
    also fails on never-cook content (`webship_report.py apk --never-cook`). Measured: both reports FAIL before
    (3 files), OK after; the panel asset `EUW_WebShip` is in neither cooked registry (editor-only class).
- [x] **XR code was linked into the web game (found 2026-11-12 18:20, fixed):** the editor added
  `{"Name": "OpenXREyeTracker", "Enabled": true}` (no platform list) to Vol3's `.uproject` at 17:55, during the
  user's editor session (most likely when Set up VR loaded the VR template content, which references it). That
  pulled OpenXR, OpenXRHMD/Input/AR, XRBase into the Wasm link (web builds of 18:14 and 18:20: +1.1 MB code). The
  15:44 isolation check predates it; the delivered 11/11 Shipping build is clean. Fixes: `project.py`
  `is_xr_plugin / unrestricted_xr_plugins / restrict_xr_plugins` (+ CLI `restrict-xr`); `apply_quest_profile`
  restricts any XR entry; doctor check **"XR plugins web-safe"** (fail); `webship.ps1 -Target Web` runs
  `restrict-xr` before building and the report reads the receipt `Binaries/Wasm/<Project>[-Wasm-Shipping].target`
  (`--receipt`: fails if an XR plugin is linked). Verified: receipt check FAIL on the 18:14 build; after the fix
  the wasm is again exactly 202,631,774 bytes, 298.2 MB download, all checks OK. **Lesson: check what's linked
  (receipt), not only what's compiled.**

## Facts found so far (don't re-research)

### Quest / Android
- Android SDK/NDK/adb installed and verified (see Status); JDK 21 at `%LOCALAPPDATA%\WebShip\jdk-21.0.13.0.2+1`.
  The engine has the `OpenXR`, `OpenXRHandTracking` and `XRBase` plugins, and `Templates\TP_VirtualRealityBP`.
- Quest USB without developer mode = `VID_2833&PID_5010`, Link interfaces only (no ADB). The ADB interface only
  appears once developer mode is on for the headset (phone app or in-headset toggle), after a reboot.
- UE 5.9 Android requirements (`Engine\Config\Android\Android_SDK.json`): NDK **27.2.12479018** (r27c–r29), platform
  **android-36**, build-tools **36.0.0**, cmake **3.22.1**. After installing, run
  `C:\Program Files\Epic Games\UE_5.9\Engine\Extras\Android\SetupAndroid.bat`.
- `UAndroidRuntimeSettings::bPackageForMetaQuest` ("Package for Meta Quest devices": arm64 + Vulkan) is at
  `Engine\Source\Runtime\Android\AndroidRuntimeSettings\Classes\AndroidRuntimeSettings.h:411`.
  `EOculusMobileDevice` is deprecated since 5.8.
- **Meta XR plugin:** no confirmed 5.9 build. The UE5 integration v81 lists 5.6.1; the Interaction SDK v207 supports
  5.7–5.8. Both ship with source.

### Why not WebXR
- The 5.9 Wasm platform has no XR support: stereo and multiview are off on every tier in `DataDrivenPlatformInfo.ini`,
  OpenXR can't build for Wasm, and presentation is hard-wired to `#canvas` + window rAF in `WebGPUViewport.cpp` /
  `WebGPUDevice.cpp`.
- WebGPU-in-WebXR on Quest Browser is experimental and behind a flag (Quest Browser 146, "WebXR experimental features").
- **three.js alternative (researched 2026-11-13, nothing built):** three.js r185 (June 2026) added WebXR to
  WebGPURenderer, which falls back to WebGL2 in XR on Quest unless the browser flags are on. Quest Browser 149–154
  added experimental WebGPU space-warp, foveation and composition layers. A WebXR site can be packaged as a Quest
  APK (PWA, `@meta-quest/bubblewrap-cli`, Digital Asset Links needed), and testing in Quest Browser needs no
  developer mode. UE 5.9 glTF exporter still has `bExportLightmaps` (`GLTFExportOptions.h:154`, extension
  `EPIC_lightmap_textures`), but three.js has no loader for it. Its encoded lightmaps would need a custom decoder (untested).
- **Collision for a three.js / splat build (2026-11-13):** `webship\collision_export.py` + runner
  `Tools\editor\ws_collision.py` (headless or `py` in the editor; read-only; needs GeometryScripting: added to
  Vol3's `.uproject` as editor-only on 2026-11-13, backup in that session's scratchpad) → `<Project>\WebShip\three\collision.glb` (meshes "solid" + "walkable", up within
  45°, one shared vertex buffer) + `collision.json` (start point/facing) + `reports\collision.md`. Frame = UE glTF
  exporter `(X, Z, Y)/100`; **splat capture cameras must use the same conversion**. Each mesh is welded and
  simplified to 1 cm; left out: props < 25 cm, grabbables (variants.json), backdrops, everything outside play box +5 m.
  **Mistake found and fixed:** the first version (simplify to 1 cm, unchecked) gave 7k triangles on Vol3 and 49k on
  SUITE_1, but **`apply_simplify_to_tolerance` drops whole parts** (Vol3: SM_Floor / SM_Room_Walls lost 55% / 19% of
  their area, a wall missing at the start, gaps up to 63 cm vs the unsimplified export). Now each asset is checked:
  its used vertices + triangle centres (unused vertices left by welding must be skipped, they read as huge drift)
  must stay within **2 cm** of the result (`GeometryScript_MeshSpatial.find_nearest_points_on_mesh`), trying 1 / 0.3 /
  0.1 cm, else lossless `apply_simplify_to_planar`. An area test was wrong: SketchUp double-sided faces halve the area
  without changing the shape. `WEBSHIP_COLLISION_TOLERANCE_CM=0 WEBSHIP_COLLISION_NAME=collision_raw` writes the
  unsimplified reference. **Vol3:** 220k solid / 47k walkable, 4.6 MB, 147 s; vs raw (`Tools\three\compare_collision.mjs`)
  max gap 1.0–1.2 cm both ways. **SUITE_1:** 808k solid / 134k walkable, 26.5 MB, 76 s (330 → 137 lossless assets;
  heavy for Quest: next lever = per-component simplification or meshopt compression). SUITE_1 map has no PlayerStart
  at the moment. Walkable normals are +Y with glTF CCW winding (UE indices kept as-is); walkable includes roof tops,
  so teleport raycasts "solid" and needs a walkable triangle **and** room to stand (`physics.js standProblem`: 3 of
  4 floor points 20 cm around within 15 cm, capsule clear: a 33° sloped object at head height in Vol3 was accepted
  before that).
- **three.js collision viewer (2026-11-13):** `Tools\three\viewer\` (index.html, main.js, physics.js: capsule walker,
  three-mesh-bvh shapecast) + `Tools\three\serve.py --project <dir> [--port 8960]` (`/scene/` = `<Project>\WebShip\three`).
  three 0.186.1 + three-mesh-bvh 0.9.16 from jsDelivr (import map); same versions in `Tools\three\package.json` for
  the headless test `node Tools\three\test_walk.mjs <Project> [collision|collision_raw] [x,y,z]` (settle on floor,
  16 directions × 8 s with ray checks for wall crossing, teleport): PASS on Vol3 and SUITE_1 (start 5.75,0,-6.57).
  Desktop only (no WebXR yet). User: shaded view OK (default = lit grey Lambert; 5 = normal colours).
- **Baked lighting in three.js, route 1 = UE lightmaps via glTF (2026-11-13, user chose it; splats = route 2,
  later):** `webship\gltf_scene.py` + runner `Tools\editor\ws_gltf.py` (headless needs `-AllowCommandletRendering`,
  no `-nullrhi`: the exporter reads lightmaps back from the GPU and bakes materials) → `<Project>\WebShip\three\scene.glb`
  + `scene.json` + `reports\scene.md`. Options: lightmaps on, JPEG 85 (the exporter keeps PNG when alpha is needed:
  `GLTFImageConverters.cpp:54`), no lights/cameras/animations. Extension `EPIC_lightmap_textures`: root
  `lightmaps[]` {texture {index, texCoord 1}, lightmapScale, lightmapAdd (coefficient 0 only), coordinateScaleBias},
  node `extensions.EPIC_lightmap_textures.lightmap`. Texture = whole HQ lightmap: UV0 = (uv·sb.xy+sb.zw)·(1, 0.5),
  UV1 = UV0 + (0, 0.5). Decoder `Tools\three\viewer\lightmap.js` = `GetLightMapColorHQ` (LightmapCommon.ush:132) with
  Directionality 0.6 (UE's own value when the directional term is off) × π (three's Lambert divides by π); env map
  (RoomEnvironment PMREM) for reflections only (its diffuse part removed from the patched chunk). Viewer: loads
  `scene.glb` when present, 6 = lit scene / collision, [ ] = exposure, ACES tone mapping; URL `?pos= &dir= &view=
  &exposure=` for headless shots. **Vol3 Interior:** export 192 s, 0 errors, 141.6 MB (JPEG 60.7 + PNG 43.2 MB;
  lightmap atlases 4096² + 1024² + 64²), 117/117 mesh nodes lightmapped; viewer: 281 meshes decoded, 1 not,
  60 fps on the RTX 5090. Headless Chrome screenshots (puppeteer-core in the session scratchpad, real GPU through
  ANGLE D3D11, no window) look right at exposure 1.0 (window light, soft contact shadows, no seams). Weak spots:
  plants dark (Two Sided Foliage exported as Default Lit), reflections generic, size (next: KTX2 textures, texture
  cap, meshopt). Not yet compared side by side with UE by the user.
- **GPU compression (2026-11-13):** `Tools\three\compress.mjs <Project> [--cap 2048] [--normal-cap 1024]
  [--color etc1s|uastc] [--no-ktx] [--no-meshopt] [--out f]` → `scene_c.glb` (viewer prefers it; `?raw=1` original,
  `?file=` any). glTF-Transform 4.5.1 + `epic_lightmaps.mjs` (custom extension class: keeps EPIC_lightmap_textures,
  texture edge RGBA linear) + `toktx` (KTX-Software 4.4.2 **unpacked, not installed**: installer SHA-256 checked
  against GitHub's digest, extracted with 7-Zip to `%LOCALAPPDATA%\WebShip\KTX-Software-4.4.2`) + meshopt (16-bit
  positions/UVs) + sharp. Lightmaps UASTC no RDO full size, normals UASTC+RDO 1024, others ETC1S q255 2048.
  `Tools\three\inspect_textures.mjs <glb>` = bytes by slot. **Vol3: 141.6 → 65.3 MB** (textures 103.9 → 53.3:
  normals 20.2, colour 19.5, lightmaps 12.5 of which the 4096² atlas 11.5), 34 s; headless screenshots match the
  original. **Two bugs found on the way (both now guarded in compress.mjs):** (1) glTF-Transform's reader
  `context.textures` is indexed by **image**, not texture → base colours were taken as lightmaps; (2) default
  `prune()` deletes attributes no material uses → **TEXCOORD_1 (lightmap UVs) removed** from every mesh (washed-out
  kitchen, dark ceiling): `prune({ keepAttributes: true })`.
- **SSGI (answered 2026-11-13, not built):** three 0.186.1 has `examples/jsm/tsl/display/SSGINode.js` (+ GTAO, SSR):
  TSL = WebGPURenderer only (the viewer uses WebGLRenderer + onBeforeCompile; the lightmap patch would have to become
  a node material). Over Lightmass lightmaps it would double-count the bounce, sees only on-screen surfaces, needs
  temporal denoising; not for Quest (WebXR on Quest = WebGL2, per-eye full-screen ray march). Worth it only for
  dynamic-lit scenes (Desert) on desktop web, or moved objects (GTAO is cheaper there).
- **GTAO + SSGI versions built (user asked, 2026-11-13):** viewer URL `?post=gtao` / `?post=ssgi` switches to
  **WebGPURenderer** (default stays WebGLRenderer = the WebXR path). `viewer\lightmap_node.js`: `LightmappedMaterial`
  (MeshStandardNodeMaterial subclass; copies the glTF material like NodeLibrary.fromMaterial; `setupLightMap()` =
  TSL decode as IrradianceNode; `setupEnvironment()` = env node whose `iblIrradiance` goes to a dead var → reflections
  only). `viewer\post.js`: GTAO = normal/velocity pre-pass + `ao()` half-res, temporal, radius 0.5 m, fed through
  `builtinAOContext(mix(1, ao, strength))` + TRAA; SSGI = MRT (output, diffuseColor, normal, velocity) + `ssgi()`
  2 slices × 8 steps, radius 3 m, GI 4, **AO 0.5** (full AO darkened the room: Lightmass AO is already baked),
  out = color·mix(1, ao, s) + albedo·GI·s, + TRAA. Keys: G on/off, `,` `.` strength, H buffer only. Import map has
  `three/webgpu` + `three/tsl`. Headless Chrome with `--enable-unsafe-webgpu` runs real WebGPU: both at 60 fps
  (vsync cap, RTX 5090: not a cost measure). Screenshots: GTAO adds contact shadows (sofa, joints, ceiling
  corners); SSGI adds warm bounce, noisy per frame, resolved by TRAA. Not for Quest (see above). Not seen by the user yet.
- **Better reflections (user asked, 2026-11-13):**
  - `webship\probes_export.py` + `Tools\editor\ws_probes.py` (headless, -nullrhi OK, read-only) → `WebShip\three\probes.json`:
    box captures (box = actor transform: half size in cm = actor scale), sphere captures (influence radius), planar
    reflections (position + normal). Vol3: 5 box probes (3 room-sized floor-ceiling, 2 small) + 1 planar (wall mirror
    at x −6.51 m, normal +X; the mirror is material `M_Mirror` (metal 1, rough 0.1) inside `SM_Room_Walls`).
  - `viewer\reflections.js`: one HDR cube per probe rendered in three.js from the lightmapped scene (256², no env =
    one bounce like UE), PMREM (WebGL) / `pmremTexture` (WebGPU); each mesh takes the smallest probe box containing
    its centre, else the nearest. **Box projection**: WebGL patches `envmap_physical_pars_fragment` after the line
    `reflectVec = transformDirectionByInverseViewMatrix(...)` (it occurs once in r186; the guard checks it) with a
    world-position varying; WebGPU = own TSL `boxProject` (capture point ≠ box centre allowed) as the uv of
    `pmremTexture`. `lightmap.js` restructured: `makeMaterial(src, tex, lm, lmIndex, probe)` cached by
    material/lightmap/probe, `applyEpicLightmaps(gltf, make)` returns entries, `assignMaterials` re-assigns;
    `lightmap_node.js` exports `makeNodeMaterial` (same contract). Materials without a lightmap keep the
    environment's diffuse part. Key P = probes / generic RoomEnvironment.
  - `viewer\mirrors.js`: at each planar actor, the biggest mirror-like primitive (metal ≥ 0.9, rough ≤ 0.15, flat
    across the normal, near the actor) is hidden and replaced by a planar reflection (WebGL `Reflector` 1024²;
    WebGPU `reflector()` × 0.85), added after the probe capture. Key M toggles. Costs a scene render per frame
    (per eye in VR).
  - SSR: `?post=ssr` (now `?post=` takes a list, e.g. `gtao,ssr`; post.js rewritten, H cycles each buffer).
    `reflectNonMetals: true` (default false would skip wood/stone), max distance 8 m, half res, intensity 0.6 added
    over the probes. Vol3's floor roughness comes from a baked texture and is too rough for visible SSR: SSR mostly
    shows on glass, chrome, the marble.
  - Headless shots: probes vs generic env = less grey sheen, darker panels, warmer wood, saturated fabrics; the
    mirror is sharp and correctly placed with the planar reflection vs blurry/misplaced from its probe. 51–60 fps.
- **Unbaked lights ("lightspots", user 2026-11-13):** `webship\lights_export.py` + `Tools\editor\ws_lights.py`
  (headless, read-only) → `WebShip\three\lights.json` (type, mobility, position/direction glTF frame, colour,
  intensity + units, range, cones, IES name, shadows, temperature). Enum values: `str()` gives
  `<ComponentMobility.STATIC: 0>` → use `.name` (`_enum_name`); first export had that bug and the viewer re-added
  the Static spots. **Vol3: 9 rect + 5 spot lights all Static (fully baked); sun (10 lux) and sky light
  Stationary** → the sun's DIRECT light (patches through windows/blinds) was missing in three.js.
  `viewer\lights.js` `addUnbakedLights`: Static/sky skipped; Stationary/Movable directional (shadow camera over the
  collision bounds, 4096², `?shadow=`), spot/point (candela; lumens / 4π; unitless/EV not converted, reported);
  rect not supported yet. Transparent materials don't cast (glTF glass is BLEND). Added before the probe capture
  (probes see the sun patches). Key L. Units used as in UE (three physical units = UE's; lightmaps on the same
  scale). Headless shots: slatted sun patches on the floor, table and sofa; 60 fps.

### Plugin mechanics (UE 5.9)
- **Python toolsets → MCP.** Pattern: `Engine\Plugins\Experimental\Toolsets\EditorToolset\Content\Python\`:
  - `init_unreal.py` imports the toolsets package and calls `toolsets._registration.register()`.
  - `editor_toolset\toolsets\__init__.py`: `from toolset_registry.registration import Registration`, then
    `_registration = Registration([ToolClassA, ToolClassB])`.
  - Tool classes: `@unreal.uclass() class X(unreal.ToolsetDefinition)` with `@toolset_registry.tool_call(mode=unreal.ToolAccessMode.READ)`
    then `@staticmethod` (see `toolsets\python_scripting.py`).
  - Registration helper: `Engine\Plugins\Experimental\ToolsetRegistry\Content\Python\toolset_registry\registration.py`.
  - The plugin needs `"CanContainContent": true`; its `Content/Python/init_unreal.py` runs at editor start.
- **Skills:** `<Plugin>\Skills\<name>\SKILL.md` is exposed over MCP automatically.
- A Python `@unreal.uclass` is **not** added to the `unreal` module: use `webship.toolsets.WebShipTools`, not
  `unreal.WebShipTools`. `"EditorOnly"` in a .uplugin is read by neither the engine nor UBT; editor-only comes from
  `TargetAllowList ["Editor"]` (on the .uproject entry and on the plugin's own dependencies).
- Headless test: `UnrealEditor-Cmd.exe <uproject> -run=pythonscript -script="<py>" -unattended -nop4 -nosplash -nullrhi -stdout`
  (≈1 min, no window).
- **Quest config facts (UE 5.9):** the cooker reads `GameMapsSettings` (`GlobalDefaultGameMode`, `GameDefaultMap`)
  **per platform** from `Config/<Platform>/<Platform>Engine.ini` (`CookOnTheFlyServer.cpp` ~9095), so a VR game
  mode set only in `Config/Android` cooks the XR pawn for Android only. `DirectoriesToAlwaysCook` is NOT per
  platform: don't use it for VR content. VR template content = shared packs in
  `Templates\TemplateResources\Standard\{XRFramework,XRMannequins}\Content`. `BP_XRPawn` references only those two
  (plus EnhancedInput, Niagara, UMG, XRBase). Template mobile-VR cvars: `r.Mobile.ShadingPath=0`, `r.MobileHDR=False`,
  `vr.MobileMultiView=True`, MSAA 4x, `r.DistanceFields=0`, `r.PSOPrecaching=0`, `r.Mobile.AllowFramebufferFetch=1`.
  Vol3 Interior: no GameMode override, 5 PlayerStarts, **no NavMesh** (teleport needs one: M2).
- **Device profiles / texture caps:** the cook's texture caps come from the `Android` device profile, built from the
  editor platform's DeviceProfiles hierarchy → put them in `Config/DefaultDeviceProfiles.ini [Android DeviceProfile]`,
  not in Config/Android (see M3).
- **Which config the Android cook reads (UE 5.9, checked in source):**
  - Per platform (`Config/Android` works): `GameMapsSettings`; cvars read via `FShaderPlatformCachedIniValue`
    (`r.Mobile.ShadingPath`, `vr.MobileMultiView`, `r.Mobile.AllowFramebufferFetch`); runtime-only cvars (MSAA).
  - **Editor/host config only** (must go in `DefaultEngine.ini`): `[AndroidRuntimeSettings]` (`bBuildForES31`,
    `bSupportsVulkan`: `AndroidTargetPlatformSettings.cpp` uses `GEngineIni`), and **`r.MobileHDR`**
    (`ReadOnlyCVARCache.cpp`). Setting `r.MobileHDR=False` project-wide would also change the web mobile tier.
    Decide in M3 (Quest perf) whether LDR is worth it.
- **Open (M2):** check the eye height at the PlayerStart (the XR pawn uses a floor tracking origin).
- **Open (M2):** if VR assets go in the plugin's `Content\VR`, check they still cook for Android, since the plugin is
  editor-only. They may need to move to the project or to a second, runtime content plugin.
- **Hard constraint:** ToolsetRegistry and AI toolsets crash a **Wasm cook**, so WebShip must be **editor-only**
  (`TargetAllowList ["Editor"]`, Python content only, no runtime module). XR plugins get
  `PlatformAllowList ["Win64","Android"]`.
- Useful editor APIs (from Python): `LevelEditorSubsystem.build_light_maps`, `StaticMesh.set_minimum_lod_for_platform`,
  `StaticMesh.lod_for_collision`, `StaticMeshEditorSubsystem.set_nanite_settings`, `AutomationLibrary.take_high_res_screenshot`.
- **Headless (commandlet) mesh editing:** `get_editor_subsystem(StaticMeshEditorSubsystem)` is None until
  **`unreal.load_module("StaticMeshEditor")`**; after that, LOD0 reduction (`set_lod_reduction_settings`) and LOD
  chains (`set_lods`) work headless (Quadric reduction). Without it, the deprecated `EditorStaticMeshLibrary`
  forwards to the missing subsystem and **fails silently** (set_lods returns -1, reductions do nothing): always check
  the effect (triangle counts, LOD count), not the call.
  `StaticMeshComponent.bounds` is NOT exposed: use `mesh.get_bounds()` × component scale.
- **Engine Wasm tools to call, not fork:** `Engine\Platforms\Wasm\Build\Tools\deploy\check_stage.py`, `deploy\deploy.py`,
  `web\serve.py`, `web\webrun.py`, `web\load_report.py`; the `Skills\web-texture-sets` recipe (BC + ASTC).

## M6: Twinmotion intake (approved 2026-11-12, plan in [PLAN_TWINMOTION.md](PLAN_TWINMOTION.md))

Goal: Twinmotion 2025.2 project → Datasmith export → new WebShip project → guided Python steps (import, survey,
clean/instance/LOD, materials, baked lighting, start/nav) → existing web + Quest builds. Decided: guided steps (not
one click), new project per scene, interiors then exteriors, no Twinmotion variants, first test = a Twinmotion
sample interior. UE 5.9 has **no .tm importer**: Datasmith `.udatasmith` export from Twinmotion is the route.
**M6 status (end of 2026-11-12):** the whole Twinmotion → UE path works on Desert (exterior template): import →
optimize → materials → lighting (dynamic) → start → VR setup (horizon panorama optional, not used), each a headless step
(`Tools\tm-step.ps1 -Project <dir> -Step survey|optimize|materials|lighting|bake|start|vr`) or an in-editor `py`
command. User-facing steps: `Docs\USER_GUIDE.md` chapter 6. First web +
Quest builds of Desert: done (web 281 MB, Quest Dev APK 395 MB); user checked the web walk. Not done: the panel's Import page
(steps are scripts for now), `Tests\test_m6_intake.py`, an interior Twinmotion scene, the exterior `test001.tm`,
the headset check (decals on Quest, frame rate).

- **User: "give a path to a .tm, don't export myself."** Researched: no `.tm` importer in UE (old Marketplace plugin
  gone), Twinmotion has **no command line / Python / export shortcut** (monolithic Shipping exe; shortcut sheet),
  the `.tm` is **SQLite** (ProjectInfo, ObjectBlobs `TMBL` = proprietary scene, Content = a few embedded UE 5.6
  `SM_Twinmotion_*.uasset`): not readable as a scene. Decided with the user: **one action, rest automatic**:
  `Tools\tm-intake.ps1 [-Tm x.tm]` (file dialog if omitted; menu **New project from Twinmotion...**) →
  `Tools\tm_intake.py`: reads the .tm (`webship\tmfile.py`: version/date/thumbnail, Twinmotion exe from the `.tm`
  registry association: `TwinmotionCookedEditor-Win64-Shipping.exe -file="%1"`), opens it in Twinmotion, puts
  `<exports>\<Name>\<Name>.udatasmith` on the clipboard, waits for the export (folder stable 15 s), creates +
  compiles the project (`newproject` + `apply_quest_profile`), imports headless (`tm_import.py`), opens the report.
  User action: File > Export to Datasmith file (Standard), Ctrl+V in the file name, Save.
- [x] **Phase 0, first real run (2026-11-12, Twinmotion template "Desert", exterior, 649 MB .tm, TM 2025.1 file):**
  - **Twinmotion export facts:** File > Export to Datasmith file (Standard) **only accepts an Unreal project root,
    i.e. a folder with a `Content` subfolder** (else: "Please select the root folder of your Unreal Engine
    project"); the user navigates INTO the folder and types a name. Output: `<name>.udatasmith` (XML, SDK 5.6.1),
    `<name>_Assets\` (41 `.udsmesh` + 161 PNG, 586 MB) and **`Content\Twinmotion\`** (827 UE 5.6 `.uasset`,
    1.5 GB: Twinmotion master materials M_TMStd*, sky, clouds, weather, lights) that the scene references as
    `/Game/Twinmotion/...`. Meshes have no lightmap UVs (`LightmapUV -1`). Epic recommends unticking Generate
    Lightmap UVs for vegetation (we need them for the bake: decide per mesh type in step 4). Export took a few min.
  - The user's export first failed on paths (pasting a file path, then a folder without `Content`): `tm_intake.py`
    now creates `<exports>\<Name>\Content`, puts the **folder** on the clipboard, and copies `Content\Twinmotion`
    into the project before importing. Running Twinmotion's open project is detected from its log
    (`%LOCALAPPDATA%\Twinmotion\Saved\Logs\Twinmotion.log`, "Project file successfully opened").
  - **Import into `E:\UE5Projects\Desert`** (made by newproject + Quest profile, compiled): 112 s headless,
    **0 errors**, UE 5.6 Twinmotion assets load in 5.9 (warnings: 13 ISM "unable to create InstanceBodies", 1 older
    asset version). Map `/Game/Maps/Desert`, assets `/Game/TM/Desert/desert/` (278 uasset).
  - **Survey (`reports\survey.md`):** 124 M triangles placed (**`Desert_BackgroundMountain01` 8.4 M tris × 14 =
    117 M**), 1,253 draw calls, 288 mesh components incl. **13 instanced (HISM) carrying ~25,000 bushes** (Datasmith
    instances scattered vegetation itself), 41 meshes (25 with LODs, 0 Nanite), 34 materials all on Twinmotion
    masters (M_TMStdOpaque 25, M_TMStdFoliage 4, CarPaint 2, Emissive 2, Tire 1), **130 textures = 348 Mpix after
    the 2048 cap**, many of them Twinmotion master/weather textures (snow, car-paint flakes, 4K), **no light actors**
    (Twinmotion's sun/sky don't export as lights), 11 cameras, no PlayerStart, 4.3 km ground + background
    mountains (oversized, outside the playable 239 × 284 m).
  - Survey fix: textures right after an import come from the instances' texture parameters (the asset registry
    doesn't know the new assets yet: 0 textures found before the fix).
  - **Step 4 optimize (`webship\prep.py` + `zones.py`, headless `Tools\editor\tm_prep.py`), decided with the
    user:** zone strategy for landscapes: play zone = box around the cameras + 30 m (Desert: 77 x 82 m, 11 cameras;
    adjustable in `intake.json` "zones"), mid zone to 400 m, far beyond. Far: web only (component detail mode High;
    Quest device profile `r.DetailMode=1`), Quest horizon = panorama (lighting step, not done). Per mesh by nearest
    zone (or far if >= 75% of copies are far): far 30k / mid 60k triangles; LOD chains (100/50/25/12%); Quest
    min LOD 1 above 10k triangles and for all vegetation; mid/far no collision + small lightmaps; repeated meshes
    (>= 4 copies, play/mid) merged into `BP_WebShipInstances` actors (plain ISM, Static); vegetation (Datasmith
    HISM) no collision, cull 120-200 m web, **Quest cap 80 m via `foliage.MaxEndCullDistance=8000`** in the Android
    device profile (HISM only, which is why the instancer uses plain ISM).
  - **Engine facts found:** Quadric LOD0 reduction of an 8.4 M-triangle mesh ran > 21 min / 20 GB and was killed;
    **Nanite on + fallback** builds it in ~1 min (web and Quest draw the fallback; the fallback % applies to the
    *kept* Nanite data, keep = 10x fallback). `duplicate_actor` **crashes headless**; Blueprint creation via
    `SubobjectDataSubsystem` + `spawn_actor_from_class` + `add_instances` work. HISM `bEnableDensityScaling` isn't
    settable from Python. Draw calls must count mesh **sections** (Twinmotion rocks: 6 slots, 1 section): slot
    counting said 1,253, sections 301.
  - **Desert results (headless, ~2 min per run, reports `Desert\WebShip\reports\prep.md`):** placed LOD0 124 M → 7.2 M;
    around a player at the play-zone centre (360°, LOD by distance, culling): **web 2.30 M triangles / 84 draws
    (budget 2.5 M / 1,500: OK); Quest 1.41 M / 71 (budget 1 M / 400: triangles WARN)**. Quest triangles: bushes
    6,389 within 80 m x 55 (lowest LOD) = 351k, rocks/sandstone ~225k. One view sees ~1/3 of the 360° figure.
    Textures 348 Mpix (WARN): mostly Twinmotion master/weather textures → materials step.
  - **Step 5 materials (`webship\materials.py`, headless `Tools\editor\tm_materials.py` with
    `-AllowCommandletRendering`, no -nullrhi: compiling materials needs a renderer):** 5 masters generated in code
    in `/Game/WebShip/Materials` (M_WS_Opaque / Masked / Foliage / Emissive / Decal) with **Twinmotion's parameter
    names** (ColorMap, NormalMap, RoughnessMap, MetallicMap, AmbientOcclusionMap, OpacityMap, LuminanceFilterMap,
    TintColor, UVOffsetAndScale = (offset u, v, scale u, v), UVRotation radians, *Amount scalars); every Twinmotion
    instance re-parented in place (effective values read, `clear_all_material_instance_parameters` drops weather /
    season textures, values set back; car paint and tire params renamed). Desert: 75 instances converted, 0 compile
    errors, **textures 130 → 91, 348 → 256 Mpix after the 2048 cap** (web OK, Quest 2% over). Backup of the TM
    content before: `Desert\Saved\WebShipBackup\TM_before_materials`.
    Facts: Twinmotion normal maps are TC_Default **linear** (not TC_Normalmap): sampled as linear color, unpacked
    x2-1; roughness/AO/opacity linear, color sRGB. Python can't create `MaterialExpressionCustomRotator` (Custom
    HLSL used); `unreal.CustomInput()` takes no constructor args. `blueprint_get_size_x` returns the resident mip
    when rendering is on: texture sizes come from the registry tag "Dimensions". **Desert has 203 decals** (41 decal
    materials): mobile forward (Quest) likely doesn't draw deferred decals; to check in the Quest build.
    **Visual check by the user (2026-11-12 evening): first version broken, fixed, now OK.**
    Bugs found on screen: (1) every master failed to compile on PCD3D_SM5 ("Sampler type is Linear Color, should
    be Linear Grayscale" for the default texture `BaseFlattenGrayscaleMap`), so all materials used the default
    material; my "0 compile errors" was wrong because UE logs "Failed to compile Material" as a **Warning**. Fix:
    WebShip placeholder textures generated as PNGs and imported (`T_WS_White` sRGB, `T_WS_WhiteLinear`,
    `T_WS_FlatNormal` 128,128,255), masters rebuilt **in place** (`delete_all_material_expressions`, keeps the
    instances' parent), and `build_masters` now fails if the log gets "Failed to compile Material" for
    /WebShip/Materials. (2) decals invisible: Twinmotion decals take opacity from the color map alpha unless
    `UseOpacityMap` (12 of 41); the effective OpacityMap of the others is the master default `T_Generic_H` (a
    height map). Decal opacity = lerp(ColorMap.A, OpacityMap.R, UseOpacityMap) x Opacity; UseOpacityMap carried
    over. Re-conversion from the backup (Content/TM restored; broken copy kept in
    `Saved\WebShipBackup\TM_after_materials_broken`): 0 compile failures in the whole log.
  - **Step 6 lighting (`webship\lighting.py`, headless `Tools\editor\tm_lighting.py`, safe to re-run):** post-process
    (GI None, SSR, Manual exposure), sun/sky created when the map has no light (Twinmotion exports none): WS_Sun,
    engine `BP_Sky_Sphere`, WS_SkyLight. **Decided with the user: exteriors are lit dynamically, no bake**
    (`"exterior_mode": "dynamic"`): sun + sky light Movable, sun shadows 150 m / 3 cascades (Quest device profile:
    `r.Shadow.DistanceScale=0.27` → ~40 m, `r.Shadow.CSM.MaxCascades=2`, `r.Shadow.MaxCSMResolution=1024`),
    instanced vegetation casts no shadows, no importance volume, map `_BuiltData` deleted,
    `r.AllowStaticLighting=False` in the project (smaller shaders). Interiors keep the baked path (importance volume
    over the play zone, Lightmass presets, lightmap x2 on big play-zone meshes, Vol3 light mobility rules).
    User: **lighting looks OK** in the editor (first open recompiles shaders).
    Facts: a headless Production bake of Desert took 36 min (Lightmass 32) and made **809 MB** of `_BuiltData`
    (8192² atlases) because Datasmith's vegetation HISM got per-instance lightmaps → `lightmap_type =
    FORCE_VOLUMETRIC` for instanced vegetation in the baked path. Bake headless: `-run=resavepackages
    -buildlighting -quality=Production -map=<Map> -allowcommandletrendering`. **SceneCapture screenshots in a
    commandlet come out black** (no engine tick): visual checks and the Quest panorama capture need the editor.
  - **Quest horizon (`webship\horizon.py`, in the OPEN editor: `py ".../Tools/editor/tm_horizon.py"`):**
    SceneCaptureCube at the play-zone centre showing only far actors + sky sphere + meshes bigger than the mid zone
    (21 on Desert) → `/Game/WebShip/T_WS_Horizon` (cube 1024 LDR, **4.8 MB**; a first 2048 HDR one was 75 MB) on
    `WS_HorizonQuest` (engine sphere, radius 600 m, M_WS_Horizon unlit masked two-sided, opacity =
    ShadingPathSwitch Mobile 1 / Default 0: drawn on Quest only). `show_only_actors` "cannot be edited on templates"
    from Python in the editor: `show_only_actor_components(actor)` instead. A capture needs engine ticks
    (slate post-tick callback, ~30 frames).
  - **User decision (2026-11-12 night): no horizon sphere, no bake zone for exteriors.** Removed from Desert
    (WS_HorizonQuest + T_WS_Horizon / RT_WS_Horizon / M_WS_Horizon); `horizon.py` stays as an optional tool, not
    in the default flow. Dynamic-lit exteriors have no importance volume (lighting.py already removes it).
    Then: **far mountains visible on Quest too, at "LOD 4–5"** (user): `prep` `far_on_quest` (far components detail
    mode Low; far meshes with LOD chains use their last LOD on Quest) and `far_max_tris` 30k → **10k** (a Nanite
    mesh has one fallback for every non-Nanite platform, so web and Quest share it). Desert: mountain 10,149
    triangles; around the player web 2.03 M (OK), Quest 1.53 M over 360° (mountains 142k, bushes 351k).
  - **Walkable collision (found by the user in the web build: "spawned under the floor"):** Datasmith meshes have
    **no simple collision** (40/40 play-zone meshes on Desert), and a character only collides with simple
    collision; traces (complex) still hit, which hid it. `prep.walkable_collision`: play-zone meshes >= 1 m →
    complex-as-simple (`DataprepOperationsLibrary.set_collision_complexity`), smaller → NoCollision profile. Also
    `Editor.AsyncStaticMeshCompilation 0` in `prep._mesh_lib` (a mesh rebuilt after a collision change reports 0
    LODs while compiling async; no Python API to wait). Desert: 20 meshes complex-as-simple.
  - **Web walk mode + desktop tier** (same night): new projects had the engine default free camera and the mobile
    renderer only. `config.apply_web_profile` now also sets `WasmTargetSettings` (bTargetDesktopTier, DPR 2, page
    title) and copies the first-person template (`/Game/FirstPerson`, `/Game/Characters`, `/Game/Input`) with
    `GlobalDefaultGameMode = BP_FirstPersonGameMode` (Quest overrides it in Config/Android). Desert web: desktop
    shaders now present, 283.7 MB download (the arms of the template show; a lighter walker later).
  - **Web check by the user (end of 2026-11-12):** walking OK (first-person, collision), mountains OK, but a
    "NAVMESH NEEDS TO BE REBUILT" message (Development). Headless nav build refused ("navigation build is locked",
    `-run=resavepackages -buildnavigationdata`). Fix: **`Templates\Wasm\WasmEngine.ini` sets
    `[/Script/NavigationSystem.NavigationSystemV1] bAutoCreateNavigationData=False`** (the web walk needs no
    navigation; Quest builds its NavMesh at load), applied to Desert. **The web rebuild with it finished OK**
    (281.2 MB, all checks pass; `Desert\Saved\WebShip\Web-Development`): next session, serve it
    (`serve.py --root Wasm --port 8952 --game-run` from that folder, or `webship.ps1 -Target Web -ServeOnly`) and
    confirm the message is gone. Latest sizes: web 281 MB download, Quest Development APK 395 MB.
  - **Start + VR (`webship\start.py` + `Tools\editor\tm_start.py`, `tm_vr.py`):** WS_PlayerStart (tag VR) on the floor
    below the camera named in intake.json "start_camera" (user: **Desert_A_01**, 0.85 m above the floor; default =
    nearest the play-zone centre), GameDefaultMap/EditorStartupMap = the map; VR game mode + variant set in
    **`/Game/WebShip/VR`** (vr.vr_dir; Vol3 keeps /Game/WebShip), NavMesh bounds = the play zone box when intake
    zones exist. **Web never-cook now lists `/Game/WebShip/VR` only**: `/Game/WebShip` also holds web content
    (masters, placeholders, instancer, horizon) and would have been stripped from the web build.
  - The editor again added `OpenXREyeTracker` (all platforms) to Desert's .uproject when the VR template content was
    used: `project.py restrict-xr` limited it (doctor OK).
  - **First Desert builds (Development, 2026-11-12 ~22:05):** web OK in 4 min (stage check, no never-cook, no XR
    code) but **390 MB download**; Quest OK in 5 min, APK **437 MB** (Development). Two causes found:
    (1) **no web texture caps**: new projects lacked Config/Wasm → `config.apply_web_profile` (templates
    `Templates\Wasm\WasmDeviceProfiles.ini` + `WasmEngine.ini`, same as Vol3: caps 2048, desktop tier Epic, CSM,
    no fog reprojection/motion blur), called by `tm_intake.py`, applied to Desert;
    (2) **102 MB (web) / 38 MB (APK) of Twinmotion masters** (car-paint flakes, snow, puddles) cooked although
    every instance is re-parented: converted instances keep a **soft** reference to their old Twinmotion master
    (not in the Datasmith import data or user data: clearing them didn't remove it) and hard references to 7
    1x1 generic Twinmotion textures. Fix: `materials.detach_twinmotion` (end of the Materials step; standalone
    `Tools\editor\tm_detach.py`) copies those textures to `/Game/WebShip/TwinmotionGeneric` and repoints the
    instances (Desert: 7 textures, 68 instances), and **`/Game/Twinmotion` is never-cooked** (web + Android lists).
    **Rebuilt (Development): web 390 → 254.6 MB download (content 210.8, code 39.3, shaders 4.3; Vol3 is 298);
    Quest APK 437 → 394 MB** (Development; Shipping saves ~45 MB of native code). No Twinmotion content in either
    build; all checks OK. Left: ~7–10 MB of `Engine/Content/EditorMaterials/AssetViewer` cooked (find the
    referencer), Quest content still 196 MB of `/Game/TM/Desert` (2048 caps; mountain Nanite data trimmed).
    Not looked at in a browser / headset yet.
  - **Consequences for the next steps:** (4) decimate/replace the background mountains (one mesh = 117 M tris) and
    give far scenery low LODs; (5) **replace the Twinmotion masters** by WebShip masters (they drag weather/car-paint
    4K textures and features); (6) lighting must **create** the sun + sky light (+ HDRI sky); (7) PlayerStart from
    one of the 11 cameras. .tm files here: `D:\Scenes\MyScene.tm`, `D:\Scenes\test001.tm`
  (305 MB), Twinmotion's `DefaultScene.tm`.
  - `webship\newproject.py` + `Templates\Project\` (C++ module, uproject with WebShip + DatasmithImporter +
    DataprepEditor + VariantManager **editor-only**, DefaultEngine baked-lighting/no-Nanite settings). Made
    **`E:\UE5Projects\TMSpike`**: editor target compiled in ~1 min.
  - Python API probe in TMSpike (headless): available: `DatasmithSceneElement` (construct/import/get_options/
    meshes/materials/textures/lights/cameras), `DatasmithImportOptions` (defaults: scene_handling CURRENT_LEVEL,
    lightmap UVs generated, 64–512), `DatasmithStaticMeshLibrary`, **`DataprepOperationsLibrary` (yes, despite the
    Private header)**, `EditorDataprepAssetLibrary`, `MaterialEditingLibrary`, `StaticMeshEditorSubsystem`
    (set_lods, lod reduction settings, merge/join_static_mesh_actors), `StaticMesh.set_minimum_lod_for_platform(s)`,
    `UVGenerationFlattenMapping`, `LevelEditorSubsystem.build_light_maps`. Missing: `DatasmithContentBlueprintLibrary`
    (use the scene element's metadata functions instead).
  - Written, waiting for the export to test: `webship\intake.py` (`import_datasmith`: new map /Game/Maps/<name>,
    assets /Game/TM/<name>, lightmap UVs 64–1024, writes `<Project>\WebShip\intake.json` + `reports\import.md`) and
    `Tools\editor\tm_import.py` (headless, env `WEBSHIP_UDATASMITH`).
  - `webship\survey.py` (step 3) tested read-only on Vol3 Interior: 1,095,205 tris (matches), 282 draw calls,
    67 textures = 501 Mpix authored / **208 Mpix after the 2048 cap** (→ 77 MB ASTC in the APK), lights by mobility,
    sky sphere flagged as backdrop. Budgets calibrated on Vol3 (Quest 1 M tris / 400 draws / 250 Mpix; web 2.5 M /
    1500 / 300). Fixes found: `MaterialEditingLibrary.get_used_textures` takes base materials only and returns
    nothing headless → textures come from **asset-registry dependencies** instead.

## M7: AutoPrep (approved 2026-11-12 night, scope steps 1-3 first; plan in [PLAN_AUTOPREP.md](PLAN_AUTOPREP.md))

- **Done (steps 1-3):** scene profiles `Templates\Profiles\{interior,exterior,large_site,product}.json` (budgets,
  lighting mode, zone sizes, levers + limits); `webship\check.py` (pre-import check of the `.udatasmith`, plain
  Python, 0.6 s on Desert; triangles estimated from `.udsmesh` sizes: tris ~ 0.00118 x bytes^1.196, within 40% on
  Desert's meshes); `classify.py` (scene type + confidence + reasons; post-import signal = share of cameras with a
  ceiling within 8 m, `survey.camera_ceilings`); `estimate.py` (around-the-player measure on a recorded
  `survey.scene_model`, the ONE implementation: `survey.around_player` calls it; `apply_rules` = prep's rules on a
  copy); `planner.py` (greedy: cheapest visual cost = lever rank + steps already taken, so levers take turns;
  tolerance 5%; user `"prep"` values pinned; advice when over budget at every limit); `prep.settings()` = DEFAULTS
  -> profile -> plan -> user; new prep keys `quest_veg_cull_m`, `quest_texture_cap`, `web_texture_cap`,
  `quest_min_lod` applied through `config.apply_plan_device_settings` (rewrites the Android/Wasm device profiles
  from the templates); `lighting.setup` takes its mode from the profile and adds a sun + sky whenever the map has
  neither (Twinmotion exports lamps, never its sun). `tm-step.ps1 -Step plan` (`Tools\editor\tm_plan.py`, writes
  `WebShip\scene_model.json`, intake `classification` / `profile` / `plan`, `reports\check.md` + `plan.md`).
  `tm_intake.py` runs the check after the export (stops on fail). Tests without Unreal: `Tests\test_m7_planner.py`
  (fixture `Tests\fixtures\desert_scene_model.json`), `Tests\test_m7_check.py`: all pass.
- **Desert, measured:** type exterior (68% with ceilings 0/11). Plan applied: Quest vegetation 80 -> 50 m, heavy
  meshes from LOD2 on Quest (LOD1 from 5k triangles); Quest 1.53 M -> 1.04 M, web 2.02 M, textures 2048 kept (2%
  over = within tolerance). Predictions vs measured: within 0.5% (twice). **Mistake on the way:** the first plan
  (written before the tolerance / turn-taking fixes) was applied once (Quest textures 1024, vegetation 40 m,
  mountain 2.5k); the corrected plan was applied right after (config rewritten from the templates, mountain back to
  9.6k). Quest min LOD is only ever raised by prep, so the six small meshes it moved to LOD1 stay so. Backup before
  this: `Desert\Saved\WebShipBackup\before_plan` (Content without Twinmotion, Config, intake.json).
- Re-running Plan on an optimized scene plans from what's there (applied LODs aren't lowered), so the second plan's
  settings can read lower than what was applied; harmless.
- **SketchUp (.skp) intake:** `tm_intake.py <file.skp>` starts Twinmotion empty, `.skp` path on the clipboard,
  watches `%LOCALAPPDATA%\Twinmotion\Saved\Logs\Twinmotion.log` for the model's name, then switches the clipboard
  to the export folder. UE 5.9 has no SketchUp importer (Datasmith: CAD, C4D, FBX only); Twinmotion reads `.skp`
  with its own SketchUp SDK: 2025.2 = SDK 23.1, **2026.2 = SDK 25.0** (installed 2026-11-12, now the `.tm`
  association). `SUITE+1.skp` is SketchUp 2026 (26.0.429, 197 MB): not tested yet (SketchUp files are said to open
  across versions since 2021). Project name: `SUITE_1`.

- **SUITE_1 (first interior, SketchUp 2026 via Twinmotion 2026.2, 2026-11-13 ~00:00):** Twinmotion 2026.2 (SDK
  25.0) imported the SketchUp 2026 file fine. Export 1.97 GB (2,583 files). Check: no cameras, 10 glass materials,
  first guess "product" (fixed: product needs <= 150 meshes; a room-sized scene with many meshes counts as interior).
  Import 59 s: 8.3 x 9.9 x 2.8 m, 1,508 meshes, 2,672 copies, 4.9 M triangles, 4,268 draw calls, no lights, plus
  Twinmotion's 4 km `Starting_Ground`. User: **interior, it has ceilings**; **merging per area OK**.
  - **Line traces hit nothing right after a Datasmith import** in a commandlet (no simple collision; complex traces
    miss too): `survey.camera_ceilings` now tests mesh BOUNDS (a >= 1.5 m wide mesh starting 0.5-8 m above the point).
    Without cameras it samples a 3 x 3 grid at floor + 1.6 m. `zones.propose` without cameras: the scene bounds
    (+ `floor_z`); `start.place_start` without cameras: scene centre at eye height, or intake `"start_point"`.
  - New levers (interior profile): `merge_cell_m` (0/2/3/4/6 m; `prep.merge_cells`: StaticMeshEditorSubsystem
    .merge_static_mesh_actors per cell, objects <= `merge_max_m` 2.5 m, `WS_Merged_*`, works headless) and
    `play_max_tris` (0/100k/50k/25k/12k; `prep.reduce_dense`, before merging); `quest_min_lod` up to 3 (12%).
  - **Merged meshes are only built when saved**: in the same session they report 0 triangles, so the LOD pass skipped
    them (first run: 10 cells, 2.5 M triangles without LODs, Quest = web 3.0 M). Fix: `merge_cells` builds the LOD
    chain right away (set_lods builds the mesh) and checks the triangles.
  - **Re-planning after optimize overwrote the applied plan** (the measuring run found "nothing to do" and saved
    that). Fix: optimize marks the plan `"applied"`; the plan step then only verifies (`reports\verify.md`, predicted
    vs measured) unless `WEBSHIP_REPLAN=1`. The SUITE_1 plan was restored by hand (note in intake.json).
  - **Result (plan: merge 4 m cells, cap 12k triangles per object, Quest LOD3 above 10k):** web 1.29 M triangles /
    295 draws, Quest 858 k / 295 (budgets 2.5 M / 1,500 and 1 M / 400). Prediction: Quest triangles +2%, but web
    triangles and draws were predicted 2.90 M / 641: **the merge estimate is pessimistic by ~55%** (merged meshes
    share sections across cells and drop LODs sooner than the auto screen sizes assumed): calibrate it from
    `SUITE_1\WebShip\scene_model.json`. Backup before optimize: `SUITE_1\Saved\WebShipBackup\before_optimize`.
    **(Superseded by the next item: that merge had lost every material.)**

- **The merge result above was WRONG (found when the user said "stop and check first", 2026-11-13):** UE 5.9's
  `MergeStaticMeshActors` dropped every material (each merged mesh: 1 slot = WorldGridMaterial; sources fine: real
  materials in their own mesh slots, no overrides). Tried 5 settings variants (equivalent materials on/off,
  defaults, specific LOD 0, all LODs) and both `-run=pythonscript` and `-ExecutePythonScript`: always lost. The
  "295 draw calls" were that bug. SUITE_1 was restored from `before_optimize` (robocopy /MIR /XD Twinmotion).
  **WebShip now merges with Geometry Script** (`prep._merge_geometry_script`: copy_mesh_from_static_mesh RENDER_DATA
  LOD0 -> remap material IDs onto the cell's list -> append in world space -> create_new_static_mesh_asset_from_mesh
  -> slots set from that list (a NEW StaticMaterial list: Python can't edit array elements in place) -> lightmap UVs
  regenerated into channel 1 -> fails if a slot is missing/WorldGrid). Needs the **GeometryScripting** plugin
  (editor-only; added to the project template and SUITE_1). Test: 40 objects / 23 materials -> 23 slots, same set,
  triangles exact. Other headless facts: `spawn_actor_from_object` returns None in a commandlet (spawn
  StaticMeshActor + set_static_mesh); complex-as-simple collision on an 800k-triangle merged mesh made a background
  worker crash while saving (merged cells = small props: no collision now; the map wasn't saved, orphan merged
  assets are replaced on the next run).
- **SUITE_1 now (Geometry Script merge, 4 m cells, Quest LOD3):** 10 merged meshes with 3-95 materials each (one
  section per material). Measured: web 1.10 M triangles / 622 draws, Quest 856 k / 622 (budgets 2.5 M / 1,500 and
  1 M / 400): **Quest draw calls 55% over**. Predicted vs measured: draws 641 vs 622 (-3%), Quest triangles +2%,
  web triangles -62% (the estimator picks LOD0 for merged cells too often). Next levers for Quest draws: material
  de-duplication (SketchUp repeats identical materials), bigger cells; or accept after a headset measurement.
- **SUITE_1 materials / lighting / start done (2026-11-13):** materials PASS (9 min, no compile failure), lighting
  PASS (profile interior → baked; WS_PostProcess, WS_Sun, sky sphere, WS_SkyLight added; no bake yet), start PASS
  (no cameras → WS_PlayerStart at the play-zone centre, floor {475, -548, 0}). `start._floor_from_bounds`: traces miss
  in the commandlet, so the floor = the **largest** flat mesh (>= 1 m wide, < 40 cm thick) under the point (the
  highest one was the bed at 60 cm). `tm_plan` now also writes `WebShip\scene_model_before.json` while the plan isn't
  applied (offline re-plans). New levers written, **not run yet**: `dedupe_materials` (`webship\matdedupe.py`: 54 exact
  duplicates of 329 materials on SUITE_1) and `instance_min` [4, 8, 16]. Using them on SUITE_1 means restoring
  `before_optimize` and redoing optimize → materials → lighting → start (~20 min).
  **Next: the user's visual check in the editor** (merged areas keep their materials, 12k-capped objects, 10 glass
  materials now opaque, start point), then bake (~30+ min), vr, builds.
- **User's Map Check on that version (2026-11-13): merged meshes' lightmap UVs overlapped 63-99%** (my fault:
  `set_generate_lightmap_uv` regenerated them from UV0 = SketchUp's tiled texture UVs), and the instancers'
  "total lightmap size is large". Fixes in `prep.py`: the merge keeps each part's channel-1 lightmap UVs and
  **repacks** them (`GeometryScript_UVs.repack_mesh_u_vs`, 1024; generation off); `uv_overlap()` measures it on the
  DynamicMesh (fails > 10%; the in-merge check was added after the SUITE_1 run, not exercised yet); instanced
  actors get a lightmap res so instances x res^2 <= 1024^2. **matdedupe bug:** `str(struct)` embeds the memory
  address, so all 328 materials looked different; signature now reads override fields + static switches,
  textures by source file → 56 duplicates. Python names: `get_all_triangle_i_ds` (returns a tuple, no `list`
  property), no `get_triangle_count`: use the source triangle count.
- **SUITE_1 redone from `before_optimize` (2026-11-13 04:20-04:45):** plan (dedupe 1, merge 4 m, instance_min 16,
  play_max_tris 12k, Quest LOD3 from 5k) predicted Quest 690 k / 474 draws; **measured Quest 662 k / 445 draws**
  (-6%; budget 400: 11% over, accepted until a headset measurement), 56 duplicate materials → 21 originals.
  Materials, lighting (interior, baked), start: PASS. Merged lightmap UV overlap measured **0-3.2%** (was 63-99%).
  Next: user's visual check in the editor, then bake, vr, builds.
- **SUITE_1 bake (user: "run it", no editor check), 2026-11-13 05:10:** 18 min (Lightmass 14), 0 errors, no UV
  overlap warning left; `SUITE_1_BuiltData` **219 MB on disk** (Vol3 Interior: 169 MB on disk, ~18 MB cooked in the
  APK). 4 instancers still "total lightmap size is large": the engine warns when instances > (P/res) x (P/2/res),
  P = World Settings PackedLightAndShadowMapTextureSize (1024) → `prep.instance_repeated` cap fixed to that formula
  (applies on the next optimize; not re-baked). **`tm-step.ps1 bake` reported failure on a good bake**: the fail
  test was `"$tag FAIL"` with an alternation tag (matched any "Lightmass on" line) → `$fail` per step
  ("Failure - |error code"). VR step PASS (no variants, no grabbables).
- **First SUITE_1 web cook FAILED: 20 glass materials still on Twinmotion's `M_StdTranslucentNEW`** (no `M_TM` prefix,
  so `materials.convert` neither converted nor listed them; /Game/Twinmotion is never-cooked → "Content is missing
  from cook"). The earlier claim "glass converted to opaque" was wrong. Fix: master **`M_WS_Glass`** (translucent,
  TLM_SURFACE, opacity = OpacityAmount x optional OpacityMap/InvertOpacity; Twinmotion glass = Metallic 1,
  Roughness 0, TintColor, OpacityAmount 0.03-0.88), FAMILY maps it, and **convert now fails if any material still
  has a root under /Game/Twinmotion**. SUITE_1: 21 converted, compile OK. Glass was baked with the Twinmotion
  translucent master (same blend mode): no re-bake.
- **First SUITE_1 builds (Development, 2026-11-13 ~06:45), all checks OK:** web **449.2 MB download** (content 379.7:
  /Game/TM/SUITE_1 252 MB, Maps 75 MB = lightmaps; code 39.3; shaders 29.9); Quest APK **362 MB** (content 232:
  TM 131, Maps 30; native 113.5; Shipping would save ~45 MB). Web is 1.5x Vol3 (298): next levers web texture cap
  1024 and lightmap resolution (merged cells 1024). Also seen again: ~7-10 MB `EditorMaterials/AssetViewer` cooked.
  Served at http://localhost:8952/ for the user's walk.
- **User's web walk: "impossible to move, I start outside the house" (2026-11-13).** Cause: with no cameras the
  start was the middle of the scene box (475, -548), which is ON a 4 m bench/low partition (Component_173/176,
  BlockAll, complex-as-simple); the character spawned overlapping it and was pushed out. Physics traces return
  nothing in a commandlet (confirmed again after a plain map load), so **`start.clear_spot`** rasterizes every placed
  mesh's LOD0 triangles (Geometry Script `copy_mesh_from_static_mesh` + `GeometryScript_List.convert_*_to_array`,
  ~1 s per 400k triangles) into a 10 cm grid: body band 15-190 cm above the floor, floor band +/-10 cm, ceiling band
  1.9-6 m (cells need a ceiling when most of the floor has one = indoors); picks the most open free cell (clearance
  capped 1.2 m, then nearest the middle; fails under 45 cm) and faces the longest free view. SUITE_1: (575, -657),
  81 cm clear, 34.5 m2 free, 40 s. Checked with a headless `-game -nullrhi` run +
  `-ExecCmds="getall CapsuleComponent RelativeLocation, ..."`: BP_FirstPersonCharacter spawns at the start, Walking.
  Note: merged cells (`WS_Merged_*`) have no collision, so the visitor walks through furniture inside them.
- **SUITE_1 Lit view completely dark after the bake (user, 2026-11-13).** The bake itself was fine (219 MB
  BuiltData): the interior has **no lamps** (Twinmotion exported none), only WS_Sun 3.14 lux + sky light through the
  windows, with manual exposure +0 (tuned for Desert's outdoor daylight). **The user added 2 lights in the editor and
  it works** (which lights / whether re-baked: ask). Pipeline TODO: when an interior has no exported lamps, the
  lighting step must do something (add fill lights or raise the interior exposure) and say so in the report.
  `Tools\editor\ws_exposure.py [bias]` (open editor): prints lights + post-process, optionally sets the bias (undoable).
- **HDRI daylight (user asked "better lighting with a HDRI", 2026-11-13):** `webship\hdri.py` + runner
  `Tools\editor\ws_hdri.py [exposure] [bake]` (open editor, report `WebShip\reports\hdri.md`). HDRI = Poly Haven CC0
  `Templates\HDRI\kloofendal_48d_partly_cloudy_puresky_2k.hdr` (5.4 MB) + `.json` from `Tools\hdri_sun.py` (sun
  48° up; **UE long-lat mapping: u = (1 + atan2(X, -Y)/pi)/2, v = acos(Z)/pi**, TextureCompressorModule.cpp ~2173 +
  axis swap ~2200 → WS_Sun pitch -47.9 yaw 124.2). Imports as TextureCube (TC_HDR_COMPRESSED); dome WS_HDRISky
  (engine sphere x2000, Movable, unlit M_WS_HDRISky sampling -CameraVectorWS), engine sky sphere removed, sky light
  = specified cubemap, Lightmass Portals from **holes in the building box's outer walls** (`wall_openings`; the
  glass-object search found showers/partitions instead): SUITE_1 = 1.44 m2 glazed (x-) + 5.57 m2 unglazed (y-).
  Portal box = +/-1 x component scale (PortalComponent.cpp:20-26). Tested: TMSpike headless (assets, dome, sun, sky,
  exposure; no compile failure), SUITE_1 openings read-only (18 s). **The editor's MCP has no Python tool** (SUITE_1
  lacks the EditorToolset plugin; this chat's MCP client also failed at start): editor work goes through `py`.
  **Outcome:** the user ran it, deleted the portals, ran 2 Preview bakes (2:43 / 2:32 min, `ws_preview_bake.py`),
  then judged **"the lighting is not ok"**: all lights removed (`ws_remove_lights.py`); **the user lights SUITE_1
  by hand**. Don't re-run the lighting / HDRI steps on SUITE_1 (they would add WS_Sun / WS_SkyLight again). The HDRI
  approach is unvalidated: don't put it in the default flow without the user's go.
- **Edit map + ship map (user, 2026-11-13: "the merge strategy messed up the model" = impossible to edit; chose
  "separate ship map").** `prep.optimize(world, stage)`: **"edit"** = mesh-asset settings (LODs, triangle caps,
  Quest min LOD, collision), per-component zone settings, material dedupe; no instancing/merging. **"ship"** =
  everything, run by **`webship\ship.py`** (`tm-step -Step ship`, runner `tm_ship.py`) on `<map>_Ship`, a fresh
  duplicate of the edit map (old ship map + its BuiltData deleted first), report `ship.md`. Ship step sets
  GameDefaultMap = ship map, EditorStartupMap = edit map, intake `ship_map`; `start.place_start` keeps GameDefaultMap
  on the ship map; **`tm-step bake` bakes intake `ship_map` when present**. intake `"prep_stage": "edit"` turns the
  flow on (default "all" = old single-map flow, Desert). Re-run `ship` after every edit of the map.
  SUITE_1: Content restored from `before_optimize` (kept `/Game/WebShip`, Twinmotion), backup of the merged state in
  `Saved\WebShipBackup\before_unmerge` (Content, Config, intake). **User lighting carried over** by
  `Tools\editor\carry_actors.py` (whole-level T3D export via `AssetExportTask` + `LevelExporterT3D`, **UTF-16**, keep
  only the carried actors' `Begin Actor` blocks, import with `AssetImportTask` + `LevelFactory`; World Settings
  lightmass via struct `export_text/import_text`). Selection does NOT work in a commandlet (`EDIT COPY` copies
  nothing). Carried: DirectionalLight + SkyLight (**both Movable**: no baked bounce, told the user), SpotLight
  (Stationary), SkyAtmosphere, VolumetricCloud, ExponentialHeightFog, WS_PostProcess, WS_LightmassImportance,
  WS_ReflectionCapture, WS_HDRISky.
- **SUITE_1 state when paused (2026-11-13 ~09:35, user: "stop all", switch to the Vol3 headset test):**
  map `/Game/Maps/SUITE_1` = restored editable model + carried lighting (saved 09:21). A stray optimize run (the
  first chain: TaskStop killed its PowerShell but **not its UnrealEditor-Cmd child**, which ran on ~40 s) saved 665
  mesh assets in `TM/SUITE_1/suite_1/Geometries` (dedupe / caps / LODs = mesh-level, same as stage edit) and was
  killed while writing the first merged mesh (map not saved, no `Merged` folder; its `.tmp` removed). The second
  chain was stopped inside optimize before writing anything. **Not done:** optimize (edit) to completion,
  materials (still Twinmotion materials: a build would fail on never-cooked `/Game/Twinmotion`), start, vr, ship,
  bake. To resume: `foreach ($s in "optimize","materials","start","vr","ship") { tm-step.ps1 -Project
  E:\UE5Projects\SUITE_1 -Step $s }` (intake `prep_stage` = edit is set), then bake, then builds. The user may have
  edited / relit the map meanwhile: re-run from optimize regardless. `tm-step.ps1` now refuses to start while an
  UnrealEditor-Cmd on the same project is running.
  User-facing docs: `USER_GUIDE.md` 6.2 (edit map / ship map, Start/VR/Ship rows), 6.3 (lighting scripts, Movable
  lights don't bake), 7 (new problems).

## three.js app for web + Quest (plan approved 2026-11-13: [PLAN_THREE_APP.md](PLAN_THREE_APP.md))

Full reference of the built viewer (pipeline, controls, URL parameters, files, data contract, tests, open items):
[THREE_VIEWER.md](THREE_VIEWER.md). Phase status table at the top of PLAN_THREE_APP.md.

- **In the plugin, first in the UI (user, 2026-11-13).** The menu's first section is **three.js / WebXR**, with four
  entries: Export (+ preview), Preview in browser, Preview on Quest, Prepare web site folder. The panel's first card
  has the same four buttons and the last export's status.
  - Backend: `Tools\three\export-all.ps1` (steps collision, gltf, probes, lights, compress; `-Only`, `-Serve`,
    `-ServeOnly`, `-Quest`; writes `export.json` + `ExportReport.txt`) and `webship\three.py` (status, doctor rows,
    `make_site`).
  - The panel asset **rebuilt itself when `panel_build.NAMES` gained widgets** (until LayoutV2). Since LayoutV3
    (2026-12-11) it doesn't: a warning names the missing widgets and **Rebuild panel (reset design)** is the only
    rebuild.
  - **Lesson:** a commandlet's stdout misses the LogPython lines. Pass `-abslog=<file>` and read the
    `WEBSHIP_* PASS` lines there. The first collision run "failed" on that although it had passed.
  - Tested: `test_m5_panel.py` PASS (44 widgets, three.js first in the menu and the page).
  - **Vol3 re-exported after its full bake (19:02-19:11; the editor was closed):**
    - collision 156 s;
    - gltf 117 s, 141.4 MB, 117/117 lightmapped, 0 exporter errors;
    - probes 5 box + 1 planar;
    - lights 16, all Static, so nothing live is added;
    - compress 134.9 → 62.1 MB.
  - `-ServeOnly -Quest` serves the export and sets `adb reverse tcp:8960` over Wi-Fi adb.
  - `make_site` checks: copies viewer + 6 scene files (66.6 MB), keeps `.git` on a re-run, refuses a foreign folder.
  - **Not tested:** the menu and panel clicks in a real editor; the Quest Browser side. The user did click
    **Preview in browser** in the panel: it worked.
- **Grab / variants from the selection (user, 2026-11-13: "yes" to the proposed buttons).** `webship\variants_edit.py`
  + menu section **Grab and variants** (2nd; Edit VR setup moved there) + 2nd row of the three.js card
  (`BtnGrabAdd`, `BtnGrabRemove`, `BtnVariantAdd`, `BtnThreeEditVr`; LayoutV3 merged `BtnThreeEditVr` and the
  Quest card's `BtnEditVr` into one `BtnEditVr` in this row).
  - Make grabbable adds the mesh name (APK) and the sanitized label if three.js wouldn't match it.
  - Remove keeps wildcards that cover other objects and names them.
  - Variant group: target = the object's material that is also selected in the Content Browser, else its only one;
    warns about options not used in the map (three.js n/a).
  - Tests: `test_variants_edit.py` PASS (no Unreal); `test_m5_panel.py` PASS (48 widgets).
  - Read-only probe on Vol3: the floor picks M_Floor, the sofa has 4 materials (asks), the "not in map" check flags
    Fabric.
  - **Not tested:** the real selection calls (`get_selected_level_actors`, `get_selected_assets`) in the editor:
    commandlets can't select.

- Goal: one three.js app (desktop WebGPU top quality + Quest WebXR) with the APK's features (start, teleport/turn,
  hands, grab, variant menu).
- **User chose option B (2026-11-13): no IWSDK**, plain three.js 0.186.1 (CDN import map, no npm install), our own
  port of WebShipXR. `Tools\three\app\` (IWSDK draft) deleted. Built in the viewer itself:
  - `viewer\xr.js` (`createXR`): rig = floor under the visitor (local-floor), camera inside; controllers (right
    stick forward = teleport arc, release = teleport; stick L/R = snap 45°; grip = grab within 10 cm; trigger =
    menu button; left X = menu) and hands (pinch 1.5 / 3.0 cm; grab within 5 cm of bounds; pinch on a button;
    right pinch = aim along shoulder→knuckle, release = teleport; left pinch = menu). Arc hits go through
    `physics.teleportTarget` (walkable + room to stand). Hand/controller models from three's XR factories (CDN).
  - `viewer\grab.js` (`createGrab`): variants.json `grabbable` wildcards on glTF node names (= UE actor labels; a
    trailing copy number is ignored). Pick = re-parent to a holder + drop the lightmap (probe light only, like UE
    turning it Movable). Drop = ballistic fall with the hand velocity, stopped by the "solid" collision. T resets.
  - `viewer\variants.js` (`createVariants`): variants.json groups; glTF material by name (MI baked per mesh =
    `<MI>_<Mesh>`, prefix match); swaps keep each slot's lightmap; 3D canvas-button panel (desktop V + click, XR).
  - main.js: `WebGLRenderer({ multiviewStereo: true })`, VRButton (hand-tracking optional feature), `?foveation=`,
    `?xrscale=`; desktop F = pick up / drop, V = menu, T = reset. serve.py serves `WebShip\variants.json` as
    `/scene/variants.json`.
  - **Headless check (desktop, Vol3):** 41 grabbables (= the APK's 41); variants Floor 1 slot 3/3, Walls 3 slots
    4/4, Sofa 1 slot **3/4** (`M_Fabric` isn't in scene.glb: not used in the map → greyed "n/a"; needs a
    material-library export); all swaps keep the lightmap; SM_Vase_4 lifted 0.5 m and dropped lands in 19 frames,
    3.4 cm above its start (collision tolerance). **XR not tested** (no emulator without npm; needs the headset).
  - Quest test: `adb reverse tcp:8960 tcp:8960`, Quest Browser `http://localhost:8960/`, Enter VR; VrApi in logcat.
  - **Vol3 scene.glb / lights.json predate the 16:32 full bake** (sun now Static): re-export (ws_gltf + compress +
    ws_lights) with the Vol3 editor closed.
- **Publishing (user, 2026-11-13):** GitHub Pages with **another scene than Vol3** (Vol3 is a marketplace pack: raw
  glb assets can't be published). Nothing created on GitHub yet. Process documented in
  [PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md) (export runners, site folder outside WebShip = separate public
  repo, `.nojekyll`, no LFS, 100 MB file limit, `gh repo create` + `gh api .../pages`); pointer in USER_GUIDE 6.7.
  gh on this PC is logged in as `urbandronedesign` (repo, workflow scopes). WebShip itself is still not a git repo.
- (Superseded) IWSDK route:
- Research facts: IWSDK latest npm = **1.1.0-rc.2** (`latest` tag, 2026-10-23; stable 1.0.1 uses super-three
  0.181, rc.2 uses **super-three 0.185.0**, Meta's three fork). IWSDK creates a **WebGLRenderer with
  `multiviewStereo: true`, antialias** (`init/world-initializer.js:248`): our WebGL `lightmap.js` path fits; no
  renderer option in WorldOptions (set toneMapping / foveation on `world.renderer` after create). Locomotion
  walkable = `LocomotionEnvironment {type:'static'}` on an entity; grab = `OneHandGrabbable`/`TwoHandsGrabbable`
  (+ `grabbing.useHandPinchForGrab`); physics = Havok. `@iwsdk/create` ships Claude skills (iwsdk-dev, -grab,
  -physics, -ui, -ray, -debug, -pwa-packaging, -native-xr-test...) **and a `.claude/settings.json` that auto-allows
  its MCP servers** (iwsdk-runtime, iwsdk-reference, metavr).
- **(Superseded: the app folder was deleted with option B.) P0 state:** `Tools\three\app\` written by hand (package.json, vite.config.ts serving `/scene/` from
  `$WEBSHIP_PROJECT\WebShip\three`, index.html, tsconfig, `src\main.ts`: IWSDK world, walkable collision as
  locomotion environment, scene_c.glb via the viewer's `applyEpicLightmaps`, probes, start at the PlayerStart,
  `?emulate=1` IWER). **Not installed / not run:** `npm create @iwsdk` and `npm install` of the new packages were
  refused by the auto-mode permission check; waiting for the user's go (`cd Tools\three\app; npm install`).

## WebShipEditorStyle: what it exposes (Phase 3 UI-0)

`UWebShipEditorStyle` (Source/WebShipEditor, `unreal.WebShipEditorStyle` in Python, a Blueprint function library in
Widget Blueprints) hands the editor's own Slate style (FAppStyle, the Starship theme) to WebShip's panels, so they match
the editor and follow the user's theme. Python wrapper with fallbacks: `webship/style.py`. API list: [UI.md](UI.md).

- **Colours** by `EStyleColor` enumerator name (`GetColor` / `GetSlateColor` / `GetColorHex`), read live from
  `USlateThemeManager`; `GetSlateColor` is an `EStyleColor` reference, so it keeps following the theme.
- **Brushes / fonts / widget styles** by their FAppStyle name; a missing name warns once (`LogWebShipStyle`) and returns a
  default. The scroll bar is registered as `Scrollbar` (names are case-insensitive).
- **`ApplyEditorStyle(root)`** styles a UMG tree by class and by widget-name suffix (`_Primary`, `_Small`, `_Card`, ...).
  UMG's `UComboBoxString` font and foreground are construction-time only, so the combo's text font is not touched.
- **`Notify`** is the editor's corner toast; the toast has no warning state, so Warning uses the warning icon.
- Module deps added: UMG, EditorStyle (private), Slate, SlateCore (public: the header exposes Slate structs).
- Same build trap as the lightmap library: compile with every UnrealEditor / UnrealEditor-Cmd closed (LNK1104, and a
  failed link leaves the module manifest missing so every project then fails to load the plugin).
- Not built or run when written (the editor was in use): the first build may need compile fixes.

## UI / UX audit (proposed 2026-11-13)

The user asked for a complete UI/UX audit with current best practice after the first iteration of the three.js menu
and the grab / variant buttons. Plan: [PLAN_UX_AUDIT.md](PLAN_UX_AUDIT.md) (surfaces S1–S11, four lenses, phases A–F,
~3 days). Nothing in the plugin changes during the audit.
- **Phase A done (2026-11-13, user: "yes go"):** [ux/PHASE_A.md](ux/PHASE_A.md).
  - Generated: `Tools/ux/inventory.py` → `Docs/ux/inventory.md` (283 strings); `Docs/ux/console_samples.md`;
    `Tools/ux/ux_shots.mjs` → `Docs/ux/shots/` (8 viewer states + VR menu geometry).
  - 12 observations queued for phase B (bug: `export-all -Only <typo>` says "No map").
  - **Editor screenshots e01–e08 done** (Claude drove the editor with mouse clicks + screen capture, user's
    go). 10 more observations (22 in total).
- **Phase B done (2026-11-13):** [ux/PHASE_B_FINDINGS.md](ux/PHASE_B_FINDINGS.md).
  - 37 findings: severity 3 ×8, 2 ×21, 1 ×8; none blocking.
  - Top: F34 (pinch kept on hand-tracking loss, `xr.js` ~182: frame skipped), F27 (first button within 3 cm
    pressed, not the nearest), F17 debug HUD for visitors, F01 panel rows don't wrap, F03 PowerShell stack traces.
  - 19 quick wins (S effort).
  - **Next: phase C** walkthroughs (headset + user), or fix quick wins first if the user prefers.
- **Quick wins fixed (2026-11-13):** the table in PHASE_B_FINDINGS.md "Quick wins fixed".
  - VR: F34 tracking loss, F27 nearest button + 12 mm, F35 hand hover, F28 haptics, F31 cross marker.
  - Viewer: visitor mode by default, `?debug=1` or the <code>`</code> key for developers.
  - Scripts: `trap` → one English error line.
  - Editor: wording, undo (`variants.json.bak`), stale export, headset label, wrap rows, tab title, guide contents
    list.
  - **Panel rebuilt (19:08, editor closed):** `test_m5_panel.py` PASS (49 names). Checked in the real editor:
    - tab "WebShip";
    - Build combo at normal size, starting on Development;
    - "Quest 3 over Wi-Fi (192.168.0.10)";
    - "Grab and variants in the APK … grabbable patterns".

    The rebuild in `build()` deletes the old asset, then keeps the old layout with a warning if the file survived
    (another editor holds it: sharing violation 32). A pre-check was tried and dropped: the process's own handle
    gave a false positive.
  - **Still to verify:** the XR changes on the headset.
- **Phase C started (2026-11-13 20:28):** [ux/PHASE_C.md](ux/PHASE_C.md).
  - The user tested in the Quest Browser and said "let's say everything is OK" with no detail, so the VR fixes
    are not confirmed one by one.
  - **Measured from VrApi: three.js on the Quest runs at 62 fps on a 90 Hz display**: App GPU 14.0 ms vs an
    11.1 ms budget, foveation off. That's new finding F38.
  - Next: Quest tier (72 Hz, foveation, mirror off in VR), measured one change at a time with
    `adb logcat -s VrApi`.
  - **Decided (user, 2026-11-13): the UI stays English only.** Scripts print their own English errors, not the
    localised PowerShell text.
  - **Lesson:** a PowerShell function named `Move` is shadowed by the built-in `Move-Item` alias (aliases win), so
    the click landed at the cursor's position. Name UI helpers `MoveTo`, etc.

## Next steps (in order)

000. **UX test session, week of 2026-11-16 (user: "document and we will test all this next week"):**
   [ux/TEST_SESSION_NEXT_WEEK.md](ux/TEST_SESSION_NEXT_WEEK.md), about 1 h 30.
   - Before it, Claude adds a `?hz=72` switch to the viewer (F38 measurement).
   - In the session:
     1. the Quest frame-rate series (VrApi log);
     2. the 8-point VR checklist, plus the APK menu for comparison;
     3. editor checks (wrap, undo, out of date, guide contents);
     4. J2 / J7 timed;
     5. a phone check.
   - Then phase E: `Docs/UX_AUDIT.md` (report + backlog), and the user picks what's next.

000. **Priority now: the three.js WebXR viewer** (user, 2026-11-13: "way better than this implementation"). Next for
   it: re-export Vol3's scene.glb / lights.json after the full bake (with the Vol3 editor closed), headset test of
   the XR features (teleport, hands, grab, variant menu), and publishing on GitHub Pages with a non-marketplace scene
   ([PUBLISH_THREE_WEBXR.md](PUBLISH_THREE_WEBXR.md)). The viewer server may still be running
   (`Tools\three\serve.py --project E:\UE5Projects\ArchvizInteriorvol3 --port 8960`).

**Native Quest APK: state when stopped (2026-11-13 evening).** Kept for reference. Resume only if the user asks.
   - On the headset: the max-quality **Development** APK (562 MB; textures 305 MB) with
     `xr.SecondaryScreenPercentage.HMDRenderTarget 105` set live. Measured by VrApi: 100% = 72 fps, App GPU 10.3 ms,
     GPU% 0.86; **105% = 72 fps, GPU% 0.92 (chosen)**; 110% = 0.98 (borderline); 115 / 125 / 135% = 67 / 60 / 53 fps.
     105% was **not** written into the device profile. No final Shipping build was made. The user gave no verdict yet
     on brightness (unbound PPV), floor dots (bias 0.5 + trilinear) or sharpness.
   - To finish it later: add `+CVars=xr.SecondaryScreenPercentage.HMDRenderTarget=105` to Vol3's
     `[Android DeviceProfile]`, build Shipping (about 515 MB expected), and install over Wi-Fi adb.
   - **PC preview message** (`UnrealEditor.exe <Vol3> <map> -game -featureleveles31`): "On mobile the
     SkyAtmosphere component needs a mesh with a material tagged as IsSky and using the SkyAtmosphere nodes".
     Vol3 has a SkyAtmosphere but no mobile sky mesh, so the windows show no atmosphere on Quest. Options (not
     decided, nothing done): remove the SkyAtmosphere, or add a Movable sky dome (IsSky material, no shadow,
     excluded from Lightmass; baked lighting unchanged until a re-bake). Also "NAVMESH NEEDS TO BE REBUILT" on
     the PC: harmless (runtime generation is set only for Android).
   - **Vol3 changes still in place (none reverted):**
     - Shared map, so they **affect the web build too**: sun + sky light Static (full bake), rugs lifted 0.5 cm,
       NavMesh bounds −50..+220 cm, PostProcessVolume unbound. Backups: `Saved\WebShipBackup\before_full_bake`.
     - Android only: ASTC 4x4, 4096 caps, MipFilter linear, `r.MipMapLODBias=0.5`, pool 2000. Backup:
       `Saved\WebShipBackup\before_max_quality`.
   - Not re-tested on the headset: teleport on the floor with the 220 cm NavMesh band.
   - Lessons worth keeping for the WebXR route: install/debug over Wi-Fi adb, `adb logcat -s VrApi` for FPS and
     GPU on any Quest app (Quest Browser too), and wood-plank grooves alias without TAA (mip bias / trilinear).

00. ~~**Now (user, 2026-11-13): headset test on Vol3**~~ (history of the native APK test; stopped, see above) (`E:\UE5Projects\ArchvizInteriorvol3`): APKs already built
   (Shipping 275 MB, Development 423 MB, from 2026-11-12). **ADB WORKS (2026-11-13 ~12:40):** developer mode on
   (Meta Horizon phone app), `adb devices` = `<headset-serial> device` (Quest_3, `VID_2833&PID_5013` with an ADB
   interface). First `webship.ps1 -Config Shipping -InstallOnly -Launch`: **adb install failed, reason cut off**
   (webship.ps1 shows only the first stderr line: make it print adb's full output). The retry with full output was
   interrupted by the user; then `adb shell` hung for 2 min (headset asleep or cable dropped). After lunch: headset
   awake, `adb devices`, then `adb install -r <apk>` showing the full message (space? old package? signature?), then
   launch + item 2 checklist. SUITE_1 resumes after (see "SUITE_1 state when paused").
   **INSTALLED + RUNNING (2026-11-13 ~14:27) over Wi-Fi.** USB kept stalling on big transfers (streamed install
   failed with an empty reason, `adb push` stuck 10 min, device went offline/vanished from adb while Windows kept the
   ADB interface; a different cable/port helped small commands only). **Wi-Fi adb works:** in one good USB moment,
   `adb shell ip route` (wlan0 src = **192.168.0.10**) + `adb tcpip 5555`, then `adb connect 192.168.0.10:5555`;
   install with `$env:ANDROID_SERIAL="192.168.0.10:5555"` + `webship.ps1 -InstallOnly -Launch` → "Success".
   (`adb tcpip` lasts until the headset reboots.) Fixed in webship.ps1: install output in full via cmd + hints;
   launch via cmd (monkey's stderr "args:" line made PS 5.1 fail a good launch) + pidof check.
   Headset checklist results: (pending, user testing).
   **First headset finding: "light flickering" = lighting patches switching lit/dark** (objects stay visible).
   Vol3 had no mobile shadow settings: Stationary sun + sky light → runtime direct light + CSM on Quest. Test
   without a rebuild: Shipping reads `/sdcard/Android/data/<pkg>/files/UnrealGame/<Project>/UECommandLine.txt`
   (LaunchAndroid.cpp ~442, no Shipping guard; it REPLACES the command line, so keep the APK's
   `-project="../../../ArchVizInteriorVol3/ArchVizInteriorVol3.uproject"`) and `-dpcvars=` works in Shipping
   (DeviceProfileManager.cpp ~776); Shipping logs nothing to confirm. Pushed `-dpcvars=r.ShadowQuality=0`; result
   not reported. **User then chose "full baked now":** `Tools\editor\ws_static_lights.py` (any map, env
   `WEBSHIP_MAP`) set Vol3's sun + sky light Stationary → **Static** (14 other lights already Static), backup
   `Vol3\Saved\WebShipBackup\before_full_bake` (Interior.umap + BuiltData 169 MB). **This also changes Vol3's web
   build** (shared map: no runtime sun direct light/shadows there either). Then Production bake + Shipping APK +
   Wi-Fi install (override file removed from the headset).
   **Fully baked Shipping on the headset (15:00).** User then reported: (a) "antialiasing" = **black dotted lines on
   the floor**, (b) **teleport onto the ceiling**, (c) **bake much dimmer than the PC preview**. Findings / fixes:
   - (b) NavMesh bounds went -100..390 cm (ceiling slab 280-300): `vr.limit_navmesh_to_floor` (runner
     `Tools\editor\ws_navmesh_floor.py`; also called by `ensure_navmesh_bounds` for new volumes) → **-50..+30 cm
     around the floor under the PlayerStart**, footprint kept. One storey only. Applied to Vol3. Not yet re-tested.
   - **Live tuning works:** Development APK + `Tools\quest-cmd.ps1 "<cvar> <value>"` (adb broadcast
     `android.intent.action.RUN`, `ConsoleCmdReceiver`, non-Shipping only; reads values back from logcat).
     Useful: `r.ExposureOffset` (cheat: Development only), `xr.SecondaryScreenPercentage.HMDRenderTarget` (eye
     resolution %, HeadMountedDisplayBase.cpp:175), `r.EyeAdaptation.MethodOverride` (3 = manual), `viewmode unlit`,
     `ShowFlag.Specular 0`, `r.MSAACount`, `r.MipMapLODBias`. A restart resets them.
   - (a) Diagnosis by elimination on the headset: specular off, MSAA off, unlit: dots stay → not lighting/MSAA.
     SM_Floor = 9 triangles (no cracks). Floor dots = **texture aliasing of the plank grooves** (no TAA on Quest; our
     caps use MipFilter=point); `r.MipMapLODBias 1` live → user: "fix". Now `+CVars=r.MipMapLODBias=1` in
     `Templates\Android\AndroidTextureCaps.ini` and Vol3's `[Android DeviceProfile]` (backup in before_full_bake).
     Rug edge dots = **rug undersides coplanar with the floor** (SM_Carpet/SM_Carpet2 bottom faces at z = 0):
     `Tools\editor\ws_lift.py` lifted both 0.5 cm. Then re-bake + Shipping + install (running at 15:40).
   - (c) Not solved: Vol3's PostProcessVolume is **bounded** (not unbound) with auto exposure clamped to EV100
     -0.5..1 and no manual setting; `r.ExposureOffset 1` was applied live once, user gave no verdict. Next: find the
     stop offset live in the Development APK, then make it permanent for Quest (cheat cvars don't work in Shipping:
     candidates = device-profile `r.EyeAdaptation.MethodOverride` + PPV values, or an unbound Quest PPV).
   - **NavMesh band -50..+30 cm gave NO floor NavMesh** (user: "navmesh is not working on the floor"); now
     **-50..+220 cm** (below Vol3's 280 cm ceiling, room for the agent). PC check: `-game -nullrhi
     -ini:Engine:[/Script/NavigationSystem.RecastNavMesh]:RuntimeGeneration=Dynamic -LogCmds="LogNavigation Verbose"`
     shows the 4 tiles building at load. Shipping rebuilt (1 min: full cook from DDC, 850 packages) + installed.
   - **User: "highest quality possible on the headset".** Baseline from **`adb logcat -s VrApi`** (the Quest system
     prints one line per second, also for Shipping): 72/72 fps, App GPU 10.1 ms (budget 13.9), GPU% 0.84, `Fov=0`
     (no foveation), Free 3 GB. Applied to Vol3 (backup `Saved\WebShipBackup\before_max_quality`):
     `[/Script/UnrealEd.CookerSettings] DefaultASTCQualityBySize=4` (4x4; engine default 3 = 6x6; read from the host
     GEngineIni by TextureFormatASTC.cpp:194) + `DefaultASTCQualityBySpeed=3`; Android device profile World /
     WorldNormalMap 4096, WorldSpecular 2048, **MipFilter=linear**, `r.MipMapLODBias=0.5`,
     `r.Streaming.PoolSize=2000`; **PostProcessVolume unbound** (`Tools\editor\ws_ppv_unbound.py`; it was a
     900 x 950 x 350 cm box offset from the room: part of the room got default exposure on Quest). Next: Development
     build (running 16:40), tune `xr.SecondaryScreenPercentage.HMDRenderTarget` live against VrApi GPU time, then
     write it as a device-profile CVar and build Shipping. (These Vol3 settings are NOT in the WebShip templates.)

0. **M7 / SketchUp, next:** run the SketchUp intake on `SUITE+1.skp` with Twinmotion 2026.2, then `plan` (should
   classify interior, baked), optimize, materials, lighting, bake, start, vr, builds: the first interior run.
   Then M7 steps 4-8 when the user asks.

0b. **Twinmotion (M6) leftovers:**
   - check the last Desert web rebuild (navigation off on the web) and serve it; the user confirms the NavMesh
     message is gone. Open small items: ~7–10 MB of `EditorMaterials/AssetViewer` cooked (find the referencer); the
     first-person template shows arms (lighter walker later); Quest 1.53 M triangles over 360° (next lever:
     vegetation cull 80 → 60 m on Quest);
   - **decide on `Docs\PLAN_AUTOPREP.md` (M7: automatic check, scene type, budget planner, one-button Prepare)**:
     written at the user's request ("plan and make it better"), not approved yet; the user also has to name the
     interior scene for validation;
   - panel **Import** page (one row per step, calling the same functions as `tm-step.ps1`);
   - `Tests\test_m6_intake.py` on a small Datasmith fixture;
   - an **interior** Twinmotion scene (baked path: `tm-step bake`), then `D:\Scenes\test001.tm`;
   - on the headset (when ADB works): Desert frame rate, decals (mobile forward probably doesn't draw them), horizon.

1. **User (tomorrow):** turn on **developer mode on the headset** (see the "Quest 3 connection" item above), reboot
   it, replug, accept USB debugging. Check: `adb devices` lists the headset as `device`.
2. **Headset test (closes M1 + M2):** install the Shipping APK (`webship.ps1 ... -Config Shipping -InstallOnly -Launch`).
   Check: start height, head tracking, baked lighting, controller teleport/turn (NavMesh), X menu + trigger select,
   grip grab; hands: right pinch teleport, left pinch menu, pinch on buttons, pinch grab (5 cm). Then tune pinch
   thresholds / menu distance / ray. For logs, use the Development build (Shipping logs almost nothing).
3. **M3 on the headset:** OVR Metrics frame rate (≥72 Hz) and GPU; HDR on/off decision (`r.MobileHDR` is project-wide);
   record a bundled PSO cache; visual check of the 2048 texture caps; LODs only if triangles are the bottleneck
   (1.1 M placed).
4. **Check the WebShip menu in a real editor** (open Vol3, click each entry; builds open a PowerShell window).
5. **M4 remainder:** port the web scene scripts (Nanite off, LOD strip, lighting, splash) and `apply_web_profile`
   into `webship/*.py` + menu; a Web Shipping run through `webship.ps1`. Try a second project (Temples, Bistrot)
   from scratch with only `USER_GUIDE.md`.

## Working conventions (from earlier sessions)

- The user runs editor-side scripts (Output Log > Cmd > `py "<path>"`). Don't edit maps or assets from outside while
  the editor has them open. Syntax-check scripts with the engine Python before handing them over.
- Builds: `$env:EMSDK = [Environment]::GetEnvironmentVariable("EMSDK","User")`. Use `-nocompileeditor` while the
  editor is open. Run builds in the background; check for `BUILD SUCCESSFUL`.
- Don't open game or editor windows on the user's screen without asking.
- Report measured numbers, and say so when an estimate was wrong.
