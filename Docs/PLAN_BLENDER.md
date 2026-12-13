# Plan: Blender scenes through WebShip — export, import, bake, WebXR

Status: **decided 2026-12-13** (owner: "go with your recommendations and start"): BD1–BD7 as recommended in section 8.
Built on spike SB1 (section 2), run the same day on a real Blender interior. Steps 1 and 2 started 2026-12-13.

## 1. Goal

A scene built in Blender goes through WebShip the way a Twinmotion scene does: one action (or one batch line) turns a
`.blend` into an Unreal project with a baked, audited level, then into the three.js / WebXR site and the Quest app.
Same template, same `tm-step` steps from `lighting` on, same batch, same report. What differs is only the front end:
how the scene leaves Blender and how it lands in Unreal.

Concretely:

1. **WebShip Export for Blender**, an add-on: one button in Blender, and the same code headless
   (`blender -b scene.blend -Y --python-expr ...`) for the batch. It writes a USD file, its textures and a sidecar
   (`webship_blender.json`) with what USD does not carry.
2. **A USD intake in WebShip**: import, flatten to static mesh actors, lightmap UVs, lights converted, roles tagged,
   saved. From there the existing steps run unchanged.
3. **The pipeline pieces accept a `.blend`**: the template's first-open dialog, `tm_intake` (or its Blender
   sibling), the batch job spec, the installer (Blender + the add-on), the doctor.

## 2. Spike SB1 (2026-12-13): the facts this plan is built on

Scene: Blender's own **Classroom** demo by Christophe Seux, **CC0**
(`download.blender.org/demo/test/classroom.zip`, 70 MB), opened in Blender 5.3 headless with auto-run scripts off
(`-Y`). 56 collection instances from 11 linked asset files, 854 mesh pieces after evaluation, 606k triangles, 85
materials in the old node style (Diffuse / Anisotropic / Mix shaders, procedural masks, no Principled BSDF), 4 lights,
1 camera, a rigged venetian blind (armatures, hooks, lattices), 29 meshes without a UV map.

**Export (Blender 5.3, headless):** USD 0.8 s, glTF 2.9 s.

| Into Unreal 5.9, headless | USD (`wm.usd_export` → `UsdStageImportOptions`) | glTF (`export_scene.gltf` → Interchange `import_scene`) |
| --- | --- | --- |
| Unique static meshes | **96** (instances share their mesh) | 731 (instancing lost on import) |
| Actors | 112, holding 192 mesh components | 1,920 static mesh actors |
| Materials with their image textures | **80 of 82** (41 textures) | 0: the exporter wrote no image (it reads Principled BSDF only) |
| Room size | 10.2 × 8.5 × 3.1 m, correct | same |
| Import time | 19 s | 31 s |
| Lights | all 4 + the world as a dome; intensities far too low (sun 0.25 lux) | 5, plausible candela values |
| The rigged blind | 5 skeletal meshes | 24 skeletal meshes |

**Then through WebShip (USD level):** `lighting` PASS, `audit` PASS after one fix (below), GPU bake 11 s,
`bakereport` PASS, web export PASS (36 MB site, 134 draw calls, 22 Mpix). The classroom is recognisable in the viewer,
with Blender's camera as the start point and a tour stop. Not presentable yet, for reasons that are each a
workstream below:

- **Lightmaps on 30 of 208 meshes.** Unreal's USD importer does not create a lightmap UV channel (the Datasmith import
  does); the audit sent 47 meshes to the volumetric lightmap and the rest got none. White and black patches follow.
  Lightmap audit: black share 0.158 (target < 0.03), waste 0.45.
- **Over-exposed.** Light units: USD carries Blender's watts as Unreal reads them literally.
- **Patchy walls.** The base textures came through; the layering of the old node materials (dirt masks mixed over
  paint) did not.
