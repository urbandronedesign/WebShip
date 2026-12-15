# Plan: baking Blender scenes in Cycles, headless, triggered from WebShip

Status: **decided 2026-12-13** (section 8): the owner chose baking in Blender with Cycles and a Blender plugin for that workflow, after the six-way comparison (6c results); the other decisions follow the recommendations. Spike SB2 (Cycles lightmaps + Unreal preview on
the Classroom, `E:\UE5Projects\BlendCycles`) is done: section 2. Builds on [PLAN_BLENDER.md](PLAN_BLENDER.md) (USD intake, WebShip Export add-on, sidecar, material bake).

## 1. Goal

The best light a Blender scene can have on the web and in the Quest app: **the lighting the artist set up in Blender,
rendered by Cycles**, baked into lightmaps, with the WebShip quality controls around it. WebShip (the panel, the menu,
`tm-step`, the batch) starts the bake; Blender runs headless; the result goes into the existing web export and the
native Quest app, and an Unreal preview map shows it for review.

Two promises:
- **Fidelity to Cycles.** Every bake is judged against a Cycles render of the original `.blend` from the same camera
  (owner's rule). The Lightmass bake stays as the fallback and the A/B reference.
- **No hand work in Blender.** The artist does not unwrap, bake or pack anything: WebShip prepares a temporary copy
  of the scene in memory and never saves the `.blend`.

## 2. Facts this plan rests on

- **Unreal cannot use outside lightmaps** in its lighting system: Lightmass writes them into the map's built data.
  So Cycles lightmaps serve the **web export and the native Quest app** (webxr-to-native runs the same viewer), and an
  **Unreal preview map** (unlit material: base colour × Cycles lightmap on the lightmap UV) for review. The Unreal
  level and the Unreal Quest app (WebShipXR) keep Lightmass.
- **The viewer already decodes Unreal's HQ lightmap format**, directional (coefficient 0: log luminance + colour,
  coefficient 1: dominant direction, `Tools/three/viewer/lightmap_decode.js`), per-node scale/bias into shared
  atlases, instanced copies through a data texture, and light layers (`light_layers.js`). If Cycles results are
  **encoded into the same format**, the viewer, light switches, compression and the Quest app need no new path.
- **Cycles bakes per object** into an image on a UV map. It has no directional bake, no per-instance tiles and no
  adaptive sampling for bakes; it has OptiX, light linking (Blender 4.0+), and OpenImageDenoise.
- From spike SB1 and the Blender plan: the add-on already freezes rigs, adds missing UVs, bakes non-Principled
  materials, writes a sidecar, and runs on Blender 4.2 LTS to 5.3. The Classroom has 56 collection instances, 860
  placed meshes, 1.2 M triangles.
- **Spike SB2 (2026-12-13): it works end to end, and the Cycles bake is the closest to the Cycles render.** Classroom,
  Blender's own lights (sun, the window-portal emission, the exterior fill). Side-by-side:
  `<data_root>\exports\ClassroomCycles_spike\side_by_side.png` (+ `.json`), all from `renderCam`, 1280x720.
  - The 56 instancers were realised into 838 mesh objects (827 receive light); one shared lightmap UV, `WSLightmap`,
    made in Blender and used by Unreal as its lightmap channel (238 meshes, no UV generation) and by the viewer.
  - Bake times in Blender: lightmap UVs 90 s, Cycles bake **12 s** (OptiX, 256 spp, one 4096 atlas at 64 texels/m,
    8.3 M texels used), denoise 5 s. GPU Lightmass on the same UVs: 1.4 min, 766 / 766 components lightmapped.
  - Encoded into Unreal's HQ lightmap format and injected into `scene.glb`: **the viewer needed no change**. Site
    35.7 MB with Cycles lightmaps against 27.5 MB with Lightmass (one 4096x8192 HQ atlas; 2k atlases needed for Quest).
  - Median luminance: Cycles render 0.129; viewer with Cycles lightmaps 0.112 (-0.2 stop) and visually the closest,
    sun patches and soft window light included; Unreal unlit preview 0.183 (+0.5 stop, diffuse only, chrome white);
    Lightmass is harsher (blown windows, hard sun) because WebShip's lighting step adds the HDRI sky light and
    re-aims every directional light to the HDRI sun even with `keep_blender_sun` (hdri.py), and Lightmass cannot see
    the window-portal emission that is Cycles' sky: the two bakes did not see the same lights.
  - Defects on every Unreal and viewer panel: pinned papers lose their alpha (black patches), thin alphabet letters;
    black stripes on the window frames in the Unreal preview only (not investigated).
  - Spike code (uncommitted, worktree `agent-a6290ddec08b19e76`, `Tools/blender/spike_cycles_bake/`): the Blender bake,
    the Unreal import / preview / capture, the HQ encode and the glb inject. The Unreal preview map is
    `/Game/Maps/Classroom_CyclesPreview` in `E:\UE5Projects\BlendCycles` (unlit: base x lightmap, per-component scale/bias).
  - Needed for a real feature: keep instancing (bake per placement into atlas tiles), several 2k half-float atlases,
    alpha-aware receivers, Cycles' diffuse-colour pass as the albedo, the lightmap channel from the USD behind an
    intake key, a first-class inject step matched by object (1 of 766 actors did not match by label), HQ encode with
    UVW scale 3 (2 clipped 1.9 % of texels), the directional term (lost today: constant 0.6).

## 3. Do we need a Blender plugin?

**Yes, and we already have it: the WebShip Export add-on grows into "WebShip for Blender"**, one extension with three
modules sharing one code path for the button and for headless runs:

| Module | Does | Status |
| --- | --- | --- |
| `export` | USD + sidecar, rigs frozen, UVs added, roles, lights, cameras, speakers | done (Blender plan steps 2-6) |
| `material_bake` | non-Principled materials to PBR textures | done (step 4) |
| `light_bake` (new) | lightmap UVs, light bake in Cycles, encode, pack, layers | this plan |

Scene preparation has to run inside Blender: realising instances, packing lightmap UVs, reading Cycles lights and
light linking, rendering with Cycles. A standalone script would duplicate the add-on; a second add-on would split
one contract in two. The UI part stays small: a **WebShip** sidebar panel with *Export*, *Bake preview* (a quick,
low-sample bake viewed in Blender's own viewport, so the artist can judge lightmap resolution before the long bake),
and role tags. Everything else is driven by WebShip.

## 4. Architecture

```
Unreal editor (WebShip panel / menu)  ─┐
tm-step.ps1 -Step cyclesbake            ├─► Tools/blender/bake_blend.py job.json ─► blender -b -Y scene.blend
batch stage "cyclesbake" (slot gpu)    ─┘        (the same runner pattern as export_blend.py / blender_intake.py)
                                                         │
                         WebShip for Blender: light_bake │  prepare (in memory) → lightmap UVs → bake (OptiX)
                                                         │  → denoise + dilate + stitch → encode UE HQ → pack
                                                         ▼
          <Project>/WebShip/cycles/  lightmaps (KTX2 later), bake.json (atlases, per-node scale/bias, layers, stats)
                                                         │
   export-all.ps1 step "cyclesmaps": swaps the lightmaps of scene.glb / scene_c  ─►  viewer, native Quest app
   Unreal: /Game/Maps/<map>_CyclesPreview (unlit preview material)                 ─►  review in the editor
```

- **Contract: `job.json` in, `bake.json` + `WEBSHIP_BLENDER_LIGHTBAKE PASS|FAIL` out**, as for the export. The job
  names the `.blend`, scene, quality preset, texel density bands (the profile's `bake` key), layers, output folder,
  device. Progress lines (`WEBSHIP_BLENDER_PROGRESS n/N object`) let the Unreal panel show a progress bar through
  the same Slate-tick watcher the Blender import uses.
- **Same lightmap UVs everywhere.** The light bake makes the lightmap UV channel (`WSLightmap`) in Blender, the USD
  carries it, and the Unreal intake uses it as the lightmap channel instead of generating one. Lightmass and Cycles
  then bake into identical layouts, the A/B is exact, and the web export swaps textures without touching geometry.
- **Where it runs:** the build node's GPU slot (shared with GPU Lightmass: one GPU bake at a time), or the artist's
  workstation from the panel.

## 5. Bake quality: what "best" means and how each part gets there

| Part | Approach |
| --- | --- |
| What is baked | **Irradiance**: Cycles DIFFUSE, direct + indirect, colour off, linear float (EXR), so materials stay sharp in the viewer and lightmaps can be lower resolution than textures |
| Directional detail | Normal maps and bevels must react to baked light, as with Unreal's HQ lightmaps. Three extra bakes against the tangent-space basis normals (radiosity normal mapping), fitted to Unreal's coefficient 1 (dominant direction): the viewer decodes it already |
| Lightmap UVs | Blender's exact-shape island packing, margin from the resolution (2+ texels), one UV per mesh data block; texel density per class from the profile bands (structure 16-40 texels/m, props 8-20, ...), the same rules as the bake audit |
| Instances | Geometry stays shared; **each placement gets its own atlas tile** (per-node scale/bias, as Unreal does). For the bake, placements are realised in the temporary copy and their UVs offset into their tile |
| Noise | High samples (preset: Preview 64, Production 512, Final 2048), OptiX, then OpenImageDenoise guided by baked albedo and normal (also in UV space), the existing WebShip lightmap denoise as a second pass |
| Seams and bleeding | Dilation into the margin, seam stitching (average texels across UV seams of the same edge), lightmap audit on the result |
| Glass, cut-outs, emissive | Glass and cut-outs as decided by `usd_glass` (light passes, shadows tinted); emissive lamp shades light the room |
| Light switches | One bake per light group with Cycles light linking (base = sun + sky, then each group alone), the same layers contract as Unreal's `bakelayers`, so the viewer's Lights menu works unchanged |
| Reflections | Probes rendered by Cycles (equirectangular cameras at the probe positions) instead of Unreal captures: reflections then match the Cycles look too |
| Sky and sun | Blender's own world and sun by default (the artist's lighting); WebShip's sky preset only when asked, as in the Blender plan |
| Validation | Viewer shots against Cycles renders from the same cameras: median luminance within a third of a stop, SSIM threshold, lightmap black share and noise from the lightmap audit |

## 6. Workstreams, order and size

| # | Work | Size | Gate |
| --- | --- | --- | --- |
| C0 | Spike SB2 (running): Cycles lightmaps on the Classroom, Unreal preview, side-by-side | 1 d | the side-by-side; go / no-go |
| C1 | Lightmap UVs in Blender (`WSLightmap`, density bands, packing, per-placement tiles) + Unreal intake uses them | 1.5 d | Lightmass on the Classroom bakes from Blender's UVs with no overlap warnings |
| C2 | `light_bake` core: bake job, realise, irradiance bake, denoise, dilate, stitch, `bake.json`, the runner and its PASS line | 2 d | Classroom bake within budget; lightmap audit black share ≤ 0.03, noise below Lightmass's |
| C3 | Encode to Unreal HQ format (coefficient 0) + `export-all` step `cyclesmaps` | 1 d | viewer shows the Cycles bake; luminance within a third of a stop of the Cycles render |
| C4 | Directional term (3 basis bakes, coefficient 1) **(built 2026-12-14 as MonoSH, see C4 progress)** | 1.5 d | normal-mapped walls and floor react like Unreal's directional lightmaps |
| C5 | Unreal preview map (unlit material, per-object instances) + panel button + progress | 1 d | owner reviews the preview in the editor |
| C6 | Light layers by light linking + Cycles-rendered probes | 2 d | Lights menu works on a Cycles bake; reflections match |
| C7 | Pipeline: `tm-step -Step cyclesbake`, batch stage, intake option `lighting.baker: "cycles" | "lightmass"`, installer checks, docs (manual EN/FR) | 1 d | a `.blend` batch job baked by Cycles end to end |
| C8 | Validation on three scenes (Classroom, an Archiviz-type Principled interior, an exterior), Lightmass vs Cycles | 1 d | one report, the owner's look on desktop and headset |

### C1 progress (2026-12-13): lightmap UVs made in Blender, used by the Unreal intake

**Gate met on the Classroom (Blender 5.3; Blender 4.2 not run this time, the code keeps to the 4.2 API):** CPU
Lightmass Preview from Blender's UVs reports **no "Lightmap UV are overlapping" line on any mesh carrying the add-on's
layout** (224 of 233 meshes). Two warnings remain, both on meshes the add-on could not lay out and left to Unreal
(`coat 1`, 36.5 %, and `Loft01`, 1.7 %). Before, with the old import (meshes collapsed, lightmap UVs generated from
UV0): **42 overlap lines on 36 meshes, the worst 64.4 %**. Lightmass 17.9 s / 40.3 MB of lightmaps (252 actors) then,
5.4 s / 16.5 MB (838 actors) now. Scratch project `<projects_root>\BlendC1`, maps `ClassroomGen` (before) and
`ClassroomC1` (after).

- **Add-on** (`webship_export/lightmap_uv.py`, button **Make lightmap UVs** + headless in the export): one layer per mesh
  data block, named **`wsLightmap`**, not the spike's `WSLightmap`: with collapsing off, Unreal sorts UV primvars
  case-sensitively, so `WSLightmap` became channel 0 and the texture UVs channel 1. Resolution from the profile's
  density bands (bake_budget.band_res mirrored, held equal by a test), Smart UV Project + AABB pack, 2-texel margin
  at the smallest resolution any placement gets (res - 2: Lightmass' padding), conservative texel check, retries,
  then res_min doubled when the margins eat the square (130 of 244 meshes). The exact-shape packer took 1-40 s a mesh
  for nothing. Objects with face-duplicating modifiers are frozen first (26), and linked meshes are copied locally.
  The written USD is read back and checked again. Classroom: 244 meshes laid out, 2 not, in 126 s.
- **Sidecar** `lightmaps` block (schema still 1): per mesh prim name: res, res_min, uv_area, uv_sets, the predicted
  channel and every prim path showing the mesh.
- **Intake**: when the sidecar has the block, the USD is imported with **kind collapsing off**. Collapsing merged a
  collection instance's meshes (a chair) into one asset, whose layouts overlap. Each asset finds its row through the
  importer's prim paths (UsdMeshAssetUserData). The channel is picked by UV area and range, never 0. Generation off,
  the add-on's resolution, min_lightmap_resolution = res_min plus a `WebShip.LightmapMin` tag (the quest / final
  sizing in `lighting._lightmap_density` keeps that floor). The render data's channel is re-read. Any mismatch
  falls back to the old generation (9 meshes: 3 area off by 2-4 %, 4 read as "collapsed" by `uv0_state`, 2 left by
  the add-on). `lighting.blender_lightmap_uvs: false` turns it off.
- Open: the import shape changes (838 actors / 233 meshes instead of 252 / 155) whenever the sidecar has lightmaps;
  `lighting.py`'s floor is untested in a quest / final bake; the 2-4 % area mismatches are unexplained (likely
  triangles Unreal drops); the old test_export failure on 4.2 (instanced lamp prims) predates C1.

### C2 progress (2026-12-13): the light bake core

