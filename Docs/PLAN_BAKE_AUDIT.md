# Plan: bake audit v2 (an automated, measured scene audit for light-baking quality)

Status: **Phase 1 merged 2026-12-11** (steps 0 to 6). Phase 2 (viewer, compression, effects) merged the same day; its
track list is in the plan file named at the end, what shipped is in the status table below. What the operator does with it: [USER_GUIDE.md](USER_GUIDE.md) section 6.2 and 6.3.
What state it is in: [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md), "2026-12-11: bake audit v2".
Measured gate (`bake_gate.py`, step `testbake_gate`, opt-in `"lighting": {"bake_gate": "measured"}`): **implemented
2026-12-11**; it enforces the profiles' `test_bake` black-share and noise limits before the Production bake. Black share is a covered-texel-weighted mean with each node's weight capped at 2 %
of the total (uncapped, one dark-undersided structure carried 43 % of Serre's weight: 0.274 vs 0.108 capped); the
report lists the 10 biggest black areas.

## Status (2026-12-11)

"Gate" is what was run beyond the unit tests. **unknown** = nothing is recorded.

| Step | Commit | Gate result |
| --- | --- | --- |
| 0 API spike | `00106ec` | Notes only ([notes/bake-audit-spike-2026-12-11.md](notes/bake-audit-spike-2026-12-11.md)) |
| 1 bake log, `bakereport` | `d126fa6` | Unit tests; on a real log: unknown |
| 2 rule engine | `6ad4714` | Unit tests on recorded facts (Serre fixture) |
| 3 UV rules, xatlas regeneration | `95a0e18`, `1f9809b`, `5e4d72e` | Regen gate on a Rock_5 copy: 1155 to 52 charts, utilisation 0.012 to 0.371 |
| 3 test bake (copy, save, check) | `f61e033`, `dd1849f` | Serre_GRP01 end to end, about 8 min; SUITE_1: Preview bake 2 min 40 s, export over 40 min |
| 4a `lightmap_audit.mjs` | `5ae1300` | Node tests; measured Serre's lightmaps (blockiness caveat in UE_TO_WEBXR) |
| 4b measured loop (`export-all` audit, `-Compare`) | `d28eee1` | Serre_GRP01: ran; numbers in HANDOFF_ARCHIVE |
| 5a scene rules | `b8044a9` | Unit tests; Blueprint-built components fixed in `4d37918`, `78c0047` |
| 5b density bands, texel budget | `4cb60f9` | Serre_GRP01: 233 structure components raised |
| 6b `audit` in `all`, menu, panel | `43fcece`, `34ade8f` | Serre_GRP01 `all` ran: 123 fixes; `Tests/test_m5_menu.py` needs the editor (not re-run in this pass) |
| 6c docs | `6e9ac89`, this pass | `verify`-style checks: greps only |
| Audit outcome rules (volumetric fallback, overlap rejected) | `ef21785`, `6afdafb` | Serre_GRP01 `all` had stopped on exactly these cases; the re-run and the visual result: unknown |
| Measured gate (`testbake_gate`) | `fd9ee51` | Unit tests; calibrated on Serre_GRP01 only; never failed a real run: unknown |
| Phase 2: bake presets, light layers, scenarios | `f4728da`, `8343185`, `8f58fe9` | `bakelayers` on Serre_GRP01, 21 min; browser: unknown |
| Phase 2: lightmaps (directional, denoise, probes) | `fcea10f`, `f8d0d47`, `acf5afb`, `617a190` | Serre_GRP01 export; denoise noise median 0.0010 to 0; browser and headset: unknown |
| Phase 2: size (encoding, merge, cull, tiers) | `1ff9da2`, `6238525`, `105380e`, `af1ebcb` | Serre_GRP01 compress numbers in THREE_VIEWER; browser and headset: unknown |
| Phase 2: viewer features (quality, tour, loading, photo, glass, wind) | `4a4ba20`, `47217de`, `445f3bc`, `2c4170b`, `9ea1f90` | Unit tests and headless smokes; browser and headset: unknown |
| Phase 2: effects, materials | `743613d`, `2786133`, `fefbed8`, `2903944` | Unit tests; Niagara library not authored; headset: unknown |
| Phase 2: visual regression gate | `1b5cf9d`, `c0d4cf1` | Two runs of one export: SSIM 1.000 |
| 3e regen judged at the baked res, pack res stepping, bakereport oracle line; tiny rows stay informational | `796a848` | No overlap measure matched the engine (best worst-case error 30.8 points on seven meshes, notes "3e"); the engine's warning does not follow the tiny share (14 tables at 100 % tiny baked silent), so the density-sized tiny rows stay information; the likelier source of the remaining warnings is the LODs' lightmap UVs (`lod_uv_copy`, not built). Gate on copies: regen judged at 32, two meshes collapse to the volumetric fallback, one rewritten and re-read; the engine's number: unknown (no bake) |
| 3f `lod_uv_copy` (LOD0's lightmap UVs projected onto the LODs) and `lod-uv-follow` on every lightmapped multi-LOD mesh, one row per mesh | this commit | Gate on copies of six Serre_GRP01 meshes, saved and re-read in a new process: Rock_5 LOD1/2 99 % / 97 % off LOD0's layout to 1.3 % / 1.2 % (seam slivers), LOD3 100 % to 26 %; Cabinet_028 and DishCabinet01Washer LODs to 0.05-0.2 %, overlap unchanged at 0.03 %; Kids_Game_P7Z refused before the write (7-11 % of the surface would collapse: its LOD0 is collapsed); Bridge_01's LODs already followed; a forced post-write failure was undone by a reload from disk, exactly. Reduction-generated LODs (settings-only path): not met, untested. The engine's number after the copy: unknown (no bake) |
| GPU Lightmass backend (`"lighting": {"backend": "gpu"}`), engine crash fixed in a project-level plugin copy | in this tree | SUITE_1 copy: Preview and Production GPU bakes end to end through tm-step, 2672/2672 components lightmapped, reloaded from disk; bakereport parses the GPU run. Serre_GRP01 and the headset: unknown. Section "GPU Lightmass backend" |
| GPU first: `"backend"` auto by default, size preflight (reduced settings or CPU), CPU fallback on any GPU failure, what baked recorded | branch `feat/gpu-auto-backend` | Unit tests (`Tests/test_gpu_bake.py`) and parse / compile checks only; no editor run (the card was busy). Section "GPU first" |

Not built: the `fix_mirrored` action (reported only). Open: a re-baked Serre_GRP01 judged by eye and on
the headset. Details: [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md), "State on 2026-12-11".

## Context

Serre_GRP01 (December 2026) showed the pattern: every bake problem was found **after** a 20 min to 2 h Production
bake, by eye, in the viewer or the headset. 8192 x 8192 per-instance grass atlases (400 of 555 MB of `_BuiltData`),
1024 x 1024 lightmaps on soda cans, blotchy people, props exported unlit, four meshes Lightmass logged as 12 to 33 %
overlapping that nobody read. Each one then became a hard-coded rule. The plan inverts that: an automated procedure that
audits an imported scene (Twinmotion, or any DCC through Datasmith / FBX / glTF), fixes what it can, measures the
result, and says what must change at the source. Targets: the three.js WebXR export first, the Quest APK second
(paused since 2026-11-13: its rules are reported, not tuned).

Nothing off the shelf audits a UE scene headless. Unreal's own checks (Lightmap Density view, Map Check, Lighting
Build Info) are visual and interactive; Unity's (per-object overlap list, texel validity) are the model to copy.
WebShip has the two pieces nobody else has: a glTF export of the **actual** lightmaps (a measurable oracle) and a
planner that applies levers within budgets.

## Decisions (owner, 2026-12-11)

| Question | Decision |
| --- | --- |
| What happens to a finding | **Gate + auto-fix.** A new `audit` step before the bake applies every safe fix by itself. Only problems the source must fix fail the run ("Fix in the source") |
| How is quality known | **Measured loop.** A Preview test bake of a copy of the map, exported and scored from the atlases, so settings are compared in minutes, not judged in the headset after 30 |
| Which target first | **three.js WebXR first.** APK rules are reported (`apk` scope), not tuned |
| Where do thresholds live | In data: the scene profiles' `"bake"` key; the owner's `intake.json "lighting"` values pin |

## The three tiers

| Tier | Where | What | Code |
| --- | --- | --- | --- |
| A, before the import | No Unreal, from the Datasmith XML (seconds) | Mirrored actors (negative scale), duplicates stacked on a twin, lamp intensity spread | `webship/check.py` (commit `bfcafb6`) |
| B, static audit | Headless editor, `-nullrhi`, on the edit map | The rule engine below: facts read once per mesh and per level, rules over the facts, actions that fix and re-read | `bake_rules.py`, `bake_rules_scene.py`, `bake_budget.py`, `bake_audit.py`; step `audit` |
| C, measured | Bake log + the exported atlas | What the bake did (`bakereport`), what came out (`lightmap_audit.mjs`), the Preview test bake with numbered runs (`testbake`) | `bake_log.py`, `testbake.py`, `Tools/three/lightmap_audit.mjs` |

### Tier B: the rule engine

- **Facts** (`bake_rules.collect(world)`) are the only code that reads the level. They are plain data, so a recorded
  level (`Tests/fixtures/bake_facts_*.json`) replays without Unreal. Mesh facts are read lazily and once from a
  `DynamicMesh` copy of LOD0's render data.
- **Rules** are functions `ctx -> [row]`. A row has the actor and component, a rule id, a category, a severity
  (`info`, `warn`, `fail`), a scope (`web`, `apk`, `both`), a reason, an action and its metrics. Thresholds come
  from the profile, never from code.
- **Actions** (`ACTIONS`) change one thing and **re-read it**, raising if it did not change (check the effect, not
  the call). `apply_safe` runs them in one undo step. `gate(rows)` lists the `fail` rows: only the source can fix
  them. Actions not implemented yet (`fix_mirrored`) never run.
- The rule list per category, with what each does about it: [USER_GUIDE.md](USER_GUIDE.md) section 6.3, "What the bake
  audit checks".

### Tier C: the measured loop

`bakereport` reads the editor log of the last bake (result, Lightmass time, atlases, meshes Lightmass warned about).
`lightmap_audit.mjs` rasterises each lightmapped node's UVs into its atlas region and measures waste, black share,
noise, clipping, islands, seam texels and the DXT block signature, per node and per atlas. `testbake` chains copy,
Preview bake, export and score into numbered runs that `-Compare a,b` puts side by side. The Production bake is for
when the numbers are right.

## Key findings (do not re-research)

- **Lightmass' "Lightmap UV are overlapping by N %" cannot be reproduced.** The text lives in `UnrealLightmass.exe`
  (closed source); the editor only displays the Swarm message. Calibration on Serre_GRP01 (spike note, section
  "Calibration"): Rock_5 and Rock_5_2 have identical UVs, triangles and resolution, and Lightmass reported one at
  14.2 % and said nothing about the other; every texel-footprint candidate puts an unflagged table at 23 to 31 %. So
  `uv-overlap` measures real overlap (no false alarm) and does **not** try to match the percentage.
- **What the four flagged meshes (Rock_5, Rock_3, Kids_Game_P7Z, Bridge_01) share is a collapsed layout:** 800 to
  1,750 charts shrunk to sub-texel dots, using 0.6 to 2.7 % of the map. `uv-islands-tiny` and the utilisation test
  catch all four, and `regen_uvs` (xatlas) repairs them. A bigger lightmap does not help: at twice the resolution
  47 to 100 % of their surface is still in tiny islands.
- **A regenerated layout is measured on overlap too.** PatchBuilder (the generator for dense meshes) folds its charts
  on thin or twisted shapes: Bridge_01 came out with 10 % real overlap, Triangle_Net_01 74 %, Rope_3D_Model_01 53 %,
  where xatlas gives 0 %. A layout over `overlap_max` is rejected like a collapsed one, xatlas is tried last, and a
  mesh regen_uvs cannot improve keeps its original and is listed under "Fix in the source" (no action error).
- **The glTF exporter reads lightmaps back DXT-compressed.** `GLTFDelayedTextureLightMapTask` draws the in-game
  texture into a render target and reads that back. So `compress_lightmaps` on in the world bakes 4 x 4 blocks into
  the web lightmaps (Serre's 1024 atlases scored blockiness 1.59 and 1.41; 1.0 is clean). The audit turns it off.
- **Datasmith defaults:** minimum lightmap resolution 64 on every mesh (chart padding is computed for 64, so a
  component lit at 32 has half-texel gutters; rule `padding`), maximum 512, lightmap UVs generated, one lightmap
  channel per mesh (index 2 by default), resolution from a per-scene area weight.
- **Blueprint-built components revert writes.** Unreal regenerates construction-script components on load, so a
  write to `Area_light_2` (a `DatasmithAreaLight_C`) passed its re-read and came back on the next audit. The
  `creation_method` is not exposed to Python; the test is a Blueprint-generated owner class plus a `NODE_` name.
  Rows on such components carry no action (information: change the Blueprint or convert the actor).
- **`duplicate_asset` makes an in-memory copy only.** The test bake's map copy has to be saved and its `.umap` checked
  on disk; otherwise ResavePackages reports `Success` on nothing and the export opens an empty Untitled world.
- **The Fab plugin blocks every headless run** when the launcher rewrites its DLLs with a mismatched BuildId
  (2026-12-11): `UnrealEditor-Cmd` exits before any script. All headless steps pass `-DisablePlugins=Fab`.
- **Python reaches almost all of the lightmap APIs** in 5.9 (`auto_generate_x_atlas_mesh_u_vs`, `get/set_lod_build_settings`,
  `use_two_sided_lighting`, `use_emissive_for_static_lighting`, `compress_lightmaps`); `LightingBuildInfo` and the
  `MapBuildDataRegistry` are not reachable. Details: [notes/bake-audit-spike-2026-12-11.md](notes/bake-audit-spike-2026-12-11.md).
- **The old audit skipped instanced meshes before its UV check**, which is how Serre's four meshes were missed.
  The new rules check instancers too.

## GPU Lightmass backend (2026-12-11)

The owner reversed the old "CPU only" decision: GPU Lightmass is a second bake backend, chosen per project with
`intake.json` `"lighting": {"backend": "gpu"}` (default `"cpu"` on 2026-12-11; since 2026-12-12 the default is `"auto"`,
GPU first: section "GPU first" below). Operator view: USER_GUIDE 6.2 "Bake backend: GPU first" and "GPU Lightmass". Code: `webship/gpu_bake.py` (settings, quality table, project settings, the engine fix),
`Tools/editor/tm_bake_gpu.py` (the bake session), `Tools/editor/tm_bake_gpu_verify.py` (the proof from disk),
`Tools/tm-step.ps1` `Install-GpuLightmass` / `Invoke-GpuBake` (bake, testbake, bakelayers), `bake_log.py` (GPU runs).

**The VoxelizeScene crash (RUNBOOK §12) is an engine bug, and every 5.9 GPU bake hits it.** Reproduced on a copy of
SUITE_1, on a three-cube map, and with every mesh made Movable: `Breadcrumbs ... GPULightmass VoxelizeScene`, access
violation in `UnrealEditor-Renderer.dll` called from `UnrealEditor-GPULightmass.dll`, two seconds after launch.
Cause, read in the 5.9 source: `FSceneRenderState::SetupRayTracingScene` (LightmapRenderer.cpp) builds the member
`ReferenceView` on a `FSceneViewFamily` that is a local variable, so `ReferenceView->Family` dangles after the call;
5.9's `FMeshPassProcessor` constructor resolves a null scene through `View->Family->Scene`
(`ResolveSceneFromViewIfNull`, MeshPassProcessor.cpp), and the voxelization pass builds its processor with a null scene.
No setting avoids it (the processor is built even with no mesh). **Fix:** keep the families alive next to the view
(`TArray<TUniquePtr<FSceneViewFamily>> ReferenceViewFamilies`, emptied in `DestroyRayTracingScene`): three text edits,
`gpu_bake.PATCHES`. The engine install is never touched: tm-step copies the engine's plugin source to
`<WebShip>/Intermediate/WebShipGPULightmass/src`, applies the edits (each must match exactly once, or it stops),
builds it with `RunUAT BuildPlugin` (1.4 min on the RTX box) into `.../GPULightmass`, and junctions that into the project
as `Plugins/GPULightmass`. A project plugin of the same name wins over the engine's (PluginManager: "prioritizing
project plugin"), and its descriptor keeps it disabled except in the bake session (`-EnablePlugins=GPULightmass`).
Epic's source is not committed; only the edits are. A future engine that fixes the bug: the edits stop matching, and
the backend should then run on the engine's own plugin (drop the junction). **That happened on 2026-12-14:** the 5.9
hotfix (CL 61469031) ships Epic's own fix (`FReferenceViewStorage` in LightmapRenderer.cpp keeps the family alive next
to the view; otherwise the plugin only gained a licence line per file). `gpu_bake.upstream_fixed` detects it, and
tm-step then removes the junction and bakes with the engine's plugin: no copy, no build, no MSVC. Older 5.9 installs
keep the patch route.

**Other traps found on the way** (each cost a session):
- A WebShip project targets `PCD3D_SM5` only, so the editor starts at SM5: "Ray tracing is disabled. Reason: not
  supported by current RHI". The session forces `-dx12 -sm6` plus ray tracing through `-ini:` overrides, and
  `gpu_bake.ensure_project_settings` writes the same into `DefaultEngine.ini` (DX12, `-SM5 +SM6`, `r.RayTracing`,
  `r.SkinCache.CompileShaders`), so a normal editor open can bake too.
- `-ExecutePythonScript` quits the editor on the first tick after the script returns unless the script calls
  `unreal.EditorPythonScripting.set_keep_python_script_alive(True)`; the bake then launched into a closing engine
  and crashed inside GPU Lightmass (a different crash, same plugin).
- `LevelEditorSubsystem.load_level` from a tick callback on the startup map killed the editor on its world-leak check
  (`EditorServer.cpp` "World Memory Leaks", Fatal). The map is opened from the command line instead, and the proof
  from disk is a separate headless session (a leaked package would "reload" from memory).
- Python has no getter for a world subsystem in 5.9 (`SubsystemBlueprintLibrary` is not exposed): the runner finds
  the `GPULightmassSubsystem` whose outer is the editor world with `unreal.ObjectIterator`.
- `OnLightBuildEnded` is a C++ delegate: the runner polls `is_running()` / `get_percentage()`; a Full Bake that reaches
  100 % applies its lightmaps and stops itself IN THE SAME TICK, so the last poll can read 99 %. `gpu_bake.bake_end`
  saves on a stop the runner did not ask for when the last poll was >= 95 % or the plugin logged "Total lighting time"
  (it logs that on any stop); the proofs after the save (fresh `_BuiltData`, lightmapped components, the fresh-process
  verify) catch a wrong call. A stop the runner made (stall, timeout) fails.
- The plugin spawns a hidden `GPULightmassSettingsActor` into the map; the runner deletes it before saving (it is
  spawned again on the next launch) and saves only the map package and its `<Map>_BuiltData` package (a separate
  package), not every dirty package of the session. Not run in an editor yet (changed after the measured runs).
- The fixed plugin build carries a stamp (`gpu_bake.patch_stamp`: sha256 of `PATCHES` + the engine plugin DLL's size and
  mtime) in `WEBSHIP_GPULIGHTMASS_PATCH.txt`; tm-step rebuilds on any mismatch, and checks for the MSVC toolchain
  (Visual Studio 2022, "Game development with C++") before `RunUAT BuildPlugin`.

**Quality mapping** (`gpu_bake.QUALITY`; High = Epic's own defaults):

| WebShip quality | GI samples | Stationary shadow samples | Irradiance cache quality | Volumetric quality multiplier |
| --- | --- | --- | --- | --- |
| Preview | 64 | 32 | 64 | 1 |
| Medium | 256 | 64 | 128 | 2 |
| High | 512 | 128 | 128 | 4 |
| Production | 1024 | 256 | 256 | 8 |

Always: Full Bake, Intel OIDN denoise on completion, irradiance caching from the profile (`"bake"` `"gpu"`: on for
interior / product, off for exterior / large_site, Epic's guidance), compress lightmaps and the volumetric detail cell
size taken from the world's Lightmass settings (what the CPU bake of the same map uses), non-realtime workload 32 tiles
per tick. Not available on GPU: bounce counts, level scale, indirect quality (Lightmass world settings are ignored).

**Measured on the SUITE_1 copy** (2672 static mesh components, interior profile, RTX 5090):

| | CPU Lightmass Production | GPU Lightmass Production | GPU Lightmass Preview |
| --- | --- | --- | --- |
| Lightmass / bake time | 45.3 s | 5:28 min (328.7 s) | 50.6 s |
| Step wall time | 6.2 min | 7.1 min (incl. the one-off 1.4 min plugin build) | 2 min |
| `_BuiltData` | 25.6 MB | 231.3 MB | 191.2 MB (lightmaps uncompressed: superseded) |
| Lit components | 2672 (21 clusters) | 2672/2672, proven from disk | 2672/2672 |
| Atlases | not logged (DDC hits) | 83 HQ + 83 LQ, 1024x1024 | same |
| Warnings / UV overlap warnings | 60 warnings, 42 meshes with overlap | n/a (none logged) | n/a |
| Volumetric bricks | 3 | 0 | 0 |
| lightmap_audit (black share / noise medians) | not measured (export stopped) | measured 2026-12-11 22:51 with the lightmaps-only export (15 s, 362 MB): 2672/2673 nodes lightmapped, 83 atlases, texels covered 15.2 M of 43.4 M allocated (0.649 wasted: GPU Lightmass packs 32 nodes per 1024 atlas whatever their size), medians waste 0.619 / **black 1** / noise 0 / blockiness 1 | the black median of 1 also came out of the CPU test bake of this copy's SUITE_1_TestBake map (export agent, both bake modes), while Serre scores 0.108: either SUITE_1's exported lightmaps are black or the scorer mis-decodes this scene. **Check first**: open the export in the viewer; until then the GPU quality is unjudged |

Reading: on a scene this small CPU Lightmass is already fast (45 s), so the GPU path is not faster at the Production
mapping; its `_BuiltData` is 9x larger (more, smaller atlases: open, see below). Its use today is speed at Preview
(a test bake in under a minute of baking) and scenes where Swarm is the bottleneck (Serre_GRP01: over 2 h CPU,
untested on GPU).

**`_BuiltData` size.** The Production GPU lightmaps are NOT stored uncompressed: its SETTINGS line has
`compress_lightmaps: true` (the world's value on SUITE_1) and the log builds them `TFO_AutoDXT` (HQ) / `TFO_DXT1` (LQ),
the same formats as CPU. The 9x comes from atlas area: 83 HQ + 83 LQ atlases of 1024x1024 written by GPU Lightmass,
against CPU Lightmass' 21 resource clusters (CPU atlas sizes were not logged: DDC hits), with the same per-component
lightmap resolutions; the uasset also carries each texture's editor-only source, which grows with the area. The
Preview run's 191 MB is the one where compression was forced off (BGRA8, an early setting, since replaced by the
world's value). Compression is a backend setting (`"gpu": {"compress_lightmaps": ...}`; default = the world's, which
the "final" bake mode turns off for the web export because DXT blocks show in the viewer). Trade-off: off = cleaner web
lightmaps, about 4x the texture bytes on disk and in the Quest APK; the Quest cook re-encodes the atlases anyway, so its
size follows the atlas AREA, and the GPU atlas area is the open problem for the APK.

**"LIGHTING NEEDS TO BE REBUILT" after a GPU bake (2026-12-12): not the runner.** The owner's SUITE_1_gpu editor,
reopened after a Production GPU bake, said "2926 unbuilt objects". Reproduced on a copy (Preview GPU bake through
tm-step, then the editor reopened with the same `-dx12 -sm6 -EnablePlugins=GPULightmass` flags): as loaded, `MAP CHECK`
clean and `DumpUnbuiltLightInteractions` 0 lights / 0 primitives; after `lighting_presets.apply_preset("golden_hour")`
(what that editor's log shows 50 s after it opened, and again 3 min later: "WebShip: Lighting ... Sky Golden hour",
lighting setup re-run and map saved) "Maps need lighting rebuilt", 2 lights (DirectionalLight, SpotLight) x 591 primitives.
The count is light-primitive interactions whose light GUID the built data does not hold (`FLightCacheInterface::
GetStaticInteraction`, `SceneCore.cpp`); setup changes the sun and lamps (mobility, rotation, intensity), which gives the
lights new GUIDs. On the un-audited map 2926 would be 2672 primitives for the sun + 254 in the spot's range (consistent; not counted on the owner's map).
Deleting the settings actor and saving only the map + `_BuiltData` are fine. Re-applying a lighting preset needs a bake
(the panel already says "Bake to see it").

**Open:** the GPU atlas area (166 atlases against CPU's 21 clusters: measured on the export, 65 % of the allocated texels are empty, GPU Lightmass packs a fixed 32 nodes per 1024 atlas);
the lightmap scores of the GPU bake (export stopped, see the table); the volumetric lightmap with 0 bricks (CPU: 3, both
near empty on this map); a GPU bake on Serre_GRP01 (the scene GPU is for); the visual side by side (not made).

## GPU first: auto, preflight, fallback (2026-12-12)

The owner's rule: GPU Lightmass is the priority backend for every project, and a project too big for the card (or a
GPU bake that fails) must still get its lightmaps. `"lighting" "backend"` absent or `"auto"` is now the default; `"gpu"`
and `"cpu"` force one (a typo still raises). Operator view: USER_GUIDE "Bake backend: GPU first". Code:
`webship/gpu_bake.py` (`auto_choice`, `plan`, `classify_failure`, `record_backend`, `record_vram`), `Tools/tm-step.ps1`
(`Get-BakeBackend`, `Invoke-GpuFirst`, `Invoke-GpuBake`, `Save-BakeBackend`, `Get-VramUsedMb`), `Tools/editor/tm_bake_gpu.py`
(`_preflight`), `webship/panel.py` (the Bake card's Auto), `bake_log.py` (`backend_choice` in `bake_last`). Tests:
`Tests/test_gpu_bake.py`. Not run in an editor yet (the card was busy with another project's bake when this was built).

**The order, each step printed and recorded:**
1. **Can this machine bake on GPU?** (`decide_auto`) An NVIDIA RTX card (nvidia-smi: hardware ray tracing and a known
   memory size), at least 8 GB, the engine's GPULightmass source, and the fixed build with a matching stamp or MSVC to
   build it. Otherwise CPU, with the reason ("no NVIDIA RTX card found", "... MSVC ... not installed", ...).
2. **Does the map fit?** (`plan`) Before the editor opens, from the map's last measured numbers
   (`WebShip/reports/gpu_scene.json`), against nvidia-smi's free memory now; and again inside the bake session on the
   live map, before `launch()`, where the editor's own use is already counted. Fits: GPU. Fits only with the reductions
   (step (a) below): GPU, reduced. Too big even reduced: CPU (the session writes `WEBSHIP_GPU_BAKE TOOBIG` and quits
   without baking). Forced `"gpu"` bakes anyway, reduced.
3. **Did the GPU bake work?** Any failure (TOOBIG, out of video memory, device removed / hung, a crash, the runner's own
   stall or timeout, tm-step's hung-editor timeout, no SAVED line, no fresh `_BuiltData`, the verify from disk) re-bakes
   the same map at the same quality on CPU, unless the backend is forced to `"gpu"` (then the step fails, as before).
   The class and the log line come from `classify_failure`, read before the verify session rotates the log. A throw on
   the GPU route (the plugin build, the project settings, another GPU bake on the card) falls back too.
4. **Recorded:** `intake.json` `"bake_backend"` `"bake"` / `"testbake"` / `"bakelayers"`: requested, chosen, used,
   reason, fallback, quality, map; `bakereport` copies the `"bake"` one into `bake_last.backend_choice` and the report's
   "Backend choice" line, when it matches the log it parsed. tm-step prints `WEBSHIP_BAKE_BACKEND <step>: lightmaps
   baked by GPU|CPU Lightmass`. bakelayers: after a fallback the remaining layers bake on CPU, and the layers already
   baked on GPU are named (mixed backends light slightly differently).

**What bounds GPU Lightmass' memory, from the 5.9 source** (`Engine/Plugins/Experimental/GPULightmass/Source/
GPULightmass/Private/`):
- **Surface lightmaps do not scale video memory.** A Full Bake generates at most 128 tiles of work a frame with the
  viewport non-realtime (`LightmapRenderer.cpp:3733` `NumWorkPerFrame`), round-robins the pending requests down to
  128-255 (`:1926`), and works them in a pool of `LightmapTilePoolSize`^2 tiles (`:227`, five RGBA32F layers of 68 x 68,
  `:241-252`; LRU, evicting, `:2014-2040`). Converged tiles are read back to the CPU and kept there (`LightmapStorage.cpp:89`:
  uncompressed up to 65536 tile layers, "4 gig", Oodle-compressed beyond). So the texel total costs CPU RAM and time,
  not VRAM. The pool is the one allocation a setting sizes (`GPULightmassSettings.h:128-131`: "Increasing this number
  increases GPU memory usage"); logged "LightmapTilePool created with 1095.94MB" at the default 55
  (`LightmapTilePool.cpp:182`). The scratch pool is sized by the tiles in flight, capped at 64 x 64 tiles (`:2073-2082`).
- **The irradiance cache is fixed:** 4 M records x 2 buffers + a 16 M-entry hash table (`IrradianceCaching.h:29`,
  `IrradianceCaching.cpp:14-66`), 576 MB logged, built in the scene's constructor and rebuilt on every revision
  whether `bUseIrradianceCaching` is on or not (`Scene/Scene.cpp:71`, `:1597-1601`; the new one is built before the old
  is released, so briefly two). **Turning it off frees nothing**, so it is not a lever.
- **The volumetric lightmap scales with the scene:** bricks of 5^3 voxels over the importance volume at the detail cell
  size (`VolumetricLightmap.cpp:94-95`, `:152-168`), refined near geometry, 33 B a display voxel (`:36-69`) plus validity
  and two request buffers; the accumulation batch is a fixed 2048 bricks (`VolumetricLightmap.h:17`, `:452-463`). Only a
  coarser cell shrinks it, and that changes the result.
- **Ray tracing:** a BLAS per unique mesh LOD (a lightmap per LOD, halved per level, `Scene/StaticMesh.cpp:53-57`),
  shared by its instances, plus a TLAS entry per instance (`LightmapRenderer.cpp:666-810`); every pending BLAS is built
  at setup (`:883` `ProcessBuildRequests(bBuildAll)`).
- **Failure in the RHI:** out of video memory is a Fatal log line and an exit, no crash report (`D3D12RHI/Private/
  D3D12Util.cpp:758-820`, "Out of video memory trying to allocate a rendering resource"); a removed / hung device logs
  "GPU crash detected" with the DXGI reason (`:880-900`). Before either, WDDM pages a full card to system memory: the
  bake crawls and a long GPU frame can trip the 2 s TDR.

**The model** (`gpu_bake.estimate`; MB): editor baseline (pre-launch only) + unique triangles x 100 B + instances x
512 B + pool^2 x 0.3623 + scratch 54 + irradiance cache 2 x 576 + volumetric (cells / 64 x refined share 0.25 x
4282 B + indirection + 31.5) + lightmap texels x 8 B (applied textures) + headroom max(1024, 8 % of the card).
Measured terms: the tile pool and the irradiance cache (SUITE_1 log). Everything else is a named constant marked
**TO CALIBRATE**: `tm-step` samples nvidia-smi every 5 s during each GPU session and appends the peak, the card before
the session and both estimates to `WebShip/reports/gpu_vram.jsonl` (line `WEBSHIP_GPU_VRAM peak ...`). What it says
today, Production on the RTX 5090 (32 GB, 30.6 GB free):

| Scene | Inputs | Estimate (pre-launch) | Verdict |
| --- | --- | --- | --- |
| Mini fixture (`bake_facts_mini.json`) | 19 meshes, 193 k triangles, 1023 instances, 2.6 M texels | 9.1 GB (4.1 editor, 2.6 headroom, 1.1 pool, 1.2 cache) | gpu |
| Serre_GRP01 (`bake_facts_serre.json`) | 675 meshes, 14.1 M triangles (LODs included), 945 instances, 3.6 M texels, 100 cm cells | 10.4 GB (+1.3 BLAS) | gpu |
| A synthetic site | 120 M triangles, 2 M instances, 1 km x 1 km x 100 m at 50 cm | 34.8 GB (BLAS 11.4, volumetric 13.2); 34.1 reduced | cpu |

**(a) Same quality, less memory** (`REDUCED`): the tile pool 55 -> 32 tiles a side (-725 MB; 1024 tiles stays 4x the
255 a frame can have in flight, because an evicted tile restarts its samples, `:2033-2038`), and 8 tile passes a tick
instead of 32 (no memory, but GPU frames 4x shorter against the TDR). The bake is slower, never different. Not used:
irradiance caching off (frees nothing, see above), first-bounce ray guiding (already off; on, it adds three pool layers),
a coarser volumetric cell (changes the result).

**(b) Splitting the bake: not built, because the lightmaps would not be correct.** The engine would let one bake a
subset: only registered, visible components enter the scene (`GPULightmass.cpp:127-131`), and the apply step leaves
the build data of hidden levels alone (`Scene/Scene.cpp:1903-1913`, "Do not touch invisible, normal levels") while
invalidating the visible ones (`:1919-1933`). But (1) a hidden sub-level's geometry is not in the ray-tracing scene, so
it casts no shadow and bounces no light into the part being baked: seams of light leaks and missing occlusion at every
split; (2) the volumetric lightmap is stored once, keyed to the persistent level (`:1957-1961`), so each pass would
overwrite the last with a volume lit without the hidden parts. WebShip's Datasmith maps are also single persistent
levels with nothing to split along. When a scene is too big, CPU Lightmass (which sees the whole scene) is the answer.

**(c) CPU Lightmass** for the rest: the same map, the same quality, through the unchanged CPU path.

**Open:** run it in an editor (auto on SUITE_1 and Serre_GRP01, a forced TOOBIG, a forced failure falling back);
calibrate the constants from `gpu_vram.jsonl`; whether a pool of 32 thrashes on a big scene (the bake time says);
whether GPU first is worth it on small scenes (SUITE_1 Production: 5.5 min GPU against 45 s CPU, table above: the
owner's rule stands, the numbers are there); non-NVIDIA DXR cards are CPU under auto (no memory query).

## GPU Lightmass settings in the panel (2026-12-12)

The owner: "the most important parameters of GPU Lightmass exposed in the plugin". The Bake lighting card has a
**GPU Lightmass settings** section (operator view: USER_GUIDE "GPU Lightmass settings"); it is a front for the owner's
layer of `gpu_bake.resolve`, `intake.json` `"lighting"` `"gpu"`, nothing else. Code: `webship/panel_gpu.py` (pure: the
fields, their ranges, the pin rules, Reset), `webship/panel.py` (`_gpu_*`, `gpu_save`, `gpu_reset`), `gpu_bake.py`
(`project_layers`, `owner_pins`, `apply_reduced`). Tests: `Tests/test_panel_gpu.py`.

| Field | Intake key(s) under `"lighting"` `"gpu"` | Pins | Range (engine clamp) |
| --- | --- | --- | --- |
| GI samples | `gi_samples` | per quality | 32-65536 |
| Shadow samples | `stationary_light_shadow_samples` | per quality | 32-65536 |
| Irradiance cache | `use_irradiance_caching` | flat | On / Off |
| Cache quality | `irradiance_cache_quality` | per quality | 4-65536 |
| Cache cell size | `irradiance_cache_spacing` | flat | 4-1024 |
| Corner rejection | `irradiance_cache_corner_rejection` | flat | 0-8 |
| Leak prevention | `use_irradiance_cache_backface_detection` (new in `BASE`, Epic's default off) | flat | On / Off |
| Ray guiding | `use_first_bounce_ray_guiding` | flat | On / Off |
| Denoiser | `denoising_options` + `denoiser`: OIDN = `ON_COMPLETION` + `INTEL_OIDN`, firefly = `ON_COMPLETION` + `SIMPLE_FIREFLY_REMOVER`, None = `NONE` | flat | 3 choices |
| Volumetric quality | `volumetric_lightmap_quality_multiplier` | per quality | 1-256 |
| Volumetric cell (cm) | `volumetric_lightmap_detail_cell_size` (blank = `null` = the world's) | flat | 1-20000 |
| Compress lightmaps | `compress_lightmaps` (Auto = `null` = the world's, i.e. the bake mode's) | flat | Auto / On / Off |

Per quality = `"gpu": {"quality": {"<Q>": {...}}}`: exactly the keys `QUALITY` varies, so switching quality still
changes them unless that quality is pinned. Flat = `"gpu": {...}`, every quality (a flat write also drops a per-quality
pin of the same key). A value equal to what the quality gives without the owner layer is never written (it would freeze
the table's value), and one already pinned is removed. A bad entry raises one message naming every bad field and
nothing is written. Reset to quality removes the pins of these keys only (flat and every quality); other `"gpu"` keys
(`lightmap_tile_pool_size`, `tile_passes_in_full_speed_mode`, `mode`) and the rest of `"lighting"` stay.

**Both bake paths read it unchanged:** the panel's in-editor GPU bake and tm-step's `bake` / `testbake` / `bakelayers`
call `gpu_bake.for_project` (tm-step through `preflight`), whose owner layer is this dict. The card writes it on
Save settings and on Bake lighting (before the bake reads it), so a headless `tm-step bake` after a Save uses it too.

**The preflight against pins.** The card never writes the two `REDUCED` keys (machine bounds, not quality), so its pins
and the size preflight cannot conflict. A hand-written pin of one can: `apply_reduced` treats `REDUCED` as ceilings. A
pin at or below the reduction is kept; a pin above is lowered, the preflight wins (the alternative is a bake that runs
out of video memory), and it is never silent: tm-step's `size preflight:` line carries "your pin
lightmap_tile_pool_size 64 lowered to 32 ...", the bake session logs `WEBSHIP_GPU_BAKE PREFLIGHT your pin ...`, the
panel logs it and says it in the bake-started message.

## Density equalisation (2026-12-12)

Why: the owner's Lightmap Density view of SUITE_1 (walls green; bed, sofa, rugs, tiles blue; armchair, cabinets, shelves,
frames red). The class bands (`bake_budget.py`) size by mesh surface and class; they cannot see a lightmap layout that
uses 0.2 % of the map, nor where the engine's own ideal sits. `webship/lightmap_density.py`, step `density` (not in
`all`), menu **Light baking ▸ Equalise lightmap density**. Operator view: USER_GUIDE 6.2 / 6.3.

**The measure is the engine's.** `LightMapDensityShader.usf`: TexCoord = lightmap UV x LightMapResolutionScale x 2,
density = |ddx x ddy| of TexCoord / |ddx x ddy| of world position, i.e. texel area per cm2 (a SQUARED density),
compared with the squares of `GEngine->Min/Ideal/MaxLightMapDensity` (`LightMapDensityRendering.cpp`; BaseEngine.ini
0 / 0.2 / 0.8 texels per cm = 0 / 20 / 80 per metre). The scale is the component's resolution minus 2 when
`bPadMappings` (default on; the built path's atlas scale-bias drops the same 2 padding texels, `LightMap.cpp`), x2 in Y
for HQ lightmaps which `GetLightMapCoordinates` halves back. Ramp: under ideal green = d2 / ideal2, blue = 1 - green; over
it red = (d2 - ideal2) / (max2 - ideal2). So the view paints blue under 14.1 and red over 58.3 texels/m. A UV triangle is
affine, so per triangle density = (res - 2) x sqrt(UV area / world area), read from LOD0's render data (the lightmap
channel) with the component's world scale on the edges; per component the area-weighted P10 / median / P90. No power of
two is required anywhere in 5.9: only multiples of 4 (`StaticMeshComponent::PostEditChangeProperty`).

**Validated against the view** (SUITE_1 copy, GUI editor, view mode set by `AutomationLibrary.set_editor_viewport_view_mode`,
each component shown alone, HighResShot; the density read back from the pixels by inverting the ramp on linear channel
ratios): 9 of 9 components the right colour (3 blue, 3 green, 3 red); medians 8.1 / 3.0 / 1.4 / 16.4 / 22.5 / 23.4 / 76.2
predicted against 8.1 / 3.3 / 1.9 / 16.4 / 23.2 / 24.0 / 76.1 from the pixels (the two red at 175 read 80: the shader clamps
at max). The `viewmode lightmapdensity` console command is not reliable from Python (it toggles, and lands on whichever
viewport has focus).

**The loop:** measure, solve each out-of-band component for its median (target = the ideal, or `density_target`; band
`density_band` 0.7-1.4), held to `[min_lightmap_resolution, lightmap_max]` and the mesh's own
`min_lightmap_resolution` when the engine generates its UVs (pin `mesh_min`; a mesh where every component wants less is
repacked, `act_set_min_lightmap_res`, and re-measured); over `texel_budget_m.web` the target is lowered uniformly and the
level re-solved; apply (override + re-read), re-measure, at most 6 passes. A collapsed layout (UVs covering under 5 % of
the map, `UV_COLLAPSED`) is pinned `uv_collapsed` and not sized: SUITE_1's sofa (FLEXFORM_Edmond) would need 1024 and still
show blue, and its 64x texels would lower everyone's target through the budget (offline replay of the un-audited level:
target 20 cost 41 M texels with them sized, 19.9 M without). Collapsed and uneven (P90 / P10 over `density_spread_max`,
default 2) components are listed; `regen=True` (`WEBSHIP_DENSITY_REGEN=1`, the menu asks) regenerates them through
`bake_rules.regen_lightmap_uvs` and runs the loop again. Once it has run, intake `"lighting": {"density_sizing": "view"}`
makes `bake_budget` and `lighting._lightmap_density` keep the resolutions: an audit after the equalisation proposed 240
resizes back to the class bands before that guard, 0 after.

**Measured on a SUITE_1 copy** (2026-12-12; un-audited = the owner's screenshot state):

| State | Lightmapped | Blue / green / red (components) | Area blue / green / red | Texels |
| --- | ---: | --- | --- | ---: |
| As imported (density measured, nothing changed) | 2672 | 71 / 375 / 2226 | 55 % / 27 % / 18 % | 44.8 M |
| After `audit` (2,081 components to the volumetric lightmap: mostly objects under 0.6 m, plus 35 collapsed-UV fallbacks; class-band sizes) | 591 | 258 / 331 / 2 | 14.2 % / 85.7 % / 0.1 % | 2.57 M |
| After `density` (regen on: 244 resized, 52 meshes repacked, 2 passes) | 591 | 22 / 569 / 0 | 0.9 % / 99.0 % / 0.1 % | 3.41 M |

The step itself takes about 2 s on 591 components (28 s to measure all 2672 of the un-audited level). Left: 77 pinned
(66 at `min_lightmap_resolution` 32, green but over the band; 10 collapsed layouts that regen_uvs could not fix, e.g.
FLEXFORM_Edmond_003: PatchBuilder gave 916 islands at 2.9 % utilisation; `Rectangl*` / `Group_697` 100 % tiny islands:
fix in the source; the 32 km2 `Starting_Ground` at lightmap_max). Area shares leave out single components over
5,000 m2 (that ground plane would be 99.99 % of the area). CPU Preview bake of the result (tm-step `bake -Quality Preview`): Success, 0 errors, 17 warnings, Lightmass 9.5 s, 591 meshes stored in 5 clusters (591/2672 mappings), step 6.5 min.

**The view still shows colours after the run, on objects that are not lightmapped:** the proxy's resolution
(`FStaticMeshSceneProxy` from `GetStaticLightMapResolution`) ignores Force volumetric, so the view paints those
components by a resolution Lightmass never uses. On the copy the biggest of the 2,081 are the owner's blue sofa
(FLEXFORM_Edmond parts), cushions and cloths (`Cloth_Sha*`, `Agrupar_5/111`): collapsed layouts that the audit's regen
could not fix and sent to the volumetric lightmap, so the after captures still show them blue. Not sized here on purpose (cosmetic); open if the owner wants the view all green.
Captures before / after (start camera and its reverse) were taken on the copy.

**Open:** the 2,081 objects on the volumetric lightmap are the audit's decision (`small` etc.), not this step's; their
look is unjudged. Spread-flagged components are rare here (1): UE-generated layouts have uniform density.

## Files

| New | Role |
| --- | --- |
| `Plugins/WebShip/Content/Python/webship/bake_rules.py` | The engine, mesh and UV rules, actions, report |
| `.../bake_rules_scene.py` | Scene-level rules: geometry, lights, materials, settings, web |
| `.../bake_budget.py` | Lightmap density bands per class, texel budget levers |
| `.../bake_log.py` | Reads the bake's editor log |
| `.../testbake.py` | Numbered test bake runs and `-Compare` |
| `Tools/editor/tm_audit.py`, `tm_testbake.py`, `ws_bake_audit.py` | Step runners (audit with fixes, map copy, read-only audit) |
| `Tools/three/lightmap_audit.mjs` | Lightmap scorer (Node) |
| `Tests/test_bake_*.py`, `test_testbake.py`, `Tools/three/tests/lightmap_audit.test.mjs` | Tests on recorded facts and fixtures |
| `.../gpu_bake.py`, `Tools/editor/tm_bake_gpu.py`, `tm_bake_gpu_verify.py`, `Tests/test_gpu_bake.py` | GPU Lightmass backend (section above) |
| `.../lightmap_density.py`, `Tools/editor/tm_density.py`, `Tests/test_lightmap_density.py` | Density equalisation (section above) |

Changed: `bake_audit.py` (now a facade over the engine), `check.py`, `lighting.py` (takes its volumetric and density
decisions from the rules), `profiles.py` and `Templates/Profiles/*.json` (`"bake"`), `menu.py`, `panel.py`,
`panel_build.py`, `toolsets.py`, `Tools/tm-step.ps1`, `Tools/three/export-all.ps1`.

## Export cost (2026-12-11)

The glTF export baked materials per mesh (the exporter's default `USE_MESH_DATA`): SUITE_1, 2,672 components, 140 unique
materials, 1,367 evaluations (Color_1 x441). Two levers, measured on a copy of SUITE_1's baked map (RTX box, one run each):

| Export | Wall (editor start + load + export) | Exporter | Material evaluations | Output |
| --- | ---: | ---: | --- | --- |
| Per mesh (before) | not finished: stopped at 48 min (GPU backend run) | , | 1,367 for 140 materials | , |
| Per mesh, this copy | stopped at 11 min, unfinished | , | 162 after 11 min, Color_1 already x57 | , |
| `SIMPLE`, once per material (`options()` default) | 740 s | 695 s | 250 lines, 250 distinct materials | 324 MB, 271 materials, 173 images, 256 lightmaps |
| `--lightmaps-only` (`DISABLED`) | 44 s | 5 s | none | 300 MB, 9 images, 256 lightmaps |

The exporter has only a global bake mode (`default_input_bake_settings` sets size, filter and tiling per input
group, there is no per-material override), so `SIMPLE` is global: a material that reads mesh data (vertex colour,
world or object position, per-instance data, UV1+) is baked on a quad. `gltf_bake.scan_materials` lists them in
`scene.json` / the report, but it does not evaluate static switches: on SUITE_1 it flags 272 of 273 materials, all
instances of the two Twinmotion masters (M_TMStdOpaque, M_StdTranslucentNEW), because the masters carry
dither / triplanar / weather functions behind switches. Do not read that list as "272 broken materials"; the viewer
smoke (the textured wood renders) is the check. `WEBSHIP_GLTF_BAKE=mesh` restores the old mode. The lightmap
audit of the lightmaps-only and the SIMPLE exports is identical (same 256 nodes, same medians). Not measured:
Serre_GRP01 after the change (its before: gltf 266 s).

## Phase 2

Viewer adaptive quality, texture encoding by distance, Twinmotion effects (particles) and the rest were planned in
the plan file `i-need-an-automated-stateless-moonbeam-of-c3be708a-1437-4d46-b2b7-9e312ca1564c.md` (the session plans
folder), section "Phase 2". Each step landed with its own documentation: THREE_VIEWER.md (viewer, keys, URL parameters), USER_GUIDE.md (operator), UE_TO_WEBXR.md (the path).