- **Two pipeline assumptions broke:**
  - the USD importer makes generic actors holding mesh components, while WebShip looks for `StaticMeshActor`
    (collision, zones, prep): "no mesh to build collision from";
  - `plan` reads the source's facts from the Datasmith XML and failed on a `.usdc`.
- **Saving:** the importer's actors were not written with the level by `save_current_level` alone; an explicit
  `save_dirty_packages` after the import is needed.
- **The rig** came in as skeletal meshes, which do not bake.
- **`compress`** flagged one node and one material whose size changed by more than 1 % (not yet read).

Found and fixed on the way: the bake audit divided by zero on a mesh whose UVs are all collapsed (a Blender mesh with
no UV map), commit 7d70073.

**Verdict: USD** (BD1). glTF stays the WebShip *output* format; it is the wrong *input* from Blender because it keeps
neither instancing (through Unreal's importer) nor textures of non-Principled materials.

## 2b. Progress

| Step | State | Result |
| --- | --- | --- |
| 1 B1 import core | **done** 2026-12-13 (70d2659) | Classroom: 192 StaticMeshActors, 94 of 96 meshes with lightmap UVs, 60/60 eligible components lightmapped (132 sent to the volumetric lightmap by the lighting policy), audit fallbacks 47 -> 1, lightmap black share 0.158 -> 0.100 (target 0.03: lights, step 3, are still raw USD values), compress scale check PASS (skinned nodes no longer measured) |
| 2 B2 add-on (no material bake) | **done** 2026-12-13 (be02e7c) | Classroom on Blender 5.1-5.3: 0 skeletal prims, 332 meshes all with UVs, 556 instances / 45 prototypes, sidecar prims all in the stage; panel not yet clicked in a UI; Blender 4.2 untested (not installed); lamps inside instanced collections are in the sidecar since step 3 (one row per placement) |
| 3 B1 lights + roles + sounds | **done** 2026-12-13 (5bfaf70) | Lights from the sidecar (10 rows on the Classroom: 4 + 6 placed ceiling lamps, matched to Unreal's actors by prim path, 0 unmatched), converted by one documented table (`usd_intake.convert_light`, glTF-Blender-IO's 683 lm/W cited): default `sun_matched` = lumens = W x WebShip sun lux / Blender sun W/m2 (Blender's sun lands on WebShip's 3.14 lux, every lamp keeps its ratio to it), `spec` (x683) and `scene` (x1) selectable via intake lighting `blender_light_units`; dome and sun removed so the preset's WS_Sun/WS_SkyLight drive (`keep_blender_sun` keeps the sun); roles tagged `webship-role-<role>`, grabbable to variants.json, hide deletes, the rest have no consumer; speakers to `effects.json` audio rows + WAVs + AmbientSounds (tested on a synthetic speaker). Classroom with baked materials: median luma 0.18 (lamps + fill) / 0.49 without the exterior fill, Cycles reference 0.39; export audit black 0; `lighting.drop_blender_lights` drops named lamps (the 1963 W window fill stands in for the sky in Cycles and duplicates WebShip's). Also fixed: scale_check no longer reports a node that lost same-material primitives to a merged mesh (dustBin) |
| 4 B2 material bake | **done** 2026-12-13 (f77c6a1) | Classroom: 78 of 78 materials baked in 87 s (OptiX), from cache in 2.3 s; walls, wainscot, boards, wood and chrome match the original Cycles render. Open issues resolved (worktree, not yet merged): baked PNGs written into `textures/` where the USD exporter looks, identical bakes folded into one file (Classroom export 105 MB -> 55 MB, 183 images, every one referenced once, none duplicated by name or content); per-object variation (Object Info Random / Location / Color, Object or Instancer attributes) sampled per use exactly as Cycles computes Random, grouped by k-means into at most 4 variants per pool (`--bake-variants`), one local collection copy per variant (Classroom: desks and crinkled paper, 4 variants each, 16 variant sets, bake 98 s -> 110 s, prototypes 45 -> 116, mesh prims 332 -> 404); metallic of a Glossy closure = smoothstep(0.08, 0.12) of its colour's luminance (schoolDesk_blackPlastic metallic 0 base 0.023, sc.blade and desk chrome 1); colour attributes dropped from atlas meshes; uniform atlases (dayLight_portal) keep the mesh's UVs; Blender 4.2.23 LTS: tests and Classroom PASS (fixed: removing attributes through held references deleted the atlas UV map), but its USD exporter writes collection instances as copies (0 prototypes, 838 mesh prims) |
| 5 B3 USD check reader | **done** 2026-12-13 | `check.check` dispatches on the extension (.usd/.usda/.usdc/.usdz -> `webship/check_usd.py`; Datasmith reader untouched) and returns the same facts dictionary, so `plan`, `survey` and the batch's prepare run unchanged. Facts come from the sidecar (host, version, roles, lights, materials, textures, cameras) plus the stage read by `webship/usd_stage.py` (triangles, placements, bounds, mirrored copies, duplicates): in process when `pxr` imports, else through the python Blender bundles (Unreal's has no pxr; `WEBSHIP_BLENDER_PYTHON` overrides), else sidecar + file size, flagged (`stage_read`, issue `usd-stage-unread`). Classroom: 348 meshes, 860 placed (556 instances of 45 prototypes), 1.20 M triangles exact, interior (100 %). Test: `Tests/test_usd_check.py` |
| 6 B4 pipeline wiring | **done** 2026-12-13 | `blender_intake.py` takes a `.blend` (Blender headless `-b -Y`, `export_blend.py`, WEBSHIP_BLENDER_EXPORT/BAKE lines echoed; export to `<data_root>\exports\<Name>` unless `--out`; `--export-only --result` for the batch; `--drop-blender-light` writes `lighting.drop_blender_lights`); `machine.json` `blender_exe` (else the newest 4.2+ in Program Files) in machine.py/machine.ps1, reported by the machine report; template `.uproject` enables USDImporter (editor-only; **the template must be rebuilt** to ship it); first-open dialog + WebShip > Setup > Import Blender scene (.blend / .usd / .usdc, Slate-tick watcher, import in the open editor); batch job `tm` may be a `.blend` (export stage on a `blender` slot with its own timeout, then `blender_intake.py --usd`) or `.usd(c)`, inbox picks them up; `Install-WebShip.ps1` installs Blender (winget, optional) and the add-on into each Blender 4.2+. Classroom `.blend` through `blender_intake.py --project BlendSpike --replace`: Blender export PASS, import 248 StaticMeshActors, 152 of 152 meshes with lightmap UVs |
| 7 B5 docs | **done** 2026-12-13 | Manual chapter 4b "Preparing a Blender scene" / "4 bis. Préparer une scène Blender" (EN + FR, for artists: add-on install and panel, headless route, metric units, Principled BSDF and the automatic bake, UV maps, roles, cameras, speakers, linked libraries, frozen rigs, light conversion and `blender_light_units` / `keep_blender_sun` / `drop_blender_lights`, importing into Unreal, batch, troubleshooting table); `Docs/INSTALL.md` (Blender, winget, add-on); README line. `Tools/batch/README.md` and `Tools/blender/README.md` checked against the code. Tests without Unreal were written with their steps (`Tests/test_usd_intake.py`, `Tests/test_usd_check.py`, `Tools/blender/tests/`) |
| 5b Exporter additions for the source check | **done** 2026-12-13 | The check asked for four sidecar additions (fields only, schema stays 1, old sidecars still read): `stats` (meshes / triangles unique, triangles placed with instances multiplied, placed copies, per-block triangles) and per object `triangles`, `position_m`, `bounds_m` (world box, metres; an instance object lists its `parts`, one per prim written under it) so a check without the stage is exact (`facts_from` = stage / sidecar / estimate); cameras `position_m` + `rotation_deg`; objects `mirrored` (negative world determinant) and `mirror_ok` (custom property `webship_mirror_ok` on the object or a collection, or `mirror_ok` in a collection name: info, the rest stay warn); materials `opacity` (`{constant}` or `{texture, min, mean}`, UV and mesh bakes, Principled Alpha, fallbacks 1.0) feeding the glass detection. Classroom (Blender 5.3): check with the stage read and without it give the same facts (420 meshes, 860 placed, 1 197 816 triangles, camera, 5 glass materials, 27 mirrored, all unmarked so still warn) |

