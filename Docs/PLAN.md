# Plan: WebShip, a Python-first UE 5.9 plugin for one-click Web builds and Quest 3 VR APKs

## Context

Over the last sessions we turned three Fab scenes into web builds by hand (webproject / Temples, RealtimeArchviz /
Bistro, ArchvizInteriorvol3). Each needed the same ~20 manual steps: PowerShell builds, editor Python scripts the user
ran by hand, config files, size measurements. Everything learned is in `E:\UE5Projects\webproject\RUNBOOK.md` (§1–13)
and `CLAUDE.md`.

The user wants an **internal UE 5.9 plugin** that:
1. automates that pipeline, and
2. produces, **from the same project**, a **web build (no VR)** and a **standalone VR APK for Meta Quest 3**: a VR
   walkthrough with controllers, **hand tracking** and object **interaction**.

The plugin and a host test project live in a new folder, **`E:\UE5Projects\WebShip`**.

**Strategy (chosen after an audit of a first, C++-heavy draft): Python-first.**
- Scene preparation runs as Python inside the editor, and is also exposed as MCP tools.
- Builds run headless from a command-line script.
- The VR experience is built from the engine's VR template content, plus Meta's Interaction SDK if it can run on 5.9.

Estimated effort: about **5–7 weeks** for one senior developer. **Order: the Quest APK first** (user decision). The
first APK target is **ArchViz Vol3 `Interior`**, which is already baked and quality-tuned. A first VR APK should be
running on the headset after about 1 week; web automation follows.

