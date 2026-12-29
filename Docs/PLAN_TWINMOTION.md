# Plan: Twinmotion → UE 5.9 → web + Quest (WebShip milestone M6, "Twinmotion intake")

> **Status, end of 2026-11-12** (details in HANDOFF_ARCHIVE.md, how-to in USER_GUIDE.md chapter 6):
> - Done on Desert:
>   - Phase 0 and steps 1–7: import, survey, optimize, materials, lighting, horizon, start, VR.
>   - Each step is headless through `Tools\tm-step.ps1`, except the horizon, which runs in the editor.
>   - First web and Quest builds: running.
> - Changes from this plan, decided with the user:
>   - **Import:** the user gives a `.tm`, and WebShip opens it in Twinmotion. One manual export remains (Twinmotion can't be scripted).
>   - **Optimize:** a **zone strategy** for landscapes (play / mid / far); the Quest horizon is a panorama.
>   - **Lighting:** exteriors are **lit dynamically, without a bake**; interiors keep the bake.
>   - **Materials:** re-parented to generated masters that keep Twinmotion's parameter names, instead of substitution tables.
>   - **Instancing:** into a generated Blueprint, because actor duplication crashes headless.
> - Not done:
>   - the panel's Import page;
>   - the step 8 budget lines in `WebShipReport.txt`;
>   - `Tests\test_m6_intake.py`;
>   - an interior scene;
>   - `test001.tm`;
>   - the headset check.

## Context

WebShip already ships an existing Unreal scene as a web build (Wasm/WebGPU) and a Quest 3 APK (Vol3: web 298 MB,
APK 275 MB). The user now wants to start from **Twinmotion** projects (interiors first, then exteriors). Twinmotion
scenes aren't ready for either target:
- they rely on real-time lighting (Lumen);
- they have heavy meshes and vegetation;
- they use Twinmotion materials, a dynamic sky, and nothing for navigation.

**Decided with the user:**
- **Import route:** WebShip recommends it (see below).
- **Projects:** a new Unreal project per Twinmotion scene.
- **Workflow:** guided steps. Each step is a button with a report; the user checks it before the next step.
- **Variants:** Twinmotion 2025.x, no variants used.
- **First test:** a Twinmotion sample scene (an interior).

**Facts established (read-only survey, 2026-11-12):**
- **No `.tm` importer in UE 5.9** (no registration anywhere). The only route is to export from
  **Twinmotion 2025.2** (installed: `C:\Program Files\Epic Games\Twinmotion2025.2`, which runs on UE 5.6.1) to
  **Datasmith `.udatasmith`**. FBX and GLB are fallbacks.
- **Twinmotion has no command line**, so the export stays a manual step (documented and checked).
- **Datasmith import is scriptable:**
  - `unreal.DatasmithSceneElement.construct_datasmith_scene_from_file(path)`, then `.get_options()`, then
    `.import_scene("/Game/...")`.
  - Options (`DatasmithImportOptions`): `scene_handling`, `include_*`, and `static_mesh_options` with
    `generate_lightmap_u_vs`, min/max lightmap resolution and `remove_degenerates`.
  - The scene can be inspected before import: meshes, materials, textures, lights, cameras, metadata.
- **Helpers:**
  - `DatasmithStaticMeshLibrary.setup_static_lighting(...)` and `compute_lightmap_resolution(...)`.
  - `DataprepOperationsLibrary`: `set_lods`, `set_simple_collision`, `substitute_material(s_by_table)`,
    `set_mobility`, `consolidate_objects`, `resize_textures`, `set_nanite_settings`. Callable from Python once the
    plugin is loaded. Its header is Private, so this must be confirmed in the spike.
- **Plugins:** DatasmithImporter (off by default; pulls in DataprepEditor, VariantManager and InterchangeEditor).
  DatasmithContent is on by default and is a runtime plugin.
- **Samples:** `Twinmotion2025.2\...\DefaultScene\DefaultScene.tm`. User projects also exist on disk:
  `D:\Scenes\MyScene.tm` and `D:\Scenes\test001.tm`.
- **The existing pipelines need what Fab scenes already had:**
  - lightmap UVs;
  - authored LODs (Nanite off; Quest has to budget 1.1 M triangles);
  - a PlayerStart;
  - no sky spheres or backdrops inside the importance volume;
  - materials that compile for the mobile tiers;
  - baked lighting and fixed exposure (RUNBOOK §13.4–13.6).
- **Not ported to `webship/*.py` yet (the M4 ports):** baked-lighting setup, importance-volume fit, quality preset,
  exposure, Nanite off, `apply_web_profile`. They are scripts in `webproject\Scripts` and
  `ArchvizInteriorvol3\Scripts`. This plan ports them, since the Twinmotion path needs them.

## Approach (recommended)

**Twinmotion 2025.2 → Datasmith export → a new WebShip project → guided Python steps → existing builds.**
- Plain Python, not Dataprep recipe assets. This keeps the "thin wrappers over plain Python" rule; recipes are
  binary graphs that are hard to review and version.
- The few Dataprep and Datasmith library functions that do the job well are called directly.
- Each project's choices live in a text spec, `<Project>/WebShip/intake.json` (like `variants.json`): source file,
  budgets, delete and merge rules, material substitutions, start camera.

### Phase 0: spike (go/no-go, ~1 day), on the Twinmotion sample interior
1. **Export (user):** in Twinmotion, export the sample to Datasmith. Document the exact export settings.
2. **Import (headless):** import into a scratch project. Record:
   - meshes, triangles, instances;
   - materials (which parents: Datasmith's own masters or Twinmotion-specific ones);
   - textures;
   - lights (types), cameras, metadata keys;
   - what's lost (sky, vegetation wind, Twinmotion weather).
3. **Python access:** confirm `DataprepOperationsLibrary` and `DatasmithStaticMeshLibrary` can be called from
   Python.
4. **Cook check:** a cook for Wasm and Android finds every material that fails on the mobile tiers.
5. **Measure** the Datasmith plugin set in a web build, using the existing receipt and never-cook checks.

Output: a "Twinmotion facts" section in HANDOFF, then a go/no-go on the steps below.
**Fallbacks:** GLB through Interchange; Datasmith from the source CAD/BIM file, for example the Rhino file next to
`simu_twin.tm`.

### Step 1: new project ("WebShip ▸ New project from Twinmotion…", plus `Tools/new-project.ps1`)
- **Generate** a minimal C++ project: `.uproject`, `Source/<Name>` module and Target files (as for `WebShipHost`),
  and `TargetPlatforms` Win64, Android, Wasm.
- **Compile** with `Build.bat <Name>Editor`.
- **Install WebShip:** reuse `install-into-project.ps1`.
- **Datasmith plugins** go in as **`TargetAllowList ["Editor"]`**: DatasmithImporter, DataprepEditor,
  VariantManager and Interchange editor parts. DatasmithContent stays a runtime plugin, because imported assets
  reference it.
- **Baked-lighting config** (RUNBOOK §13.4, `apply_web_profile`, ported now):
  - GI None, `AllowStaticLighting`, SSR, reflection capture resolution 512;
  - the Wasm tier settings and texture caps.
- **Quest profile:** reuse `config.apply_quest_profile`.
- **Desktop walk mode for the web:** copy the engine's FirstPerson template pack into the project, the same way
  `copy_xr_content` copies the XR packs. Its game mode goes in `DefaultEngine`; the Quest config already overrides
  it with the VR game mode.

### Step 2: import ("Import Datasmith")
- **New:** `webship/intake.py`, with `import_datasmith(udatasmith, dest="/Game/TM/<name>", map_name)`.
- **Options:** new level, geometry, materials, lights and cameras on; animation off; `generate_lightmap_u_vs` on;
  lightmap resolution 64–1024; `remove_degenerates`.
- Writes `intake.json` and an **import report**: counts, triangles, the heaviest meshes, texture megabytes,
  materials by parent, lights by type, cameras, and the scene bounds.

### Step 3: survey and budgets (read-only report, red/orange/green against targets)

| | Quest 3 | Web |
| --- | --- | --- |
| Triangles placed (LOD0) | ≤ ~1 M | ≤ ~2–3 M |
| Draw calls (mesh × material) | ≤ ~400 | ≤ ~1500 |
| Textures (after caps) | ≤ ~150 MB | ≤ ~150 MB |
| Lights | stationary overlap ≤ 4 | stationary overlap ≤ 4 |
| Problem materials | | |
| Instance counts per mesh | | |
| Objects to drop | sky domes, tiny objects | sky domes, tiny objects |

Reuses the logic of `Tools/editor/quest_mesh_survey.py` and `vr.survey_materials`, moved into
`webship/survey.py`.

### Step 4: clean and optimize (`webship/prep.py`; each operation in one undo transaction, with a report)
- **Delete:** objects below a size or triangle threshold, hidden helpers, and Twinmotion sky domes (all rules
  in `intake.json`).
- **Instancing:** repeated meshes (furniture, vegetation, tiles) become Instanced/HISM components. Datasmith gives
  one actor per instance, which costs one draw call each. This is the biggest Quest win.
- **Merge** small static props per room or material where instancing doesn't apply.
- **LODs:** `set_lods` reduction on meshes over N triangles. Quest/web minimum LOD per platform with
  `set_minimum_lod_for_platform` (the 5.9 API). Nanite off: port `disable_nanite.py`.
- **Collision:** floors and walls simple or complex-as-simple (teleport and walking); props none or box.
- **Mobility** Static everywhere except grabbables.

### Step 5: materials (`webship/materials.py`)
- **Generate** a small WebShip master-material set in the project with `MaterialEditingLibrary`: opaque PBR,
  glass, foliage (masked, two-sided), emissive. Generated by code, not stored as binary.
- **Substitution table** (Twinmotion parent → WebShip master, keeping textures and parameters), via
  `substitute_materials_by_table`, or by our own code if parameters need remapping.
- **Rules:** glass without refraction; no virtual textures (they failed on Quest with Vol3's sofa); textures above
  4K resized at the source (`resize_textures`).
- **Compile check:** the Phase 0 cook check becomes a button. It runs a short cook and lists the materials that
  fail.

### Step 6: lighting (`webship/lighting.py`, ports of the existing scripts)
- **Port:**
  - `setup_baked_lighting.py` (Vol3 version, with the backdrop filter);
  - `fix_importance_volume.py`;
  - `improve_lighting_quality.py`;
  - `fixed_exposure.py`, kept within `[v−12, v+8]`.
- **Exteriors:**
  - Twinmotion's sky doesn't come across, so add an unlit HDRI sky sphere outside the importance volume;
  - directional and sky light Stationary;
  - sky light captured, not real-time.
- **Interiors:** lights Static.
- **"Bake" button:** `LevelEditorSubsystem.build_light_maps(Production)` with CPU Lightmass (GPU Lightmass: an opt-in
  backend since 2026-12-11, PLAN_BAKE_AUDIT "GPU Lightmass backend"), then a check:
  - `_BuiltData` size (alert above ~150 MB);
  - lightmap UV overlap warnings in the log.

### Step 7: start and navigation
- PlayerStart from a Twinmotion camera the user picks (`intake.json`), dropped to the floor and tagged `VR`.
- NavMesh bounds (`vr.ensure_navmesh_bounds`) and the VR game mode (`vr.setup_from_spec`, with no variant groups).
  Grabbables optional.

### Step 8: ship
- Existing `webship.ps1 -Target Web | Quest`, with all current checks: stage, never-cook, XR receipt, size report.
- Add budget lines to `WebShipReport.txt`.
- Headset test once ADB works (still blocked on developer mode).

### Panel and docs
- A new **Import** page in the WebShip panel: one row per step (status dot, last report, button, "open report").
  Step state is kept in `intake.json`. Builds stay on the Ship page.
- `USER_GUIDE.md` gets a "From Twinmotion" chapter: export settings, steps, budgets, what doesn't transfer.
- HANDOFF and CLAUDE.md get the Twinmotion facts and rules.

## Files

| | Files |
| --- | --- |
| **New** | `webship/{intake,survey,prep,materials,lighting,newproject}.py`, `Tools/new-project.ps1`, `Templates/Project/` (uproject/Source/Config templates), `Tests/test_m6_intake.py` |
| **Changed** | `webship/config.py` (`apply_web_profile`), `menu.py` and `panel.py`/`panel_build.py` (Import page), `vr.py` (start from camera), `webship_report.py` (budget lines), `Docs/USER_GUIDE.md`, `Docs/HANDOFF.md`, `CLAUDE.md` |

**Reused as is:** `config.apply_quest_profile`, `project.restrict_xr_plugins` / `ensure_plugin_entry`,
`vr.ensure_navmesh_bounds` / `setup_from_spec` / `draft_variants`, `webship.ps1`, `webship_report.py`, the
panel/menu framework, and `install-into-project.ps1`.

## Verification
1. **Phase 0:** the import report from the sample. The cook check lists material failures. Web receipt and
   never-cook checks stay OK with the Datasmith plugins enabled editor-only.
2. **`Tests/test_m6_intake.py` (headless):** imports a small checked-in `.udatasmith` fixture, made from the
   sample, into a temp project. It asserts lightmap UVs exist, instancing cut actor count, LODs were set, the
   material substitutions applied, and an importance volume and PlayerStart exist.
3. **End to end on the sample interior:**
   - new project → import → steps 3–7 → bake;
   - `webship.ps1` Web Development + Shipping and Quest Shipping;
   - all checks OK and budgets green;
   - a visual check in the web build (`stat fps`, `stat unit`).
4. **The same on an exterior:** `D:\Scenes\test001.tm` exported by the user.
5. **Quest:** the 72 Hz check on the headset when ADB is available.

## Order and rough size
Phase 0 spike (1 d) → steps 1–2 (2 d) → 3–4 (3 d) → 5 (2 d) → 6 (2 d, ports) → 7–8 + panel/docs (2 d) →
exterior pass (2–3 d).