## 3. Target architecture

```
Blender (.blend)                         WebShip toolkit                          Unreal 5.9 (headless)
  WebShip Export add-on  ──USD + textures + webship_blender.json──►  blender intake  ──►  USD import + flatten +
  (button, or blender -b -Y)                                         (Tools/blender_intake.py)   lightmap UVs + lights
                                                                                          + roles + save
                                                                                              │
                                              existing: tm-step lighting → audit → effects → start → bake →
                                                        bakereport; export-all.ps1; batch; report
```

The sidecar, `webship_blender.json`, is the contract between the two halves (versioned, `"schema": 1`):
- `blender` (version), `scene`, `units` (system, scale_length), `exported_at`;
- `objects`: per exported prim path, the WebShip `role` (from a collection name or a custom property
  `webship_role`: `vegetation`, `glass`, `people`, `grabbable`, `backdrop`, `hide`) and `frozen_from_rig`;
- `lights`: per light, Blender type, power in W (W/m² for the sun), colour, size / spread, so the import converts
  them instead of trusting USD's numbers;
- `materials`: per material, `principled` / `baked` / `fallback`, and for baked ones the texture set written;
  `opacity`; `glass` (a baked Glass / Refraction BSDF) and `transmission` (0..1, optional: a Principled's Transmission
  Weight, 1 for baked glass), which the Materials step reads to make WebShip glass (`webship/usd_glass.py`);