**Built**: `webship_export/light_bake.py` + runner `Tools/blender/bake_blend.py` (job.json in, `bake.json` + EXR atlases
out, `WEBSHIP_BLENDER_LIGHTBAKE PASS|FAIL` last, `WEBSHIP_BLENDER_PROGRESS i/N phase` lines) + the panel's **Bake lighting
(Cycles)** with a preset choice (a background Blender on a saved copy). Placements are the depsgraph's mesh instances;
each gets its own power-of-two tile (BC4; the UVs 0..1 fill the inner res - 2 texels, as Lightmass pads), res = the
lighting step's band rule for that placement, floored at the mesh's res_min; Z-order packing, no gaps; one Cycles
DIFFUSE bake of all placements joined; a 16-sample "buried texel" bake (front faces emit green, back faces red, view-layer
material override) marks texels inside other geometry, which are then filled from their neighbours as Lightmass does;
fill (4 texels, then the tile mean), OIDN (Blender's library, CPU), fill again, seam stitch; half-float EXR, coverage mask,
preview PNG. `bake.json` per placement: object, instancer, persistent id, prim / instancer prim (export naming), mesh,
world matrix, tile, `scale_bias` (viewer convention) and Blender's, the audit's black share / noise; per mesh a
`uv_hash` of wsLightmap. Normal maps are cut from the irradiance bake (C4's term; measured: no effect on the noise score).

**Classroom, Blender 5.3, RTX 5090 (OptiX)**, 825 placements of 244 meshes (1.02 M triangles), one 2048 x 2048 atlas
(2.87 M tile texels, 0.86 M covered), EXR 9 MB:

| | Preview 64 | Production 512 | Final 2048 | GPU Lightmass Production (testbake 1) |
| --- | --- | --- | --- | --- |
| total | 119 s | 121 s | 128 s | 66 s (+ export) |
| of which lightmap UVs / bake / buried / post | 109 / 2.5 / 1.0 / 5 s | 108 / 4.3 / 1.0 / 5 s | | |
| black share (median per placement / node) | 0 (0.028 before the buried pass) | 0 (0.031 before) | 0 | 0.025 |
| noise (median) | 0.0107 | 0.0073 (raw 0.034) | 0.0058 | 2.5e-5 (CPU ref. and PathTraced: 0) |

Black share passes; **noise does not**, and cannot be compared one to one: Lightmass' irradiance cache and smoothing give
plateaus (261 of 718 nodes score exactly 0), the score is 0 on any linear gradient, and what remains in ours is mostly
on the 32-64 texel tiles of small props (res 128+: 0.0005-0.0009). Production vs Final differ by ~1.6 % per texel, low
frequency (denoiser blotches), which the score does not see. The HQ encode (simulated) changes neither number. Cycles'
seed has no effect on a bake, so two-seed noise estimates are not possible.

Open: the 2 meshes C1 cannot lay out are not baked (coat, Loft01); papers whose faces point into the wall bake black
(scene content, Lightmass too); `make_lightmap_uvs` mode auto re-checks a kept layout at the unraised res_min (a saved
raised layout is redone); lightmap UVs are made twice (export and bake: deterministic, `uv_hash` lets C3 check);
predicted prim paths under collection instances (C3 matches by instancer + object + matrix).

### C3 progress (2026-12-13): Cycles lightmaps in the web export

**Built**: `export-all.ps1` step **`cyclesmaps`** (after `gltf`; default only when intake `lighting.baker` is `"cycles"`,
default `"lightmass"`; `lighting.cycles` = the bake job's keys, `blend` when intake has no `source_blend`).
`Tools/three/cyclesmaps.py plan` writes `<Project>\WebShip\cycles\job.json` and says whether the bake is stale (no
bake.json, `stamp.json` missing, the .blend's size / time or the job changed); Blender bakes through `bake_blend.py`
(`-b -Y`); `cycles_lightmaps.mjs` then runs `cyclesmaps.py match`, encodes each EXR into UE HQ (coefficient 0 =
`lightmap_codec.encodeTexel` with k = 1, colour x `per_watt` / 0.6, Scale / Add per atlas: UVW to its 99.9th percentile,
LogL from the black point to the brightest texel; coefficient 1 neutral, no `lightmapScale1`: the viewer's constant 0.6
until C4) and swaps it into scene.glb (kept: `scene_lightmass.glb`; `--restore` when the baker goes back). Lightmass
entries no node uses are dropped, so compress prunes their atlases. `denoise` is skipped on a Cycles scene unless `web`
`denoise` true. **Units**: the encode multiplies by `per_watt`, so the Cycles maps are in Unreal's units like everything
else in the export (Lightmass fallbacks, probes, sky); the viewer shot is then at x 1/per_watt like the six-way's Unreal
images.

**Matching** (`cyclesmaps.py`): names cannot carry it (the USD writer renames data prims under collection instances;
Unreal labels actors after the mesh prim and dedups identical meshes: node `Cylinder_027_frozen_0` draws
`SM_Cylinder_055_frozen`). A node and a placement pair when Blender's matrix in the glTF frame (x, z, -y) equals the
node's world matrix (1 mm, 1e-3), then on the **lightmap UV signature** of the node's lightmap channel (area within 5 %,
area-weighted centroid within one texel: `lightmap_uv.uv_signature`, order-free; bake.json's loop-order `uv_hash` cannot
survive USD -> Unreal -> glTF), with the evaluated mesh's local box and the name as tie-breaks (a chair's parts share its
matrix). The bake now records `uv_sig` + `bbox` per placement on its EVALUATED mesh (subdivision: the base cage's box
missed 60 nodes). Unmatched nodes keep their Lightmass lightmap; a node with no lightmap keeps the viewer's unlit fill;
all listed in `three\cyclesmaps.json`.

**UV cache (C2's open item)**: the export writes `wsLightmap_cache.json` + `.bin` next to the USD (layout per loop, the
mesh's geometry hash, the row); the bake (job `uv_cache`, set by the plan from intake `source_usd`) puts a layout back on
a mesh of the same geometry, checked by uv_hash. Classroom: 148 of 238 baked meshes cached (the rest changed by the
export's material bake), lightmap UVs 108 -> 35 s, bake total 121 -> 47 s; all 238 `uv_hash` equal to C2's uncached bake.

**Gate, Classroom on `<projects_root>\BlendC1` / `ClassroomC1`** (C1's import, a CPU Lightmass Preview with WebShip's day
preset, NOT Blender's lights), Production 512 spp, viewer shot from `renderCam` at LinearToneMapping x 0.3185, compared
with the Cycles render (`<data_root>\exports\ClassroomC3\side_by_side.png` + `.json`):

| | Median luma (stops) | SSIM vs Cycles |
| --- | --- | --- |
| Cycles render | 0.129 | 1 |
| **C3: viewer, Cycles lightmaps** | 0.102 (**-0.33**) | **0.706** |
| SB2 spike viewer (BlendCycles) | 0.112 (-0.20) | 0.757 |

**Not met, by a hair on luminance (-0.334 stop against a third) and 0.05 SSIM under the spike**, for reasons outside the
encode: per region, ceiling 0.00, windows -0.02, desks + floor -0.21 (spike -0.14), front wall -0.42 (spike -0.32: the
alphabet strip is BLACK, a node refused on its UVs whose Lightmass map is black), left wall -0.52 (spike -0.12: the cork
board's papers render black, the known alpha defect, worse on this import, and the doorway is dark). The encode itself
round-trips to 0.3 % luminance (test). 784 of 838 lightmapped nodes on Cycles; 54 keep Lightmass: 41 refused on their UVs
(the 9 meshes C1's intake gave Unreal-generated lightmap UVs: alphabet, plank, 3 coat-rack cubes, 20 chair Cylinder813.003,
16 paper balls; plus 3 thumbtacks Unreal dedup'd onto one layout), 13 with no placement (glass, lamp shades, coat, Loft01,
a wall piece). Size: lightmaps in scene_c 10.5 MB (Cycles 2048 atlas 4.4 MB + the 6 Lightmass atlases the fallback nodes
still need, 5.6 MB) against 7.2 MB Lightmass only; scene_c 27.0 against 24.2 MB.

Open (C3 follow-ups): the 41 refused nodes (fix C1's intake fallbacks, or re-encode their Lightmass texels into a small
Cycles-units atlas so the 6 atlases go); the alphabet / papers / doorway on this import; rerun the gate on a project
lit by Blender's own lights (BlendCycles setup) and on C8's other scenes. C4: the directional term (coefficient 1). C5:
the Unreal preview map from the same bake.json + match.

### C3b (2026-12-13): every Blender mesh keeps its Cycles tile; the gate rerun with Blender's own lights

C3's 54 Lightmass fallbacks had five causes, none in the encode:

- **Layouts packed to dust** (alphabet, plank, the chairs' Cylinder813, the 13 paper balls): the add-on's ladder kept
  the FIRST clean layout when none reached MIN_FILL, and a mesh of hundreds of islands at 32-128 texels gets margins
  that eat the square (alphabet: UV area 0.0002, 889 islands). Unreal stores UVs as half floats, so those charts
  flattened to zero area and the intake's state check called the channel collapsed. Fixed in the add-on
  (`lightmap_uv.layout_mesh`): every method is tried at each level, plus **texture_uv** (the artist's texture UVs,
  islands scaled to their 3D area and repacked, Unreal's own way: the paper ball goes from 220 folded islands to one
  chart filling 0.75), the best clean layout wins (`better_layout`: clean, no tight texel, area >= MIN_FILL, no
  stacked coplanar faces, then area), and `island_levels` raises a many-island mesh past RAISE_MAX (alphabet: 512).
  The fold check takes 3D positions: overlapping COPLANAR faces in one island (a font's overlapping contours) bake one
  light and are not folds (`same_place`; preferred against, since Lightmass still counts them as overlap). The
  material bake's atlas UV (`WSBake`) is never a texture_uv source (the light bake has no material bake). The
  intake also sets **full-precision UVs** on every wsLightmap mesh. coat and Loft01 now get layouts (texture_uv /
  smart project): 246 of 246 laid out, 0 failed.
- **Subdivision written two ways**: Blender's USD default (BEST_MATCH) wrote a trailing Catmull-Clark subsurf as a
  scheme over the CAGE for scene objects but subdivided inside instanced collections; Unreal ignores the scheme, so
  the thumbtacks were cages next to a subdivided bake, and the coat rack's sidecar area (cage) missed the stage's
  (subdivided) by 2-4 %. The export now writes `export_subdivision: TESSELLATE` (the mesh Cycles renders; the
  Classroom 1.20 -> 1.25 M triangles), the sidecar's `uv_area` is the WRITTEN STAGE's (`stage_area_row`), with
  `uv_areas` when objects sharing a mesh carry different modifiers (Cylinder.005: three geometries), and the intake
  accepts a channel matching any.
- **Mirrored placements baked from the wrong side** (the left cork board's papers and thumbtacks, the door: negative
  determinant): Join does not flip faces. The bake now puts each placement's matrix into its copy and flips a
  mirrored one (`light_bake`), so the papers and the door are lit.
- **Non-receivers** (glass, lamp shades, the hall-window portal, the camera-invisible window plane): bake.json
  `non_receivers` records where they stand (`kind` glass / emission / camera_invisible); `cyclesmaps.py match` gives
  those nodes fallback `none` (no lightmap: their own glass / emissive material and the viewer's fill) or `hidden`
  (not drawn). In this run the materials step had already removed both portal helpers.
- **The bake audit made small props volumetric** (647 of 836 components after a full `tm-step all`), and a
  volumetric component exports without a lightmap slot. With `lighting.baker` "cycles" the audit now reports, and
  does not apply, the actions that take a lightmap slot away or rewrite lightmap UVs (`bake_rules.for_baker`:
  volumetric, movable, regen_uvs, lod_uv_copy).
- Also: the layout cache shadowed linked meshes' local copies (the library original, without wsLightmap, came first
  by name); `cyclesmaps.py match` no longer crashes on a lightmap-less node at a placement.

**Gate rerun, `<projects_root>\BlendC1` / `ClassroomC3b`** (a fresh export and import with the fixes, Blender's own
lights as BlendCycles had them: `keep_blender_sun`, no light dropped, `blender_sky` = the portal-sky HDR with Lightmass
portals on Blender's portal planes; steps materials, impostors, lighting, effects, start, bake CPU Production; the
audit was skipped in this run because the engine's plugin copy predates `for_baker`; export-all with `cyclesmaps`
and `look`). The intake took **239 of 239 meshes from Blender** (0 generated); Lightmass: 836 meshes, one overlap
warning (Loft01, 3.1 %; boiteLarge's 27 % went with the same-place rule). Cycles Production: 827 placements, one
2048 atlas + one 256, 17 s with the export's layout cache (235 of 246 cached). **827 of 836 nodes on Cycles, 0
Lightmass fallbacks, 0 refused, 9 non-receivers** (6 ceiling-lamp shades, the blackboard lamp, 2 glasses) without a
lightmap. Shot from `renderCam` (`<data_root>\exports\ClassroomC3b\side_by_side.png`, all five in
`side_by_side_all.png`):

| | Median luma (stops) | SSIM vs Cycles | ceiling | windows | front wall | left wall | desks + floor | alphabet strip |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Cycles render | 0.129 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| C3 (day preset, 54 fallbacks) | 0.102 (-0.33) | 0.706 | 0.00 | -0.02 | -0.37 | -0.40 | -0.21 | -0.30 |
| **C3b, viewer default path (Blender look, L1)** | 0.112 (**-0.20**) | **0.749** | +0.03 | -0.07 | -0.28 | -0.11 | -0.14 | -0.19 |
| C3b, LinearToneMapping x 0.3185 | 0.111 (-0.22) | 0.748 | +0.03 | -0.08 | -0.28 | -0.13 | -0.17 | -0.19 |
| SB2 spike (BlendCycles) | 0.112 (-0.20) | 0.757 | +0.02 | -0.18 | -0.25 | -0.13 | -0.13 | -0.01 |

(regions: fixed boxes on the 1280 x 720 frame, median luminance, stops against the Cycles render.) **Luminance met
(-0.20 stop); SSIM 0.749 is 0.008 under the spike's 0.757; zero Lightmass fallbacks.** The alphabet, the left cork
board's papers, the door and the coat are lit now. What still differs: the chairs' chrome frames and the desk varnish
reflect a dark room in the viewer where Cycles reflects the bright one (one sphere probe; C6's Cycles probes), the
lamp shades are dimmer, the front wall stays a quarter stop low (C4's directional term and Cycles' 2 bounces vs the
encode's constant 0.6 are the suspects), and the viewer's "Controls" button sits in every viewer shot.

Open: the audit with `for_baker` needs the engine plugin synced (this run skipped the step); Loft01's 3.1 %
Lightmass overlap (laid out clean at 128, lit lower by the lighting step); a texture_uv source the export made itself
(a mesh with no UV map gets a smart-projected `UVMap` in the export, the light bake makes none: such meshes rely on
the layout cache, which matched here).

About 12 days after the spike, one opus agent per hard step (C1, C2, C4, C6), sonnet for wiring and docs, orchestrated
as before; Blender runs can go in parallel, Unreal runs are serialised per project.

## 6b. CPU Lightmass reference bake (owner, 2026-12-13)

A third bake for the comparison: **Unreal's CPU Lightmass at the highest quality this machine can afford** (Ryzen 9
9950X, 32 threads, 126 GB), on the same copy (`BlendCycles`), the same lights (Blender's own: `keep_blender_sun`, no
light dropped) and the same lightmap UVs as the Cycles bake. Result: a four-way side-by-side from the same camera:
Cycles render | Cycles lightmaps | CPU Lightmass reference | GPU Lightmass (today's default), with bake times.

Settings, from Epic's CPU Lightmass documentation and the long-running community tests (sources below); the
starting point is WebShip's `final_lightmass` preset, pushed further:

| Where | Setting | `final_lightmass` today | Reference | Why |
| --- | --- | --- | --- | --- |
| World Settings | Static Lighting Level Scale | 0.5 | **0.25** | finer photon / irradiance-cache detail; Epic's rule of thumb keeps level scale × indirect quality ≈ 1 |
| | Indirect Lighting Quality | 4 | **4** (8 if the noise test still shows blotches) | more final-gather rays; with a lower level scale it costs more per point |
| | Indirect Lighting Smoothness | 0.75 | **0.7** | Epic: lower it a little when raising quality; 0.7–1.0 is the recommended range, lower keeps contact detail |
| | Indirect bounces | 4 | **10** | cheap after the first (photon mapping), interiors need them |
| | Sky lighting bounces | 3 | **5** | |
| | Ambient occlusion | on | **off** | Cycles has none: the comparison must not add darkening Cycles does not have |
| | Compress lightmaps | off | off | the web export reads raw lightmaps |
| | Volumetric lightmap cell | 50 | 50 | |
| Build | Quality | Production | **Production** | the preset the Production-quality ini section scales |
| `Config/DefaultLightmass.ini` (project) | `[DevOptions.StaticLightingProductionQuality] NumHemisphereSamplesScale` | 8 (engine) | **16** | the final-gather ray count: the main blotch killer (forum: raise this or NumHemisphereSamples, not both) |
| | `NumShadowRaysScale` / `NumPenumbraShadowRaysScale` | 8 / 32 | **16 / 64** | soft area-light shadows without grain |
| | `[DevOptions.PhotonMapping] IndirectPhotonDensity` / `IndirectIrradiancePhotonDensity` | 600 / 300 | **2400 / 1200** | denser photon map: fewer leaks and splotches in corners (community values go up to 24000 / 8000; measured, not guessed) |
| Lightmaps | resolution | profile bands | **×2** for this bake | resolution is half the look; the Cycles bake uses the same texel density |
| Scene | Lightmass portals | off | **on, from the window openings** (`hdri.py` already finds them) | Epic: concentrate sky photons through windows, the main interior quality lever |

The step: a `reference_lightmass` preset next to `final_lightmass` in `lighting.py`, the ini override written into the
copy's `Config/` by the step (and removed after), backend forced to CPU, run through `tm-step -Step testbake` on the
copy (so the real map is never touched), then the lightmap audit and the side-by-side. The values above are a
starting point: the first run measures time and noise, then one pass raises whichever term the noise test blames.
Expected time: one to a few hours on the Classroom; it runs after spike SB2 (one Unreal process per project).

Sources: [CPU Lightmass Global Illumination (Epic)](https://dev.epicgames.com/documentation/en-us/unreal-engine/cpu-lightmass-global-illumination-in-unreal-engine),
[Lightmass World Settings (techarthub)](https://techarthub.com/lighting-companion-lightmass-world-settings-in-unreal/),
[Lighting masterclass summary](https://unrealarchviztvdm.wordpress.com/2018/11/30/lighting-masterclass-summary/),
[Lets make Lightmass EPIC (forum)](https://forums.unrealengine.com/t/lets-make-lightmass-epic-and-understandable/45505/444),
[Archviz lighting (forum)](https://forums.unrealengine.com/t/archviz-lighting/217901).

## 6c. GPU Lightmass at path-traced settings, and Unreal Path Tracer stills (owner, 2026-12-13)

Unreal's Path Tracer renders images, not lightmaps. Its closest baker is **GPU Lightmass**, which traces light paths
on the GPU with hardware ray tracing: run at settings that remove its shortcuts, it is the nearest thing to baking
Unreal's path-traced light. And **Path Tracer stills** (Movie Render Queue, headless, from the scene camera) give
Unreal's own ground truth next to the Cycles render, so a difference between images can be split into "renderer"
and "bake". Both join the comparison, on `BlendCycles`, same lights and lightmap UVs, after the CPU reference bake.

**GPU Lightmass "path-traced"** (a `PathTraced` level next to `QUALITY` in `webship/gpu_bake.py`, Production today):

| Setting | Production today | Path-traced | Why |
| --- | --- | --- | --- |
| `use_irradiance_caching` | on | **off** | every texel from its own paths: no cache interpolation, no cache blotches or corner leaks (slower, noisier) |
| `gi_samples` | 1024 | **4096**, 8192 if the noise test asks | convergence without leaning on the cache |
| `stationary_light_shadow_samples` | 256 | **1024** | soft area-light shadows |
| `use_first_bounce_ray_guiding` | off | **on** (one A/B run) | guides first-bounce rays toward the bright openings: interiors lit through windows converge faster |
| `denoising_options` / `denoiser` | on completion, OIDN | **one run off, one run on** | Epic calls the built-in denoiser unreliable; with enough samples it may not be needed, or WebShip's own lightmap denoise runs after export |
| `volumetric_lightmap_quality_multiplier` | 8 | 8 | |
| lightmap resolution | profile bands | **x2** | as the CPU reference |

Caveats: GPU Lightmass is in maintenance mode at Epic (forum, Feb 2026), and its material evaluation is simplified next
to the Path Tracer (translucency, complex materials): the Path Tracer stills show what that costs.

**Path Tracer stills:** Movie Render Queue headless (`-MoviePipelineConfig` or the Python executor), Path Tracer pass,
4096 samples per pixel, the scene camera (`renderCam`, Blender's focal length mapped to the CineCamera), 1280x720, the
same exposure as the viewer shot; Unreal's own denoiser on. Rendered twice: with the lights as Unreal has them (the
Lightmass lights), and as the reference for both Lightmass bakes.

**The comparison then has six images**, same camera, with median luminance, SSIM against Cycles, bake time and size:
1. Cycles render (the artist's intent) | 2. Cycles lightmaps (spike SB2) | 3. CPU Lightmass reference (6b) |
4. GPU Lightmass path-traced (this section) | 5. GPU Lightmass today's default | 6. Unreal Path Tracer still.

### 6c results (2026-12-13, `E:\UE5Projects\BlendCycles`, the same lights)

Grid: `<data_root>\exports\ClassroomCompare\six_way.png` (+ `.json`; viewer shots for 2-5) and `six_way_unreal.png`
(Unreal captures for 2-5). Tools: `Tools/compare_bakes/` (README in each script's docstring).

**Same lights, now fixed in WebShip.** With `keep_blender_sun` the lighting step no longer re-aims Blender's sun
(`hdri.apply(keep_suns)`: only `WS_*` suns), makes Blender's sun Static (baked, as Cycles bakes it), and the sky comes
from Blender's world (`usd_intake.blender_sky`: the sidecar's new `world` row, or intake `lighting.blender_sky`), a
Static SkyLight at strength x `per_watt`, the lamps' factor, no WebShip dome. The Classroom's world is black: its sky
is the `dayLight_portal` emission, so `blender_sky` points at an equirect of what that portal emits
(`portal_sky.py`, radiance 5-10 in Blender units) and Lightmass portals sit exactly on Blender's two portal planes
(`portal_boxes_m`; `wall_openings` finds no opening behind the venetian blinds). **The unit rule is right**: the
Unreal Path Tracer with these lights, shown at 1/`per_watt` (x 0.3185), has the Cycles render's median to 0.01 stop.
That factor is used for every Unreal image below (measured: a Cycles sun of 1 W/m2 lights white to 1/pi, Unreal's
3.14 lux sun to 1.0). The approximation that remains: the sky light enters through every opening (not only the portal
planes), Cycles uses 2 diffuse bounces (the Lightmass runs 4-10, the Path Tracer 32).

| # | Image | Median luma (stops vs Cycles) | SSIM vs Cycles | Bake | Lightmaps |
| --- | --- | --- | --- | --- | --- |
| 1 | Cycles render | 0.129 | 1 | - | - |
| 2 | Cycles lightmaps, viewer (SB2) | 0.112 (-0.20) | **0.757** | 12 s (+90 s UVs) | 16.9 MB HQ atlas; site 35.7 MB |
| 3 | CPU Lightmass reference, viewer | 0.053 (-1.28) | 0.621 | **57 min** (32 threads) | BuiltData 92.6 MB; web 66.1 MB |
| 4 | GPU Lightmass PathTraced, viewer | 0.120 (-0.10) | 0.614 | 6.3 min | BuiltData 93.6 MB; web 67.8 MB |
| 5 | GPU Lightmass default (Production), viewer | 0.116 (-0.16) | 0.603 | 1.1 min | BuiltData 32.0 MB; web 52.8 MB |
| 6 | Unreal Path Tracer, 4096 spp, denoised | 0.128 (-0.01) | **0.764** | 27 s render | - |

Unreal captures of 3 / 4 / 5 (SSAO on, no reflections in a commandlet): 0.040 / 0.092 / 0.090, SSIM 0.57 / 0.59 / 0.58.
3 and 4 at lightmaps x 2 (4x texels), 5 at the imported resolution. Viewer shots: `LinearToneMapping` x 0.3185 (three.js
ignores the exposure under `NoToneMapping`: the spike's "exposure 1.16" Lightmass shot was really x 1).

What the images show:
- **Unreal's renderer is not the gap**: the Path Tracer with the same lights is as close to Cycles as the Cycles
  lightmaps are (SSIM 0.76), window light and wall tones included; chrome and the pinned papers' alpha still differ.
- **The bakes are**: every Lightmass bake is 0.14-0.15 SSIM below the Cycles lightmaps. Both GPU bakes have a black,
  blotchy front wall above the blackboard and dark patches on the side walls (in the GPU bakes only: the CPU
  reference and the Path Tracer light that wall), harder contact darkening and no sun patch on the desks.
  PathTraced is barely different from the default (+0.06 stop, SSIM +0.01) for 6x the time and 3x the data.
- **The CPU reference is the cleanest Lightmass** (no blotches, sun patches on the window wall, warm walls) but
  **1.3-1.7 stops too dark**, which no setting in it explains yet. Suspects, in order: the Lightmass portals (CPU
  only: sky photons then come only through them), and the log line `Writing scene settings w/ QualityLevel
  mismatch! 3 vs 0 (ini setting)`. Next test: the same bake without portals.
- **GPU Lightmass bug**: `PathTraced` with first-bounce ray guiding (the plan's first setting) bakes BLACK lightmaps
  with the irradiance cache off ("done" in 1.3 min, every texel 0, no error). Guiding is off in the level now; the
  denoiser-off A/B was not run.

**What this changes for the decisions**: BC2 (Cycles by default for Blender scenes) is strengthened: with the same
lights, the best Lightmass bake an hour of CPU buys is darker and no closer to Cycles than a 12 s Cycles bake, and the
GPU bakes carry wall artefacts the Cycles bake does not. BC7 holds (the artist's world and portals, converted by
`per_watt`, are now what Lightmass sees too). The Lightmass fallback should use GPU Production, not PathTraced. What
would reverse it: the CPU reference's darkness turning out to be a setting (portals or the quality-level warning) and
the corrected reference beating the Cycles lightmaps' SSIM, or the Cycles path failing C3's gate on the two other
scenes (C8).

## 6d. Look and quality: the viewer as close as possible to the Cycles camera render (owner, 2026-12-13)

The owner, after C3 on the web (http://127.0.0.1:8962/): better quality; a post-process system so the viewer renders
nearly the same as the Cycles camera render; artefacts on the little meshes and in the AO; a smarter texel density.

### What is wrong today (measured or read, 2026-12-13)
- **The tone curve.** The Classroom renders with Blender's *Standard* view transform (no look, exposure 0, gamma 1,
  sRGB display, no curves). The viewer always applies `ACESFilmicToneMapping` (`viewer/main.js:106`): different
  contrast, desaturated highlights, a different mid-grey. The comparisons so far used `LinearToneMapping` × 1/per_watt
  only for the shots: what the owner sees in the browser is ACES. Nothing tells the viewer how Blender displays.
- **Small meshes.** C2 gives a placement 32–64 texels when its band says so; small props' charts get a few texels
  each, the empty texels are filled with the tile mean, and OIDN smears what is left (C2 report: the remaining noise
  sits on the 32–64 tiles; tiles of 128+ are clean). The result is blotchy, AO-like dark patches on chairs' legs,
  thumbtacks, the coat rack.
- **Density** follows only the object's size and class (`lightmap_uv.band_res`). It knows nothing of where the
  visitor stands, how big the object looks from there, or how much the light varies across it (a wall in flat sky
  light needs few texels; a desk under the window's sun streaks needs many).
- **Specular.** The viewer's reflections come from Unreal-captured probes under different lights (BC8: Cycles probes
  in C6). Glossy desks and the floor differ from the render.

### Workstreams (order: L1 done; L2 after the C3 fix lands; then L5 (owner 2026-12-13); then L3, L4)
| # | What | Gate |
| --- | --- | --- |
| L1 | **Camera look.** The add-on writes a `look` row in the sidecar: view transform, look, exposure, gamma, display device, curve mapping, white balance (5.x), and the compositor's glare/bloom if any. It also bakes a **3D LUT** of Blender's OCIO display chain (a 33³ cube through a log2 shaper over the scene-linear range, rendered by Blender itself, so any transform: Standard, Filmic, AgX + looks + curves is exact). The viewer applies exposure + the LUT as its tone mapping (`THREE.CustomToneMapping` on the material shaders: no extra pass, so it works in WebXR and on Quest), ACES kept for Twinmotion scenes. Desktop-only post (`post.js`): bloom/glare matching the compositor, optional. Viewer URL `?look=blender|aces`. | viewer still from renderCam *as the owner sees it* (no linear trick) vs the Cycles render: SSIM ≥ the linear shot's; median within 1/6 stop |
| L2 | **Small meshes.** (a) A floor on texels per chart, not per tile: every UV island ≥ 4×4 texels at the placement's res, raising res (or merging tiny placements' tiles) until it holds; (b) placements under a size threshold (thumbtacks, paper balls, chair feet) baked to **vertex colours** (Cycles bakes to a colour attribute; exported as COLOR_1 and decoded like a lightmap texel) instead of a tile; (c) OIDN with **albedo + normal** auxiliary passes (edges preserved, no smear across charts), denoise per atlas with chart-aware padding; (d) no tile-mean fill inside charts. | the six-way crops of small props: SSIM per crop vs the Cycles render up; no blotch visible in a 2× crop review |
| L3 | **Smarter texel density** (built 2026-12-14, see "L3 texel density"). Texels go where they are seen and where the light changes: (a) *importance* = projected size from the visitor's places (the tour cameras, the play area's walk grid at eye height: solid angle per placement), (b) *light complexity* = a 16-spp pre-bake at a uniform low density measures each placement's irradiance gradient energy (sun streaks, contact shadows); (c) a greedy allocator spends the atlas budget (per profile: web / Quest) where the predicted error drops most per texel, within band floors/ceilings. Report: texels before/after per class, the 10 biggest movers and why. | same atlas budget, higher SSIM on the six-way view and on two extra tour views; no placement below its floor |
| L4 | **Contact AO / detail.** The bake already holds occlusion, so no separate AO is added on top by default (a doubled AO darkens). For texel-starved surfaces, an optional **detail-AO map per mesh** (short-range Cycles AO, 0.1–0.3 m, in the mesh's own UV, shared by its instances, high density because it is reused) multiplies only the *indirect* part in the viewer; on by profile, off on Quest by default. | contact shadows on chairs/desks visible at L2's density; no double darkening (median unchanged within 0.05 stop) |
| L5 | **Reflections, robust (owner 2026-12-13: widened, after L2; built 2026-12-13, see L5 progress).** Correction: the viewer's probes are NOT Unreal captures; `probes.js` renders them at load from the lightmapped scene (6 views each, re-captured on a light/scenario switch), so with Cycles lightmaps they already see the Cycles-lit room. Weak points: placement is a floor grid (2-6 m cells, up to 24), probes see only lightmapped diffuse (no glossy interreflection, no lamps unless emissive), Quest has probes only (128 px), and reflections were never measured on their own. Steps: (a) **measure**: per-region score vs the Cycles render (floor, desk tops, chrome, window wall), SSR on/off, headset tier separately; (b) **Blender-authored probes**: Blender's light probe objects (sphere / cubemap) to the sidecar (position + influence box), plus an add-on auto-placer (one per room from Blender's geometry); the viewer's grid fills only rooms without one; (c) **Cycles-baked probes** at export: path-traced cubes (glossy, lamps, the real sky), HDR, compressed, pre-filtered per roughness, one set per light layer / scenario as the lightmaps; the in-viewer capture stays the fallback when a set is missing; (d) SSR (desktop) and mirrors kept, plus a check that probe and SSR agree in brightness where both are valid. Cost about 0.5-1.5 MB per probe (Quest 128 px about a quarter). | per-region SSIM on floor, desks and chrome up vs today's in-viewer probes; Quest tier scored separately; no visible probe/SSR seams |

Quality presets after L1–L5: *Final* = 2048 spp, atlas cap 4096 on desktop (2048 on Quest), detail AO on.

### L1 progress (2026-12-13): the camera look

**Built**: the add-on writes the sidecar's `look` row (`webship_export/look.py`, `sidecar.validate_look`, schema stays 1:
view transform, look, exposure, gamma, display, curves + points, white balance, film transparent, the compositor:
`used`, its Glare nodes, the other node kinds as not reproduced; 5.x `compositing_node_group` and 4.x `node_tree`) and
bakes **`look_lut.png`**: a 65^3 lattice through a log2 shaper (log2 x from -15 to +9: 12.5 stops under middle grey, 11.5
over, 0.375 stop a step, 1.0 on a node so Standard's clip is exact) pushed through Blender's own colour management by
`Image.save_render` (16-bit, dither off), rounded to 8 bits, strip N^2 x N. Exposure is kept out of the LUT (the viewer
multiplies) unless curves are on. Accuracy against Blender's transform on 4200 colours (8-bit levels, mean / p99 / max):
Standard 0.13 / 0.48 / 0.49 (33^3: 0.22 / 1.5 / 1.6), AgX 0.19 / 1.1 / 5.3, Filmic 0.20 / 1.1 / 6.7 (maxima at the gamut
edge). Sanity: Blender 5.3's AgX vs three's AgXToneMapping on a grey ramp, mean 4.7 / max 13.8 levels (three's is a fit,
through a 2.2 power). `look_blend.py` adds it to an older export. export-all step **`look`** (`look_export.py`) ->
`three/look.json` (`exposure_scale` = 2^exposure / per_watt) + `look_lut.png`; the viewer (`look.js`) tone maps with it as
`CustomToneMapping` (WebXR / Quest included), auto exposure off unless `?autoexp=1`, `?look=aces` for the old curve; SSR's
history, photo mode and the WebGPU path (`post.js`, TSL) follow it.

The Classroom renders with Standard (no look, exposure 0, gamma 1, sRGB, no curves); its compositor (glare, vignette,
dust, grading) is NOT run by its render (`render.use_compositing` false), so the viewer adds no glare.

**Gate met**, C3 export copied to `<data_root>\exports\ClassroomL1\site`, renderCam as the browser shows it
(`<data_root>\exports\ClassroomL1\side_by_side.png` + `.json`):

| | Median luma (stops) | SSIM vs Cycles |
| --- | --- | --- |
| Cycles render | 0.129 | 1 |
| ACES + auto exposure (the viewer until L1) | 0.203 (+0.65) | 0.635 |
| LinearToneMapping x 1/per_watt (the comparison trick) | 0.102 (-0.33) | 0.706 |
| **L1: Blender look** | 0.103 (**-0.32**) | **0.707** |
| L1 on the WebGPU path (`?post=gtao`, TSL look + GTAO) | 0.093 (-0.47) | 0.709 |

`?post=` had not loaded since the anisotropy setting (`renderer.capabilities` is WebGL-only): fixed. What still differs is the light, not the curve: C3's open items (the black alphabet strip and papers, the dark doorway,
the left wall), Unreal-captured reflections (L5), small-mesh blotches (L2). Open: a desktop bloom for scenes whose render
runs a Glare node; non-sRGB display devices are shown on an sRGB canvas.

## 6e. Research-driven revision of 6d (2026-12-13)

A survey of production techniques (Call of Duty, Frostbite, Bakery, Unity 6, Enlighten, Meta's WebXR guidance), judged
for this pipeline and for Quest Browser (WebGL2 + multiview). It revises 6d; the order below replaces 6d's.

**Correction to L2(c).** `light_bake.py` denoises with OIDN's `RT` filter (camera images) over the whole atlas. OIDN has a
dedicated **`RTLightmap`** filter for HDR and directional (SH) lightmaps, with **no albedo / normal auxiliaries**
(openimagedenoise.org documentation). So L2(c) becomes: RTLightmap, per chart (gutter filled first, explicit
`inputScale` so tiles do not seam); check that Blender's bundled OIDN has the RTLightmap weights, else the standalone
`oidnDenoise`.

| Order | Item | What | Quest | Effort | Workstream |
| --- | --- | --- | --- | --- | --- |
| 1 | RTLightmap per chart | above | no cost | 0.5 d | L2 |
| 2 | Bicubic (B-spline) lightmap sampling | 4 bilinear taps instead of 1 (Unity 6 URP); margin 3 texels or taps clamped to the chart; `?bicubic=0` | yes, measure fill cost | 0.5 d | L2 |
| 3 | Tiny props off the atlas | per-instance baked colours fetched by instance id from a data texture (Cycles bakes to colour attributes), or probe SH + the frozen sun shadow; replaces 32-64 px tiles | yes | 1 d | L2(b) |
| 4 | Probe normalisation by lightmap irradiance | scale the probe's reflection by lightmap irradiance / probe SH irradiance at the normal, clamped 0.25-4, weaker on mirror-like surfaces (Black Ops II, Infinite Warfare); fixes bright reflections in dark corners and probe seams | yes, a few ALU | 0.5-1 d | L5, first |
| 5 | L5 as widened (measure per region, Blender-authored probes, Cycles-baked probes RGBD in KTX2 + PMREM, nearest probe + normalisation within Quest's sampler budget) | | yes | 2-3 d | L5 |
| 6 | C4 as MonoSH | Cycles DIFFUSE against the normal + 3 tilted normals, solve L0 colour + L1 luminance per texel (UE HQ coefficient 1 is already that layout); RTLightmap `directional`; non-linear L1 reconstruction in the viewer (Enlighten / Hazel); **SH specular** from the L1 dominant direction for roughness > ~0.35, fading into the probe below | yes | 1.5-2 d | C4 (+ L5) |
| 7 | Specular anti-aliasing (IQ) | roughness widened by screen-space normal variance (Tokuyoshi-Kaplanyan, Filament) + Toksvig roughness mips at compress: the shimmer fix where TAA cannot run (WebXR) | yes | 0.5-1 d | new IQ |
| 8 | Exterior sun as shadowmask | analytic sun x a baked sun-visibility channel at 2-4x density + an indirect-only lightmap at 0.5-2 texels/m on terrain; near the visitor the frozen sun shadow map can override (distance shadowmask); exact normal-map and specular response to the sun | yes | 2-3 d | new X1 |
| 9 | Vegetation lighting | three's `LightProbeGridWebGL` (L2 SH in a 3D texture) filled from Cycles panoramas at 1-3 m, per-room volumes against leaks; sky occlusion baked to plants' vertex colours; impostors far | yes (3D textures) | 2 d | new X2 |
| 10 | Sky and aerial perspective | Blender's world rendered by Cycles to the viewer's sky + probe captures (sun disc and horizon match); height-exponential fog in the material shaders from Blender's world/volume, colour from the sky SH (no pass, works in XR) | yes | 1 d | new X3 |
| 11 | Quest pass, measured | 4x MSAA + multiview, no TAA in XR; spend headroom on `framebufferScaleFactor` 1.2-1.4 first; foveation 0.3-0.5; try 90 Hz; no bloom on Quest (glare sprites on lamps); budgets to measure (Meta's pages disagree: < 200 vs 400-600 draws) | - | 1 d | new Q |
| 12 | L3 importance-driven density | after 1-3, which shrink the need | yes | as planned | L3 |
| - | L4 detail AO | **parked** until 1-3 are measured (double-occlusion risk, nothing production-proven needs it on a path-traced bake) | | | L4 |

Not now (evidence weak or unsupported on Quest Browser): UASTC HDR / ASTC HDR lightmaps (three passes ASTC HDR only if
the 'hdr' profile is exposed; else RGBA16F at 8 B/texel; Quest unverified; the log-luminance HQ encoding covers the
range); TAA in WebXR; WebGPU for VR; adaptive probe volumes; SSGI on Quest.

### 6e items 4 and 7 progress (2026-12-13): probe normalisation, specular anti-aliasing

**Built** (Docs/THREE_VIEWER.md section 8, "Probe normalisation" and "Specular anti-aliasing"; `?probenorm=`, `?specaa=`):
- **Item 4.** On lightmapped surfaces with a probe, the probe's specular radiance x clamp(lightmap irradiance / the probe's
  own SH irradiance, both at the shading normal), weaker on mirror-like surfaces, both renderer paths, no pass and no
  sampler (the probe's SH as a uniform array). Two findings changed the recipe: (a) the raw ratio is biased because the
  lightmap holds the baked lamps' and the sun's direct light and the in-viewer capture sees neither (Classroom: 10-20 on the
  open floor), so each probe is calibrated at load by the median lightmap / SH ratio on the surfaces under it (one GPU
  read-back, WebGL and WebGPU; Classroom 1.2-2.4, Serre 0.46, as plant_ambient.js's `open`); (b) the ratio carries the
  lightmap's direct sun, which must not brighten a reflection, so the clamp is 0.25..1 (darken only), not 0.25..4. With
  it, Lagarde's specular occlusion takes only what normalisation did not apply (no double darkening).
- **Item 7.** Tokuyoshi-Kaplanyan in the material on the shading normal (sigma2 0.5, kappa 0.3; Filament's 0.15 / 0.2
  measured too weak), in place of three's geometric term; Toksvig roughness mips at export (`compress.mjs` step,
  `toksvig_mips.mjs`) for metallicRoughness textures paired with exactly one normal map.

**Measured** (Classroom renderCam, 1280x720, the C3 export, vs the Cycles render; stops of the median / SSIM; desktop with SSR):

| | whole | floor | desk tops | chrome legs | window wall | under desks |
| --- | --- | --- | --- | --- | --- | --- |
| before | -0.32 / 0.708 | -0.33 / 0.736 | -0.50 / 0.772 | -0.04 / 0.505 | -0.03 / 0.658 | -0.16 / 0.542 |
| item 4 | -0.32 / 0.707 | -0.33 / 0.734 | -0.50 / 0.772 | -0.05 / 0.503 | -0.03 / 0.664 | -0.16 / 0.538 |
| item 7 | -0.32 / 0.709 | -0.33 / 0.736 | -0.50 / 0.772 | -0.05 / 0.501 | -0.03 / 0.658 | -0.17 / 0.535 |
| both | -0.32 / 0.707 | -0.33 / 0.734 | -0.50 / 0.771 | -0.06 / 0.499 | -0.03 / 0.664 | -0.17 / 0.531 |

The Quest tier (`?tier=quest`, no SSR) moves the same way (whole SSIM 0.706 -> 0.705 / 0.708 / 0.706). Shimmer (8 frames
of sub-pixel projection jitter, temporal std of the luma on edge-free pixels, levels): chrome legs 1.16 -> 1.01 desktop,
0.98 -> 0.93 Quest tier; whole frame 0.69 -> 0.67. GPU (timer query, 300 frames, two alternating runs): desktop
0.84-0.94 -> 1.09 ms, Quest tier 0.70-0.71 -> 0.77 ms. Serre_GRP01 start view (vs before: 11 % of pixels change by more
than 8 levels, mean luma 146 -> 144): against UE's render of the same camera the shaded gravel moves 0.17 stop closer,
the sunlit gravel and the glass do not move, a trunk 0.02 stop further. The Classroom's Toksvig mips changed nothing visible
in this view (7 of 8 textures qualify; the chair tubes' normal map is almost flat; only the bin grille's level 3 moves
0.14 -> 0.21).

**Reading.** Neither item moves the Classroom's score against Cycles by more than noise: what separates the viewer from
the render there is the light (C3's open items, the black small-mesh lightmaps of the chair tubes: L2) and the probe
content (in-viewer captures without lamps: L5(c)). Item 4 is in place for L5 (Cycles-baked probes then make the
calibration nearly 1 and the brightening side usable); item 7 removes the tubes' speckle. Open: a scenario switch
calibrates against the base bake's lightmap; the desktop cost (+0.2 ms) is more than the Quest tier's and not explained.

### L2 progress (2026-12-13): 6e items 1-3, measured one by one

**Built.** (1) `light_bake.py` denoises **per chart** (`denoise_scope` "chart"): the 8-connected charts of covered texels
(`label_charts`, never across a tile), each in its own crop = its box + 8 texels, filled with the chart's OWN extension
(4 dilation rings, then a pull-push pyramid: no other chart, no tile mean), one `inputScale` for the whole bake (0.18 /
the geometric mean, OIDN's own auto-exposure, so no seam between charts); `denoiser` "RT" | "RTLightmap". **RTLightmap
check:** Blender 5.3's OIDN (2.5) has NO RTLightmap weights (commit: "unsupported combination of input features"); Unreal
5.9's (`Engine/Binaries/Win64`, OIDN 2.3.1) has them; both cannot share a process, so `webship_export/oidn_worker.py` runs
it in a child Blender Python (`oidn_dir`, `WEBSHIP_OIDN_DIR`, else the UE installs; `cyclesmaps.py plan` passes its own
engine's). No standalone `oidnDenoise` on the machine. (2) `viewer/lightmap_bicubic.js` (+ `_node.js` for the WebGPU path):
cubic B-spline from 4 bilinear taps, **each tap decoded and the taps weighted in linear light** (weighting the encoded
sqrt UVW / LogL blurred in the log domain: -0.05 stop over the frame, -0.19 on the alphabet strip), taps clamped to the
tile (decided over 3-texel margins: no layout change; at most 1/48 weight two texels past a chart), `textureGrad` with
the UV's derivatives, `?bicubic=0`. The decode chunk is rewritten by `bicubicChunk`, lightmap_decode.js is untouched.
(3) Placements under `tiny_m` (0.1 m: 351 of 827 on the Classroom: thumbtacks, chair feet and rubber caps, paper balls,
small hardware) bake into scratch atlases (same Cycles bake, not written) + a NORMAL bake; `fit_tiny` keeps E(n) = rgb
(1 + d . n) in bake.json (`tiny`). `cyclesmaps.py match` pairs them on matrix + box even with other UVs (they read one
texel) and counts them as matched; `cycles_lightmaps.mjs` writes `Lightmap_Cycles_tiny` (4 x 4 constant tiles,
scale 0 / bias = tile centre, the direction on coefficient 1 with this atlas' `lightmapScale1/Add1`): the viewer's own
directional decode, no new path; `compress.mjs` keeps coefficient 1 per instance, the audit reads constant entries.
Also: `atlasRange` ignores texels under 2 % of the median luminance for the shared UVW range (noisy hue of near-black
texels had pushed blue to 3.75, 13.9 with RTLightmap; now 1.36-1.38 for every variant: more 8-bit precision for all).
Decided by the measurements below: **Production default = RT per chart + tiny props + bicubic**; RTLightmap stays opt-in.

**Classroom, BlendC1 / ClassroomC3b, Production, renderCam, the viewer's default path (Blender look)**, vs the Cycles
render; crops at native resolution (2x sheets in `<data_root>\exports\ClassroomL2\L2_*_crops2x.png`):

| desktop | stops | SSIM | chair legs front | legs left | chair frames | right board | left board | coat rack | teacher desk | radiator | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C3b (bilinear) | -0.216 | 0.7508 | 0.474 | 0.588 | 0.642 | 0.823 | 0.785 | 0.796 | 0.736 | 0.824 | 0.7085 |
| item 1: RT per chart | -0.217 | 0.7512 | 0.474 | 0.583 | 0.644 | 0.822 | 0.783 | 0.793 | 0.736 | 0.824 | 0.7074 |
| item 1: RTLightmap per chart | -0.232 | 0.7501 | 0.478 | 0.583 | 0.639 | 0.811 | 0.789 | 0.792 | 0.735 | 0.821 | 0.7059 |
| item 2: bicubic | -0.207 | 0.7673 | 0.481 | 0.589 | 0.652 | 0.843 | 0.830 | 0.811 | 0.742 | 0.839 | 0.7233 |
| item 3: tiny props | -0.218 | 0.7502 | 0.475 | 0.582 | 0.642 | 0.826 | 0.783 | 0.797 | 0.738 | 0.822 | 0.7082 |
| **L2 (1 RT + 2 + 3)** | -0.211 | **0.7668** | 0.482 | 0.587 | 0.654 | 0.844 | 0.824 | 0.811 | 0.745 | 0.838 | **0.7232** |
| `?tier=quest`: C3b / L2 | -0.232 / -0.224 | 0.7500 / 0.7662 | | | | | | | | | 0.7074 / 0.7223 |

Regions (stops vs Cycles, L2 desktop): ceiling +0.01, windows -0.00 (C3b -0.10), front wall -0.27, left wall -0.12,
desks + floor -0.15 (-0.17), alphabet strip -0.23 (-0.15). **Bicubic is the whole gain** (+0.016 SSIM, +0.015 on the
crops, desktop and Quest tier alike); items 1 and 3 are neutral on this view (within +-0.001). **RTLightmap rejected for
now**: smoother in the audit (noise 0.0019 vs 0.0047 whole-atlas, 0.0054 per chart) but dark / tinted blotches on the
front wall above the number boxes at any inputScale (auto, x1, x4) and per chart or whole atlas (alphabet strip region
-0.42 stop per chart, -0.25 whole atlas). In a 2x crop review of L2, no blotch on the chairs, boards, coat rack, desk or
radiator; the chair backs' dark streaks of C3b are softer. **Atlas:** 4.26 M allocated texels in 2048^2 + 256^2 (EXR 13.1
MB, HQ PNG 9.3 + 0.2 MB) -> 3.65 M in one 2048^2 (EXR 11.0 MB, HQ PNG 8.0 MB) + the tiny atlas 128 x 256 (3.5 KB); scene_c
23.2 -> 22.2 MB, download 27.6 -> 26.7 MB; draw calls 218 -> 221. **Bake** 17 s -> 28 s (charts 6.6 s + denoise 4.2 s; the
tiny normals 0.7 s); RTLightmap through the worker 31 s. **Bicubic fragment cost** (RTX 5090, WebGL2 / D3D11, a
full-screen decode at a Quest 3 eye's 2064 x 2208): 0.016 ms bilinear, 0.061-0.065 ms bicubic: about 4x the decode;
on the headset it is 6 more fetches and 3 more `exp2` per lightmapped pixel, not measured on a Quest yet.

Open: measure bicubic on the Quest itself (Q workstream); the buried-texel classification of thin charts is unstable
between bakes (a ceiling-lamp disc's median 0.26-0.44 for the same light: 16-sample pass, threshold 0.4), a likely source
of the remaining dark patches; the chairs' frames still read dark brown where Cycles shows chrome (reflections, L5), which
caps the crop scores; C4 can reuse the tiny atlas' coefficient 1 path for every tile. **C3b's Loft01 item**: not a
resolution mismatch (headless check: SM_Loft01 is lit at 128, its layout floor, no component override); the 3.1 %
overlap is Lightmass reading Blender's 128 layout itself, and Cycles bakes Loft01 fine, so left as is.

### L5 progress (2026-12-13): robust reflections

**Built.** (a) **Region scores** as the standard gate tool: `Tools/three/score_regions.mjs` (whole frame, named regions,
crops, 2x crop sheet, side by side, `--ratio a/b`; regions in a JSON next to the reference: `<data_root>\exports\
ClassroomCompare\cycles\cycles_render.regions.json`, the 6e regions + chrome frames + L2's crops + 4 walk views) and
`Tools/three/view_shots.mjs` (shots per variant and view, load time, MB, probe list, GPU medians, `--serve` an older
checkout's viewer); THREE_VIEWER.md section 9. (b) **Blender probes**: `webship_export/probes.py` + `probe_place.py`:
the scene's SPHERE light probes (influence BOX / ELIPSOID through the object's matrix, custom parallax), else the
**auto-placer** (a BVH of the render-visible meshes without vegetation / people roles; walkable columns with 1.9 m free
above; a face facing up above a column = inside a solid; neighbours joined within 0.35 m and a clear 2.2 m line; roofs,
regions under 4 m² or 1.2 m wide and regions a visitor cannot reach dropped; a probe per tile of at most 8 m, 24 m over
open ground, at 1.5 m; influence = tile, parallax = room). The export writes them into the sidecar (`probes`); the web
export's step **`blenderprobes`** (`Tools/three/blender_probes.py` plan / stamp + `Tools/blender/probes_blend.py`, no
Unreal) writes `three/probes_blender.json`. The viewer loads them first (`loadBlenderProbes`), projects on the parallax
box, and its floor grid only fills cells no Blender influence box holds. (c) **Cycles panoramas**: per probe an
equirectangular Cycles render (the scene's lights, world, light paths and clamps, indirect clamped at 10 when unset,
OIDN, x per_watt) as **Radiance RGBE** 1024 x 512 + a box-filtered 512 x 256 for the Quest tier: decoded by the sky's
HDRLoader (CPU to half float: Quest-safe, no float filtering, no transcoder, full lamp range), drawn into the probe's own
cube (`fromEquirectangularTexture`) and pre-filtered by the viewer's PMREM exactly as a live capture, so the SH, the
calibration and the box projection are unchanged; RGBE-in-PNG was set aside (a canvas premultiplies its alpha = the
exponent) and KTX2 HDR is out per 6e. In-viewer capture stays the fallback (no file, a failed file, a lighting scenario
without its own set: `scenarios` reserved in the file, base only implemented: Blender scenes have no layers yet).
(d) **Blending / agreement**: nearest (smallest box) probe per mesh + normalisation kept (one probe per material, no
extra sampler); SSR on surfaces whose probe is a panorama marches near-mirrors only (`SSR_ROUGH_BAKED` 0.1..0.25,
`?ssrbaked=`), after the agreement check found SSR 0.14 stop under the panorama on the desk tops. (e) The clamp, measured.

**Classroom, BlendC1 export (L2) + `blenderprobes`, renderCam vs the Cycles render** (stops / SSIM; desktop with SSR;
side by sides and crop sheets `<data_root>\exports\ClassroomL5\L5_{desktop,quest}_*.png`):

| desktop | whole | floor | desk tops | chrome legs | chrome frames | window wall | under desks | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L2 (viewer grid, live capture) | -0.212 / 0.7669 | -0.181 / 0.6726 | -0.406 / 0.7839 | +0.141 / 0.4935 | -0.203 / 0.6542 | -0.015 / 0.7352 | -0.070 / 0.5455 | 0.7232 |
| (b) Blender placement, live capture | -0.204 / 0.7718 | -0.290 / 0.6739 | -0.392 / 0.7963 | +0.043 / 0.5134 | -0.197 / 0.6619 | -0.015 / 0.7352 | -0.124 / 0.5648 | 0.7313 |
| **(b)+(c) Cycles panoramas** | -0.149 / **0.7747** | -0.148 / **0.6755** | -0.208 / **0.8031** | +0.269 / **0.5158** | -0.087 / **0.6736** | -0.015 / 0.7356 | +0.083 / 0.5826 | **0.7349** |
| (b)+(c)+(e) clamp 0.25..2 | -0.129 / 0.7742 | +0.039 / 0.6792 | -0.133 / 0.8035 | +0.301 / 0.5105 | -0.060 / 0.6749 | -0.010 / 0.7366 | +0.316 / 0.5802 | 0.7341 |

| `?tier=quest` (probe cubes 128 px on this tier now, as on a headset; L2 measured so) | whole | floor | desk tops | chrome legs | chrome frames | window wall | under desks | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L2 | -0.225 / 0.7661 | -0.188 / 0.6721 | -0.488 / 0.7888 | +0.121 / 0.4870 | -0.205 / 0.6530 | -0.015 / 0.7349 | -0.086 / 0.5445 | 0.7221 |
| (b) | -0.202 / 0.7714 | -0.293 / 0.6738 | -0.372 / 0.7981 | +0.018 / 0.5116 | -0.205 / 0.6603 | -0.015 / 0.7350 | -0.145 / 0.5714 | 0.7312 |
| **(b)+(c)** | -0.149 / **0.7747** | -0.153 / **0.6756** | -0.207 / **0.8030** | +0.274 / **0.5158** | -0.086 / **0.6736** | -0.015 / 0.7353 | +0.093 / 0.5845 | **0.7350** |
| (b)+(c)+(e) | -0.130 / 0.7742 | +0.033 / 0.6793 | -0.132 / 0.8032 | +0.306 / 0.5104 | -0.060 / 0.6749 | -0.010 / 0.7363 | +0.323 / 0.5823 | 0.7342 |

**Gate met** on both tiers: floor, desk tops, chrome legs and frames up against L2 (desk tops +0.019 desktop / +0.014
Quest, chrome frames +0.019 / +0.021, the crops +0.012 / +0.013); the median luma 0.06 stop closer. The chairs' frames
read grey chrome where L2 showed brown (2x crop `seam_front_back.png`). Decisions from the measurements: **calibration
kept for panoramas** (`?bprobek=1`, trusting the units, read chrome +0.58 stop and lowered the SSIMs: the lightmap floor
under a probe holds sun streaks the probe 1.5 m up does not see, k = 1.1-1.5 corridor side, 2.8-3.8 by the windows);
**clamp kept darken-only** (e): allowing x2 brings the floor's median onto Cycles' but the regions under the desks 0.32
stop over and the chrome's SSIM down; **spacing 8 m** (4 probes) over 4 m (9) and 3 m (12): no better, the per-probe
calibration noise dominates; **SSR range** on panorama probes (before it: desk tops 0.7817, SSR / probe ratio -0.14
stop; after: 0.8031, ratio 0.00 on every region). Seams: none seen in renderCam + 4 walk views (`walk_L2_vs_L5_desktop.png`);
the floor is one mesh (one probe, the room's parallax box), and neighbouring desks on different tiles differ by their
probes' k (1.1 vs 3.8) without a visible step. Two-probe blending was not needed for that and is not built.

**Cost.** 4 probes, Cycles 8 s on the RTX (256 spp, OIDN), 5.40 MB desktop (1.2-1.6 MB each) + 1.43 MB Quest (0.34-0.41 MB);
download 22.8 -> 28.3 MB desktop, 24.3 MB Quest tier. Load (local server, two alternating runs) 2.02 -> 2.09 / 2.19 s
desktop, 2.03 -> 1.91 / 1.95 s Quest tier; decode + draw 100 ms desktop, 40 ms Quest; the probes' total draw 350 ms either
way (the grid's 14 live probes, most of them on the roof the viewer's walkable floor includes). GPU per frame unchanged
(renderCam 0.92 -> 0.91 ms desktop, 0.75 -> 0.72 ms Quest tier: no new sampler or pass).

**Auto-placer.** Classroom: 1 room (classroom + corridor, 63 m², the roof dropped), 4 probes at 1.5 m over the floor on 4.5 x 4 m
tiles, parallax = the room (glTF x -5.67..3.58, z -3.57..4.68, floor to 2.90 m), 0.35 s. Pavilion garden
(`pavilion_garden.blend`, placement only): 4 rooms, 25 probes in 1.6 s on a 0.65 m grid of the site (the 800 m ground no
longer stretches it): the lawn (7356 m², open) 20 probes on ~20 m tiles, the pavilion podium (1495 m², open, floor 1.2 m)
3 probes at 3.0 m, a 43 m² and a 6 m² patch one each. The hedges were "rooms" until the inside-a-solid rule, their tops
until the reach rule. Not yet separated: the pavilion's roofed rooms from its open podium (the majority of the region
is open; its glass and marble walls leave doorways), and the reflecting pools get the lawn's probes.

**Serre_GRP01** (Twinmotion, no Blender file): start view before / after pixel-identical (0 pixels over 8 levels), the
same 1 + 21 probes, GPU 2.15 / 2.23 ms (noise). **What still differs from Cycles**: the chrome legs' sharp highlights (a
256 px cube PMREM'd and box-projected cannot hold a chrome tube's near-field reflection; SSR is off there by design), the
desk tops' diffuse level (-0.21 stop: the lightmap's, C4), the reference's depth of field (the near desk), and the
per-probe calibration's spread. Open: a set per lighting scenario when a Blender scene gets scenarios; the WebGPU path
(`?post=`) loads the panoramas but its calibration median reads 33 (300 without them: the floor read-back there is off,
not L5's) and the desks' metal pipelines exceed 8 vertex buffers (both before L5).

### C4 progress (2026-12-14): Cycles lightmaps as MonoSH (6e item 6)

**Built.** (1) **Bake** (`light_bake.py`, presets Production and Final; job `directional`, `dir_tilt` 45): after the main
DIFFUSE bake, a NORMAL bake of every atlas, then three more DIFFUSE bakes with each BSDF's (and each group's) Normal input
fed by a node group (`_tilt_group`) that tilts the geometric normal 45 degrees at azimuths 0 / 120 / 240 in the texel's
tangent frame (T = cross(ref, n), ref Z when |n.z| < 0.9 else X; the same frame in numpy, `tangent_frame`) on CAMERA
rays only (`Is Camera Ray`: a bake path starts as a camera ray, so the room's bounce light stays the untilted scene's;
checked on a lit plane: the tilt toward the sun gives 0.310 against cos 5 deg x 0.318). The four are cleaned alike
(fill, RT per chart with the one inputScale, fill, stitch) and `solve_monosh` fits E(n) = A + B . n per texel through
them (one constant 4 x 4 inverse in the tangent frame). Written: `WSLM_<n>_dir.exr` (rgb = d, Blender world frame; a =
k = 1 + d . n0), dilated into the gutters, NOT stitched (a seam's two sides are often two normals). The tiny props' fit
(`fit_tiny`) now also takes the three tilted bakes' texels with their normals. (2) **Encode** (`cycles_lightmaps.mjs`
`encodeDirAtlas`): UE's HQ coefficient 1 exactly as Lightmass lays it out (GPULightmass `ConvertToLightSample`: the
luminance SH's L1 over its L0, the colour carrying L0; decode `max(0, dot(SH, (N.yzx, 1)))` with SH.w forced to SH_DC):
colour = E(n0) gain / (SH_DC k), SH.xyz = SH_DC x d in glTF's (z, y, x), per-atlas `lightmapScale1` / `lightmapAdd1`
from the 0.1 / 99.9th percentiles of the lit texels (1.6 % clamp), sRGB-encoded like both halves of UE's export;
`--no-dir` keeps C3's. Round trip against the viewer's decode at the geometric normal and tilted
(`tests/cycles_monosh.test.mjs`; on the real atlas with the bake's normals: median 0.00 stop, 0.06-2 % of texels off by
more than 0.1 stop). `cyclesmaps.py`: BAKE_REV "C4", a missing `dir_file` makes the bake stale, match passes `dir_file`.
(3) **Viewer** (`lightmap_decode.js` / `lightmap.js` / `lightmap_node.js`, both renderers, bicubic too): Cycles scenes
(`asset.extras.webship_cycles` -> `LM_OPTS.cycles`) always decode coefficient 1; `?lmdir=1` (default) UE's linear term at
the shading normal, `?lmdir=0` at the geometric normal (`nonPerturbedNormal`, the A/B baseline), `?lmdir=nl` Geomerics /
Hazel's non-linear L1 rescaled to the linear value at the geometric normal; **SH specular** (`?shspec=k,r0,r1,share`):
the L1 as one light, direction n0 + d, A |d|, three's `BRDF_GGX`, weight smoothstep(0.4, 0.7, roughness), the probe
lowered by weight x |d| / (1 + |d|). WebGPU: merged / instanced Cycles copies use the constant SH_DC instead of the
per-vertex coefficient 1 (two more attributes took normal-mapped merged meshes past 8 vertex buffers: the `?post=` path
failed on the walls; now no pipeline error at all, the desks' metal included).

**The finding that shaped the format.** The first version stored the full L1 (u_n capped at 0.6, then 0.5): on the
Classroom u_n = B_n / E(n0) is above 0.6 on half the texels (the tilted bakes are darker than the lamp-lit centre), so k
reached 2.5, and the decode at n0, E(n0) (1 + d . n0) / k, is exact only when d is read against its own texel's normal.
Anything that mixes texels of different normals (bilinear / bicubic taps around a chair tube, mips of a thin window frame,
the seam stitch) averaged d's normal part away: whole frame -0.11 stop, window wall -0.32, chair legs -0.08 against the
same bake without a direction (the CPU decode at the bake's own normals was exact, so it was not the encode). Stitching d
across hard edges was a second, smaller cause (dark lines on every edge). **Decision: store only the tangential gradient**
(DIR_UN_RANGE 0, k = 1). The level at n0 then does not depend on d, a mixed d reads within a few hundredths of a stop,
and what is lost is only the second-order term u_n (cos(tilt) - 1): under 2 % at 15 degrees of normal-map tilt, 7 % at
30. The format is still UE's (an L1 that happens to be tangent to the surface); the main checkout's viewer reads it as
any directional Lightmass entry.

**Measured, Classroom** (BlendC1 / ClassroomC3b, the L5 export + a C4 Production bake, renderCam vs the Cycles render,
`score_regions.mjs` with the C3b front / left wall boxes added: `<data_root>\exports\ClassroomC4\regions_c4.json`; side
by sides and sheets in `<data_root>\exports\ClassroomC4\`):

| desktop | whole | floor | desk tops | front wall | left wall | window wall | chrome legs | chrome frames | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L5 baseline | -0.149 / 0.7747 | -0.148 / 0.6755 | -0.208 / 0.8031 | -0.262 / 0.8701 | -0.061 / 0.8606 | -0.015 / 0.7356 | +0.269 / 0.5158 | -0.087 / 0.6736 | 0.7349 |
| C4 data, `?lmdir=0` (no response) | -0.144 / 0.7783 | -0.141 / 0.6802 | -0.240 / 0.8027 | -0.270 / 0.8662 | -0.064 / 0.8636 | -0.050 / 0.7479 | +0.310 / 0.5229 | -0.077 / 0.6791 | 0.7402 |
| directional (linear) | -0.145 / 0.7780 | -0.140 / 0.6807 | -0.240 / 0.8026 | -0.270 / 0.8655 | -0.064 / 0.8634 | -0.050 / 0.7476 | +0.308 / 0.5227 | -0.077 / 0.6791 | 0.7399 |
| + non-linear L1 | -0.145 / 0.7780 | -0.143 / 0.6805 | -0.240 / 0.8025 | -0.270 / 0.8654 | -0.064 / 0.8634 | -0.050 / 0.7476 | +0.308 / 0.5226 | -0.077 / 0.6791 | 0.7398 |
| **+ SH specular (default)** | **-0.094 / 0.7809** | -0.086 / 0.6653 | -0.236 / 0.8001 | **-0.188 / 0.8744** | -0.058 / 0.8631 | -0.042 / 0.7479 | +0.408 / 0.5172 | +0.058 / 0.6966 | **0.7423** |
| non-linear + SH specular | -0.094 / 0.7808 | -0.087 / 0.6651 | -0.236 / 0.8000 | -0.188 / 0.8742 | -0.059 / 0.8631 | -0.042 / 0.7479 | +0.407 / 0.5171 | +0.058 / 0.6965 | 0.7422 |

`?tier=quest` (SSR off, 128 px probe cubes): L5 -0.149 / 0.7747, `?lmdir=0` -0.144 / 0.7782, directional -0.146 / 0.7780,
+ SH specular -0.095 / 0.7808 (front wall -0.262 -> -0.188, desk tops -0.207 -> -0.232, crops 0.7350 -> 0.7423): the
same moves. SH specular variants (desktop whole / floor / desk tops / front wall / chrome legs): rough 0.25-0.45 share 1
-0.083 / -0.052 / -0.258 / -0.172 / +0.438 (SSIM 0.7809); share 0 (added on top, no energy split) -0.050 / +0.043 / -0.220
/ -0.151 / +0.583 (0.7793: the doubling, the floor over the render and chrome +0.58); k 0.5 share 0 -0.093 / 0.7804; rough
0.35-0.6 -0.081 / 0.7810; **0.4-0.7 (chosen)** -0.094 / 0.7809 with the best crops (0.7423) and chrome legs (0.5172). The
direction n0 + d matters: with d / |d| alone (a light in the tangent plane) the floor went -0.22 stop and desk tops -0.27.

**Gate**: whole SSIM 0.7809 >= 0.775 met (L5 0.7747); front wall median -0.262 -> -0.188, met; **desk tops not met**
(-0.208 -> -0.236). The desk tops' level is not C4's to move: the same scene served uncompressed (`?raw=1`, scene.glb)
reads desk tops -0.10 stop with L5's lightmaps and -0.11 with C4's; `compress.mjs`'s output costs them 0.11 stop in both
(not investigated: albedo / lightmap compression or the KTX2 mips). Normal-mapped surfaces respond, faintly at this
distance: `?lmdir=1` against `?lmdir=0` moves the floor planks' crop by 0.008 stop mean (0.33 max), the front wall 0.006,
the left wall 0.003; the 2x sheet with the difference x8 (`C4_normalmap_response_2x.png`) shows the planks' and the desk
sides' grain catching the light; the region scores do not move (+-0.001), and the 2x crop review shows no seam, blotch
or dark edge. Non-linear L1: equal to linear within 0.0002 SSIM (the tilts are small next to where the linear lobe goes
negative), kept as `?lmdir=nl`, not the default.

**Cost.** Bake 28 s -> 84-88 s on the RTX 5090 (tilted bakes 11.7 s, normals 1.1 s; the post: four chart denoises
17-20 s, chart crops 26 s, fills 8 s); `WSLM_0_dir.exr` 12.3 MB in the bake folder (not shipped); the HQ PNG 8.0 -> 12.6 MB (coefficient 1 now
holds data), the KTX2 lightmaps 5.6 -> 6.4 MB, download 26.7 -> 27.6 MB (+ the L5 probes). GPU per frame (renderCam,
300 frames, two runs): desktop 0.911 / 0.913 -> 0.910 / 0.925 ms, Quest tier 0.718 / 0.713 -> 0.728 / 0.772 ms (within
the runs' spread). **Serre_GRP01** (Lightmass, copy of its export): start view before / after pixel-identical on both
tiers (max difference 0 levels). RTLightmap for the L1 channels: not tried (L2 rejected it for blotches; the RT-per-chart
denoise gives a smooth direction field: `dir_preview` in the sheets folder).

**BlendC1 export updated** (`export-all -Only cyclesmaps,audit,compress`, the step re-baked on BAKE_REV C4 in 90 s):
its renderCam scores reproduce the table's default row exactly (desktop -0.094 / 0.7809, Quest tier -0.094 / 0.7808);
four walk views (`C4_walk_views.png`) show no seam or dark edge.

Open: the desk tops' 0.11 stop in `compress.mjs`; the chart-crop step runs four times (cacheable: 26 s of the 84);
light layers / scenarios keep the constant on their layers (Blender scenes have none yet); the SH specular is a
single-light approximation tuned on one interior (chrome legs read brighter: +0.41 stop against +0.27).

### Fidelity pass (2026-12-14): the desk tops' 0.11 stop in compress, and the chrome under SH specular

Two findings left open by C4, measured on the Classroom (a copy of the C4 export, renderCam vs the Cycles render,
`score_regions.mjs` with C4's regions file; shots, sheets and side by sides in `<data_root>\exports\ClassroomFidelity\`).

**1. Desk tops darker compressed than raw: not an encoding, the instancing.** Bisected with compress flags on the same
`scene.glb` (desk tops, stops vs Cycles, the C4 viewer): raw (`?raw=1`) -0.108; `scene_c` -0.236; `--no-ktx` -0.220;
`--no-ktx` + `--no-meshopt`, + `--merge-cell-m 0` or + `--cull-distance-m 0`: -0.220 each; `--no-ktx --instance-min 100000`
(no instancing): **-0.108**. The desks (and chairs) are 4+ copies of a mesh, which `compress.mjs` turns into one
InstancedMesh; the cause is in the viewer: the lit materials' world position `vWsPos` (the probe's box projection, SSR's
ray origin) was `modelMatrix x` the vertex without `instanceMatrix`, so every copy projected its reflection as if it stood
at the mesh's origin (`?probes=0` and `?shspec=0` kept the gap: it is the reflection's lookup, not a probe or SH choice).
**Fix:** `lightmap_decode.js` `WS_POS_VERT` (instanceMatrix under `USE_INSTANCING`), used by `lightmap.js`; impostor cards
take their own placement (`impostors.js`, it had the same omission). No compress change: sizes unchanged (desktop 29.13
MB, Quest tier 25.15 MB downloaded; budget 27.6 / 250 MB). The WebGPU path (`positionWorld`) was right already.
What compress still moves, swapping single textures between the raw and the compressed output (fixed viewer): the
lightmap's UASTC encode, floor +0.03, chrome legs +0.03, front wall and desk tops -0.013 (the lightmaps as PNG: -0.114 /
-0.114 / -0.175 / +0.374 against -0.084 / -0.127 / -0.188 / +0.404); not the mips (UASTC with no mips, box or lanczos
mips: the same), not the colour maps' ETC1S level (colour UASTC: whole SSIM 0.7806 against 0.7809 with ETC1S, same viewer), normal maps nothing.
Per texel the atlas' UASTC error is the coarse LogL byte, rms 1.45 levels = 0.15 stop (p1 / p99 +-0.2 stop), the same at
UASTC levels 3 and 4; re-fitting the fine LogL byte against the decoded coarse one halves the chrome / front-wall part
(level 0 only, needs its own mip chain): not built, small. Dropping d's normal part at decode (it should be 0 on Cycles
atlases; UASTC puts a few hundredths there) was tried and rejected: whole SSIM 0.7811 -> 0.7775 (window wall 0.748 -> 0.735).

**2. Chrome over-bright with SH specular: the gate read the AA-widened roughness.** The chair metal (`MI_schoolDesk_metal`,
metallic 1) is polished: roughness map green 0..52 / 255 (mean 0.13). SH specular's weight is smoothstep(0.4, 0.7,
roughness) and read `material.roughness`, which specular AA (Tokuyoshi-Kaplanyan, 6e item 7) widens to 0.5-1 on a thin,
curved tube; there the light n0 + d (one light above every texel: right on a flat wall or floor, wrong around a tube) lit
the whole viewer-facing side at a metal's F0. Measured on the metal pixels alone (a material mask rendered from the
viewer): median +0.47 stop over the render with C4 (L5 0.00), +0.06 with SH specular off. **Fix:** the weight reads the
material's own roughness (`roughnessFactor`: factor x map; TSL: the material's roughness node), the lobe keeps the widened
one; `?shspecaa=1` restores C4's gate. Equal on this scene to excluding metals (tried as a knob, metal 0: identical
numbers), so no metal rule: the cause is the gate. The chrome_legs region box is 77 % floor and desk pixels: its metal
part is now L5's (+0.240 / L5 +0.237), its floor part keeps C4's SH-specular gain (+0.356 / L5 +0.333), hence +0.308.

| desktop (stops / SSIM) | whole | floor | desk tops | front wall | window wall | chrome legs | chrome frames | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C4 | -0.094 / 0.7809 | -0.086 / 0.6653 | -0.236 / 0.8001 | -0.188 / 0.8744 | -0.042 / 0.7479 | +0.408 / 0.5172 | +0.058 / 0.6966 | 0.7423 |
| 1: instanced vWsPos | -0.082 / 0.7817 | -0.084 / 0.6684 | -0.127 / 0.8033 | -0.188 / 0.8743 | -0.042 / 0.7476 | +0.404 / 0.5290 | +0.064 / 0.6972 | 0.7443 |
| **1 + 2 (default)** | -0.096 / **0.7811** | -0.089 / 0.6812 | **-0.128** / 0.8060 | -0.188 / 0.8744 | -0.042 / 0.7476 | **+0.308** / 0.5338 | -0.042 / 0.6829 | 0.7427 |
| 1 + 2, `?raw=1` | -0.098 / 0.7857 | -0.119 / 0.6737 | -0.109 / 0.8160 | -0.168 / 0.8708 | -0.041 / 0.7460 | +0.280 / 0.5488 | -0.045 / 0.6928 | 0.7490 |

| `?tier=quest` | whole | floor | desk tops | front wall | chrome legs | chrome frames | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C4 | -0.094 / 0.7808 | -0.089 / 0.6648 | -0.232 / 0.8002 | -0.188 / 0.8742 | +0.413 / 0.5170 | +0.056 / 0.6966 | 0.7423 |
| 1 | -0.081 / 0.7814 | -0.087 / 0.6677 | -0.114 / 0.8036 | -0.188 / 0.8742 | +0.410 / 0.5264 | +0.062 / 0.6974 | 0.7438 |
| **1 + 2** | -0.096 / 0.7807 | -0.093 / 0.6805 | -0.116 / 0.8062 | -0.189 / 0.8743 | +0.314 / 0.5312 | -0.042 / 0.6832 | 0.7422 |

Metal pixels only (median stops, all / in the legs box / in the frames box): L5 -0.002 / +0.237 / -0.177; C4 +0.473 /
+0.685 / +0.428; 1 + 2 +0.057 / +0.240 / -0.016 (Quest tier +0.060 / +0.237 / -0.010). Whole frame: the median goes back
to -0.096 because C4's -0.094 held the chrome's lift; SSIM 0.7811 desktop, 0.7807 Quest tier (C4 0.7809 / 0.7808); the
front wall and floor gains of C4 stay. In the crop sheet the chrome reads as L5's darker grey; the render's thin white
highlight lines along the tubes are missing at any setting (specular AA's widening turns the polished tubes matte: the
metal pixels' MEAN is 1.2 stops under the render's); `?specaa=0` gives +0.18 on the metal median and the same SSIM.
WebGPU path (`?post=gtao`): loads without errors, `?shspecaa=1` within 0.001.

**Serre_GRP01** (Lightmass, start view, a copy of its export, the C4 viewer against this one): **not** pixel-identical, by
the instancing fix (SH specular is off on Lightmass scenes): 2.6 % of pixels move by more than 8 levels on the desktop
(max 161), 2.8 % on the Quest tier, mean luma 145.3 -> 145.0 / 144.5 -> 144.2; all on instanced copies (the fence rails
and posts, the light poles, the trunks' sections), whose reflections now come from where each copy stands, as an
un-instanced copy's always did. Diff: `<data_root>\exports\ClassroomFidelity\serre_diff_after_before.png`.

Open: the lightmap UASTC's LogL error (above); polished metal under specular AA; the Classroom's play zone (one camera
+-30 m, margin 30 m) shrinks to a point, so 97 of its 107 colour maps are "far" ETC1S (UASTC for all: +6 MB, SSIM no better).

### Exterior validation scene (owner, 2026-12-13)
After the 6d workstreams the whole pipeline is redone on an exterior and everything that breaks is fixed; the goal is the
best quality in the web viewer AND on Quest, judged against a Cycles render of the original. Scene chosen by the owner:
**Barcelona Pavilion + garden** - Blender's CC-BY Barcelona Pavilion demo (eMirage; already downloaded under the data
folder's `sources/blender/pavilion`), extended by WebShip into a garden exterior with Poly Haven CC0 assets (trees, shrubs,
grass, ground materials) and a Poly Haven HDRI sky with a sun. The extension is built by a script (reproducible, credited
in the scene's credits) so the test covers vegetation, water, glass, marble and a large sunlit site.

### Exterior baseline (Pavilion garden, 2026-12-14)

The whole Blender route on the exterior validation scene, unchanged in method: `pavilion_garden.blend` (Blender 5.3,
AgX, exposure -0.5, a sun-free HDRI world + a Sun lamp; 1,348 objects, 10,207 instances of 85 prototypes, 147 unique
meshes, 24 M realised triangles), the add-on headless (`-b -Y`, loaded from the repo), the exterior profile, intake
`lighting` = `keep_blender_sun`, baker `cycles`, preset `production`; scratch project `<projects_root>\BlendPavilion`,
map `/Game/Maps/Pavilion`; data, logs, shots and side by sides in `<data_root>\exports\PavilionBaseline\`.

**What broke, and the fixes (each with a test):**

| # | Breakage (measured) | Cause | Fix |
| --- | --- | --- | --- |
| 1 | Export never finished (stopped after 29 min, single core) | the lightmap UV ladder ran ~30 attempts of 8 s Smart UV + 15 s pure-Python texel check on a 1.85 M-triangle jacaranda of **509 k leaf islands** (no layout can be clean at 1024: ~8.6 k texels needed), and Blender's Lightmap Pack ran minutes per level on a 142 k-face sapling; the light bake repeated it (failed meshes are not in the layout cache) | `lightmap_uv`: give up after the first level when the islands need more than 2 x `lightmap_max` (`too_many_islands`), skip the other Smart UV margins and Lightmap Pack when they cannot fit; the report lists the 10 slowest layouts. Lightmap UVs 199 s, export 511 s |
| 2 | Every plant material became `M_WS_Glass` (translucent foliage) | Poly Haven's plant group is Add(Principled alpha, Mix(Translucent)); the material bake took an Add Shader as a 50 / 50 mix, so cut texels baked at **0.5** (opacity min 0.5, nothing ever cut) | `material_bake`: an Add Shader's transparencies add, opacity = clamp(a + b - 1); cache version 5. 60 cut-out materials now `M_WS_Masked` |
| 3 | The pavilion's glazing opaque (opacity 1.0), black | `glass_architectural` = Mix(Facing, Add(Transparent, Glossy), Glossy): Add(Transparent, x) kept x's opacity | Add(Transparent, glossy-only) is glass at GLASS_OPACITY with a white tint (the glossy colour, 0.011, is the pane's F0, not a tint); else the add rule. Cache versions 6, 7 |
| 4 | The light bake's tiles scaled **x 0.25** (texel budget), ground 256, pavilion 1.3 % of the texels, noise median 0.076, 886 s, 4 atlases | 9.6 k plants (+ 6.7 k pebble instances, all vegetation-tagged) took 95 % of the tile texels | bake job `vegetation` "constant" (default): vegetation-role placements leave the atlas as one colour + an L1 direction each (the tiny-prop path, 16-texel scratch tiles). 10,190 plants constant; 115 receivers on 2048^2 + 2048 x 1024 at scale 1 (ground 1024, paths / hedges 256-512); noise median 0.0033; **365 s** |
| 5 | `cycles_lightmaps.mjs` threw "no EPIC_lightmap_textures" | the exterior profile lights the Unreal level dynamically: no Lightmass bake, so scene.glb has no lightmap entries | `cyclesmaps.py match` finds a lightmap-less node's channel by the bake's UV signature over its TEXCOORD sets and marks `new_entry`; `injectCycles` adds the extension and the node entries. 10,302 of 10,316 nodes on Cycles lightmaps, no Lightmass at all |
| 6 | The Movable sun (dynamic exterior) would be added live on top of lightmaps that hold it | lights.json kept Unreal's mobility | export-all, after `lights` on a Cycles scene: `cyclesmaps.py lights` marks every light baked (`mobility` static, `mobility_unreal`, `baked_by`) |
| 7 | Black sky in every viewer shot (sky region -4.3 to -4.7 stops) | the dynamic path never used Blender's world (`keep_blender_sun`), and the Blender-sky path builds no dome, so lights.json had no `sky` | `lighting.dynamic_sky_source`: Blender's world on the dynamic path too, with its visible dome; the dome's intensity = strength x per_watt (`hdri.apply(dome_intensity)`; at 1 the sky was +1 stop); the viewer turns a sky without a sun pixel by the dome's own turn |
| 8 | Collision **17.6 M triangles, 481 MB, 12 min** | Blender plants are on M_WS_Masked + the `webship-role-vegetation` tag; collision only dropped M_WS_Foliage plants | `collision_export`: the vegetation tag also means a plant: **58,752 triangles, 1.3 MB, 24 s**; site 209.6 -> 144.6 MB |

Also met: `blender_intake.py` from Git Bash needs `MSYS_NO_PATHCONV=1` (else `/Game/...` becomes a Git install path);
without `keep_blender_sun` the intake replaces Blender's sun by WebShip's preset one (the viewer's fill for unlit meshes
then shades from the wrong direction); export-all's `shots` step serves on 8962 by default. Not broken: memory (bake
peak 20.4 GB RAM, 11 GB GPU before fix 4, 9.5 GB after), instancing (10,207 instances, 85 prototypes kept), the USD
import (10,315 actors, 407-643 s), the look (AgX LUT), Cycles probes (25 auto-placed, 76 s).

**Timings (RTX 5090, Ryzen 9 9950X):** Blender export 511 s (material bake 280 s uncached / 10 s cached, lightmap UVs
199 s); Unreal import 407-643 s; materials 303 s, lighting 31 s, audit 169 s (one source-side FAIL, `Cube_099_frozen_0`);
Cycles bake 365 s (UVs 51, build 52, bake 18, normals 4, tilted bakes 47, buried 16, denoise 17, dilate 11, charts 28,
directional solve 48 s); export-all gltf 93 s (262.6 MB GLB, 10,316 nodes), cyclesmaps 8 s, blenderprobes 81 s,
compress 46 s. **Sizes:** site 144.6 MB; the page downloads 176.3 MB desktop / 153.8 MB `?tier=quest` (Cycles probes
31.0 / 8.5 MB of it); lightmaps KTX2 5.3 + 2.0 MB + the plant constants 0.19 MB; geometry 75 MB, textures 66 MB; 153
draw calls (budget 1,200). **GPU per frame** (timer query, 300 frames, 1280 x 720, RTX 5090): desktop 1.90 / 2.20 / 1.10
/ 1.31 ms, Quest tier 1.78 / 2.05 / 1.02 / 1.17 ms (approach / garden / terrace / pool view), 69-147 calls; load 7.6 s
desktop, 5.6 s Quest tier (local server).

**Scores** (`score_regions.mjs`, viewer default path vs the Cycles reference at each camera; regions in
`<data_root>\exports\PavilionBaseline\regions\<camera>.regions.json`, eyeballed boxes; stops of the median / SSIM;
side by sides `scores_final\<camera>_side_by_side.png`):

| camera | tier | whole | sky | marble | glass | travertine | trav. floor | roof soffit | white wall | pool water | paving | sunlit ground | shaded ground | canopy | shrubs | hedges | grass | hills |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| approach | desktop | -0.01 / 0.676 | -0.01 / 0.961 | -0.23 / 0.808 | -4.36 / 0.338 | -0.01 / 0.763 | | | | | | +0.18 / 0.523 | -0.52 / 0.479 | +1.06 / 0.493 | -1.03 / 0.343 | -0.23 / 0.638 | -0.44 / 0.357 | |
| approach | quest | -0.01 / 0.677 | -0.01 / 0.961 | -0.23 / 0.809 | -4.37 / 0.337 | -0.01 / 0.763 | | | | | | +0.18 / 0.523 | -0.52 / 0.479 | +1.06 / 0.493 | -1.03 / 0.343 | -0.23 / 0.638 | -0.44 / 0.357 | |
| garden | desktop | +0.19 / 0.665 | +0.10 / 0.997 | -0.14 / 0.791 | -1.06 / 0.417 | +0.03 / 0.779 | | | +0.12 / 0.926 | | | +0.11 / 0.669 | -0.10 / 0.432 | +1.07 / 0.511 | -0.17 / 0.374 | -0.61 / 0.460 | +0.12 / 0.747 | |
| garden | quest | +0.19 / 0.665 | +0.10 / 0.997 | -0.14 / 0.790 | -1.06 / 0.418 | +0.04 / 0.778 | | | +0.12 / 0.926 | | | +0.11 / 0.668 | -0.10 / 0.432 | +1.07 / 0.511 | -0.17 / 0.374 | -0.61 / 0.460 | +0.12 / 0.747 | |
| terrace | desktop | +0.44 / 0.703 | +1.26 / 0.823 | | | | | | | | -0.12 / 0.634 | +0.08 / 0.647 | +0.17 / 0.498 | +1.24 / 0.553 | -0.23 / 0.532 | -0.32 / 0.743 | +0.08 / 0.600 | +0.11 / 0.465 |
| terrace | quest | +0.44 / 0.703 | +1.26 / 0.823 | | | | | | | | -0.12 / 0.634 | +0.07 / 0.647 | +0.17 / 0.498 | +1.24 / 0.553 | -0.23 / 0.531 | -0.32 / 0.743 | +0.08 / 0.600 | +0.11 / 0.465 |
| pool (Camera) | desktop | +0.89 / 0.674 | +0.52 / 0.980 | +0.41 / 0.594 | -1.76 / 0.413 | +0.08 / 0.889 | +0.60 / 0.376 | +0.03 / 0.951 | | +2.54 / 0.514 | | | | +0.45 / 0.646 | | | +0.24 / 0.386 | |
| pool (Camera) | quest | +0.89 / 0.675 | +0.52 / 0.980 | +0.41 / 0.593 | -1.50 / 0.435 | +0.08 / 0.888 | +0.61 / 0.376 | +0.03 / 0.951 | | +2.54 / 0.514 | | | | +0.45 / 0.646 | | | +0.24 / 0.386 | |

Whole-frame progression (desktop, stops / SSIM; approach, garden, terrace, pool): before fixes 7 (black sky) -2.29 /
0.398, -1.84 / 0.397, -3.19 / 0.436, +0.13 / 0.470; sky with dome intensity 1 +0.58 / 0.662, +0.59 / 0.648, +0.45 / 0.686,
+1.22 / 0.659; final -0.01 / 0.676, +0.19 / 0.665, +0.44 / 0.703, +0.89 / 0.674. The Quest tier equals desktop within
0.002 SSIM everywhere but the glass (SSR off: -1.50 against -1.76 on the pool view). **The Cycles light itself
carries**: travertine -0.01 to +0.08 stop (SSIM 0.76-0.89), the white wall +0.12 (0.93), the soffit +0.03 (0.95), sunlit
ground +0.07 to +0.18, paving -0.12.

**Gap list, ranked by measured impact:**

1. **Pool water** (pool view +2.54 stops, SSIM 0.51, 40 % of the frame): drawn as an opaque reflector. With live
   probes (`?bprobes=0`) the water turns black, with the Cycles panoramas white (`shots_water\water_ab.png`): nothing is
   transmitted, so the pebble bed (a texture on `Plane_003`) never shows, and the unlit fill's sun shadow lands on the
   surface. Cycles' water is a Glass BSDF with a bump map over that bed. **New item W** (water as a refracting /
   transmitting surface over a lightmapped bed, Fresnel by angle, the pool's own probe or a planar reflection); touches
   X3 for the reflected sky.
2. **Glass and the pavilion seen through it** (glass region -1.06 to -4.37 stops, SSIM 0.34-0.44): the panes are glass
   now (fix 3), but what is behind them reads near black. Candidates, not separated yet: the interior's lightmaps (the
   pavilion pieces' black share per placement 0.18-0.26, against 0 on the Classroom: shade under the roof judged against
   a sunlit p95, or the buried-texel pass on thin walls), the thin-glass draw (opacity 0.15 + Fresnel 0.5 over a dark
   probe), and no probe inside the pavilion (the auto-placer joins the roofed rooms to the open podium, L5's open item).
   **New item G** (exterior glass), with L5.
3. **Vegetation** (canopy +0.45 to +1.24 stops, SSIM 0.49-0.65; shrubs -0.17 to -1.03, SSIM 0.34-0.53; grass SSIM
   0.36-0.75; shaded ground under plants -0.52 / 0.48): every plant is one colour + one direction (fix 4's interim), with
   no sky occlusion inside the crowns, no leaf translucency, no contact shadow from a plant onto the lawn other than the
   bake's; the 9 large trees (jacaranda, island tree: no lightmap layout possible) get the viewer's unlit fill; the
   jacaranda and pine materials stay `M_WS_Glass` because their **mesh-mode material-bake atlas cannot hold leaf alpha**
   (2048 px: 76 % binary, under the 80 % mask rule; the pine at 256 px for 116 k faces: a blur). **X2** (probe grid +
   vertex sky occlusion, then impostors far) and a **new item MB-foliage** (UV-mode bake or the artist's leaf textures
   kept for dense foliage).
4. **Sky toward the horizon** (pool view sky +0.52, terrace +1.26 stops; hills +0.11): the dome shows the sun-free HDRI
   without Cycles' horizon haze; the dome's orientation follows the world's rotation (fix 7) but was not checked against
   a feature (a clear sky has none). **X3** (Blender's world rendered by Cycles as the viewer's sky, aerial perspective).
5. **Hedges** (-0.23 to -0.61 stop, SSIM 0.46-0.74): Cycles shows a mottled procedural noise, the viewer a flat green
   (the material bake of the hedge's object-space noise, at the bake's resolution). **New item MB-procedural** (material
   bake resolution / texture space for large procedural surfaces).
6. **Sun shadows near the visitor**: sunlit ground and paving are within 0.2 stop, but contact and plant shadows are as
   soft as the lightmap (ground 1024 over 800 m: ~1.3 texels / m) and the 9 unlit trees take the fill's shadow map.
   **X1** (sun as shadowmask, analytic near the visitor).
7. **Quest**: 153.8 MB to download on the Quest tier (Cycles probes 8.5 MB, 25 probes), 10,316 nodes, GPU 1.0-2.1 ms on
   the RTX at 1280 x 720 (headset not measured). **Q** (budgets, probe count / size for exteriors, plant constants vs
   per-instance cost).
8. Smaller, seen by eye: the roof's fascia reads black (desktop and Quest), a glass lantern box above the roof shows
   grey (Cycles: near invisible); the audit's `black share` is relative to the brightest 5 %, which flags plain shade on
   a sunlit exterior (C2's metric, to revisit for exteriors); export-all's `shots` step defaults to port 8962
   (collides with a running preview); the bake audit's one source-side FAIL (`Cube_099_frozen_0`).

**Installed plugin**: fixes 7 and 8 are in the plugin's Python (`lighting.py`, `hdri.py`, `collision_export.py`); the
baseline ran them through a worktree wrapper. Until the engine's copy is synced, export-all and tm-step reproduce the
black sky and the 17.6 M-triangle collision.

### X2 vegetation (2026-12-14): irradiance volume, vertex sky occlusion, MB-foliage, MB-procedural

Gaps 3 and 5 of the exterior baseline, on a copy of the Pavilion garden (`<data_root>\exports\PavilionVeg\`: the whole chain
again, Blender export -> Unreal -> export-all + the new step; shots, sheets and logs there).

**Built.**
- **X2, the volume** (`webship_export/veg_volume.py` + `veg_place.py`, runner `Tools/blender/vegvolume_blend.py`, export-all
  step `vegvolume` = `Tools/three/veg_volume.py` plan / stamp + `veg_vertex.mjs`; viewer `vegetation.js`): a grid of
  irradiance probes over every plant, two cascades (0.5 m over the play zone's near box up to 6 m, 1 m over the site's
  plants), baked by Cycles in one DIFFUSE bake of a mesh of invisible 4 mm triangles (14 directions a probe, colour
  attribute per corner: the scene's lights, world and 4 diffuse bounces, the plants included) + a small sun-only bake for
  the sun's visibility V. The fit keeps the ambient as a colour and a luminance L1 direction after taking the sun's direct
  share out; the viewer adds the sun back analytically (`E = rgb (1 + d . n) + sun V max(0, n . s)`), lights the back of a
  leaf with the same at -n times the material's translucency (read off the Blender tree: Poly Haven's Translucent weight,
  0.3-1 on leaves, 0 on bark) and skips three's directional lights, the plant's lightmap constant, the fill and the SH.
  One RGBA8 3D texture (sqrt colour + V, direction), two trilinear fetches a pixel, no pass: WebXR / Quest alike. Plants
  are found by material stem (`MI_<blender material>[_v<n>]...`), so the 9 trees without a lightmap layout take the same path.
  Probes inside solid geometry (a ray up meets a face facing up: under the ground, inside the podium or a hedge) are
  filled from their valid neighbours (78.9 k of 254 k on the Pavilion).
- **Per-vertex sky occlusion**: each plant mesh of the export's scene.glb rebuilt in Blender (one per distinct geometry: the
  jacaranda's 4 material variants share one), its cut-outs as transparency, white world, DIFFUSE direct per vertex on each
  face side, smoothed (two 1-ring passes) and kept at 16 levels -> `_WS_VEGAO` (VEC2 u8, stride 4) in scene.glb, carried by
  compress (dedup keeps one accessor per geometry). The viewer applies it x 0.8 (`?vegao=`): at 1 the crowns read 0.46-0.52
  stop under Cycles (the probes inside a crown already hold part of what the vertex sees), at 0 0.29-0.92 over.
- **MB-foliage / MB-procedural, one cause**: an atlas ("mesh" mode) evaluated the material through the ATLAS being baked
  into (it is the render-active UV map while it bakes): the jacaranda's leaf texture came out spread over its atlas (random
  alpha per leaf: glass in Unreal), the hedges' metre-scale UV noise as four blobs per hedge. `material_bake.py`: (a)
  `pin_uv`: implicit UV references read the mesh's own map; (b) mixed meshes: only the mesh-mode slots go into the atlas, the
  others keep their material and their own UVs in the atlas map (the jacaranda's trunk atlas next to its UV-mode leaves);
  (c) an atlas whose smart project covers < 35 % of the square is laid out again by Lightmap Pack (hedges: 8-18 % -> 80-90 %);
  (d) view-dependent coordinates (the leaves' Camera-space colour noise) are frozen to their mean instead of forcing an
  atlas; (e) an Attribute node reading a UV map by name (the pine) is a UV coordinate; (f) a UV-mode cut-out keeps its
  source image's size (1024: the density rule gave 256). BAKE_VERSION 8. The jacaranda, island tree and pine leaves are
  now 1024 px UV-mode cut-outs (opacity mean 0.23-0.25, binary): **M_WS_Masked**, alpha-to-coverage with MSAA; the hedges'
  2048 atlases hold the noise at ~50 texels / m.

**Measured** (the four reference cameras, 1280 x 720, `score_regions.mjs`, stops of the median / SSIM; baseline = the
exterior baseline's final shots; after = the X2 export, default viewer). Desktop:

| camera | whole | tree canopy | shrubs | hedges | grass |
| --- | --- | --- | --- | --- | --- |
| approach | -0.01 / 0.676 -> -0.06 / 0.762 | +1.06 / 0.493 -> **-0.11 / 0.698** | -1.03 / 0.343 -> **+0.12 / 0.549** | -0.23 / 0.638 -> **-0.31 / 0.829** | -0.44 / 0.357 -> -0.44 / 0.454 |
| garden | +0.19 / 0.665 -> +0.16 / 0.765 | +1.07 / 0.511 -> **+0.10 / 0.737** | -0.17 / 0.374 -> **+0.08 / 0.558** | -0.61 / 0.460 -> **-0.12 / 0.873** | +0.12 / 0.747 -> **+0.12 / 0.799** |
| terrace | +0.44 / 0.703 -> +0.39 / 0.802 | +1.24 / 0.553 -> +0.90 / **0.751** | -0.23 / 0.532 -> **+0.01 / 0.693** | -0.32 / 0.743 -> **+0.18 / 0.855** | +0.08 / 0.600 -> **+0.07 / 0.666** |
| pool (Camera) | +0.89 / 0.674 -> +0.90 / 0.693 | +0.45 / 0.646 -> +0.46 / 0.609 | | | +0.24 / 0.386 -> **-0.05 / 0.825** |

The `?tier=quest` rows equal these within 0.01 stop / 0.006 SSIM (shrubs 0.549 / 0.558 / 0.692; the glass of the pool view
-1.62 against -1.91, SSR off as before). Plant pixels alone (the canopy boxes without the pixels that are sky in the
reference or the shot): approach +1.52 -> **-0.14**, garden +1.58 -> **-0.22**, terrace +1.78 -> **-0.31**, pool +0.39 ->
**+0.37** (both tiers). The four regions' SSIM rise on every camera (+0.05 to +0.44) but the pool view's canopy (-0.037).

**Gate, read honestly.** Met: shrubs, hedges on every camera (|stops| <= 0.31, SSIM +0.11 to +0.41); grass on three
cameras; canopy on approach and garden; Quest moves the same way. Not met: (1) **terrace canopy +0.90**: the box is half
sky and the viewer's sky is +1.24 stop over the render's (gap 4, X3); its plant pixels are -0.31. (2) **pool-view canopy
+0.46 / SSIM 0.609** (baseline +0.45 / 0.646): far jacarandas, plant pixels +0.37; the SSIM loss is the masked leaflets'
sub-pixel speckle against the render's smooth crown (the baseline's glass leaves were smooth and wrong: translucent, the
sky through them). (3) **approach grass -0.44** (baseline -0.44): the box is lawn, a lightmapped surface, darker in a strip
along the hedge (the 1.3 texel / m ground lightmap: X1), the clumps in it do not move the median. Other regions worse by
more than 0.05 stop: **terrace shaded ground** +0.17 -> -0.23 (the island tree's trunk base, over-bright under the unlit
fill before, now under the tree's own shade) and **pool-view glass** -1.80 -> -1.91 desktop / -1.53 -> -1.62 Quest (the
garden seen through and reflected in the glass, now darker; the glass itself is item G). Everything else within 0.02 or
closer to the render (approach shaded ground -0.52 -> -0.37, hills +0.11 -> -0.05).

**Cost.** GPU per frame (timer query, 300 frames, two runs, RTX 5090, 1280 x 720; approach / garden / terrace / pool):
desktop 1.90 / 2.20 / 1.10 / 1.31 (baseline) -> 1.55 / 1.82 / 0.93 / 1.10 ms; Quest tier 1.78 / 2.05 / 1.02 / 1.17 ->
1.43 / 1.69 / 0.85 / 0.98 ms (the same export with `?veg=0`: 1.98 / 2.26 / 1.23 / 1.39 and 1.85 / 2.10 / 1.14 / 1.28: the
masked leaves cost 0.1 ms over the glass ones, the volume path saves 0.3-0.45 ms: no bicubic lightmap decode, shadow-map
lookup or SH on plants). Download 176.33 -> 176.43 MB desktop, 153.80 -> 153.89 MB Quest tier: the volume +2.17 MB, the
occlusion attribute +2.69 MB (2.88 M distinct vertices, 0.9 byte each), the material bake's fix -4.8 MB (the jacaranda's
four 2048 atlases gone; its leaves 1024 UV-mode maps). Load 7.6 -> 4.6 s desktop, 5.6 -> 3.9 s Quest tier (no live probe
SH for the 9 trees). Bake: the step `vegvolume` 70 s (Blender 65: validity 10, volume 14, sun 2, vertex occlusion 38);
the Blender export 506 s (material bake 226 s, uncached; baseline 280).

**Classroom / Serre.** Their exports have no `vegetation.json`: the viewer's path is unchanged. Classroom renderCam
(ClassroomFidelity working copy) pixel-identical to the HEAD viewer on both tiers: -0.096 / 0.7811 desktop, -0.096 /
0.7807 Quest. Serre_GRP01 start view pixel-identical on both tiers. The material bake's fix applies at the next Blender
export: the Classroom has 23 mesh-mode materials (vertex colour `Col` + images: desks, floor planks, door, windows) whose
atlases will then sample their textures at the mesh's own UVs (today: the image spread over the atlas) and keep their
Principled / UV-mode slots out of the atlas: a correction, not measured on the Classroom here.

Open: the sky (X3) decides the canopy boxes' medians; leaf speckle at distance (a prefiltered impostor or a coverage
bias for the far mips); the lawn's shade strip (X1); the vertex occlusion's 2.7 MB could drop to a per-plant local grid;
WebGPU (`?post=`) keeps the constants.

### X3 sky (2026-12-14): the Blender world's turn, a quarter turn off

Gap 4 of the exterior baseline (sky region +1.24 stop on the terrace, +0.52 on the pool view; the terrace canopy +0.90
because its box is half sky), on a copy of the X2 export (`<data_root>\exports\PavilionSky\`: shots, scores, logs).

**Cause, measured.** Not the exposure, the look or a haze: the viewer showed **another part of the sky**. A yaw scan
(Blender, `-b -Y --factory-startup`, a script of our own: each reference camera's sky pixels against the HDRI sampled at
every turn 0-359 deg, mirrored or not, Pearson on log luma) puts the Cycles references at a turn of **104 deg** on all four
cameras (r 0.87-0.999; the world's Mapping Z rotation is -256.12 = 103.88) and the viewer's shots at **14 deg** (r
0.87-0.998): 90 deg apart. The terrace looked toward the HDRI's cloud bank instead of the clear blue the render shows.
Blender's equirect lookup starts its azimuth at +X (u = 0.5 - atan2(y, x) / 2pi after the Mapping's turn); `hdri.py`'s
dome at Unreal's -Y (u = 0.5 + atan2(X, -Y) / 2pi of the direction turned by -Rotation, Unreal's axes Blender's (x, -y,
z)). `usd_intake.blender_sky` passed Blender's turn unchanged as the dome's Rotation, so Unreal's dome, its sky light and
lights.json `sky.rotation_deg` (the viewer turns by 90 - rotation_deg) were all a quarter turn off. The other suspects,
checked: the .blend has no world volume, no volume object and no mist pass (Cycles shows no aerial perspective: the
horizon haze is in the HDRI itself), so **no fog was added**; intensity (strength x per_watt) and the look LUT are right
(the sky's median lands at 0.00 / +0.01 stop once turned); the Pavilion's sky has no backdrop (plain background).

**Fix.** `usd_intake.dome_rotation` (Rotation = Blender's turn + 90, wrapped), `blender_sky` returns it as
`dome_rotation_deg` for a world read from the sidecar, `lighting._apply_blender_sky` gives it to `hdri.apply`. A
hand-set `lighting.blender_sky` (the Classroom's portal render, `portal_sky.py`, whose camera looks along Blender +Y =
Unreal -Y, the dome's u = 0.5) keeps its number: it was right. No viewer code changed. Verified end to end on the copy:
Unreal's `lighting` step headless (dome Rotation -166.1 deg), export-all `lights` (lights.json `rotation_deg`
-166.12, nothing else in the file changed). An export made before this needs its `lighting` and `lights` steps again.
Not handled: a Mapping node of type TEXTURE (the inverse turn) is read by the add-on as a POINT one.

**Measured** (`score_regions.mjs`, stops / SSIM, desktop; the `?tier=quest` rows move the same way within 0.01 / 0.001):

| camera | sky | whole | tree canopy | hills | other regions |
| --- | --- | --- | --- | --- | --- |
| approach | -0.03 / 0.983 -> **+0.00 / 0.984** | -0.06 / 0.762 -> -0.03 / 0.762 | -0.11 / 0.698 -> -0.10 / 0.697 | | unchanged (glass SSIM +0.001) |
| garden | +0.10 / 0.997 -> **+0.00 / 0.999** | +0.16 / 0.765 -> +0.01 / 0.771 | +0.10 / 0.737 -> -0.14 / 0.781 | | unchanged |
| terrace | +1.24 / 0.877 -> **+0.01 / 0.960** | +0.39 / 0.802 -> -0.01 / 0.842 | +0.90 / 0.751 -> **+0.01 / 0.851** | -0.05 / 0.847 -> -0.06 / 0.877 | unchanged |
| pool (Camera) | +0.52 / 0.980 -> **+0.00 / 0.998** | +0.90 / 0.693 -> +0.34 / 0.700 | +0.46 / 0.609 -> **+0.03 / 0.664** | | glass SSIM 0.420 -> 0.418 (the garden reflected in it); grass SSIM +0.015 |

The garden canopy moves from +0.10 to -0.14 stop (0.04 further, SSIM +0.044): its box's sky pixels now match, leaving
the plant pixels' -0.2 (X2). GPU per frame (timer query, 300 frames, RTX 5090, 1280 x 720; approach / garden / terrace /
pool): desktop 1.554 / 1.828 / 0.936 / 1.101 -> 1.541 / 1.812 / 0.934 / 1.096 ms, Quest tier 1.431 / 1.693 / 0.839 / 0.974
-> 1.424 / 1.694 / 0.840 / 0.971 ms: no change (a turn costs nothing). Classroom (no lights.json sky; its hand-set portal
sky keeps Rotation 0) and Serre (a Twinmotion sky with a sun pixel, not a Blender world) take no new path and no viewer
file changed: unchanged by construction.

### L3 texel density (2026-12-14): the band rule's atlases spent where they are seen and where the light changes

The owner: "the texel density should be more intelligent". Until L3 a placement's tile followed its size and class only
(`lightmap_uv.band_res`): the Pavilion's ground got 1.3 texels / m everywhere (the garden around the visitor is 1 % of its
800 m plane, its UV chart held **1.06 %** of the square next to a horizon ring of 79 %), so plant and hedge shadows near
the visitor were mush and the approach lawn read -0.44 stop.

**Built** (`webship_export/texel_density.py`, wired in `light_bake.py` step 3; job `density` `importance` | `bands`, the
Production and Final presets bake by importance, Preview by bands; `density_opts`, `views`; Tools/blender/README.md):
- **Seen** = demand D, screen pixels per metre of surface: the scene's cameras (frustum weight 1, around them 0.35) and a
  walk grid at the cameras' median height over their footprint + 4 m (0.5, every direction); D = w sqrt(cos) /
  (distance x 0.0012 rad). No occlusion test.
- **Light changes** = C, stops per metre: a **point pre-bake** (Cycles DIFFUSE into tiny invisible triangles, as X2's
  volume; 1024 spp, 48 k points on the Pavilion, 94 k on the Classroom, 2-4 s) at clusters of 4 points per placement: a
  point twice (the bake's noise) and two neighbours of the same orientation 5 cm - 1 m away. Two first versions were
  wrong, measured: tangent-plane offsets left small / curved surfaces (26 % of the Classroom walls' offset points read 0,
  inside geometry: 100+ stops / m on mouldings), and 1-2 cm spacings at 128-384 spp read 20-30 stops / m of pure noise on
  plain boards. Now: neighbours from the placement's own surface samples, zero points dropped, the noise subtracted
  (E[dl^2] = h^2 |grad|^2 / 2 + 2 sigma^2) and averaged over 3 clusters before the root.
- **Error** of a placement at tile side r: sum over its candidate points (drawn by area x D^2 on placements over 8 m) of
  a (C + 0.1) D g(t D), t = metres per texel there, g(x) = x^2 / (1 + x): edge pixels x blur pixels x contrast.
- **Repack** (non-uniform UV scaling by chart; geometric splitting needs a re-export through Unreal, not done): a
  placement that is its object's only one, at least 4 m, with 2-64 charts, scales its charts apart (density ~ (K_c /
  A_c)^(1/3), none under 1/32 of the densest, shelf-packed, no rotation) when its predicted error drops by a quarter.
  bake.json `uv_repack` (per chart: its ORIGINAL box, uv' = s uv + o, glTF convention); `cyclesmaps.py match` still pairs
  on the original layout and passes it on; `Tools/three/lightmap_repack.mjs` (called by `cycles_lightmaps.mjs`) finds the
  glTF's charts by equal UV corners across primitives, pairs them by box, rewrites the node's lightmap UVs into a new
  accessor (a mesh shared with another node is copied); a node it cannot pair gets no Cycles lightmap and is listed. The
  viewer, compress.mjs and lightmap*.js are untouched (the UVs arrive rewritten).
- **Allocation**: per placement between its floor (its layout's `res_min`, where C1 planned the 2-texel margins; at most
  2 halvings under the band rule) and its ceiling (8 x the band rule, the atlas side); the budget is the band rule's
  ATLASES (same count and size; their free corner is spent too); greedy (best error drop per texel) and Lagrangian
  (error + lam r^2, lam bisected), each packed into the band rule's atlases, the lowest predicted error wins with the
  band rule as a candidate (never predicted worse). bake.json `density`: budget, method, texels per class, the 10 biggest
  movers with D and C, repacks, pre-bake points, timings; per placement `density`. `BAKE_REV` "L3" (cyclesmaps.py): every
  Cycles project bakes again at its next export.
- Debug key `pack_shuffle` (the same allocation packed in another order): the control below.

**Pavilion** (`<data_root>\exports\PavilionL3\`: a copy of PavilionSky's WebShip folder, re-encoded, `veg_vertex.mjs` again,
compressed; shots on 8967; the source .blend and Unreal project untouched). Atlases **2048^2 + 2048 x 1024 before and
after** (6.29 M texels); allocated 5.38 -> 6.29 M (the second atlas' free half used); 12 placements repacked: the
ground (garden chart x 7.27 UV scale = 6.9 x its linear density, ~8 texels / m; the horizon ring x 0.31), the pavilion's
walls and plinth (Cube.0xx: their seen faces up to 4-9 x); `Plane` (the pool basin) 512 -> 1024, the terrace walls 128 ->
256; predicted error -33 %. Bake 362.7 s (band rule, same session) -> 372.8 s (analysis 5.0 s, the rest noise); download
142.37 -> 143.45 MB (lightmaps UASTC 8.6 MB, more covered texels). Stops / SSIM, before (PavilionSky's export as shot
by this viewer, = X3's numbers) -> L3:

| camera | tier | whole | sunlit ground | shaded ground | paving | grass | hedges | shrubs | marble |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| approach | desktop | -0.03 / 0.762 -> +0.01 / **0.774** | +0.18 / 0.533 -> +0.19 / 0.544 | -0.37 / 0.611 -> **-0.09 / 0.818** | | **-0.44 / 0.454 -> +0.00 / 0.510** | -0.31 / 0.829 -> -0.07 / 0.871 | +0.12 / 0.549 -> +0.02 / 0.578 | -0.23 / 0.812 -> -0.21 / 0.811 |
| approach | quest | -0.03 / 0.762 -> +0.01 / 0.775 | +0.18 / 0.533 -> +0.19 / 0.545 | -0.37 / 0.612 -> -0.09 / 0.818 | | -0.45 / 0.455 -> +0.00 / 0.510 | -0.31 / 0.829 -> -0.07 / 0.871 | +0.11 / 0.549 -> +0.01 / 0.578 | -0.23 / 0.813 -> -0.21 / 0.811 |
| garden | desktop | +0.01 / 0.771 -> -0.01 / **0.781** | +0.11 / 0.719 -> +0.12 / 0.720 | +0.02 / 0.625 -> +0.03 / **0.718** | | +0.12 / 0.799 -> +0.13 / 0.801 | -0.12 / 0.873 -> -0.11 / 0.871 | +0.08 / 0.558 -> -0.05 / 0.590 | -0.14 / 0.797 -> -0.16 / 0.820 |
| garden | quest | +0.01 / 0.771 -> -0.01 / 0.781 | +0.11 / 0.718 -> +0.12 / 0.720 | +0.02 / 0.625 -> +0.03 / 0.718 | | +0.12 / 0.798 -> +0.13 / 0.801 | -0.12 / 0.873 -> -0.11 / 0.871 | +0.07 / 0.558 -> -0.05 / 0.589 | -0.14 / 0.797 -> -0.16 / 0.820 |
| terrace | desktop | -0.01 / 0.842 -> +0.00 / **0.865** | +0.07 / 0.673 -> +0.08 / 0.681 | -0.23 / 0.676 -> -0.29 / 0.727 | -0.10 / 0.710 -> **-0.01 / 0.740** | +0.07 / 0.666 -> +0.08 / 0.685 | +0.18 / 0.855 -> +0.09 / 0.897 | +0.01 / 0.693 -> -0.03 / 0.713 | |
| terrace | quest | -0.01 / 0.842 -> +0.01 / 0.865 | +0.07 / 0.673 -> +0.08 / 0.681 | -0.23 / 0.676 -> -0.29 / 0.727 | -0.10 / 0.709 -> -0.01 / 0.740 | +0.07 / 0.666 -> +0.08 / 0.685 | +0.17 / 0.855 -> +0.09 / 0.897 | +0.00 / 0.692 -> -0.03 / 0.713 | |
| pool | desktop | +0.34 / 0.700 -> +0.34 / 0.702 | | | | -0.05 / 0.840 -> -0.05 / 0.839 | | | +0.39 / 0.620 -> +0.42 / 0.637 |
| pool | quest | +0.35 / 0.701 -> +0.35 / 0.703 | | | | -0.05 / 0.840 -> -0.05 / 0.839 | | | +0.38 / 0.619 -> +0.42 / 0.636 |

Unlisted regions move <= 0.03 stop (glass -4.37 -> -4.39, travertine floor +0.59 -> +0.61, soffit +0.03 -> +0.04).
**Gate, read honestly.** Met: the approach lawn strip **-0.44 -> +0.00 stop** (within +-0.25); ground / lawn / paving SSIM
up on every camera and tier but the pool view's grass (0.840 -> 0.839, its lawn is the far ring seen at 30 m and more);
the whole frame up everywhere (+0.002 to +0.023); same atlases. Not met: **terrace shaded ground -0.23 -> -0.29 stop**
(0.06 over the 0.05 limit; SSIM 0.676 -> 0.727): the island tree's canopy shadow, which Cycles renders DAPPLED (light
through the leaf gaps) and the bake at ~8 texels / m now resolves as a shape but not as dapples, so the box's median goes
darker while its structure gets closer (crop row 6). Leaf-scale shadow is X1's (a sun shadowmask at 2-4 x density, or the
near-field shadow map). **Near sun-shadow edges** (`<data_root>\exports\PavilionL3\sheets\shadow_edges_2x.png`: reference |
before | L3, rows approach x3, garden x2, terrace x3, pool x2): the shrubs' and hedges' shadows on the lawn get a shape
where the base had a broad smear or nothing (the base's 2 m-wide dark strip along the approach hedge is now a narrow
contact shadow); the leaf dapples of the reference are still averaged; the pool rows are water (item W), unchanged.

**Classroom** (`<data_root>\exports\ClassroomL3\`: a copy of ClassroomFidelity's WebShip folder; the .blend from the C4
job, `sources\blender\classroom\src\classroom\classroom.blend`, with C3b's UV cache; every row through the same encode,
default compress and viewer). One 2048^2 atlas before and after; allocated 3.65 -> 4.19 M texels (the atlas' free 13 %
spent; structure 0.89 -> 1.30 M, props 2.75 -> 2.89 M); 1 repack (wall.012); the biggest movers: three walls 32 -> 128
(D 157-240 px / m, C 15-30 stops / m: the window sun on them), wall.007 128 -> 512, two chair seats 32 -> 128; predicted
error -48 %. Bake 91.8 s (band rule, same session; C4 83.9 s) -> 92.6-101 s (analysis 5-6 s). Download 23.17 -> 23.73 MB.
renderCam, stops / SSIM:

| desktop | whole | floor | desk tops | chrome legs | chrome frames | window wall | under desks | front wall | left wall | ceiling | crops mean |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| band rule (= C4 / Fidelity) | -0.097 / 0.7811 | -0.089 / 0.6812 | -0.128 / 0.8060 | +0.308 / 0.5338 | -0.042 / 0.6830 | -0.042 / 0.7476 | +0.122 / 0.5952 | -0.188 / 0.8744 | -0.058 / 0.8634 | +0.044 / 0.9131 | 0.7426 |
| control: band rule packed otherwise (`pack_shuffle` 1 / 2) | -0.102 / 0.7785, -0.100 / 0.7803 | -0.106, -0.087 | -0.119, -0.139 | +0.274, +0.289 | -0.050, -0.047 | -0.053, -0.051 | +0.084, +0.100 | -0.181, -0.188 | -0.053, -0.066 | +0.043, +0.050 | 0.7411, 0.7415 |
| first try: floors one halving under res_min | -0.049 / 0.7999 | -0.153 / 0.6774 | -0.130 / 0.8207 | +0.141 / 0.5426 | -0.084 / 0.6941 | +0.058 / 0.7972 | +0.015 / 0.5995 | -0.076 / 0.8847 | -0.003 / 0.8727 | +0.075 / 0.9270 | 0.7566 |
| v3: floors at res_min, 2-50 cm spacing, 384 spp | -0.078 / 0.7925 | -0.110 / 0.6846 | -0.139 / 0.8136 | +0.240 / 0.5432 | -0.077 / 0.6917 | -0.033 / 0.8000 | +0.059 / 0.5936 | -0.170 / 0.8766 | -0.037 / 0.8665 | +0.038 / 0.9225 | 0.7510 |
| **L3 (defaults)** | -0.078 / **0.7895** | -0.129 / 0.6808 | -0.136 / 0.8156 | +0.279 / 0.5328 | -0.045 / 0.6894 | -0.030 / 0.7950 | +0.089 / 0.5872 | -0.178 / 0.8732 | -0.088 / 0.8616 | +0.051 / 0.9225 | 0.7479 |
| `?tier=quest`: band rule -> L3 | -0.096 / 0.7808 -> -0.077 / 0.7891 | -0.093 -> -0.137 | -0.116 -> -0.122 | +0.314 -> +0.285 | -0.042 -> -0.042 | -0.042 -> -0.031 | +0.125 -> +0.093 | -0.189 -> -0.178 | -0.059 -> -0.089 | +0.044 -> +0.051 | 0.7421 -> 0.7473 |

**The control decides how to read this**: the SAME allocation packed in another order (Cycles' bake noise follows the
texel's position, so every tile's denoised blotches change) moves the whole frame's SSIM by -0.001 to -0.003 and region
medians by up to 0.04 stop (chrome legs +0.308 -> +0.274, under desks +0.122 -> +0.084). **Gate**: whole SSIM up
(+0.0084 desktop, +0.0083 Quest: 3-4 x the control's spread; crops mean +0.005); no region worse by more than 0.03 stop
but the **floor, -0.089 -> -0.129 (0.040)**, and the left wall at the limit (0.030): both within the reach of the bake's own
noise (the control's floor -0.106) plus resolution: the floor box sits at a desk's foot, where higher-resolution chairs and
desk shadows (the reference's shadows, softened by its depth of field) darken the median. The first try was better on the
frame (0.7999) and worse on the chrome frames (-0.084): the chairs' thin chrome tubes (res_min 128, many charts) went to
64, and their 1-texel margins bled, which the area-based model does not see: hence floors at res_min (`margin_drop` 0).

Open: occlusion is not in D (a cupboard's inside counts as seen through its door: a multi-room interior would spend on
rooms the visitor is not in; a BVH ray per cluster and view is ~3 M rays on the Classroom); no geometric chart
splitting (a big single chart cannot get non-uniform density without a re-export through Unreal; a per-chart smooth
warp of the UVs is possible in the same map format); the region medians' noise floor (+-0.04 stop at 512 spp) is the
size of the Classroom gate itself; X1 builds on this allocation (its shadowmask atlas can take the same importance with
the sun-only part of C).

### W + G (2026-12-14): the pool's water and the glazing, with what lies behind them

Gap items 1 (pool water +2.54 stops, SSIM 0.51) and 2 (glass -1.06 to -4.37 stops), plus the small ones of item 8 (the
roof fascia black, a grey box above the roof). Worked on a copy of the project (`<data_root>\exports\PavilionWG\`:
the whole chain re-run there: Blender export, Unreal import and steps headless, export-all, collision, compress; logs,
shots, scores, crops and side by sides in that folder).

**Causes, separated (each measured on the viewer or in the bake's own numbers).**

| # | What was seen | Cause (evidence) |
| --- | --- | --- |
| W1 | the pool an opaque sheet, white with the Cycles panoramas, black with live probes; no lilies, no pebbles | not the water: a **particle emitter** drawn over it. `lotus_scattering_plane` (300 lily particles) and `pebbles_scatter` (20,000 pebbles) have Show Instancer: Render off, so Cycles renders only their particles. The export's lightmap freeze froze each emitter (a particle-system modifier is not "safe"): the frozen copy put the emitter's own plane in the USD and dropped every particle (none in the USD: `grep` on the .usdc). A ray pick at the pool view hit `lotus_scattering_plane_frozen_0` (MI_DisplayColor, opaque) 4 mm over the water |
| W2 | the pool bed black once the sheet is hidden | the light bake froze the same emitter: an opaque plane over the bed in the bake. Pool bed `Plane.003`: black share 0.60, p50 0.0014 (bake.json) |
| G1 | the interior behind the glazing near black with the panes hidden too (`diag\glass_diag.png`) | the light bake classed the glazing's "fake glass" (Mix(Facing, Add(Transparent, Glossy), Glossy)) as a **metal**, so each pane's bake copy became white diffuse: the panes boxed the pavilion in. Interior pieces' black shares 0.37-0.73 (Cube.042 0.73, Cube.039 0.54), the 5.6 m wall behind the glass (Cube.019) p50 0.003 |
| G2 | that wall also drawn with the importer's display colour | `Cube.019` has **no material**: Cycles renders it with its default surface (measured: identical pixels to a default Principled, base 0.8; not a Diffuse 0.8); the USD got none |
| G3 | the glass itself: a pane removes light and gives little back | the marker's UE model (constant opacity 0.15 + Fresnel^5, reflection at F0 0.04 weighed by alpha) is not Cycles' glass: the glazing lets 97 % through head-on and mirrors 0.8 x f(N.V) at an angle; the pool is a Glass BSDF at **IOR 1.1** (one interface; R 0.08 at the frame's foot, 0.5 near the horizon from 0.68 m above the water) |
| G4 | (found while fixing G3) a Cycles pane drawn as a mirror read +2 stops | three tone-maps and sRGB-encodes in every material's shader, so a blended pane adds its reflection to the view behind in **display space**: a concave curve, the sum up to a stop over the linear one (checked in one session: R x mirror + T x bed predicted 0.096, the blend gave 0.205 at one row). Also the panes' baked normal maps (a 2 % noise bump in Blender, on the grazing gloss only) became sheets of glints on a mirror, and the live fill sun added a glint sheet |
| F | the roof fascia black | `black_glossy` = Mix 0.5 of a black Diffuse and a 0.8 Glossy (40 % reflectance at every angle): the material bake's coat rule made it a black dielectric (F0 0.04) |
| B | a grey box above the roof | the lantern box is the same fake glass (G3): grey under the UE model, near invisible under Cycles' |

Not a cause (checked): the probe inside the pavilion (the panes take the podium probes `auto_room1_1/2` at 3 m under the
roof; once the bake and the composite were right the glass regions came within the gate without a new probe).

**Fixes.**
- *Particles* (`exporter.py` `particles_to_instancers`, used by the export AND the light bake): every render-visible
  particle system placing objects / collections becomes collection-instance empties (one per placed object, a
  one-object collection per source object, so instancing stays), named alike in both, at a render's count (viewport
  display percentage / method / children set as a render has them); then the systems are switched off and an emitter
  whose surface Cycles does not render is hidden. Over `PARTICLE_INSTANCES_MAX` (5,000) a system is dropped and listed.
  The Pavilion: 300 lilies (4 prototypes) now in the USD, no emitter plane; the 20,000 pebbles are dropped at the cap
  (measured exported, run 3: export 429 -> 2524 s, import 490 -> 1352 s, bake 697 -> 2312 s, +52 MB, +1.3-1.6 ms on the
  pool view, and the pool 0.17 stop further from Cycles).
- *Default surface* (`exporter.py` `give_default_surface`): a mesh with no material gets `ws_default_surface` (a
  default Principled), undone after (Pavilion: Cube, Cube.003, Cube.019, Cylinder.005, .006).
- *Fake glass in the bake* (`light_bake.classify_material`): Transparent + a glossy closure, no diffuse, no image = glass
  (a non-receiver that keeps its own material in the bake); a Transparent + Glossy cut-out driven by an image stays a
  metal (the Classroom's `dustBin_wireframe`), a portal (Transparent + Emission) stays skipped. `cyclesmaps.BAKE_REV`
  C4-veg -> **C4-wg** (re-bakes).
- *Strong gloss mix* (`material_bake.strong_coat`, BAKE_VERSION 9): a Mix(diffuse, Glossy) with a constant weight w and
  constant colours mirroring w x lum(glossy) >= 0.25 becomes base = (1 - w) diffuse + w glossy, metallic = the mirrored
  share (black_glossy: base 0.4, metallic 1, its roughness); a real coat (the Classroom's 12 % gloss) keeps the coat rule.
- *Cycles' glass response* (`webship_export/glass_response.py`; sidecar `glass_response`; `cyclesmaps.py glass_by_leaf`;
  `cycles_lightmaps.mjs injectGlass` -> `extras.webship_glass.cycles`; viewer `transparency.js` `glassResponse` /
  `GLASS_CYCLES_GLSL`, `lightmap.js`): T(N.V) and R(N.V) read from the node tree (`fresnel`: Glass / Refraction BSDF or
  Principled transmission at its IOR; `mix`: Transparent / Glossy closures by Layer Weight Facing / Fresnel, a Fresnel
  node or a constant). The pane is a white mirror (metalness 1: the probe's / SSR's reflection at full strength) weighed
  by R, no live sun, no normal map, both faces (a slab is crossed twice; a sheet such as the pool once, with a polygon
  offset so the lilies 4 mm over it win). **Desktop composites it in linear light**: three's transmission pass gives the
  opaque scene behind, scene-linear; the pane writes R x reflection + T x behind before the tone curve (alpha 1).
  **The Quest tier keeps the marker's UE look** (blended in display space the response read +1.2 to +1.9 stops on the
  glass and +1.3 on the pool, worse than the UE look; the transmission pass doubles the draw calls). Refused, so the UE
  look stays: a rough glass (roughness > 0.3) and one frosted by a bump / normal map (`scatter`: the Classroom's
  `frostedGlass`: drawn clear it read 0.007 SSIM worse on its wall). A tint is reduced to its luminance; no refraction
  offset. `?glasscycles=0` (the UE look), `?glasscycles=blend`, `?glasslinear=0|1`.
- *Not built:* a planar reflection for the pool (the transmission composite plus the probe and SSR brought the
  reflected travertine within 0.07 stop of the render; what is left is elsewhere, below); ripples (the source bump is
  0.01 x 0.001 over a raindrop image: the material bake reads it as flat).

**Measured** (the whole chain on the copy, on main with X2 + X3; `score_regions.mjs` against the Cycles references,
stops of the median / SSIM; "before" = `<data_root>\exports\PavilionSky\scores_fix` (X3); side by sides (reference |
before | desktop | Quest) in `<data_root>\exports\PavilionWG\scores_final\<camera>_side_by_side.png`):

| camera | region | before desktop | **after desktop** | before Quest | **after Quest** |
| --- | --- | --- | --- | --- | --- |
| approach | glass | -4.37 / 0.374 | **+0.24 / 0.843** | -4.37 / 0.372 | **-0.12 / 0.869** |
| approach | whole | -0.03 / 0.762 | -0.02 / 0.772 | -0.03 / 0.763 | -0.03 / 0.773 |
| approach | pavilion marble | -0.23 / 0.812 | +0.23 / 0.891 | -0.23 / 0.813 | +0.02 / 0.941 |
| garden | glass | -1.04 / 0.424 | **+0.14 / 0.674** | -1.04 / 0.425 | **-0.53 / 0.742** |
| garden | whole | +0.01 / 0.771 | +0.03 / 0.774 | +0.01 / 0.771 | +0.03 / 0.774 |
| garden | white wall | +0.12 / 0.935 | +0.01 / 0.936 | +0.12 / 0.935 | +0.01 / 0.936 |
| terrace | whole | -0.02 / 0.842 | -0.01 / 0.841 | -0.01 / 0.842 | -0.01 / 0.841 |
| pool (Camera) | **pool water** | +2.54 / 0.516 | **+0.58 / 0.500** | +2.54 / 0.516 | **+0.77 / 0.359** |
| pool (Camera) | glass | -1.91 / 0.419 | **+0.36 / 0.720** | -1.62 / 0.441 | **-0.11 / 0.689** |
| pool (Camera) | whole | +0.35 / 0.700 | +0.10 / 0.725 | +0.35 / 0.701 | +0.13 / 0.663 |
| pool (Camera) | pavilion marble | +0.39 / 0.620 | -0.00 / 0.722 | +0.38 / 0.619 | -0.00 / 0.698 |
| pool (Camera) | tree canopy | +0.03 / 0.664 | +0.28 / 0.666 | +0.03 / 0.665 | +0.21 / 0.664 |

Every other region within 0.05 stop of before, or closer to the render (terrace hedges +0.18 -> -0.03, approach shaded
ground -0.37 -> -0.17, pool view travertine floor +0.59 -> +0.49). The pool view's tree canopy box moved +0.25: it holds
the roof's fascia (black before, the render's light grey now: fix F) and the lantern box (B); the tree's own pixels are
unchanged (`diag\canopy_cmp.png`). The Quest tier with `?glasslinear=1` (an option, not the default): pool +0.70 / 0.516,
glass +0.24 / +0.20 / +0.38, pool view whole 0.731.

**Gate.** Glass within 0.75 stop on every camera and both tiers: **met**. Pool water: **not met** (+0.58 desktop, +0.77
Quest against 0.5; SSIM 0.500 / 0.359 against 0.516). What is left, measured on the desktop shot: the water reflecting
the travertine wall reads +0.07 stop (the Fresnel at IOR 1.1 and the linear composite are right); the water reflecting
the sky toward the right edge +0.97, the bed near the camera +0.50 (the 20,000 pebbles of Cycles are not exported, at the
cap; exported (run 3, `run3_pebbles\`) they read the bed +0.81 and the pool +0.75: the stones' material, a Facing mix of
a Random-coloured Diffuse and Glossy, bakes lighter than Cycles draws it; not followed). The SSIM sits under the flat
white sheet's because the bed's structure differs (texture vs stones). On the Quest tier the UE look keeps the pool's
reflections dim and its SSIM low; the linear composite there costs the extra pass (below).

**Cost** (RTX 5090, 1280 x 720, timer query, 300 frames; approach / garden / terrace / pool view; X3's own run: desktop
1.541 / 1.812 / 0.934 / 1.096, Quest tier 1.424 / 1.694 / 0.840 / 0.971 ms):
- desktop: **3.371 / 3.888 / 1.841 / 3.400 ms**, draw calls 150 / 161 / 69 / 130 -> 306 / 328 / 140 / 266 (three's
  transmission pass re-renders the opaque scene when a pane or the pool is in view; CPU 0.6 -> 2.4-3.0 ms). Without the
  pass (`?glasscycles=0`): 1.697 / 1.972 / 0.934 / 1.728 (the lilies, 300 instances of 4 prototypes, and the bake's new
  receivers). Half-resolution transmission saves 0.5 ms only (the draws dominate). Glass under `GLASS_LINEAR_MIN_M2`
  (2 m2) never takes the pass (the Classroom's wall clock tripled its frame before that rule).
- Quest tier: 1.570 / 1.840 / 0.841 / 1.212 ms (no pass); with `?glasslinear=1` 3.197 / 3.737 / 1.744 / 2.484.
- Size: download 176.4 -> 187.2 MB desktop, 153.9 -> 164.7 MB Quest tier (+10.8 MB: the lily leaves' 12 per-object colour
  variants, each its own base colour map; the lightmap atlases unchanged in count). Bake 365 -> 532 s, export 511 -> 305 s
  (material bake cached), import 490 s, the whole chain about 50 min.

**Classroom** (BlendC1's C4 bake on a copy, the cyclesmaps step re-run with the glass responses in its sidecar):
renderCam desktop -0.096 / 0.7811, Quest -0.096 / 0.7807, pixel-identical to before on both tiers (its clear glasses are
the wall clock, under 2 m2, and `frostedGlass`, refused as frosted); GPU 0.948 -> 0.922 ms. Its bake is unchanged by the
fake-glass rule (no Transparent + Glossy material without an image) and it has no particle emitter; its 20 material-less
meshes would take the default surface on a re-export (base 0.8 where the display colour draws 1.0): not re-imported.
**Serre_GRP01**: start view pixel-identical on both tiers (no Cycles response; the Quest tier's two alternating states
between runs are the same with the old viewer).

**Open.** The pool's remaining +0.58 (the reflected sky at the right edge, the bed without its stones); the export's
lightmap-UV step scales with the object count (249 -> 2036 s with 20,000 more instancer empties: a depsgraph update per
layout, not profiled); a cheaper linear composite for the Quest tier (one blit of the opaque pass instead of a second
render); the lily variants as a tint instead of 12 maps; three's transmission on DoubleSide panes switches their side
twice a frame (CPU).

### Integrated run (2026-12-14): every note from C4 to W + G on one export

Main at a6f9520 (C4, Fidelity pass, X2, X3, L3, W + G merged) had never produced one export with all of them. The whole
Pavilion chain again on a fresh copy, `<data_root>\exports\PavilionAll\` (the Unreal project copied from PavilionWG's,
its `WebShip\cycles` and `three` removed so nothing was reused): Blender export (`-b -Y`, the add-on from the worktree;
513 s, material bake uncached), Unreal import (446 s) and steps headless (lighting through the worktree's Python),
export-all `gltf, cyclesmaps (BAKE_REV L3-wg: bake 581 s), denoise, audit, probes, blenderprobes, vegvolume, lights, tour,
look, audio` (913 s), collision, compress (50 s); download 186.6 MB desktop / 164.0 MB Quest tier (WG: 187.2 / 164.7). Shot by
main's viewer (an archive of a6f9520) on 8967, `score_regions.mjs` with the baseline's regions; every region against the
best value any earlier note reached (`scripts\best_of.py`, `integrated_vs_best.md`).

| scene / camera | desktop whole (stops / SSIM) | best earlier (note) | Quest tier whole | best earlier (note) |
| --- | --- | --- | --- | --- |
| Pavilion approach | +0.03 / **0.784** | 0.774 (L3) | +0.02 / **0.784** | 0.775 (L3) |
| Pavilion garden | +0.01 / **0.784** | 0.781 (L3) | +0.01 / **0.784** | 0.781 (L3) |
| Pavilion terrace | +0.01 / **0.866** | 0.865 (L3) | +0.01 / **0.865** | 0.865 (L3) |
| Pavilion pool (Camera) | +0.10 / **0.725** | 0.725 (WG) | +0.13 / 0.663 | 0.703 (L3) |
| Classroom renderCam | -0.078 / **0.7895** | 0.7895 (L3) | -0.077 / **0.7891** | 0.7891 (L3) |

The notes add up: every Pavilion whole frame is at or over the best single note, the Classroom (`<data_root>\exports\
ClassroomAll\`: the WG Classroom copy, its glass-response sidecar, re-baked at L3-wg in 110 s, encoded, compressed)
equals L3's to the fourth decimal on every region. Regions worse than their best earlier value (by > 0.05 stop or > 0.01
SSIM), each read:
- *Pool view, Quest tier, whole 0.663 against L3's 0.703, pool water SSIM 0.357 against 0.517*: not an interaction. The
  0.703 / 0.517 are the export BEFORE W + G (the pool an opaque white sheet that happened to match the render's
  structure); W + G's Quest tier keeps the UE glass look by decision, and the integrated run reproduces WG's own Quest numbers.
- *Pool view tree canopy +0.28 (X3 +0.03)*: W + G's fascia and lantern fix (the box holds them), as WG measured.
- *Pool view marble SSIM 0.694 (WG 0.722)*: L3's repack of the pavilion's walls against W + G's materials: the onyx wall's
  narrow end face (a 14 px strip of the box) reads 6 levels darker than WG's and more saturated, which is closer to the
  render's colour (ref 107 / WG 111 / integrated 104 mean luma); the lantern boxes in the box are equal (1.5 levels).
- *Terrace hedges -0.09 (WG -0.03, L3 +0.09)*: within L3's own control spread (0.04 stop from the bake's noise alone) plus
  W + G's lilies and particles changing the atlas; SSIM 0.899 is the best of all.
- *Terrace shaded ground -0.29*: L3's own value (the averaged leaf dapples; X1 below).
Glass, water and the sky are WG's and X3's values to 0.01 stop; L3's and X2's gains are all kept (approach lawn +0.02,
shaded ground -0.00, hedges -0.06). Side by sides: `<data_root>\exports\PavilionAll\shots_all\`, scores `scores_all\`.

### X1 sun (2026-12-14): the sun as a shadowmask, live in the viewer

6e item 8, with the integrated export as the baseline (`<data_root>\exports\PavilionX1\`: its WebShip folder copied,
re-baked and re-encoded there; shots, scores, side by sides and logs in that folder). The bake held the sun's direct light
at the lightmap's density (L3: ~8 texels / m on the near ground), so plant shadows and leaf dapples were averaged.

**Built.**
- *Bake* (`light_bake.py`, job `sun_mask`: null = on for the `exterior` profile with a render-visible Sun lamp, off for an
  interior; `sun_mask_scale` 1 / 2 / 4, default 2): after the main and C4's tilted bakes, one more DIFFUSE bake, direct
  light only, the strongest Sun ALONE (world off, the other lamps hidden), every receiver's BSDF normal turned toward the
  sun (a constant-vector node group in the place of C4's tilt group), into images `sun_mask_scale` x each real atlas, same
  UVs. A facing unshadowed texel bakes strength x colour / pi (checked in a test: 2.5 W/m2 -> within 2 %), so the bake
  divided by that is V, the visible fraction of the sun's disc: Cycles' own shadow, leaf cut-outs through their alpha and
  the lamp's 0.53 degree penumbra included. E x V x max(0, n . s) is then subtracted from the main bake (n = the texel's
  smooth normal) and from the three tilted ones (n = their tilted normals) before cleaning, so the colour atlas and its
  MonoSH direction hold the sky, every bounce (the sun's too) and the other lamps; tiny props and plants keep their sun
  (scratch atlases: one constant each). Written: `WSLM_<n>_sun.png` (8-bit linear, gutters filled as the colour), bake.json
  `sun` (lamp, `to_sun`, `bake_irradiance`, the sun's share, `clipped_share`: texels the subtraction drove under zero, 0.1 %
  on the Pavilion) and per atlas `sun_file`. `BAKE_REV` "X1".
- *Export* (`cyclesmaps.py` `sun_for_viewer`, `cycles_lightmaps.mjs`): one texture per atlas `Lightmap_Cycles_<n>_sun`, named by
  each of its lightmap entries (`webshipSunMask { index, texCoord }`: the entry's own scale-bias addresses it, so
  instancing and merging need nothing new), `asset.extras.webship_cycles.sun` (glTF `to_sun`, irradiance = strength x colour x
  per_watt); `--sun-scale k` resamples (the A/B below from one bake). `epic_lightmaps.mjs` carries the second texture
  through glTF-Transform, `texture_policy.mjs` class `sunmask`, `lightmap_ktx.mjs` encodes it UASTC linear (mips filter V).
- *Viewer* (Docs/THREE_VIEWER.md section 8, "Sun as a shadowmask"): the scene's baked-sun light, already there for the
  unlit meshes, lights the masked materials through three's own directional loop with its shadow replaced by V (normal maps
  and GGX see the sun); `?sunnear=` puts a real-time shadow map re-centred on the viewer over V near it.

**Three findings shaped the viewer side** (each measured on the four cameras, the 2x mask):
1. *Probe normalisation must keep counting the sun.* With the ratio on the sun-less lightmap the calibration fell and the
   reflections in shade brightened: glass regions +0.07 to +0.20 stop, garden glass SSIM 0.674 -> 0.598 (the glass looks at
   the pavilion's glossy interior). The ratio and the calibration's floor readings now add E V max(0, n . s): glass back
   to the integrated values to 0.01.
2. *The sun's diffuse needs the indirect path's energy split.* Inside the lightmap the sun went through three's indirect
   diffuse, x (1 - the specular layer's albedo at N.V) (Cycles' Principled splits alike for any light); through
   RE_Direct only (1 - F(V.H)) is applied, and a glossy floor seen at a grazing angle read up to 0.09 stop over
   (pool-view travertine floor, grass, hills). The sun's diffuse now takes the same factor: those regions within 0.04-0.06.
3. *The sun's GGX at the authored roughness*, not specular AA's widened one (as the Fidelity pass did for SH specular).
   The sun's specular itself is right at full strength: `?sunspec=0` / 0.5 darkened the approach's shaded ground to
   -0.22 / -0.14 and the hills to -0.19.

**Alternatives measured** (whole-frame SSIM desktop approach / garden / terrace / pool view; terrace shaded ground stops /
SSIM; the X1 gate's ground, paving and lawn regions with SSIM up, of 11; download; GPU per frame, timer query, 300 frames,
RTX 5090, 1280 x 720, approach / garden / terrace / pool):

| variant | whole SSIM (desktop) | terrace shaded | gate regions up | download desktop / Quest | GPU desktop ms | GPU Quest tier ms |
| --- | --- | --- | --- | --- | --- | --- |
| integrated (sun in the lightmap) | 0.7836 / 0.7835 / 0.8655 / 0.7253 | -0.289 / 0.738 | - | 186.6 / 164.0 MB | 3.341 / 3.899 / 1.795 / 3.442 | 1.565 / 1.839 / 0.825 / 1.229 |
| mask x1 (lightmap density) | 0.7863 / 0.7890 / 0.8694 / 0.7248 | -0.269 / 0.764 | 7 | +3.5 MB | 3.361 / 3.914 / 1.805 / 3.491 | 1.593 / 1.866 / 0.838 / 1.255 |
| **mask x2 (default)** | **0.7909 / 0.7968 / 0.8764 / 0.7255** | -0.283 / **0.791** | **9** | **+8.6 MB** | 3.373 / 3.914 / 1.821 / 3.507 | **1.594 / 1.864 / 0.838 / 1.264** |
| mask x4 | 0.7953 / 0.8071 / 0.8801 / 0.7261 | -0.301 / 0.799 | 9 | +19.5 MB | 3.365 / 3.924 / 1.823 / 3.534 | 1.582 / 1.855 / 0.830 / 1.253 |
| x2 + near shadow map 25 m (`?sunnear=25`) | 0.7887 / 0.7933 / 0.8692 / 0.7333 | -0.191 / 0.744 | 7 | +8.6 MB | 3.435 / 3.984 / 1.854 / 3.798 | 1.610 / 1.875 / 0.838 / 1.319 |

The Quest tier moves the same way (x2: 0.7918 / 0.7968 / 0.8763 / 0.6637 against 0.7845 / 0.7835 / 0.8654 / 0.6633).
**Chosen: the baked mask at 2x the lightmap's density, the sun live.** x4 is better on every whole frame (+0.004 to
+0.010) for 11 MB more download and 4x the mask's GPU memory (the three atlases' masks: 25 M texels at x2, 100 M at x4,
too much for a headset); an option (`sun_mask_scale` 4) for a desktop-only site. The near shadow map (three's PCF over a
65 m ortho box at 2048, re-rendered when the viewer moves 6 m) is worse than the mask everywhere but in the terrace box's
median: it lightens the shade (the leaves' alpha-tested cut-outs and the map's bias let through what Cycles' own visibility
blocks), the pool bed lit until refracting glass was made a caster (Cycles traces no caustics), whole SSIM down on three
cameras, +0.06 / +0.29 ms (desktop pool view) and a shadow render each re-centring; kept as `?sunnear=` only.
Cost of the default on the Quest tier: +0.029 / +0.025 / +0.013 / +0.035 ms (budget 0.5), one more sampler per masked
material, no pass; download +8.6 MB (the masks UASTC + zstd; 172.6 MB Quest tier). Bake: the sun pass, split and write
add SUNBAKE_COST (the same bake without X1: SUNBASE_COST).

**X1 (x2) against the integrated baseline** (stops / SSIM; desktop, the Quest tier within 0.01 stop and 0.002 SSIM of it
except where given):

| camera | whole | sunlit ground | shaded ground | paving | grass | hedges | shrubs | other moves |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| approach | +0.03 / 0.784 -> +0.03 / **0.791** | +0.18 / 0.544 -> +0.16 / 0.540 | -0.00 / 0.812 -> -0.10 / **0.875** | | +0.02 / 0.514 -> +0.03 / **0.549** | -0.06 / 0.876 -> +0.00 / **0.897** | +0.04 / 0.579 -> +0.03 / **0.603** | travertine SSIM 0.766 -> 0.792 |
| garden | +0.01 / 0.784 -> +0.01 / **0.797** | +0.12 / 0.721 -> +0.14 / **0.733** | +0.06 / 0.718 -> +0.06 / **0.752** | | +0.13 / 0.802 -> +0.15 / **0.815** | -0.11 / 0.870 -> -0.08 / 0.872 | -0.01 / 0.588 -> -0.04 / **0.619** | marble SSIM 0.828 -> 0.856, travertine 0.784 -> 0.817 |
| terrace | +0.01 / 0.866 -> +0.02 / **0.876** | +0.08 / 0.681 -> +0.07 / 0.682 | -0.29 / 0.738 -> -0.28 / **0.791** | -0.00 / 0.740 -> +0.02 / **0.783** | +0.08 / 0.683 -> +0.07 / 0.687 | -0.09 / 0.899 -> -0.09 / **0.936** | -0.02 / 0.711 -> -0.00 / 0.721 | |
| pool (Camera) | +0.10 / 0.725 -> +0.10 / 0.726 | | | | -0.05 / 0.836 -> +0.01 / 0.829 | | | travertine floor +0.50 / 0.643 -> +0.54 / **0.678**; marble -0.03 / 0.694 -> +0.03 / **0.731** (the lanterns lit, as rendered); glass, water within 0.01 |

**Gate, read honestly.** Met: whole SSIM up on every camera and both tiers against the integrated run (+0.0002 to +0.013)
and against the best of the notes on three cameras (the pool view's Quest tier stays under L3's pre-W + G 0.703, as the
integrated run); ground, paving and lawn SSIM up on 9 of 11 boxes (approach sunlit ground -0.004 SSIM, pool-view grass
-0.007, both with |stops| at most +0.02 further); Classroom and Serre unchanged (below). **Not met:** (1) *terrace shaded
ground -0.28 stop* (gate +-0.15), though its SSIM rises most (0.738 -> 0.791) and the dapples are now Cycles' (crops:
`terrace_shade_crops.png`): the box's median is a mix of shade and light patches, and split in two it reads +0.09 and +0.10
stop (left, right half) with the integrated -0.34 / +0.13 / +0.00; what keeps the whole box's median down is the share of
dark pixels, among them the island tree's root mound, drawn by the vegetation path (X2), which reads darker than Cycles'
lit grey mound in every variant. (2) *approach shaded ground -0.00 -> -0.10 stop* (worse by 0.10; its SSIM +0.063, the
largest rise): the integrated -0.00 was a coincidence of averaged shadows (L3 -0.09, X2 -0.37); the shadows of the shrubs
on the lawn are now sharp, and the box's median sits in them.

**Classroom** (an interior: `sun_mask` stays off; re-baked at BAKE_REV X1, `<data_root>\exports\ClassroomAll\x1proj`): bake.json
`sun` null, scores identical to the integrated run to 4 decimals on every region and both tiers (-0.078 / 0.7895, -0.077 /
0.7891); the shots differ by at most 6 levels from the bake's run-to-run noise (the EXRs are not bit-identical between two
runs); the same export shot by the new and the old viewer: pixel-identical on both tiers. **Serre_GRP01** (Lightmass, start
view): pixel-identical on both tiers, new viewer against main's.

Open: the trunk-base mound (X2); a mask atlas allocated by importance (L3's D on its own, so x4 only where seen) instead of
a uniform scale; the near shadow map's cut-outs against Cycles' (a coverage bias, or the mask as the far cascade of a real
CSM); the WebGPU path has the masked sun as diffuse only (no sun specular) and its probe calibration does not add the sun;
lighting layers / scenarios on a masked export keep their own suns (not exercised: the Pavilion has none).

### Vol3 through Blender (2026-12-14): an Unreal interior through both routes, judged by Cycles

The owner: "can we test on the archviz project but using blender and compare". Archviz Interior Vol3 (Epic's sample;
none of its content enters the repo) already had a Lightmass web export (GPU Lightmass Production, 1 min). The same
interior was turned into a .blend, rendered by Cycles from four cameras (the judges), sent through the add-on route
(scratch project `<projects_root>\BlendVol3`, map `/Game/Maps/Vol3`, interior profile, baker `cycles`, preset
production) and both web exports scored by region against the renders. Everything ran on copies: the sample's project
was only read (its web export copied, a project copy for the headless Unreal steps). Data, logs, shots, regions, side by
sides: `<data_root>\exports\Vol3Blender\` (`compare\<camera>_side_by_side.png`: reference | Lightmass | Cycles route, both
tiers; scripts in `scripts\`).

**Into Blender: `Tools/blender/from_webship.py`** (new, generic; Tools/blender/README.md). The web export's scene.glb
(WebShip's baked base colour / normal / ORM per material) through Blender's glTF importer, lights.json, the sky and the
tour. Unreal's own USD level export was tried headless on the copy (22 s): it keeps the lights' full transforms but its
materials are references to Unreal assets unless material baking is set up, so the glb won; what the USD had that
lights.json lacked (a rect light's roll, the sun's source angle) is now in lights.json (`lights_export`: `up`,
`source_angle`). Rules: sky shells (WS_HDRISky, the engine sky sphere: unlit and holding everything) and the 63 actor
empties removed; the three BLEND materials (window panes, lamp shades, decor glass) become Cycles glass, thin
(Mix(Fresnel 1.5, Transparent(tint), Glossy)) because some of their meshes are open sheets after welding; the emissive
materials stay emissive; lights by the inverse of usd_intake's LIGHT TABLE (k = per_watt = 1 here: sun W/m2 = lux,
point / spot W = 4 pi cd, rect W = pi cd; Cycles' own factors measured: area radiance P / (pi A), point P / 4 pi sr,
sun E / pi on white, all to 1e-5), invisible to the camera, no-shadow lights kept so; world = sky.hdr x 1, turned
140 - 90 = 50 deg (checked against the HDRI's sun pixel and Unreal's sun direction: the same azimuth); cameras from
tour.json + the viewer's start; look ACES 1.3 at log2(3.1643 / 0.6) = +2.40 stops (three.js' ACESFilmic divides by 0.6:
Blender's ACES 1.3 then matches it within 0.64 / 2.1 / 6.7 8-bit levels mean / p95 / max on 2,460 colours, AgX /
Filmic / Khronos 8-13 levels mean). Tests: `test_from_webship.py` (incl. a round trip through `convert_light`),
`test_from_webship_blender.py`.
**What the conversion loses or changes** (measured where it moves light): Unreal's emissives do not light the Lightmass
bake (no "Use Emissive for Static Lighting" on any mesh) but light the Cycles render: the LED strips' 0.95 m2 at radiance
10 give ~30 W against the lamps' ~144 W (renders without emission: -0.27 / -0.37 / -0.28 / -0.90 stop whole frame,
start / kitchen / living / bedroom); Unreal's sky light has its lower hemisphere black (Cycles lights with the whole
image: 0.00-0.05 stop); the HDRI's own sun (5 lux on a sun-facing plane) is kept beside the 10 lux directional light,
as Unreal has both; the attenuation radius' fade, barn doors, the glass' constant opacity (0.5) and metallic shades.

**The judges**: `start` (the viewer's start, living room to the window), `CameraActor2` (kitchen), `CameraActor4`
(living room to the kitchen), `CameraActor8` (bedroom with its window), 1280 x 720, 1024 spp, OIDN, 10-12 s each on the
RTX 5090. Regions (eyeballed, `regions\<camera>.regions.json`): walls dark / wood, ceiling, floor, window blinds, view
outside, furniture, lamps, metals, marble, small props, the glow strips, plant, mirror.

**Scores** (median stops / SSIM vs the Cycles render; desktop, the Quest tier within 0.03 stop and 0.02 SSIM except the
kitchen's glow strip; full tables in `compare\<camera>.md`):

| camera | route | whole | walls dark | walls wood | ceiling | floor | blinds | outside | furniture | lamps | metals | marble | props |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| start | Lightmass | +0.75 / 0.792 | +0.50 / 0.863 | +0.69 / 0.930 | +0.21 / 0.986 | | -0.15 / 0.512 | -0.23 / 0.587 | -0.09 / 0.697 | -0.12 / 0.574 | | | -0.02 / 0.260 |
| start | Cycles route | +1.24 / 0.737 | +0.77 / 0.744 | +1.04 / 0.783 | +0.09 / 0.974 | | +0.78 / 0.594 | +0.45 / 0.523 | +1.20 / 0.741 | -0.47 / 0.817 | | | +0.60 / 0.531 |
| kitchen | Lightmass | +0.45 / 0.767 | +0.41 / 0.739 | +0.09 / 0.944 | +0.48 / 0.987 | -0.09 / 0.830 | -0.33 / 0.529 | -0.38 / 0.800 | +1.18 / 0.710 | +0.96 / 0.486 | +0.61 / 0.702 | +0.46 / 0.734 | +0.13 / 0.603 |
| kitchen | Cycles route | +1.09 / 0.693 | +1.32 / 0.684 | +0.47 / 0.863 | +1.15 / 0.949 | +0.29 / 0.790 | +0.80 / 0.407 | +0.54 / 0.179 | +1.11 / 0.699 | +2.11 / 0.442 | +5.38 / 0.233 | +0.94 / 0.502 | +0.81 / 0.467 |
| living | Lightmass | +0.41 / 0.783 | -0.14 / 0.820 | +0.38 / 0.944 | +0.49 / 0.941 | +0.71 / 0.857 | | | +0.20 / 0.690 | +0.35 / 0.349 | -0.56 / 0.689 | +0.59 / 0.692 | -0.29 / 0.528 |
| living | Cycles route | +0.74 / 0.703 | -0.12 / 0.783 | +0.21 / 0.791 | +0.73 / 0.911 | +0.58 / 0.770 | | | +0.93 / 0.608 | +2.04 / 0.302 | +2.99 / 0.221 | +0.16 / 0.561 | +0.74 / 0.469 |
| bedroom | Lightmass | +0.44 / 0.775 | +0.24 / 0.858 | +0.18 / 0.849 | +0.38 / 0.970 | +0.36 / 0.872 | +0.17 / 0.586 | +0.87 / 0.496 | +0.86 / 0.746 | +0.29 / 0.925 | +0.47 / 0.644 | | |
| bedroom | Cycles route | -0.60 / 0.737 | -0.23 / 0.857 | -0.56 / 0.741 | +0.16 / 0.944 | -0.15 / 0.753 | +0.55 / 0.560 | +0.43 / 0.751 | +0.01 / 0.727 | +0.08 / 0.918 | -0.05 / 0.548 | | |

On this interior **the Lightmass route is the closer of the two** (SSIM 0.77-0.79 against 0.69-0.74; median +0.4 to
+0.75 stop, the Cycles route -0.6 to +1.24). Also the bedroom mirror: Lightmass +1.00 / 0.602 (a planar reflection actor
in the level), Cycles route -1.74 / 0.562 (probes only).

**The Cycles route's light bake is the gap, and it is not the renderer.** The bake's lightmaps, drawn from the start
camera (`lit_view`), against the same Cycles scene's Diffuse Direct + Indirect passes, region means: +0.4 to +1.1 stops
(walls dark +1.08, wood +0.99, furniture +0.68, ceiling +0.42). Split by light: the sun + sky alone +2 to +3 stops,
the lamps alone +0.4 to +1.1; per lamp the regions its light reaches directly agree (RectLight4 on the blinds: -0.02) and
those it reaches by bounces are 1.1 to 1.8 stops high. Ruled out one by one, each re-baked or re-rendered: metals as
white diffuse (the bake's rule: render with it, no change), the buried-texel fill, OIDN and the seam stitch (all off:
the same), texel density (4 x the texels: whole frame +1.27 / +1.07 / +0.74 / -0.67, the same), the window glass (render
without it: the same), an explicit UV node on every texture (bit-identical bake), the images' colour spaces (unchanged
through the bake), Cycles itself (a textured closed room, sRGB bounce surfaces: bake / render 0.997; one area / point
light, shadow and camera visibility on or off: 0.96, the edge texels). **With every material a constant grey the bake
and the render agree** (-0.3 to 0.0 stop); a render whose base-colour images are read as Non-Color matches the
textured bake within 0.1-0.4 stop. So in the bake session the textured materials of this glTF-imported scene bounce
as if their albedo were much higher. Not yet found where; reproduction: `scripts\diag_*.py`, `variant_*.py`,
`room_test_tex.py` in the data folder. This is the first item of the list below; the Classroom and the Pavilion did not
show it (white or untextured interiors; exteriors are direct-lit).

**Timings and sizes** (RTX 5090, Ryzen 9 9950X):

| | Lightmass route (existing) | Cycles route |
| --- | --- | --- |
| scene into Blender | - | from_webship 2 s; Cycles references 10-12 s each |
| Blender export | - | 459 s (lightmap UVs 346 s for 80 meshes: SM_Blinds_3 62 s, SM_Kitchen_Table_Decor 50 s, the sofa 35 s; material bake 88 s, 27 materials re-baked because the importer's KHR_texture_transform Mapping is not "image into Principled") |
| Unreal | (existing project) | import 250 s, materials 152, impostors 23, lighting 25 (47 with the dome), audit 17, effects 9, start 8, collision 179 |
| bake | GPU Lightmass Production ~1 min, 1 atlas 4096^2, 29 of 118 nodes lightmapped | Cycles 177 s (directional 94, charts 67, denoise 45), 1 atlas 2048^2 + a 128^2 tiny-prop atlas, 113 of 117 nodes |
| export-all | gltf 127 s, compress 39 s | gltf 405 s first (120 s again), cyclesmaps 4 s (bake cached), blenderprobes 18 s (4 Cycles panoramas, 5.1 / 1.4 MB) |
| download | 172.4 MB both tiers (sky.hdr 97.7 MB of it) | 153.4 MB desktop, 149.6 MB Quest tier (the same 97.7 MB sky) |
| GPU ms (start / kitchen / living / bedroom), desktop | 0.41 / 0.74 / 2.77 / 2.14 (SSR, planar reflection), 130-312 calls | 0.23 / 0.52 / 0.91 / 0.40, 40-187 calls |
| GPU ms, Quest tier | 0.34 / 0.55 / 2.64 / 1.84 | 0.11 / 0.33 / 0.65 / 0.30 |

**What broke, and the fixes (each with a test):**

| # | Breakage | Fix |
| --- | --- | --- |
| 1 | A new project from `blender_intake.py` lost Blender's sun: the import reads `lighting.keep_blender_sun` from intake.json, which only exists after the import ("sun removed 1") | `--keep-blender-sun` and `--baker cycles|lightmass` write those keys before the import (`seed_lighting`; Tests/test_usd_intake.py) |
| 2 | An interior with an image world showed black behind every window: the baked path's Blender sky made no dome, so lights.json had no sky (the dynamic path got one in the exterior baseline's fix 7) | `lighting.blender_sky_dome`, used by both paths (Tests/test_lighting_presets.py); the rerun's dome turned +140 deg, the original project's own number |
| 3 | export-all's `vegvolume` FAILed a scene without plants ("no vegetation in scene", after a Blender start for nothing) | `veg_volume.py plan` skips when the export's sidecar lists no vegetation role (`has_vegetation`; tests/test_veg_volume.py) |
| 4 | The light bake's `lit_view` debug image failed ("list index out of range") on any scene with tiny props | their scratch atlases are skipped (light_bake.py, 2 lines) |

**Ranked gaps** (by measured impact):
1. The light bake over-brightens bounced light under textured glTF-imported materials (+0.4 to +1.8 stops on this
   interior; above). Root cause open; the next step is to bake the textured room test through `light_bake.run` itself
   (not `bpy.ops.object.bake`) and bisect the session's steps (freeze, copies, join, strip_normals) on it.
2. The Lightmass route is +0.4 to +0.75 stop over Cycles although its bake has no emissive light (worth 0.3-0.9 stop
   in Cycles): its indirect light is high here; not separated (GPU Lightmass settings, the sky light's cubemap of an
   HDRI with its sun, the viewer's exposure rule).
3. Metals and lamp glass in the Cycles route (+2 to +5 stops, SSIM 0.22-0.44): the thin-glass shades bake to
   GLASS_OPACITY glass over an emitter and glow; chrome with probes only. The mirror: -1.7 stops without the planar
   reflection the Lightmass level has.
4. Emissive surfaces light Cycles but not Lightmass: an Unreal scene converted for Cycles gets brighter where its
   artist added rect lights to fake the strips' light (here 0.3-0.9 stop); a converter option (emission seen, not
   lighting) would make the reference Unreal's intent instead of physics.
5. Export lightmap UVs: 346 s for 80 meshes (texture_uv method on 20-50 k-face meshes).
6. One wall mesh for the whole apartment (10,104 islands in a 1024 tile; the floor 256 for ~70 m2): 4 x the texels
   moved medians by under 0.1 stop, SSIM by +0.01-0.11 (start blinds).
7. The 8k sky.hdr is 97.7 MB of each download (both routes).
8. export-all's tour shots of the original export show the "Start", CameraActor3 and CameraActor5 stops from above the
   ceiling (not investigated); the region shots set each view directly and are not affected.

### Vol3 with the owner's render settings (2026-12-14, evening)

The owner set the .blend's Cycles render settings (GPU, 1024 samples, adaptive min 256, OIDN, bounces 16 / 8 diffuse / 8
glossy / 16 transmission, transparent 32, clamp indirect 10, caustics, Filter Glossy 1, ACES 1.3 +2.40) and asked that
the bake use them, shown in the add-on, and that both routes be judged against a Cycles render made with them
(`<data_root>\exports\Vol3Blender\reference_owner\`, 1280 x 720, the file's settings untouched).

**1. The bake takes the scene's render settings** (`light_bake.py` preset `scene`, the new default for the add-on, the
headless job and export-all for a Blender source; `Tools/blender/README.md` "Bake settings"). Samples = the scene's
(Cycles bakes have no adaptive sampling: the maximum, recorded in bake.json `settings.render.adaptive_sampling`), device =
the scene's with the session's GPU compute type carried in the job (`compute_type`: the runner's --factory-startup
Blender has none), denoise = the scene's on / off (the bake's own per-chart OIDN). The light paths, clamps, caustics,
Filter Glossy and fast GI (`sidecar.LIGHT_PATH_KEYS`) are set explicitly in every bake (bake.json `settings.cycles`, read
back; it used to record the buried pass' max_bounces 1). The presets stay as overrides of samples and denoise. The
exporter writes the same settings to the sidecar (`render`), cyclesmaps passes them on as the job's `render` (an
explicit intake preset wins; `blender_intake.py` seeds `"scene"`); BAKE_REV S1 re-bakes. The add-on panel lists them
under the Bake choice, read-only. The Unreal plugin has no Cycles preset choice: nothing to expose there.

**2. The over-bright bounces were the bake copies' material slots.** `Mesh.materials.clear()` (light_bake's material
swap on each placement's copy) also resets every face's `material_index` to 0, so every multi-material mesh bounced
light off its FIRST material everywhere: Vol3's room-walls mesh (slot 0 the white plaster, 0.73) on the dark wood walls
(0.04), the kitchen's, the tables'. Found by rendering the start camera's diffuse passes in the bake session itself,
right before the bake: Diffuse Color 0.04 -> 0.70 on the dark walls, indirect +1.0 to +1.8 stops everywhere. It explains
every finding above (grey materials agree; "textures read as Non-Color" only looked alike); the Classroom and the
Pavilion have multi-material meshes too. Fix: `light_bake.set_materials` keeps each face's slot;
`tests/test_light_bake_scene_blender.py` fails before it (+5.0 stops on its room) and passes after (-0.03).
**Gate:** the test's textured room -0.03 stop against its Cycles render; Vol3 (owner's settings, 1024 spp, 198 s) from the
start camera, `lit_view` against the render's Diffuse Direct + Indirect: median of the regions -0.02 stop (walls dark
+0.02, wood -0.02, ceiling -0.02, blinds -0.06, furniture +0.01, lamps -0.04, props +0.17, view outside -0.26), was
+0.4 to +1.1.

**3. The lavender side table was the material bake writing into a shared texture.** SM_Kitchen's atlas (mesh mode,
M_Kitchen_wood + M_Kitchen_marble) also carries M_Wall_Black, which stays out of the atlas: its slot was set to None,
Cycles then took the mesh's own material for that slot and, with use_clear, cleared its active image node, the dark
wood T_Wood_5_dark_a, to the normal pass' flat (0.5, 0.5, 1). The USD export wrote those pixels over
`textures/T_Wood_5_dark_a.jpg`; Unreal imported a flat normal as the side table's (M_Coffe_Table_1) base colour, and its
glTF export turned the uniform texture into baseColorFactor (0.21, 0.22, 1.0). Fix: a slot outside the atlas gets a
scratch target (`material_bake._Session.scratch_material`); and the exporter reloads any source image the material bake
leaves changed in memory, with a warning (`material_bake_touched_images` in the report), so such a bug can never again
reach a texture file silently. Missing images were already listed (`missing_images`).

**5. The mirror.** The Lightmass level has a PlanarReflection actor at the bedroom mirror (probes.json `planar`); the
Blender route had none (-1.7 stops). The add-on's probe step now finds a Blender scene's mirrors
(`probe_place.mirror_material` / `mirror_plane`: metallic >= 0.9, roughness <= 0.1, the slot's faces on one plane
within 2 cm and facing one way, >= 0.05 m2; the largest 4) and writes them as `planar` entries of probes_blender.json
(glTF frame, the same record as probes.json's); the viewer adds them to UE's (`main.js`; `mirrors.js` unchanged), and
`blender_probes.py` re-runs a probes_blender.json made before (no `planar`). Vol3: one mirror, the bedroom's
(M_Mirror, a slot of the room-walls mesh, 3.5 m2, normal +X, 3 cm from the Lightmass actor's plane). Measured in the viewer
(2026-12-15, CameraActor8): the reflector lands on the right primitive (MI_M_Mirror of SM_Room_Walls, 1.3 x 2.7 m) but
shows the garden instead of the room (mirror region -2.33 stop; the probe reflection alone +0.30, the Lightmass route's
planar reflection +1.0), so the Blender planars were off by default until understood. **Understood and fixed
(2026-12-15):** the Reflector's ShaderMaterial tone-maps, and under a Blender look that is three's CustomToneMapping,
whose LUT uniform (`wsLookLut`, a sampler3D) only ShaderLib materials carry (look.js `installLook`). On the reflector it
was never set, so it sat on texture unit 0 with `tDiffuse` (a sampler2D) and WebGL refused every draw ("two textures of
different types use the same sampler location", 256 GL errors then silence): the mirror's own primitive hidden and the
reflector not drawn, the wall had a hole and the garden backdrop showed through it. The Lightmass route has no look, so
its mirror worked. Found by painting the reflector green (drawn) and filling its render target with its own uv (never
seen): the draw, not the reflection, failed; then per-mesh `gl.getError()`. The reflector now shares `LOOK_UNIFORMS`
(as particles.js does), and a Blender mirror's overlay colour is its base colour / 2 (three's blendOverlay doubles
below mid-grey: the UE route's 0xd8d8d8 is x 1.37, +0.46 stop; M_Mirror is white, so 1:1). Mirror region against
Cycles: -0.03 stop on both tiers (planar +0.49 with the old tint; the probe reflection -1.86 desktop / -2.02 Quest),
SSIM 0.61: Cycles blurs M_Mirror by its roughness (0.098), the planar was sharp. The reflection's render target is now
sized by the roughness (`mirrorRes`: 1024 x 0.025 / roughness, a power of two, 128..1024; magnified bilinearly, it is the
cheap blur; 256 here): **-0.16 stop, SSIM 0.770** (512: -0.05 / 0.66; 128: -0.33 / 0.85). The reflection is skipped while
no ray from the eye reaches the mirror through the collision mesh (`mirrorSeen`): in the living room, where the mirror
is in the frustum behind two walls, it had cost one more render of the apartment, transmission pass included (desktop
CPU 3.1 -> 9.3 ms; now 3.3). **Desktop tier: on by default; Quest tier: the probes** (`?bmirrors=0|1` forces): at the
Quest tier on the RTX the bedroom view goes from GPU 0.32 / CPU 0.4 ms to 1.33 / 2.5 ms (mirror -0.16 / 0.773; measured
outside VR, on a desktop GPU: the headset not measured). The diagonal edge seen in the render target while debugging (both routes) lies outside
the part the mirror samples;
mirrors.js also skips glass now (Cycles glass is drawn as a metal-1 white mirror), and main.js logs the planar mirrors. Tests: test_probe_place (pure), test_probes_blender (a wall mirror found, a chrome
ball not), test_blender_probes (staleness).

**Pendants, mirror, probes: verification (2026-12-15, owner: "fix the pendant glass ... repair the mirror").** (1) The
pendant bells: the glass marker built from the sidecar (cycles_lightmaps.mjs `injectGlass`) sent them to the linear
Cycles composite, but they load as `MeshStandardMaterial` (no KHR extension), where three ignores `transmission`: the
view behind read black (lamps -1.5 to -1.8 stops). Now made physical first (THREE_VIEWER.md section 8). Desktop lamps
against Cycles: kitchen -1.77 -> **+0.24**, living -1.76 -> **-0.36** (its floor lamp, not glass, -0.47; its two bell
boxes -0.09 / -0.49). Quest tier unchanged (-0.96 / -1.61): it keeps the marker's UE look; the linear composite there
(`?glasslinear=1`) reads +0.32 / -0.31 but doubles the draw calls (kitchen 89 -> 176) and the RTX GPU time 0.27 -> 1.38
ms; blended in display space it reads +1.24 / +0.61; compensating the blend with the probe's view through the glass
failed (the probe sees the glowing bells themselves). Two interfaces (the back face's reflection) brightened the kitchen
to +0.61: not taken. (2) The automatic probe over its nearest floor point (taken for the bedroom mirror) also moved the
kitchen's and living room's probes, whose cell centres stand over the island and the sofa: metals -0.74 / -2.96 stops
(were +0.65 / -0.54). Now only a cell centre outdoors (no ceiling above it in the collision mesh) moves: metals back
exactly. (3) The mirror: above. **Region table** (stops / SSIM against reference_owner; before = main fdc5729's viewer
on today's export, after = this branch): every region of the four cameras within 0.05 stop / 0.01 SSIM of before
except: kitchen lamps -1.77/0.480 -> +0.24/0.539, living lamps -1.76/0.355 -> -0.36/0.390 (desktop; better), bedroom
mirror +0.27/0.726 -> -0.16/0.770 desktop (the "before" was the probe's capture of the sky, a blue-grey panel), bedroom
mirror Quest +0.27/0.767 -> **-2.01/0.424** and its whole frame +0.37/0.775 -> -0.41/0.749 (the probe now in the room,
no planar on that tier; with `?bmirrors=1` -0.16/0.773 and -0.10/0.788), kitchen glow strip Quest -2.71 -> -2.77.
Classroom and Pavilion: unchanged (largest region move 0.002 stop, whole frames within 0.001). Data and crop sheets:
`<data_root>\exports\Vol3Blender\scripts_owner\verify\` (table4.txt, bell_kitchen_sheet.png, bell_living_sheet.png,
mirror_sheet.png, regress\).

**Glow strip and metals (2026-12-15, owner: "fix the kitchen glow strip and the metal reflections").** (1) **The
metals: a UV bug, not the probes.** The kitchen's oven, sink and hob are slots of SM_Kitchen, whose wood and marble the
material bake puts into a mesh atlas; the other slots keep their own (UV-mode) bakes and their faces their own UVs in
the atlas map (`material_bake._smart_uv`, `faces` mask). The mask was set on the polygons before EDIT mode; with every
vertex selected, the vertex select mode flushed every face back to selected, so the smart project laid out the WHOLE
mesh and the oven read its 512 px bake at atlas coordinates: its brushed steel came out black, its glass door white,
the displays gone (TEXCOORD_0 at three oven points against Blender's UVMap: (0.35, 0.45) vs (0.46, 0.54), ...;
TEXCOORD_1 matched UVMap.001 exactly). Fixed: the mask set in edit mode through bmesh, face select mode (restored
after); bake version 10; test_smart_uv_mask_blender.py. Vol3 re-exported (blend_weld_unreal\vol3.blend, the owner
run's; export_owner4). Metals against Cycles, before -> after: kitchen +0.65 / **0.101 -> -0.72 / 0.701** desktop,
+0.12 / 0.094 -> -1.06 / 0.666 Quest; living -0.54 / **0.055 -> -1.36 / 0.690** desktop, -0.83 / 0.058 -> -1.58 /
0.669 Quest. The content is right now (crop sheets); the level is low, mostly the coffee niche's brushed steel.
Probes tried and NOT taken, all measured on the fixed export: the kitchen metals pick UE's sphere capture (3.5 m away,
no parallax) because the Blender room box ends at the counter front (the walkable floor); widening the room boxes to
the walls (rays from each side, 1 m reach) gives them the room's Cycles panorama: kitchen +1.57 / 0.49, living -0.19
/ 0.60 (SSIM down in both: the steel frames read white); specular occlusion on: -1.05 / 0.67 and -2.71 / 0.59; probe
normalisation off: +3.27 / 0.37. Only other regions moving by more than 0.05 stop / 0.01 SSIM: none (all four cameras,
both tiers; whole frames within 0.01 stop, kitchen whole SSIM 0.794 -> 0.808). Pavilion's trees are mixed atlas meshes
too (trunk in the atlas, leaves in UV mode): a re-export would lay out only the trunks now (not re-exported here);
Classroom has no mixed atlas. (2) **The glow strip: not the export.** M_Kitchen_Glow is Principled emission 70 x
white; the glTF carries it whole (emissiveFactor 1, KHR_materials_emissive_strength 70; no clamp, nothing lost in
compression), and the Cycles light bake keeps it as an emitter. The region is 15 rows: 11 rows of the cabinet front
(-0.4 stop) and 4 rows where the eye, from below, grazes the cabinet's underside, the LED's 2 mm metal profile (M_Sink,
roughness 0.3) and the LED itself (`?wsterm`: the emissive term lights only parts of one pixel row; the lightmap on the
downward faces is 0.00-0.03; the reflection term 0.1-0.4 where Cycles has 0.7-1.0). Cycles averages scene-linear
radiance over each pixel and then tone-maps: a 1 px LED of strength 70 and the profile reflecting it and the lit
backsplash saturate the rows white. three tone-maps in every material's shader, per sample, before the MSAA resolve:
a sub-pixel emitter is averaged AFTER the tone curve, so it stays a thin grey line. Neither a probe nor the bake can
carry that; it needs the scene drawn to a half-float target, resolved, then tone-mapped (the whole viewer's output
path, Quest included): left as an owner decision. Unchanged: -2.45 / 0.511 desktop, -2.76 / 0.444 Quest. Every other
emissive (lamp glows, the juice's texture) is untouched by this round. Crop sheets:
`<data_root>\exports\Vol3Blender\scripts_owner\g3\` (metals_kitchen_sheet.png, metals_living_sheet.png,
glow_strip_sheet.png; rows: reference, before desktop, after desktop, before Quest, after Quest).

**2b. The lightmaps were coarse and broken up (owner).** Three causes, measured on the export's bake (before) and the
welded scene (after); data, UV layouts, atlas previews and shots in `<data_root>\exports\Vol3Blender\uvcheck\`.
(a) glTF splits every mesh at its seams: `from_webship.py` now welds every mesh (custom normals kept) and can take
Unreal's own lightmap channel (`--lightmap-uv unreal`). (b) one 2048 atlas for the whole apartment, chosen by the band
rule as if every UV square were full (walls at 12 % UV use: 20 texels/m, ceiling 14): replaced by the **automatic
budget** below. (c) bake.json's `settings.cycles` said max / diffuse bounces 1: a record of the buried-texel pass'
settings, read after it; the main bake had the scene's 16 / 8 (step 1 now applies them and records them read back
before the bake).

**The automatic budget** (`texel_density.py` budget `auto`, the default of every importance bake; the owner: "the
budget should be variable and automatically calculated according to the scene size and complexity"). Built on L3's error
model (view demand from the cameras and the walk grid x light gradient from the point pre-bake, per placement E(res)):
per display tier (`TIER_DEFAULTS`: desktop / Quest, overridable through `density_opts.tiers`), (1) a useful ceiling per
placement: no texel finer than a display pixel for 90 % of its weighted demand at that tier's px/deg; (2) the error
tables at that tier's display; (3) the allocation by error cut per BYTE (two 8 bpp coefficient halves + mips, + the
sun mask), from the floors, stopping at the tier's price lambda_min (set by "a flat-lit wall at 2 m stops paying at
flat_texels_per_m": 24 desktop, 16 Quest; scene-size free since each surface's curve is local) or at a cap (resident MB:
desktop 256, Quest 64; atlas count x the tier's largest texture), whichever first: a small room stops at its knee, a
big apartment or a site spends more up to the caps; (4) the Quest tier derived from the desktop allocation by halving
the charts whose error rises least per byte saved, while over a cap or cheaper than Quest's price; (5) bake.json
`density.tiers` (stop reason, texels, atlases, waste, MB resident / download, predicted error) and per placement
`res_quest`. The bake is made at the desktop allocation in atlas_max (2048) atlases, Quest-safe as shipped today; the
per-tier encode of the Quest allocation (cycles_lightmaps.mjs downsampling the derived charts into their own atlases)
is the open part. Tests: tests/test_texel_density.py (a room, an apartment, a site: budgets scale, caps, the Quest
derivation beats a uniform halving).

**4. Viewer shading (2026-12-15).** With the lightmaps right (steps 2, 2b) the viewer was the gap: dark wood walls -0.6
to -1.4 stop, the kitchen's oven and other metals -2.5 to -4.4, while the lightmap matched Cycles there. A/B on the
viewer's switches (start, kitchen, living, bedroom): probe normalisation and the Lagarde specular occlusion together
darkened every reflection twice: a Blender probe is a Cycles panorama of its room (its own occlusion included) and
normalisation already scales it by the lightmap's level. `?specocc` now defaults to 0 on a Cycles-lightmapped scene
whose probes are Cycles panoramas (main.js specOccStrength; Lightmass scenes and live captures unchanged). Measured:
dark walls start -0.86 -> -0.03, kitchen -0.64 -> -0.07, living -1.38 -> -0.91, bedroom -1.00 -> -0.30; metals kitchen
-2.46 -> +0.64, living -4.39 -> -0.57, bedroom -0.95 -> +0.36; lamps (kitchen) +0.86 -> +1.34. Open: the pendants'
glass bells read warm and bright where Cycles shows smoked mirror (their mesh is lightmapped as one placement: the
glass faces' texels hold ~11 next to the bulb; dropping the lightmap from Cycles glass made them brighter still,
+1.69, through the unlit fill), the living room's wardrobe -0.9 (the LED strip's light on its edge).

**SM_Candlestick and the window (2026-12-15).** The candlestick was left on the unlit fill: its layout (from its texture
UVs) had 55 % of its triangles without UV area, which Unreal's intake reads as collapsed (usd_intake.uv0_state) and
replaces by its own, so the Cycles tile no longer matched. lightmap_uv.texel_check now applies the same rule (`collapsed`,
not ok), so another method lays it out (smart project: 44 islands, none collapsed). The "view outside -0.6 stop" was the
bake-vs-passes comparison, where the window region is glass (a non-receiver, drawn with its own material in lit_view):
in the viewer the same regions read -0.23 / -0.19 / +0.16 (start, kitchen, bedroom), the blinds 0.00 / -0.16 / +0.32.

**6. Rebuilt and compared (2026-12-15).** The whole Cycles route on the welded scene (`blend_weld_unreal`, owner's render
settings, Unreal's lightmap channel, preset scene, budget auto), scored against `reference_owner` (median stops / SSIM,
desktop; Quest within 0.02 stop except where noted; tables per region in `<data_root>\exports\Vol3Blender\compare_owner\`):

| camera | Lightmass route | Cycles before | Cycles after |
| --- | --- | --- | --- |
| start | +0.75 / 0.793 | +1.24 / 0.738 | +0.04 / 0.833 |
| kitchen (CameraActor2) | +0.45 / 0.767 | +1.09 / 0.693 | +0.02 / 0.786 |
| living (CameraActor4) | +0.41 / 0.784 | +0.74 / 0.703 | -0.09 / 0.834 |
| bedroom (CameraActor8) | +0.44 / 0.775 | -0.60 / 0.737 | +0.14 / 0.780 (Quest +0.35 / 0.784) |

The Cycles route is now the closer one on every camera. Left: the kitchen pendants (+1.3), the metals' SSIM (0.05-0.10:
level right, the reflection's content not), the living room's wardrobe (-0.9), the glow strip (-2.4, an emissive the
viewer under-draws), small props at start (-0.6). Download 153.4 -> 157.4 MB (the lightmaps 4 x 2048 + tiny); bake 177 s
-> 324 s (1024 spp, the owner's samples). Regressions: Classroom -0.078 / 0.7895 -> -0.073 / 0.8032 (bake 91 -> 125 s, 1
-> 2 atlases). Pavilion against the X1 numbers is confounded: the .blend was saved again after X1 (2026-12-14 12:03, 351
MB against 384) and its 9 hedges are gone from it, so their nodes stay on the unlit fill (terrace hedges +1.98, SSIM 0.876
-> 0.83). On today's file, main's code against this branch: approach 0.781 -> 0.788, garden 0.796 -> 0.808, terrace
0.828 -> 0.831, pool view 0.725 -> 0.721 (Quest 0.663 -> 0.664); bake 641 -> 1266 s (3 -> 6 atlases: the automatic budget,
19 M texels, 160 MB resident with the sun mask on the desktop tier; the derived Quest tier is over its 64 MB cap at the
floors, 72 MB, now said in bake.json and as a warning).

**Owner decision needed: the Quest lightmap set.** The bake records the Quest allocation (res_quest, density.tiers) but one
lightmap set ships to both tiers today (scene_c/; the HD tier is opt-in, and lightmaps "never resize" between tiers).
Shipping a separate Quest set means either (a) turning the web tiers on for Blender scenes (a second scene folder for the
desktop, more disk / upload) with cycles_lightmaps.mjs writing the derived Quest atlases and compress.mjs swapping them
per tier (merge_static / instancing carry per-node lightmap attributes that would need the same swap), or (b) one export
with both sets, the viewer choosing by tier (both downloaded unless the textures load lazily). Until then the shipped set is
the desktop allocation: Vol3 42.7 MB resident (under 64), the Pavilion 160 MB (over).

**The Quest lightmap set (owner, 2026-12-15: option b, one export with both sets).** `lightmap_quest.mjs` cuts every
matched placement's tile out of the desktop atlases, box-resamples it to its `res_quest` (bake.json, the automatic
budget's Quest allocation), packs the Quest tiles with light_bake.pack_tiles' rule into atlases of at most 2048 and
`cycles_lightmaps.mjs` encodes them like the desktop ones; each lightmap entry gets `webshipQuest` (texture, scale / add,
the Quest tile's scale-bias, its sun mask), which `epic_lightmaps.mjs` carries through compress (the Quest textures are
lightmaps for the policy: UASTC, full size), the instancing and the merge carry as `_LMQ_*` beside `_LM_*`. The viewer
picks the set by the device's tier (`LM_OPTS.set`, `?lmset=`) and requests only its textures: Vol3 desktop 163.3 MB, Quest
152.2 MB (each fetched only its own lightmap files, checked from the browser's resource list: `view_shots.mjs`
lightmapFiles); dedup keeps one file where a Quest atlas is byte-identical to a desktop one (Vol3's walls atlas: its tile
kept its 2048). The tiny props' atlas is shared. A tier still over its cap at the floors has its floors halved for that
tier only (texel_density.plan_auto, `floors_halved` in bake.json, a warning), the desktop allocation and the bake
untouched; the Quest tiles may then sit closer than the layout's 2-texel margins.

Measured (2026-12-15, the browser's resource list per tier; resident = both HQ halves at 8 bpp + mips + sun masks):

| scene | desktop: download / lightmaps resident | Quest: download / lightmaps resident | Quest stop |
| --- | --- | --- | --- |
| Vol3 | 163.3 MB / 42.7 MB (4 x 2048) | 152.2 MB / 22.7 MB (2 x 2048 + 1024x512) | knee |
| Pavilion | 204.6 MB / 160 MB (5 x 2048, sun masks) | 161.2 MB / 64.0 MB (2 x 2048, sun masks) | knee, floors halved once (was 72 MB over 64) |
| Classroom | 32.4 MB / 16 MB | 26.4 MB / 11.3 MB | knee |

Scores against the Cycles references, Quest tier with its own set vs the desktop set it loaded before: Vol3 whole start
+0.08 / 0.832 (was +0.04 / 0.835), kitchen +0.00 / 0.786 (0.788), living -0.08 / 0.833 (0.834), bedroom +0.37 / 0.775
(0.784; the blinds' SSIM 0.44 -> 0.35 is the largest local loss); Pavilion approach 0.784 (main 0.782), garden 0.791
(0.796), terrace 0.826 (0.828), pool 0.662 (0.663); Classroom -0.073 / 0.7988 (desktop 0.8032, the main baseline's Quest
0.7891). Lightmass exports (one set) score as before on both tiers.

### Variants through the Blender route (owner, 2026-12-15)

The owner: "I need my materials variant interface, actually I don't have variants" (BlendVol3's export had no
variants.json, so the viewer's menu had no Floor / Walls / Sofa and nothing was grabbable). Asked where to author them
for a Blender scene: **both**, in the add-on, and carried through from Unreal when the scene came from there.

**Authoring (the add-on, `webship_export/variants.py`).** Sidebar > WebShip > **Variants**: a group = a target material
(the active object's active slot) + options (materials; the first, Original, is the target as it is), renamed, reordered,
a default; grabbable patterns (a toggle for the selected objects, wildcards typed in the list). Stored in the .blend
(`Scene.webship_variants`; an option is a material pointer, so a material nothing wears survives save / reload) and
exported in the sidecar's `variants` (`variants_spec.py`: groups by Blender material name, grabbable patterns, the swatches).

**Why option materials travel on swatches, and where the "material library" lives.** A material nothing wears is lost
at three places: Blender's USD writer (it writes the materials meshes wear), hence Unreal's import, and UE's glTF
exporter (the same rule: Vol3's Linen was "(n/a)" on the Lightmass route for that reason, PLAN P1). Options considered:
(a) a hidden material-library mesh kept in the level through the bake and the export (the brief's proposal): it would
need excluding from the lightmap UVs, both bakes, collision, probes, shadows, merge and cull at every stage, for the life
of the project; (b) materials written without geometry (USD allows unbound Material prims, glTF unreferenced materials):
neither Blender's USD writer nor UE's glTF exporter writes them; (c, built) **swatches that live only for the length of
one export, at the two points where a writer drops unworn materials**:
- the Blender export adds a swatch per option material (`WS_MatLib_<n>_sw`: ending in a letter, Unreal's importer adds `_<n>` counters to names; one quad with UVs 0..1, as wide as the
  target's metres per UV unit so a UV-space bake gets the target's resolution) before the material bake, so a procedural
  option is baked to textures like any scene material and the USD carries it; the swatches leave the scene after the USD
  (probes' room finder, look) and the export's undo removes them. The intake reads the material off each swatch actor
  (an option = the instance its swatch wore: for a per-mesh bake, its bake on the swatch, not another mesh's atlas) and
  **deletes the actor before anything else runs**: the level, Lightmass / Cycles, the collision never see it;
- the glTF export (`gltf_scene.material_library`, both routes) puts every option material of variants.json that no mesh
  of the map wears on a 1 cm engine plane `WS_MatLib_<n>` (no shadow, no collision) for the export only, then destroys
  it (the map is never saved with it). compress.mjs keeps the swatches out of the instancing, merge and cull and pins
  their textures (a 1 cm swatch would size them as a tiny prop's); the viewer's `material_library.js` takes their
  materials and removes them right after the load, before the lightmaps, probes, mirrors, shadows and cull see the scene.
So nothing in the level, the bakes or the collision ever holds a swatch, and the viewer's swap code is unchanged: an
option resolves among the scene's materials, then the library's.

**The baked lighting on a swap.** The lightmap is irradiance on the mesh; the material only changes what the surface does
with it. variants.js already remakes the slot's material with the slot's own lightmap entry (`ctx.make(e.src, e.tex,
e.lm, e.lmIndex, probe)`): the Cycles route's entries (desktop or Quest set, per-vertex `_LM*` / `_LMQ*` for merged
meshes) are the slot's, whatever the material. What can break it is the draw-call merge folding a target's mesh into a
merged mesh of another material: compress.mjs reads `<Project>\WebShip\variants.json` and keeps every node whose
material is a target apart (merge_static.mjs / cull_small.mjs, as on the Unreal route). BlendVol3's export had no
variants.json at its compress: its floor, walls and sofa stayed apart only by luck (larger than its 2 m cell, or not in a
merge group); the intake now writes variants.json before the web export, so the rule applies.

**Intake (`usd_intake.apply_variants`).** Targets = every instance the import made for the target's Blender material
(`MI_<prim>`, `MI_<prim>_<n>_TwoSided`, a per-mesh bake's atlas instances: `usd_glass.prim_index` + `mi_leaf`), merged
into variants.json by `variants_edit.merge_groups` (a group of the same name or target is extended, never replaced; the
Unreal panel's rules), grabbable patterns by `merge_grabbable`; the import report lists what was added, extended,
dropped (an option with no Unreal material, a target nothing wears).

**From Unreal (`from_webship.py --variants`).** The source project's variants.json (or the export's copy) is matched to
the glTF's materials by name (exact, else `<name>_SM_<mesh>`, else `<name>_<suffix>`) and written into the scene's
Variants section with the grabbable patterns; an option the glTF lacks is reported, never invented.

**Vol3 (2026-12-15).** Everything on copies: `from_webship.py --variants` on the Vol3 web export with the sample
project's variants.json (read only) into a new .blend (`<data_root>\exports\Vol3Blender\variants\`, the owner's
render settings applied as for `blend_weld_unreal`), one option authored in Blender on top (a procedural voronoi
"Terrazzo" for the floor, worn by nothing), then the whole Cycles route headless into a project of ours, `BlendVol3Var`
(not BlendVol3, which another session was exporting), with this branch's plugin Python. Logs, shots, report: same folder.
- **from_webship**: Floor (target M_Floor: Oak, Kitchen wood, Marble), Walls (M_Wall_White: White, Marble, Wood, Dark),
  Sofa (MI_Sofa: Original, Bed fabric, Ottoman), 18 grabbable patterns. **Linen (M_Fabric) is reported missing**: no mesh
  wore it in Unreal, so the source glTF never had it (it was "(n/a)" there too); not invented.
- **Export / intake**: 8 swatches (Kitchen wood and Marble baked per mesh: warned), 8 read and deleted at the intake;
  variants.json: Floor -> MI_M_Floor_0_TwoSided (4 options, Terrazzo = MI_WS_Terrazzo_0_TwoSided), Walls ->
  MI_M_Wall_White + its _0_TwoSided (4 options), Sofa -> MI_Sofa_0_TwoSided (3 options), 18 grabbable patterns.
  Two intake bugs found on the way and fixed with tests: swatch names ending in a number were confused with the
  importer's counters (now `WS_MatLib_<n>_sw`, recognised by material first), and an instance of a prim already
  named `MI_...` did not map back (MI_Sofa).
- **glTF**: 4 option materials on the export's library (Kitchen wood and Marble's swatch bakes, Terrazzo, Wall Wood's
  two-sided instance); compress pinned them and kept the 4 swatches out of merge and cull; 5 variant targets kept from
  the cull. Lighting unchanged: 113 of 121 mesh nodes on Cycles lightmaps.
- **Viewer** (shots `variants\shots_blend\`, desktop and Quest tier, the four judge cameras + the menu): 0 swatches in
  the scene, 33 grabbable objects, Floor 4/4, Walls 4/4 (walls, ceiling, a door: the slots wearing M_Wall_White), Sofa
  3/3; every option selects; after the swaps every slot keeps its lightmap entry (desktop `25`, Quest `25q`): lit and
  shadowed, no unlit or black swap. Terrazzo's spots are large: the procedural's scale on the floor's UVs, an authoring
  matter.
- **The Unreal route too** (`variants\ue_route\`: the sample copy's map exported again by this branch's gltf step,
  compressed): M_Fabric rides the library, so the Sofa's Linen is no longer "(n/a)": Sofa 4/4.

## 7. Risks

- **Bake time.** Per-object Cycles bakes with high samples on hundreds of placements: mitigated by density bands,
  per-object caching (hash of the object, its materials and the lights that reach it), Preview preset for iteration,
  and the build node's GPU.
- **Memory on big scenes** (realised instances): bake in batches of objects, one atlas at a time.
- **UV-space denoising** can smear across chart borders: albedo/normal guides, dilation before denoising, a seam test.
- **Blender API drift** across 4.2–5.x (as the exporter found): arguments checked at run time; the light bake needs
  Blender 4.2+ (light linking from 4.0).
- **Two bakers to maintain.** The contract (`bake.json` = the same lightmap model as Unreal's) keeps the viewer, layers
  and checks shared; only the producer differs.

## 8. Decisions (owner, 2026-12-13)

The owner: "we should have the baking done in Blender and a plugin to help that workflow" (BC2, BC6), BC1 as recommended, BC3–BC8 as recommended. The Lightmass fallback is GPU Production, not PathTraced (6c results).

| # | Decision | Decided |
| --- | --- | --- |
| BC1 | Where Cycles lightmaps go | Web export + native Quest app + an Unreal preview map; the Unreal level and the WebShipXR app keep Lightmass |
| BC2 | Default baker for Blender scenes | Lightmass until C3's gate passes on the three scenes, then **Cycles by default** for Blender scenes (intake `lighting.baker`) |
| BC3 | Output format | Encode into Unreal's HQ directional format (no new viewer path; layers, compression, Quest unchanged) |
| BC4 | Instances | Shared geometry, one atlas tile per placement (realised only inside the bake copy) |
| BC5 | Quality presets | Preview 64 spp (minutes, for iteration and the panel's *Bake preview*), Production 512, Final 2048 + directional |
| BC6 | The add-on | Extend WebShip Export into **WebShip for Blender** (one extension: export, material bake, light bake) |
| BC7 | Lighting source | The artist's Blender lights and world by default; WebShip sky presets on request |
| BC8 | Reflections | Cycles-rendered probes from C6 on; Unreal captures until then |

## 9. Out of scope

Animated lighting, volumetrics and caustics in lightmaps (Cycles bakes surfaces only), baking for the Unreal level
itself, EEVEE as a baker, Blender versions before 4.2.

## 10. Lightmap streaming per zone (owner, 2026-12-14): after the Vol3 fixes

Decided with the owner after the Vol3 wall-density finding. Today every lightmap atlas (KTX2 UASTC, full size) loads once
with the scene; the scene's pieces load near-first (`viewer/loading.js` `nearFirst`), the lightmaps do not stream; Quest and
desktop already differ by tier (`scene_c` / `scene_c_hd`). Raising texel density on an apartment (Vol3: ~600 m2 of surface,
1 cm/texel = ~6 M covered texels = one 4096 or three 2048 atlases, ~40 MB GPU on Quest with the direction texture) needs no
streaming; large sites (Serre, the Pavilion garden, several floors) do. Two parts, in this order:

1. **Atlases per zone.** The bake packs placements by spatial zone (rooms from the collision floor / intake zones, else a
   grid cell over the play zone) into separate atlases instead of one global atlas; cyclesmaps / compress keep one KTX2 per
   zone atlas and list them with the zone's bounds in a manifest. The viewer loads the start zone and its neighbours first,
   the rest in near-first order, and evicts zones far from the viewer above a per-tier GPU budget (Quest stricter); a node
   whose zone atlas is not resident draws its zone's low mip or a flat irradiance from the probes until it is.
   Same code for web and Quest; no shader cost.
2. **Low mips first.** KTX2 stores each mip level separately: fetch the header and the small levels by HTTP Range (a 256
   preview first), transcode in the worker, then the full levels. three.js's KTX2Loader does not do this: our own loader
   path. On Quest a full-size compressed upload hitches the frame (felt in VR): upload one level per frame, or during the
   teleport fade.

Not doing: virtual texturing (sparse textures are absent in WebGL2; a software page table costs an indirection fetch and
shader work on every pixel, too much on Quest for the gain at archviz scale).

Gates: the per-zone export on Serre_GRP01 and the Pavilion garden scores the same as the single-atlas export (region
medians within 0.02 stop, SSIM within 0.005) once everything is resident; first frame and full-quality times, GPU texture
MB and the largest frame hitch measured on desktop and on Quest 3 (`?debug` HUD) against the single-atlas export.

**Quest tier, owner's decision (2026-12-15):** both on by default on Quest too: Blender planar mirrors (`bmirrors`, Vol3
bedroom mirror -0.16 / 0.773 instead of -2.01 / 0.424; one more scene render while the mirror is seen) and Cycles glass
through the transmission pass (`glasslinear`, Vol3 pendants +0.3 / -0.3 instead of -1.0 / -1.6; about twice the draw
calls, Pavilion Quest-tier GPU 1.6 -> 3.2 ms on the RTX). Checked in the Quest 3 by the owner on Vol3 (2026-12-15): smooth, both
kept on. `?bmirrors=0` / `?glasslinear=0` / `?glasslinearres=0.5` stay the ways back on a heavier scene.
