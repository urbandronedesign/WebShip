# CLAUDE.md: WebShip

WebShip is an internal, **Python-first, editor-only** UE 5.9 plugin. It turns one Unreal project into two builds:
- a **web build** (Wasm/WebGPU, no VR);
- a **standalone Meta Quest 3 VR APK** (Android + OpenXR): a walkthrough with controllers, hand tracking and
  interaction.

**Direction change (user, 2026-11-13): the three.js / WebXR viewer is the Quest route** ("way better than this
implementation"). The native APK work is stopped: its pipeline still builds, but it isn't being developed. Unreal
is the authoring and export side. See [Docs/THREE_VIEWER.md](Docs/THREE_VIEWER.md).
**The whole path, UE map → WebXR on the local network or GitHub Pages:** [Docs/UE_TO_WEBXR.md](Docs/UE_TO_WEBXR.md)
(keep it in sync when the export, the servers or the site folder change).

## Start here (every session)

1. **Current state:** [Docs/HANDOFF.md](Docs/HANDOFF.md). It has the latest entries, the open work, the decisions
   already made with the user and the facts needed often. Update it at the end of every work session and keep it short.
   History, measurements and facts already researched are in [Docs/HANDOFF_ARCHIVE.md](Docs/HANDOFF_ARCHIVE.md), which is
   not loaded: search it before researching something again.
2. **Approved plan:** [Docs/PLAN.md](Docs/PLAN.md). It covers the architecture, the milestones M0–M5 and the
   verification steps.
3. **How a teammate uses it without Claude** (editor menu **WebShip**): [Docs/USER_GUIDE.md](Docs/USER_GUIDE.md).
   `webship\menu.py` is the menu; each entry is a plain function. Keep the guide in sync when a menu entry or a
   `webship.ps1` option changes.
4. **Machine setup for Quest:** [Docs/ANDROID_QUEST_SETUP.md](Docs/ANDROID_QUEST_SETUP.md). The user does this part.
5. **Knowledge from the earlier manual web work**, which the plugin automates: `E:\UE5Projects\webproject\RUNBOOK.md`
   (§1–13) and the shared guidance below.

@Docs/HANDOFF.md
@E:/UE5Projects/webproject/CLAUDE.md

## Layout

```
WebShip/
├─ CLAUDE.md, .mcp.json
├─ Docs/          HANDOFF.md (current state), HANDOFF_ARCHIVE.md (history), PLAN.md, ANDROID_QUEST_SETUP.md, USER_GUIDE.md,
│                 UE_TO_WEBXR.md (end-to-end path), UI.md (editor UI), THREE_VIEWER.md + PLAN_THREE_APP.md (three.js / WebXR
│                 viewer), PUBLISH_THREE_WEBXR.md, PLAN_BAKE_AUDIT.md (bake audit v2: rules, measured loop)
│                 TWINMOTION_FIDELITY.md (what the Datasmith route loses vs Twinmotion, the .tm format, recovery plan)
│                 VEGETATION.md (foliage colour / quality in the viewer: measurements, fixes, ranked plan)
│                 WORKFLOW.html (schematic of the whole workflow, what is done per step; a snapshot)
│                 ux/XR_DESIGN_SYSTEM.html (the menu in the headset: look, sizes, rules; made by Tools/three/design_doc.mjs)
├─ Plugins/WebShip/
│  ├─ Content/Python/init_unreal.py, webship/*.py   editor Python: menu.py (WebShip menu), panel.py (panel logic),
│  │              panel_spec.py (panel layout as data) + panel_build.py (generates Content/EUW_WebShip and
│  │              Content/UI/WBP_WS_*), style.py (editor style tokens), ui_lint.py, guide_html.py, MCP toolsets;
│  │              three.py (three.js / WebXR export status, doctor rows, GitHub Pages site folder);
│  │              Twinmotion intake (M6): tmfile, newproject, intake, survey, zones, prep, materials, lighting,
│  │              horizon, start; AutoPrep (M7): check, classify, estimate, planner, profiles; fidelity (tm-lost-* survey)
│  │              bake audit v2: bake_rules, bake_rules_scene, bake_budget (rules), bake_audit (facade),
│  │              bake_log, testbake (measured loop)
│  ├─ Templates/  ini templates (Wasm, Android), Project/ (new-project template), Profiles/ (scene types, M7)
│  ├─ Skills/     SKILL.md files exposed over MCP
│  └─ Docs/
├─ Tools/         webship.ps1 (headless builds: -Target Quest|Web), webship_report.py (apk|web),
│                 three/ (three.js / WebXR viewer, export-all.ps1 = menu's first section, compress.mjs, tests),
│                 install-into-project.ps1, quest-check.cmd, tm-intake.ps1 + tm_intake.py (Twinmotion import),
│                 tm_survey.py (Twinmotion fidelity survey, no editor),
│                 twinmotion/driver.py (W3: Twinmotion's Datasmith export with no click, step tables per version
│                 in twinmotion/profiles/, proof against the .tm inventory; Tests/test_twinmotion_driver.py),
│                 tm-step.ps1 (one intake step headless), editor/tm_*.py (step runners)
└─ Tests/         tests: Tools\test.ps1 runs all those that need no Unreal, Blender or headset (about 25 s); the ones that
                  import unreal run with UnrealEditor-Cmd -run=pythonscript
```

Also: `WebShipHost.uproject` + `Source\` (test host, minimal C++ module), `Plugins/WebShipXR/` (runtime C++ VR logic,
Win64 + Android only), `Tools\editor\*.py` (headless editor scripts: VR setup and surveys).

## Projects WebShip targets

| Project | Map | Notes |
| --- | --- | --- |
| `E:\UE5Projects\ArchvizInteriorvol3` | `/Game/ArchVizInteriorVol3/Maps/Interior` | **first APK target**; baked and quality-tuned; web best-quality profile |
| `E:\UE5Projects\webproject` | Temples interior | web size profile (~161 MB) |
| `E:\UE5Projects\RealtimeArchviz` | `/Game/Bistrot/Bistrot` | web, mobile tier |
| `E:\UE5Projects\Desert` | `/Game/Maps/Desert` | **made by the Twinmotion intake (M6)** from Twinmotion's Desert template; exterior, dynamic lighting |
| `E:\UE5Projects\TMSpike` | (empty) | scratch project for API probes |

Projects use the plugin through a **directory junction** (`Tools\install-into-project.ps1`), so all three share one
copy.

## Working loop for a baked scene (Twinmotion intake, then the web export)

Close the project's editor, then `tm-step.ps1 -Step all` (USER_GUIDE 6.2). The order matters:
- **Audit before bake.** `audit` (after `lighting`) applies the safe fixes and fails only on "Fix in the source"; a failure
  costs minutes, a failed bake costs 20 min to 2 h. Never bake first and audit after.
- **The measured gate is opt-in** (`intake.json` `"lighting": {"bake_gate": "measured"}`): `all` then runs `testbake` and
  `testbake_gate` before `bake` and stops when the Preview lightmaps are over the profile's `test_bake` limits. Off by
  default; `testbake` and `bakelayers` are never part of `all`.
- `bake`, then `bakereport` (no editor), then `export-all.ps1` (its `audit` step scores the lightmaps), then optionally
  `bakelayers` for light switches and scenarios.

## Rules specific to WebShip

- **Editor-only plugin:** `TargetAllowList ["Editor"]`, Python content + ONE editor-only C++ module
  (`Source/WebShipEditor`, `"Type": "Editor"`: lightmap coefficients for the web export, `unreal.WebShipLightmapLibrary`),
  no runtime module. ToolsetRegistry crashes a Wasm cook. UBT compiles an Editor module into editor targets only
  (`ModuleDescriptor.cs` `IsCompiledInConfiguration`). Built with the host project, editor closed:
  `"<UE_5.9>\Engine\Build\BatchFiles\Build.bat" WebShipHostEditor Win64 Development -Project="<WebShip>\WebShipHost.uproject" -WaitMutex`
  (binaries land in `Plugins/WebShip/Binaries`, gitignored, shared by every junctioned project; rebuild after a C++
  change). A project with its own C++ module builds it with its own editor target too.
- **`WebShipXR`** (decided in M2) is the only runtime piece: C++ VR logic, module and `.uproject` entry limited to
  `PlatformAllowList ["Win64","Android"]`. Its assets get into the Android cook only through the game mode
  Blueprint referenced from `Config/Android`.
- **Every web cook passes `-AdditionalCookerOptions=-NeverCookListFile=<WebShip>/Plugins/WebShip/Templates/Web/NeverCook.txt`.**
  A `.uproject` PlatformAllowList keeps a plugin's code out of the web build but not its content (OpenXR controller
  meshes leaked until this list was added). It excludes **`/Game/WebShip/VR`** only (Quest game mode, variant set),
  never all of `/Game/WebShip`: that folder also holds what the web needs (master materials `Materials/`,
  placeholder textures, `BP_WebShipInstances`, the horizon). Vol3 keeps its VR assets at `/Game/WebShip`
  (`config.quest_game_mode` / `vr.vr_dir` detect it); they aren't referenced by its web map.
- **Every Quest cook passes `Templates/Android/NeverCook.txt`** (editor-only content WebShip brings along, e.g.
  the Web Browser plugin's always-cooked `/Engine/WebBrowser`). `webship.ps1` does both; the reports fail on leaks.
- **XR plugins** go in `.uproject` with `PlatformAllowList ["Win64","Android"]`. The editor can add XR entries by
  itself (it added `OpenXREyeTracker` to Vol3): `webship.ps1 -Target Web` runs `project.py restrict-xr` first, and
  the web report checks the Wasm build receipt. Check what's **linked**, not only what's compiled. The VR game mode is set only in
  `Config/Android/*.ini`, so nothing VR reaches the web build. Check the web cook log and container listing after
  any XR change.
- Toolsets stay **thin wrappers** over plain Python functions in `webship/*.py`, because the toolset/MCP API is
  experimental.
- **Call the engine Wasm tools; don't fork them:** `check_stage.py`, `deploy.py`, `serve.py`, `load_report.py`.
- Syntax-check every Python file with the engine Python before handing it over:
  `& "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe" -c "import ast,sys; ast.parse(open(sys.argv[1],encoding='utf-8').read())" <file>`
- The Unreal MCP (`.mcp.json`, `http://127.0.0.1:8000/mcp`) only works while an editor is open. Whichever project
  is open serves it.

### Headless editor scripting (learned on the Twinmotion intake; details in HANDOFF_ARCHIVE)

- **Check the effect, not the call.** Several 5.9 calls fail silently headless (deprecated `EditorStaticMeshLibrary`
  returns -1 and changes nothing when `StaticMeshEditorSubsystem` isn't loaded: call
  `unreal.load_module("StaticMeshEditor")` first). After any change, re-read triangle counts / LOD counts / instance
  counts and raise if they didn't change.
- **UE logs "Failed to compile Material ... Default Material will be used" as a Warning.** A material step must scan
  the log for it (see `materials.build_masters`); never report "0 compile errors" from Error lines alone.
- **Compiling materials needs a renderer:** `-AllowCommandletRendering`, not `-nullrhi`. SceneCapture screenshots
  headless come out **black** (no engine tick): visual checks and captures happen in the editor.
- **`duplicate_actor` crashes headless.** Spawning (`spawn_actor_from_class`) and Blueprint authoring
  (`SubobjectDataSubsystem`) work.
- Never edit a project's map or assets headless while its editor is open: ask the user to close it, or give them a
  `py "..."` command to run inside the editor.
- **Actor selection doesn't work in a commandlet** (`set_selected_level_actors` selects 0, `EDIT COPY` copies nothing)
  and physics traces hit nothing: use geometry (Geometry Script triangles) and T3D export
  (`LevelExporterT3D`, written in **UTF-16**) instead; see `Tools\editor\carry_actors.py`.
- **Stopping a background step doesn't stop its `UnrealEditor-Cmd` child**: check for and end it before starting
  another step (`tm-step.ps1` refuses while one runs on the same project).
- **Keep the map the user edits editable**: actor-level optimizations (merging, instancing) go to a generated
  `<Map>_Ship` map (`webship\ship.py`), never into the edit map (user, SUITE_1).
### Quest headset work (learned on Vol3, 2026-11-13; details in HANDOFF_ARCHIVE + USER_GUIDE 4.1-4.3)

- **Install over Wi-Fi adb** (`adb tcpip 5555`, `adb connect <ip>:5555`, `$env:ANDROID_SERIAL`): USB stalled on
  every large transfer here. Keep the headset awake during installs.
- **Measure, don't guess:** `adb logcat -s VrApi` (FPS, App GPU ms, GPU%, Fov) works on Shipping too.
- **Tune live** with a Development APK + `Tools\quest-cmd.ps1` (adb broadcast to ConsoleCmdReceiver; not
  Shipping), then write the values as `+CVars=` in `[Android DeviceProfile]` and build Shipping.
- Diagnose visual bugs by elimination on the headset (`viewmode unlit`, `ShowFlag.Specular 0`, `r.MSAACount 1`)
  before changing assets. PowerShell 5.1: run `adb` through `cmd /c "... 2>&1"` (its stderr lines otherwise
  become terminating errors, e.g. monkey's "args:" line, adb install progress).
- Map edits on Vol3 go to the shared map (web too): say so to the user before doing them.
- Huge meshes (millions of triangles): reduce through the **Nanite fallback** (~1 min), not Quadric LOD0 reduction
  (> 21 min, 20 GB). Draw calls = mesh **sections**, not material slots.