- `cameras`: names, with the active one first (start point and tour);
- `sounds`: Blender **Speaker** objects (file, volume, distance), the Blender counterpart of Twinmotion's sound
  emitters, in the same row format as `effects.json` audio (`tmsounds.audio_row`).

## 4. Workstreams

### B1. USD intake in Unreal (the largest quality gap)

`webship/usd_intake.py` + `Tools/blender_intake.py` (the Blender sibling of `tm_intake.py`; same `finish()`):
- import with `UsdStageImportOptions` (actors, geometry, materials; no skeletal, no level sequence; merge identical
  slots), then **`save_dirty_packages`**, and re-read the level from disk to prove it (check the effect, not the call);
- **flatten** every non-`StaticMeshActor` mesh component into a `StaticMeshActor` (world transform, mesh, material
  overrides, label from the prim name, the USD hierarchy as the World Outliner folder), Static mobility; lights and
  cameras stay their own actors;
- **lightmap UVs** on every imported static mesh: generate into channel 1 with the build settings Datasmith uses
  (`generate_lightmap_uvs`, `min_lightmap_resolution`, destination index 1, lightmap coordinate index 1), so the
  existing bake audit and density steps find what they expect. Gate: ≥ 95 % of the meshes get a lightmap UV channel,
  and every component the lighting policy leaves lightmappable bakes a lightmap (the policy sends small and dense
  detailed objects to the volumetric lightmap by design, for Datasmith scenes too: 132 of the Classroom's 192);
- **lights** from the sidecar: point / spot / area in lumens from Blender watts, sun in lux, with one documented
  conversion table (BD2); colour kept; the world dome replaced by WebShip's sky (as for Twinmotion: the
  `lighting` preset drives sun and sky unless the sidecar says `keep_blender_sun`);