### Findings this plan relies on
- **Quest = native Android + OpenXR, not WebXR.** The 5.9 web platform has no XR support (stereo off on every tier,
  OpenXR can't build for Wasm). WebGPU-in-WebXR on Quest Browser is experimental and flag-gated. The engine already
  has `Engine\Platforms\Android`, `Plugins\Runtime\OpenXR`, `OpenXRHandTracking`, `XRBase`, `Templates\TP_VirtualRealityBP`
  and `UAndroidRuntimeSettings::bPackageForMetaQuest` (`AndroidRuntimeSettings.h:411`).
- **Android toolchain not installed** (no SDK, NDK or JDK). UE 5.9 needs NDK `27.2.12479018` (r27c–r29), platform
  `android-36`, build-tools `36.0.0` and cmake `3.22.1` (`Engine\Config\Android\Android_SDK.json`). The engine's
  `Engine\Extras\Android\SetupAndroid.bat` sets the environment variables once Android Studio and the SDK packages
  are installed.
- **Python toolsets reach MCP natively.** A class `@unreal.uclass() class X(unreal.ToolsetDefinition)` with
  `@toolset_registry.tool_call(mode=…)` static methods, registered from the plugin's `init_unreal.py` with
  `toolset_registry.registration.Registration([...]).register()`. Patterns:
  `Engine\Plugins\Experimental\Toolsets\EditorToolset\Content\Python\editor_toolset\` (`toolsets\python_scripting.py`,
  `toolsets\__init__.py`, `init_unreal.py`) and
  `Engine\Plugins\Experimental\ToolsetRegistry\Content\Python\toolset_registry\registration.py`. A plugin's `Content/Python`
  folder is mounted and its `init_unreal.py` runs at editor start (needs `"CanContainContent": true`).
- **Plugins can ship skills:** `<Plugin>/Skills/<name>/SKILL.md` is exposed over MCP automatically
  (`ToolsetRegistry/MarkdownAgentSkills.cpp`).
- **Hard constraint:** ToolsetRegistry and AI toolsets crash a Wasm cook (`Engine\Platforms\Wasm\Skills\web-deploy\SKILL.md`).
  The plugin is therefore **editor-only**: `TargetAllowList ["Editor"]`, and Python content only.
- **Meta XR plugin / Interaction SDK:** no confirmed UE 5.9 build. UE5 integration v81 lists 5.6.1, Interaction SDK
  v207 supports 5.7–5.8, and Meta's Oculus-VR engine fork covers other versions. Both ship with source.
- **Engine Wasm tools to call, not fork:** `Engine\Platforms\Wasm\Build\Tools\deploy\check_stage.py`,
  `deploy\deploy.py`, `web\serve.py`, `web\webrun.py`, `web\load_report.py`, the `Skills\web-texture-sets` recipe,
  and the `Wasm.LaunchOn` console command.

## Recommended approach

### Repository layout: `E:\UE5Projects\WebShip`

```
WebShip/
├─ WebShipHost.uproject              test host: minimal C++ module, test maps, OpenXR allowed on Win64+Android only
├─ Source/WebShipHost/…
├─ Content/Test/                     a small room + an interior with a sky sphere (for the importance-volume test)
├─ Plugins/WebShip/
│  ├─ WebShip.uplugin                CanContainContent; no runtime modules; PythonScriptPlugin + EditorScriptingUtilities enabled
│  ├─ Content/Python/
│  │  ├─ init_unreal.py              registers toolsets, adds the WebShip menu
│  │  └─ webship/
│  │     ├─ doctor.py                toolchain and project checks
│  │     ├─ project.py               C++ module, TargetPlatforms, plugin entries with PlatformAllowList
│  │     ├─ config.py                ini writers for the Web and Quest profiles (Size | Quality), branding
│  │     ├─ meshes.py                Nanite off, per-platform Min LOD, collision LOD
│  │     ├─ lighting.py              Lumen→baked, importance volume (ignores backdrops), quality presets, exposure, bake, size guard
│  │     ├─ splash.py                camera screenshot → JPEG → SplashImage
│  │     ├─ build.py                 launches Tools/webship.ps1 (subprocess), streams progress into the editor
│  │     └─ toolsets.py              ToolsetDefinition classes exposing the functions above over MCP
│  ├─ Content/UI/EUW_WebShip.uasset  Editor Utility Widget panel (Doctor checklist, Prepare, Build Web/Quest, Serve, Install, Report)
│  ├─ Content/VR/                    walkthrough content migrated from TP_VirtualRealityBP (pawn, teleport, grab, menu) + variant menu
│  ├─ Templates/                     config templates: Wasm/*.ini, Android/*.ini, device profiles
│  ├─ Skills/webship-pipeline/SKILL.md, Skills/webship-quest/SKILL.md
│  └─ Docs/README.md                 RUNBOOK content, migrated
├─ Tools/
│  ├─ webship.ps1                    headless builds: -Target Web|Quest -Config Development|Shipping -Map … -Clean
│  ├─ webship_report.py              post-build: download size (.br-aware), UnrealPak -List breakdown, check_stage.py, cook-log scan → WebShipReport.md
│  └─ install-into-project.ps1       junction Plugins\WebShip into a project + enable it
└─ Tests/                            headless checks (UnrealEditor-Cmd -run=pythonscript) against Content/Test maps
```

Projects use the plugin through a **directory junction**, so the three existing projects share one copy.

### Scene preparation (editor Python, also MCP tools): ported scripts

| Function | Ports | Notes |
| --- | --- | --- |
| `doctor()` | RUNBOOK §2 | EMSDK 6.0.10, .NET 4.8 SDK, Android SDK/NDK/JDK + adb, C++ module present, Nanite/Lumen in use, Live Coding |
| `ensure_code_module()` | §13.3 | writes `Source/…` from templates, `"Modules"` entry, runs `Build.bat` for the editor target; asks for an editor restart |
| `ensure_target_platforms()` | §13.3 | adds `Wasm`, `Android` to `.uproject` |
| `apply_web_profile(profile)` | §3.4, §13.4 | WasmEngine.ini, WasmDeviceProfiles.ini (caps), WasmTargetSettings (tier, Epic `[WebGPU.SM5]`, DPR, branding) |
| `apply_quest_profile()` | new | see the Quest section |
| `disable_nanite(folder)` | `webproject\Scripts\disable_nanite.py` | |
| `strip_lod0_for_platform(platform, min_tris)`, `collision_from_lower_lod()` | `web_strip_lod0.py`, `collision_from_lower_lod.py` | uses `set_minimum_lod_for_platform` (5.9 API) |
| `setup_baked_lighting(map)`, `fit_importance_volume(map)`, `improve_lighting_quality(map, preset)`, `set_fixed_exposure(map, ev)` | `ArchvizInteriorvol3\Scripts\*.py`, `fixed_exposure.py` | backdrop filter (>100 m) built in |
| `build_lighting(map)` | §9.3 | `LevelEditorSubsystem.build_light_maps`, then checks the `_BuiltData` size against a threshold |
| `capture_splash(camera)` | `splash_screenshot.py` | + JPEG conversion + sets `SplashImage` |

The rules the scripts already follow are kept: one undo transaction per call, save, tagged log lines, an undo switch
where it applies, and a refusal to run on unsaved maps.

### Builds (headless): `Tools/webship.ps1` + `Tools/webship_report.py`
- **Web:** stops old servers, cleans `Build\Web`, sets `EMSDK`, runs
  `RunUAT BuildCookRun -platform=Wasm -map=… -clientconfig=… -nocompileeditor`. Then `webship_report.py` measures
  the download, breaks down the container and runs `check_stage.py`. `-Serve` starts `serve.py`.
- **Quest:** `BuildCookRun -platform=Android -cookflavor=ASTC …` into `Build\Quest`. `-Install` runs
  `adb install -r` and launches the app.
- Both write `Build/<Target>/WebShipReport.md`: size breakdown, failed materials, bake sizes, timings.
- The editor panel calls the script through `build.py` (async subprocess, streamed log, notification when done).
  The same script runs without the editor for CI.

### Quest 3 profile (`apply_quest_profile`): same project, Android-only layers
- `.uproject`: enable the chosen XR backend (see the gate) with `"PlatformAllowList": ["Win64","Android"]`.
- `Config/Android/AndroidEngine.ini`:
  - `bPackageForMetaQuest=True` (arm64 + Vulkan), MinSDK 32 / target 36;
  - hand-tracking manifest entries (`com.oculus.permission.HAND_TRACKING`, the `oculus.software.handtracking`
    feature) unless the Meta plugin adds them;
  - mobile forward, MSAA 4x, `vr.MobileMultiView=1`, Lumen/Nanite/VSM off, the same baked lighting;
  - `GlobalDefaultGameMode` = the VR game mode. This replaces any runtime pawn-selection code: the web build keeps
    the desktop game mode from `DefaultEngine.ini`.
- `Config/Android/AndroidDeviceProfiles.ini`: Quest texture caps (start at 1024, ASTC), shadow and view-distance
  budgets for 72–90 Hz.

### VR walkthrough content and the Meta XR decision gate (M1–M2)
- **Base:** migrate `TP_VirtualRealityBP` content into `Plugins/WebShip/Content/VR`: VR pawn, teleport, snap turn,
  grab, menu. Add a **variant menu** (materials and furniture from a data asset) and comfort options.
- **Decision gate in M1, before the first APK** (timebox 1–2 days):
  1. If Meta has an official 5.9 build of the Meta XR plugin + Interaction SDK, use it: hand grab, poke, ray and pinch.
  2. Otherwise, recompile the 5.8 plugin + SDK source as project plugins on 5.9. Accept only small, contained fixes,
     kept as a patch in `WebShip/ThirdParty/MetaXR-patches/`.
  3. Otherwise, use the engine's **OpenXR + OpenXRHandTracking** with Blueprint hand interaction (pinch from hand
     keypoints → select or teleport; grab from the template).
- The content talks to input through Enhanced Input actions only (`IA_Teleport`, `IA_Grab`, `IA_Select`, `IA_Menu`)
  with separate mapping contexts for controllers and hands, so changing the backend doesn't touch the walkthrough.

### Milestones (single senior dev, rough)

| # | Milestone | Done when | Est. |
| --- | --- | --- | --- |
| M0 | Repo, host project, plugin skeleton (`init_unreal.py`, one toolset), junction installer | MCP `list_toolsets` shows the WebShip toolsets | 2 d |
| M1 | **Android toolchain + Meta XR gate + first VR APK.** User installs Android Studio (SDK `android-36`, build-tools `36.0.0`, NDK `27.2.12479018`, cmake `3.22.1`; then `SetupAndroid.bat`) and enables Quest developer mode. Then `doctor()` (Android part), `apply_quest_profile()` and the Quest part of `webship.ps1` (build, `adb install`). | Vol3 Interior APK installs and runs on Quest 3: head tracking, controllers, baked lighting | 1 wk |
| M2 | VR walkthrough: template content, teleport and turn, hands (pinch), grab/select, variant menu | Vol3 Interior walkable with hands and controllers | 1–2 wk |
| M3 | Quest performance: ASTC caps, Min LOD for Android, lightmap budget, MSAA, multiview; Quest report (APK size, OVR Metrics) | ≥72 Hz in Vol3 Interior | 1 wk |
| M4 | Web: port the remaining scripts into `webship/*.py` + the Web part of `webship.ps1` + `webship_report.py` | one command reproduces Vol3 Quality (~273 MB) and Temples Size (~161 MB) | 1–1.5 wk |
| M5 | Editor Utility Widget panel, full `doctor()`, Skills, docs (RUNBOOK migrated), headless tests; Web + Quest back to back on all three projects | a fresh Fab scene reaches both targets with only the bake done by hand | 1 wk |

Only the functions the Quest path needs are written in M1–M3 (`doctor`, `project`, the Quest half of `config`,
`build`). The other ports (Nanite, LOD, lighting, splash) come in M4, except where Quest performance needs them in M3,
e.g. `strip_lod0_for_platform("Android", …)`.

### Risks and mitigations
- **Meta XR on 5.9 unconfirmed:** the M3 gate, with OpenXR as the guaranteed fallback; content is backend-agnostic
  through Enhanced Input.
- **Hand tracking with plain OpenXR:** the manifest entries and `XR_EXT_hand_tracking` must be verified on the
  device in M3.
- **Quest performance on archviz scenes:** per-platform texture and lightmap budgets; baked + forward + multiview is
  the standard Quest path; measure with OVR Metrics Tool.
- **VR or XR code leaking into the Wasm cook:** plugin editor-only, XR plugins `PlatformAllowList` Win64+Android, VR
  game mode set only in Android config. Each milestone checks the web cook log and container listing.
- **Experimental toolset/MCP APIs may change:** toolsets stay thin wrappers over plain Python functions.
- **Python limits:** if something can't be done in Python (e.g. a Slate-only API), add a tiny editor-only C++ module
  for just that, never a runtime one.

## Critical files
- New: `E:\UE5Projects\WebShip\Plugins\WebShip\WebShip.uplugin`, `Content\Python\init_unreal.py`,
  `Content\Python\webship\*.py`, `Content\UI\EUW_WebShip`, `Content\VR\*`, `Templates\*.ini`, `Skills\*\SKILL.md`;
  `E:\UE5Projects\WebShip\Tools\webship.ps1`, `webship_report.py`, `install-into-project.ps1`.
- Ported logic: `E:\UE5Projects\webproject\Scripts\*.py`, `E:\UE5Projects\ArchvizInteriorvol3\Scripts\*.py`.
- Reference patterns: `Engine\Plugins\Experimental\Toolsets\EditorToolset\Content\Python\…`,
  `Engine\Plugins\Experimental\ToolsetRegistry\Content\Python\toolset_registry\registration.py`,
  `Engine\Platforms\Wasm\Build\Tools\deploy\check_stage.py`,
  `Engine\Source\Runtime\Android\AndroidRuntimeSettings\Classes\AndroidRuntimeSettings.h`, `Templates\TP_VirtualRealityBP`.

## Verification
1. **M0:** host opens; over MCP, `list_toolsets` shows the WebShip toolsets and `call_tool` runs `doctor`.
1b. **M1 (first APK):** `doctor()` reports the Android SDK, NDK 27.2, JDK and adb green, and the Quest visible to
   `adb devices`. `webship.ps1 -Target Quest -Config Development -Map /Game/ArchVizInteriorVol3/Maps/Interior -Install`
   produces an APK and installs it. On the headset, the app launches in VR with head tracking, controllers and the
   baked lighting.
2. **Web parity:** install into `ArchvizInteriorvol3` and `webproject` through the junction. Run Prepare
   (panel or MCP) + `webship.ps1 -Target Web -Config Shipping`. `WebShipReport.md` should match the known sizes
   (~273 / ~161 MB) and `check_stage.py` should pass. Browser test: loads, no black flicker, Epic on the desktop tier.
3. **Headless tests** (`Tests/`, via `UnrealEditor-Cmd -run=pythonscript`):
   - the importance volume ignores the test sky sphere and `_BuiltData` stays under the threshold;
   - Nanite toggles;
   - Min LOD is set for Wasm only;
   - the ini writers produce the expected sections;
   - the web container contains no OpenXR, Meta or VR content.
4. **Quest:** `doctor()` all green → `webship.ps1 -Target Quest -Install` on a Quest 3 in developer mode. In VR:
   head tracking, controller teleport and turn, a hand pinch selects or teleports, grabbing works, the variant menu
   switches materials, and OVR Metrics Tool shows ≥72 Hz in Vol3 Interior.
5. **Same project, both targets:** Web then Quest back to back on Vol3 with no manual config edits in between.