- **roles** from the sidecar to the tags WebShip's rules already read (vegetation, glass, grabbable, backdrop...);
- **sounds** to `effects.json` audio rows with their files under `WebShip/audio`, so the existing viewer step plays them;
- intake.json: `source` (the `.blend`), `host: "Blender"`, `blender_version`, `map`.

### B2. WebShip Export add-on for Blender

`Tools/blender/webship_export/` (a Blender 4.2+ extension, `blender_manifest.toml`), one module for the UI and one
for the work, so headless and button run the same code:
- works on the open file **in memory** and never saves the user's `.blend`;
- **auto-run scripts off** for every headless run (`-Y`): a downloaded `.blend` can carry Python;
- **materials**: Principled BSDF materials export as they are; any other material is **baked to textures** in Cycles
  (base colour, roughness, metallic, normal; resolution from the material's world size, capped) on a duplicate, so
  the USD preview surface gets plain textures. A material that cannot be baked (no UVs, volume) falls back to its
  base colour and is listed (BD3);
- **geometry**: rigs, hooks and lattices **frozen** at the current frame into static meshes (BD6); curves and text to
  meshes; a UV map added to meshes that have none (smart project), so the colour bake and Unreal's lightmap UVs have
  a source;
- **export**: `wm.usd_export` with instancing on, render evaluation, lights, cameras, textures copied; every
  argument checked against the operator's own property list (the spike found `export_textures` and
  `visible_objects_only` gone in 5.3), unknown ones reported, not silently dropped;
- writes the sidecar and an export report (what was baked, frozen, given a UV map, skipped).

### B3. Source facts for `plan` (and `check`)

`check.py` learns a second reader: for a USD source with a sidecar it returns the same facts dictionary the
Datasmith reader returns (meshes, instances, triangles, materials, textures, lights, cameras, host), so `plan`,
`survey` and the batch's prepare stage run unchanged. The Datasmith reader is not touched.

### B4. Pipeline: template, batch, installer, doctor

- the template's first-open dialog and **WebShip ▸ Setup** accept a `.blend` (exported through the add-on headless)
  or a `.usd`/`.usdc` already exported;
- batch job spec: `tm` may be a `.blend`; the export stage runs Blender headless (resource slot `blender`, timeout),
  then `blender_intake.py`;
- installer: Blender (winget `BlenderFoundation.Blender`, optional unless the role exports Blender scenes), the
  add-on installed into every Blender 4.2+ found, `machine.json` gains `blender_exe`; doctor checks both;
- the WebXR template enables `USDImporter` (the spike had to add it by hand).

### B5. Docs and tests

- manual (EN/FR) chapter **"Preparing a Blender scene"**, written for artists: Principled BSDF when possible (or let
  the add-on bake), roles by collection, cameras become tour stops, speakers become sounds, metric units,
  what is frozen; plus the troubleshooting rows;
- `Docs/INSTALL.md` (Blender + add-on), `Tools/batch/README.md` (`.blend` jobs);
- tests without Unreal: sidecar schema, light conversion table, role mapping, the facts reader (a small USD fixture);
  tests in Blender headless (`blender -b -Y --python tests`): a generated scene with one Principled and one
  non-Principled material, a rigged object, a mesh without UVs, a speaker.

### B6. Validation

Three scenes, each through the full batch:
1. **Classroom** (CC0, old materials, linked libraries, a rig): the hard case.
2. **A modern Principled interior** (to be chosen: CC0 or CC-BY, Blender 4.x): the common case.
3. **Barcelona Pavilion** (`download.blender.org/demo/test/`, 2015; licence to confirm before publishing anything
   from it): an older architectural file.

Acceptance, per scene: lightmap UVs on ≥ 95 % of meshes and every eligible component lightmapped; lightmap audit black share ≤ 0.03; no skeletal mesh
left; instancing ratio (unique meshes / mesh components) within 10 % of Blender's; exposure within one stop of the
owner's reference view; the owner's look in the viewer and in the headset.

## 5. Order, size and gates

| Step | Work | Size | Gate |
| --- | --- | --- | --- |
| 1 | B1 import core: import + save proof + flatten + lightmap UVs | 1.5 d | Classroom: ≥ 95 % with lightmap UVs, every eligible component lightmapped, audit and bake PASS |
| 2 | B2 add-on: export, freeze rigs, UV maps, sidecar (no material bake yet) | 1.5 d | Classroom headless export reproducible; sidecar valid |
| 3 | B1 lights + roles + sounds from the sidecar | 1 d | exposure within one stop on the Classroom |
| 4 | B2 material bake | 1.5 d | Classroom walls match Blender's look (owner) |
| 5 | B3 facts reader | 0.5 d | `tm-step -Step all` from `plan` on the Classroom |
| 6 | B4 template, batch, installer, doctor | 1 d | a `.blend` job through `webship-batch.ps1` end to end |
| 7 | B5 docs + tests | 1 d | manual EN/FR, tests green |
| 8 | B6 validation on three scenes | 1 d | acceptance above; one consolidated report |

About 9 days. Steps 1 and 2 can run in parallel (Unreal side and Blender side touch different files).

## 6. Execution

As the earlier plans: an orchestrator writes the briefs, reviews every diff, runs the gates, commits; agents by
difficulty (opus: the material bake and the lightmap UV generation against Unreal's behaviour; sonnet: the
import/flatten, the sidecar, the facts reader, the pipeline wiring, the docs; haiku: mechanical test fixtures).
Unreal runs are serialised (one headless editor per project); Blender runs can go in parallel.

## 7. Risks

- **Blender's Python API moves** between versions (two USD export options disappeared by 5.3). Mitigation: arguments
  checked against the operator's property list at run time; the supported versions tested headless (BD4).
- **Unreal's USD importer behaviour** (the save quirk, actor shapes) can change with an engine update. Mitigation:
  the import proves its result by reading the saved level back.
- **Material bake time** on big scenes. Mitigation: bake only non-Principled materials, resolution from world size,
  a cache keyed on the material's node tree.
- **Linked libraries** missing on another machine (the Classroom links 11 files). Mitigation: the add-on lists
  missing libraries and stops before exporting a scene with holes.
- **Licences** of test and client scenes: Blender demo files vary (CC0 to CC-BY-SA); nothing is published from a
  scene whose licence is not confirmed.

## 8. Decisions (taken 2026-12-13: the recommendations below)

| # | Decision | Recommendation |
| --- | --- | --- |
| BD1 | Input format from Blender | **USD** (spike SB1: instancing and textures kept; glTF lost both) |
| BD2 | Light intensities | **Convert Blender's lamps physically** (one documented table); sun and sky from WebShip's lighting preset by default, Blender's sun only when asked (`keep_blender_sun`) |
| BD3 | Non-Principled materials | **Bake them to textures in Blender**, automatically; report what was baked. (Alternative: require Principled and only report: less work, artists must fix scenes) |
| BD4 | Blender versions | **4.2 LTS and newer** (extension format); tested headless on 4.2 LTS and the newest installed |
| BD5 | Add-on distribution | **In the toolkit**, installed by `Install-WebShip.ps1` into each Blender found |
| BD6 | Rigged / animated objects | **Frozen at the current frame** into static meshes (they bake); animation out of scope |
| BD7 | Where to start | Steps 1 and 2 in parallel, Classroom as the test scene, the modern Principled interior chosen before step 8 |

## 9. Out of scope

Live link between Blender and Unreal (Send2UE-style), animation and skeletal export, Blender-only render effects
(EEVEE bloom, Cycles volumes, the Classroom's dust and light-shaft scenes), Grease Pencil, geometry-nodes simulations.
The Unreal Quest app route (WebShipXR) is unchanged: it takes the same Unreal level.
