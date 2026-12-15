# WebShip for Blender

Turns the open Blender scene into a USD file plus a sidecar (`webship_blender.json`) that WebShip's
Unreal intake reads. Plan and contract: `Docs/PLAN_BLENDER.md`. Blender 4.2 and newer (tested on 4.2 LTS, 5.1, 5.2, 5.3; on 4.2 the USD
exporter writes collection instances as plain copies: no prototypes).

What it does, in memory (it never saves your `.blend`, and puts back what it touched):

- stops with a clear error if a linked library file is missing;
- freezes rigs: every mesh deformed by an armature, hook, lattice or shape keys becomes a static mesh at the
  current frame; armatures and lattices are left out; curves and text with a surface become meshes;
- gives every mesh without a UV map one (smart UV project); linked meshes that cannot be edited are
  instanced from a local copy;
- gives every exported mesh a lightmap UV map, `wsLightmap` (`webship_export/lightmap_uv.py`,
  `Docs/PLAN_BLENDER_BAKE.md` C1): one layout per mesh data block (instances share it), sized by the scene profile's
  texel density bands (the lighting step's rule), islands 2 texels apart at the smallest resolution any placement
  gets, checked texel by texel (conservative raster, as Lightmass) in Blender and again on the written USD; objects
  whose modifiers can duplicate faces (array, mirror, solidify, geometry nodes, ...) are frozen first and linked meshes
  are exported from local copies. The sidecar's `lightmaps` block gives the Unreal intake the resolution and the UV
  area by which it finds the channel; a mesh that cannot be laid out cleanly is listed and left to Unreal;
- exports USD (instancing kept, render evaluation, lights, cameras, textures) and checks every USD argument
  against the running Blender's operator; arguments it does not have are listed in the report;
- writes `webship_blender.json` (roles, lights, materials, cameras, speakers, reflection probes, variants: below), `export_report.json` / `.md`.

Materials: a Principled BSDF fed by image textures goes out as it is; every other material is baked in
Cycles to plain textures (base colour, roughness, metallic, normal, emission, opacity) on a Principled
duplicate (`webship_export/material_bake.py`, rules in its docstring):

- a Glossy closure is a metal when its colour is bright (linear luminance above 0.08-0.12, the real
  dielectrics' F0 being 0.02-0.08): a black glossy plastic stays plastic, chrome is metal;
- per-object variation (Object Info Random / Location / Color, Object or Instancer attributes) is kept in
  at most N variants per instanced collection or per group of objects (`--bake-variants`, default 4):
  each variant is baked once and an instanced collection gets one local copy per variant;
- the PNGs are written into `textures/` next to the USD, where the USD exporter looks: each baked image
  exists once (identical bakes share one file); `<stem>.json` next to them is the bake cache;
- an atlas that comes out uniform is dropped (the mesh keeps its UVs, with a constant material), and
  atlas meshes lose their colour attributes (baked in);
- an atlas ("mesh" mode) samples the material through the mesh's OWN UV map (`pin_uv`: Texture Coordinate UV, a UV Map /
  Normal Map / Tangent node without a name, an image texture without a vector, all pinned to it). Before
  (`Docs/PLAN_BLENDER_BAKE.md`, X2) the atlas being baked into was the map they read: a leaf texture came out spread over
  the atlas (random alpha per leaf: the jacaranda and pine went to Unreal as translucent glass) and a hedge's metre-scale
  UV noise as four blobs over the whole hedge;
- only the mesh-mode slots go into a mesh's atlas: a UV-mode or Principled slot of the same mesh (a tree's leaves next to
  a trunk that needs the atlas) keeps its own material, and its faces their own UVs in the atlas map (`slots_in_atlas`;
  the smart project selects only the atlas' faces, in edit mode, in face select mode: before bake version 10 the mask
  was lost on the way into edit mode and every face was laid out again, so Vol3's oven, sink and hob read their own
  bakes at atlas coordinates);
- an atlas whose smart project covers less than 35 % of its square (one long island: a 100 m hedge took 8-10 %) is laid
  out again by Blender's Lightmap Pack, a face an island (`uv_method`, `uv_cover` in the report; meshes up to 20 k faces);
- view-dependent coordinates (Texture Coordinate Camera / Window / Reflection: an artist's camera-space noise varying a
  leaf's colour) are not a reason for an atlas: the part of the tree computed from them alone is baked once on Object
  coordinates spanning camera-space points and replaced by its MEAN (a note in the report);
- an Attribute node that reads a UV map by name (Poly Haven's pine sapling: Attribute "UVMap") is a UV coordinate, not a
  mesh dependency, when every user's mesh has that map;
- a cut-out (a Principled Alpha that is linked, a Transparent BSDF) in UV mode keeps its source image's size: the texel
  density rule had given the jacaranda's 1024 leaf alpha 256 px.

## Install in Blender

1. Zip the `webship_export` folder (the zip must contain `blender_manifest.toml` at its top level), or use
   `blender --command extension build --source-dir Tools/blender/webship_export`.
2. Blender: Edit > Preferences > Get Extensions > the arrow menu > Install from Disk, pick the zip.
3. 3D View sidebar (N) > WebShip tab: choose an output folder, press Export for WebShip. **Make lightmap UVs** (with
   the **Lightmaps** density profile) puts wsLightmap on the open file to inspect or edit; the export keeps a wsLightmap
   that still bakes cleanly and makes the others again.

## Variants (material choices and grabbable objects)

Sidebar > WebShip > **Variants** (`webship_export/variants.py`). Stored in the `.blend` (`Scene.webship_variants`), so it
survives save and reload; the export carries it in the sidecar's `variants` and the Unreal intake writes
`<Project>\WebShip\variants.json` from it (the file the web viewer's menu and the Quest APK read).

- **Add group from selection**: the active object's active material slot is the **target**: every mesh slot wearing
  that material is swapped by the group. The group is named after the material (rename it in the list); its first
  option, **Original**, is the target as it is.
- **Options**: pick a material and **Add**, or **Add from selected objects** (their materials, the target skipped).
  Rename in the list, reorder with the arrows, remove with **-**, **Set as default** (the tick) for the option shown when
  the scene opens. An option material does not have to be on any object: the group keeps it in the file.
- **Grabbable in VR**: **Grabbable on / off** adds or removes the selected objects' names; wildcard patterns (`SM_Orange*`)
  can be typed in the list.

How an option material travels when nothing wears it: the export puts it on a **swatch** (`WS_MatLib_<n>_sw`: a name ending in a letter, since Unreal adds `_<n>` counters, one quad with
UVs 0..1, as wide as the target's metres per UV unit) for the duration of the export, so the material bake turns a
procedural one into textures like any other and the USD writes it (Blender writes only the materials meshes wear). The
intake reads each swatch's material and deletes the actor: the level, the bake, the collision never see it. The web
export puts the options no mesh of the map wears on swatches again, for the glTF only, and the viewer removes them at
load (`Docs/THREE_VIEWER.md`, variants.json). The baked lighting stays on a swap: the lightmap is the light on the mesh,
the material only changes what the surface does with it. A material the bake makes per mesh (it depends on the mesh:
vertex colours, generated coordinates) shows its bake on the swatch tiled by the target's UVs: the report warns.

## Run headless

```
blender -b -Y <file.blend> --python Tools/blender/export_blend.py -- --out <dir> [--scene <name>]
        [--no-bake] [--bake-cache <dir>] [--bake-device AUTO|GPU|CPU] [--bake-variants N]
        [--no-lightmap-uvs] [--lightmap-mode auto|refresh] [--lightmap-settings <profile name or .json>]
```

`-Y` keeps auto-run scripts off: a downloaded `.blend` can carry Python. The last line printed is
`WEBSHIP_BLENDER_EXPORT PASS|FAIL <summary>`; the exit code is 0 or 1.

## Light bake (Cycles lightmaps)

`webship_export/light_bake.py` (`Docs/PLAN_BLENDER_BAKE.md` C2) bakes the scene's own lighting with Cycles into lightmap
atlases on the wsLightmap layout. The web export ships them (C3): `Tools/three/export-all.ps1` step `cyclesmaps`, when
intake.json `lighting.baker` is `"cycles"`, bakes through this runner and encodes the atlases into Unreal's HQ lightmap
format (`Tools/three/cycles_lightmaps.mjs`, matching in `Tools/three/cyclesmaps.py`; `Docs/THREE_VIEWER.md`).

- Panel: **Bake** (**Scene render**, the default: the scene's Render Properties, i.e. its samples, device + the
  session's GPU compute type, denoise on / off, light paths, clamps, caustics, Filter Glossy, listed read-only under the
  choice; Preview 64 / Production 512 / Final 2048 samples as fixed overrides; Scene render, Production and Final also
  bake the direction, C4, and size the tiles by importance, L3 below) and **Bake lighting (Cycles)**: saves a copy of
  the file to a temp folder and runs the bake on it in a background Blender (`-b -Y --factory-startup`), progress in
  the status bar; output in `<folder>/cycles`.
- Headless:

```
blender -b -Y <file.blend> --python Tools/blender/bake_blend.py -- <job.json>
```

Job keys (defaults in `light_bake.DEFAULT_JOB`): `out_dir` (required), `preset` (`scene`, the default: the scene's
render settings, see below | `preview` | `production` | `final`), `compute_type` (the GPU type, OPTIX / CUDA / HIP /
ONEAPI / METAL: the runner's `--factory-startup` Blender has no user preferences, so the panel passes the session's;
null = the first one present), `render` (the export's copy of the scene's render settings, the sidecar's `render`:
its keys win over the file's, a difference is warned),
`scene`, `atlas_max` (largest atlas side, power of two, default 2048), `texel_budget` (tile texels, default 32 M: over it
every tile is halved, with a warning), `resolution_scale` (power of two), `lightmaps` (density profile name or profile),
`lightmap_mode` (`auto` keeps a clean wsLightmap already in the file), `denoiser` (`RT`, the default | `RTLightmap`: OIDN's lightmap filter,
measured worse on the Classroom, see PLAN_BLENDER_BAKE L2),
`denoise_scope` (`chart`: each UV chart alone, in its own extension; `atlas`: C2's whole-atlas pass), `oidn_dir` (a folder
with an OpenImageDenoise that has the RTLightmap weights; else `WEBSHIP_OIDN_DIR`, else the Unreal Engine installs),
`tiny_m` (placements smaller than this leave the atlas as one colour + an L1 direction; default 0.1, 0 = off),
`vegetation` (`constant`, the default: placements with the vegetation role, the export's rule: `webship_role` on the
object or its instancer, else a collection name, leave the atlas the same way, fitted to a 16-texel scratch tile; `atlas`: a
tile each, as before; the Pavilion garden's 9.6 k plants took 95 % of the tile texels and quartered every other tile; the
viewer lights plants with the vegetation volume below when the export has one, the constants stay its fallback),
`density` (L3: `importance` | `bands`; null = the preset's: scene, production and final `importance`, preview `bands`),
`density_goal` (`band`, the default: the band rule's tiles, the floors of the automatic budget | `high`: the band read on
the texels the layout really gives, structure at the band's upper end),
`density_opts` (`texel_density.DEFAULTS` overrides), `views` (extra viewpoints `[{"pos": [x, y, z], "weight": w}]`,
Blender world, besides the scene's cameras and their walk grid),
`directional` (C4, MonoSH: three more bakes against normals tilted `dir_tilt` degrees, default 45, and
`lightmaps/WSLM_<n>_dir.exr` = per texel the light's tangential gradient d, Blender world frame, and k = 1; null = the
preset's: production and final), `sun_mask` (X1, `Docs/PLAN_BLENDER_BAKE.md` "X1 sun": null = on for the `exterior`
lightmap profile when the scene has a render-visible Sun lamp, off otherwise, an interior's window sun stays baked;
true / false force it) and `sun_mask_scale` (1, 2 or 4, default 2: mask texels per lightmap texel side), `rev`
(informational), `device` (`AUTO` = OptiX, else CUDA / HIP /
oneAPI / Metal, else CPU; preset `scene`: the scene's device), `samples` (overrides the preset), `uv_cache` (the export's `wsLightmap_cache.json`: its
layouts are put back on meshes of the same geometry instead of being made again; Classroom: lightmap UVs 108 s -> 35 s,
153 of 244 meshes cached, the rest changed by the export's material bake), `denoise`, `stitch`, `buried`, `normal_maps` (false: the
irradiance ignores normal maps and bump), `previews`, and two debug keys: `keep_raw` (the atlas before denoising, and its
scores; with `directional`, also `WSLM_<n>_nrm.exr`, the normals the solve used, and `WSLM_<n>_tilts.exr`, the four
denoised luminances), `lit_view` (the baked lighting rendered from the scene camera) and `pack_shuffle` (a seed: tiles of
equal size packed in another order, the same allocation elsewhere in the atlas; Cycles' bake noise follows the texel's
position, so this measures how much a score moves from the bake's noise alone: L3's control). Progress lines
`WEBSHIP_BLENDER_PROGRESS i/N phase`; the last line is `WEBSHIP_BLENDER_LIGHTBAKE PASS|FAIL`, PASS only once `bake.json`
was written, read back and validated.

**Bake settings** (`preset`). `scene` (the default, the panel's **Scene render**, and export-all's for a Blender source):
samples = the scene's `cycles.samples` (Cycles bakes have no adaptive sampling: every texel takes the maximum; the noise
threshold and minimum samples are camera-render settings), device = the scene's (GPU with `compute_type`, else the first
GPU type present), denoise = the scene's `use_denoising` (the bake's own per-chart OIDN either way: lightmaps, not the
render's denoiser); direction and texel density as Production. In every preset the light paths are the scene's and are
**set explicitly** in the bake session (`sidecar.LIGHT_PATH_KEYS`: total / diffuse / glossy / transmission / volume /
transparent bounces, clamps direct and indirect, reflective and refractive caustics, Filter Glossy, fast GI): `preview`
/ `production` / `final` change only samples and denoise. `samples`, `denoise` and `device` in the job override any of
it. bake.json `settings.cycles` = the light paths as set (read back), `settings.render` = where samples / denoise / device
came from (`samples_from`, `denoise_from`, `adaptive_sampling` with `baked: false`, `differs_from_blend`). The export
writes the same settings into the sidecar (`render`), and `Tools/three/cyclesmaps.py` passes them on as the job's
`render` (an explicit `lighting.cycles.preset` in intake.json wins).

Each bake copy keeps every face's own material (`set_materials`: `Mesh.materials.clear()` also resets every face to
slot 0, so a multi-material mesh used to bounce light off its first material; Vol3's walls baked +1 to +1.8 stops,
`Docs/PLAN_BLENDER_BAKE.md` "Vol3 through Blender"; `tests/test_light_bake_scene_blender.py`).

What it does, on the throwaway session: linked data made local, render visibility and modifier levels, the export's
freeze rules, wsLightmap made (C1); every render-visible mesh instance is a **placement** with its own tile (BC4: the
mesh keeps one layout; UVs 0..1 fill the tile's inner res - 2 texels, as Lightmass pads); tiles are powers of two packed
along a Z-order curve; one Cycles DIFFUSE bake (direct + indirect, colour off) of all placements joined; a second
16-sample bake finds texels buried in other geometry (they see back faces) and treats them as holes, as Lightmass does;
then per atlas: fill from covered neighbours (4 texels, then the tile mean), OpenImageDenoise per chart (L2: each 8-connected chart
of covered texels in its own crop, its surroundings its own extension, one `inputScale` for the whole bake; the job's
`denoiser` `RTLightmap` uses OIDN's lightmap filter, which Blender's OIDN lacks: `webship_export/oidn_worker.py` then runs
an Unreal Engine's in a child process), fill again, seam stitch, scores, EXR. Placements under `tiny_m` are baked into scratch atlases (never
written), a NORMAL bake gives their texels' world normals, and `fit_tiny` keeps E(n) = rgb (1 + d . n) in bake.json
(`tiny`: rgb, dir in Blender's world frame). Receivers: meshes with a diffuse material that the camera sees; metals bake as white diffuse; glass,
emission-only and camera-invisible objects are not lightmapped but still light the scene.

**The sun as a mask (X1).** With `sun_mask` on, after the main and the tilted bakes, one more Cycles DIFFUSE bake of the
strongest Sun lamp ALONE (world off, the other lamps hidden, direct light only) with every receiver's BSDF normal turned
toward the sun (`_sun_group`), into images `sun_mask_scale` x each real atlas (same UVs): per texel strength x colour /
pi x V, V the visible fraction of the sun's disc (leaf cut-outs through their alpha, soft penumbrae from the lamp's
angle). V's direct share, E x V x max(0, n . s) at the texel's normal (and at each tilted normal), is subtracted from the
main bake and the three tilted ones before they are cleaned, so the colour atlas and its MonoSH direction hold the sky,
the bounces (the sun's included) and the other lamps; the tiny props and plants (scratch atlases) keep their sun. V is
written as `lightmaps/WSLM_<n>_sun.png` (8-bit linear grey, the gutters filled like the colour), bake.json `sun` (the lamp,
`to_sun`, `bake_irradiance` = strength x colour / pi, `mask_scale`, the sun's share of the light, `clipped_share`: texels
the subtraction drove under zero) and per atlas `sun_file`. The web export carries the mask per atlas
(`cycles_lightmaps.mjs`, `--sun-scale k` resamples it) and the viewer adds the sun live x V (`Docs/THREE_VIEWER.md`).

**Texel density (L3, `webship_export/texel_density.py`, `Docs/PLAN_BLENDER_BAKE.md` "L3 texel density").** With
`density` `importance` the band rule's tiles are the BUDGET, not the answer: the same atlases (count and size; their free
corner is spent too) are shared out where the visitor sees and where the light changes.
- *Seen*: the scene's cameras (frustum weight 1, around them 0.35: a visitor turns) and a walk grid at the cameras'
  median height over their footprint + 4 m (weight 0.5, every direction); demand D = screen pixels per metre of surface
  = w sqrt(cos) / (distance x 0.0012 rad).  No occlusion test (a cupboard's inside counts as seen through its door).
- *Light changes*: a point pre-bake (1024 samples, Cycles DIFFUSE into tiny invisible triangles) at clusters of 4 points
  on each placement's surface (a point twice: the noise; two neighbours of the same orientation 5 cm - 1 m away);
  C = |grad log2 L| in stops per metre, noise taken out, points inside geometry dropped.
- *Error* of a placement at tile side r: sum over its candidate points (area-weighted, drawn by area x D^2 on big
  surfaces) of a (C + 0.1) D g(t D), t = metres per texel there, g(x) = x^2 / (1 + x): the screen pixels an edge is
  blurred over, x its contrast.
- *Repack*: a placement that is its object's only one, at least 4 m across, with 2-64 UV charts, may scale its charts
  apart (density per chart ~ (sum a (C + c0) D^2 / area)^(1/3), none under 1/32 of the densest, shelf-packed, no
  rotation) when that cuts its predicted error by a quarter; bake.json `uv_repack` gives per chart its original box and
  uv' = s uv + o (glTF convention), and the web export applies the same map to the node's lightmap UVs
  (`Tools/three/lightmap_repack.mjs`; a node whose charts cannot all be paired gets no Cycles lightmap and is listed).
- *Allocation*: per placement between its floor (its layout's `res_min`, never more than 2 halvings under the band rule)
  and its ceiling (8 x the band rule, the atlas side); greedy and Lagrangian, each packed into the band rule's atlases,
  the lowest predicted error wins with the band rule itself as a candidate.  bake.json `density`: budget, method, the
  texels per class before / after, the 10 biggest movers with their D and C, the repacked placements, the pre-bake's
  points and timings; per placement `density` (band_res, D, C, candidates, clusters).

Out: `lightmaps/WSLM_<n>.exr` (linear half RGB, Blender's irradiance units), `WSLM_<n>_mask.png`,
`WSLM_<n>_preview.png`, `bake.json`: per placement `key`, `object`, `instancer`, `persistent_id`, `prim` /
`instancer_prim` (the export's naming; under a collection instance the instancer path is exact, the rest predicted),
`mesh`, `mesh_prim`, `matrix_world`, `res`, `atlas`, `tile` (texels, y from the EXR's top row), `scale_bias` (the
viewer's coordinateScaleBias: glTF convention, v down) and `scale_bias_blender`, and the lightmap audit's `black_share` /
`noise` on covered texels (float, and `hq_*` after C3's HQ encode simulated), `uv_sig` / `bbox` (its evaluated mesh's
lightmap UV signature, area + area-weighted centroid, and local box: what the web export compares with the channel and
the box Unreal exported); per mesh `uv_hash` (Blender's loop order: the cache check) and `uv_sig`; `atlases`, `times` per phase, `device`, `texels`, `quality` (medians over placements), `skipped`,
`warnings`. `light_bake.validate_bake` checks it.

## Vegetation irradiance volume (Docs/PLAN_BLENDER_BAKE.md X2)

`webship_export/veg_volume.py` (bpy) + `veg_place.py` (the pure rules). Plants are lit in the viewer by a grid of irradiance
probes Cycles bakes over the site (`Docs/THREE_VIEWER.md`, "Vegetation volume"), not by one colour per plant (the light
bake's `vegetation` "constant") nor, for the trees no lightmap layout can hold, the viewer's unlit fill.

- **Where**: every render-visible mesh with the vegetation role (the export's rule). Two cascades in the glTF frame: a fine
  one (`fine_cell_m` 0.5) over the play zone (the job's `fine_box`: the web export passes intake `zones.play` shrunk by
  its margin; else the scene cameras' footprint + `fine_pad_m`) up to `fine_height_m` (6) above the plants' foot, a coarse
  one (`cell_m` 1) over every plant; both padded (`pad_m` 1, `top_pad_m` 0.5); cells x 1.25 while over `max_probes`.
- **What a probe holds**: one mesh of tiny triangles, 14 per probe (6 axes, 8 diagonals), invisible to every ray, baked by
  Cycles (DIFFUSE, direct + indirect, colour off: the light bake's units; the scene's own lights, world and light paths;
  the plants included, so a probe in a crown sees the crown) into a colour attribute per face corner; a second small bake
  (a triangle per probe facing the sun, the world black, the other lights hidden, direct only) gives the sun's visibility
  V. The fit takes the sun's direct share out and keeps the rest as a colour and a luminance L1 direction (`fit_probe`);
  the viewer adds the sun back exactly in direction. A probe inside solid geometry (a ray up meets a surface facing up:
  under the ground, in a hedge or the podium; or nothing below it) is filled from its valid neighbours.
- **Out**: `vegetation.json` (cascades, `scale`, `sun` {`to_sun`, `rgb`}, `materials` {stem: `translucency`,
  `ao_mean`}, `vertex`, `stats`, `bake`) + `vegetation/volume.bin`: RGBA8, width = x, height = z, depth = two slabs
  of y per cascade (slab 0 = sqrt(rgb / scale), V; slab 1 = d / 2 + 1 / 2).
- **Translucency**: per vegetation material, the weight of its Translucent BSDF(s) under the output (Mix factors and simple
  maths through group inputs; a texture reads as 1), x the Value of a Hue/Saturation/Value node on its colour.
- **Per-vertex sky occlusion** (job `glb`: the web export's own scene.glb): every primitive whose material is a plant's is
  rebuilt in a scratch scene (one mesh per distinct geometry, a material variant's copy shares it), its leaf cut-outs as
  transparency (opaque at the bake point itself: a card's vertices sit in its cut-away corners), under a white world;
  DIFFUSE direct per vertex on each face side, two passes of the 1-ring mean, 16 levels: `vertex_ao.bin` (front, back per
  vertex, in the glTF's own vertex order) + `vertex_ao.json` in `work_dir`. `Tools/three/veg_vertex.mjs` writes it into
  scene.glb as `_WS_VEGAO`.

```
blender -b -Y <file.blend> --python Tools/blender/vegvolume_blend.py -- <job.json>
```

Job keys (`veg_volume.DEFAULT_JOB`): `out_dir` (the web export folder), `scene`, `place` (`veg_place.PLACE_DEFAULTS`),
`fine_box`, `fine_pad_m`, `samples` (128 a corner), `sun_samples` (32), `gain` (the intake's per_watt), `device`, `glb`,
`work_dir`, `ao_samples` (64). Last line `WEBSHIP_BLENDER_VEGVOLUME PASS|FAIL`. The web export runs it as step `vegvolume`
(Tools/three/veg_volume.py plan / stamp).

## Output folder

`<scene>.usdc`, `textures/`, `audio/` (speaker sounds), `webship_blender.json`, `export_report.json`, `export_report.md`,
`wsLightmap_cache.json` + `.bin` (the lightmap UV layouts, for the light bake's `uv_cache`), `look_lut.png` (the look, below).

## Look (how Blender displays the scene, Docs/PLAN_BLENDER_BAKE.md L1)

The export writes the sidecar's `look` row (`webship_export/look.py`, validated by `sidecar.validate_look`; optional,
schema stays 1): `view_transform`, `look`, `exposure`, `gamma`, `display_device`, `use_curve_mapping` + `curve` (black /
white level and the 4 curves' points), `white_balance` (`{temperature, tint}` when on, else null), `film_transparent`,
`compositor` (`used`: the render runs it, `render.use_compositing` and a tree that is on; Blender 5.x
`scene.compositing_node_group`, 4.x `scene.node_tree` + `use_nodes`; `glare`: each Glare node's type, quality, threshold,
strength, size, ...; `not_reproduced`: every other node kind) and `lut`.

`look_lut.png` is Blender's own display chain baked on a 65^3 lattice: each node is a scene-linear colour through a log2
shaper (`t = (log2 x + 15) / 24`, x from 2^-15 to 2^9, 1.0 on a node), the lattice image is written by
`Image.save_render` through the scene's view settings (dither off, 16-bit) and rounded to 8 bits; strip `N^2 x N`, pixel
(x = r + N b, y = g). Exposure is left out (the viewer multiplies by 2^exposure) unless curves are on (Blender applies
them before its exposure: `lut.includes_exposure`). Measured against Blender's transform on 4200 colours (8-bit levels,
mean / p99 / max): Standard 0.13 / 0.48 / 0.49, AgX 0.19 / 1.1 / 5.3, Filmic 0.20 / 1.1 / 6.7 (maxima at the gamut edge).
A failed bake leaves `lut` null (a warning; the viewer keeps ACES). An older export gets both without exporting again:

```
blender -b -Y <file.blend> --python Tools/blender/look_blend.py -- --out <export dir> [--scene name]
```

(`WEBSHIP_BLENDER_LOOK PASS|FAIL`; the row goes into the sidecar there.) The web export's `look` step
(`Tools/three/look_export.py`) turns it into `three/look.json` + `look_lut.png`: Docs/THREE_VIEWER.md, "Blender look".

## Reflection probes (Docs/PLAN_BLENDER_BAKE.md L5)

`webship_export/probes.py` (bpy) + `probe_place.py` (the pure rules). **Where**: the scene's light probe objects of type
SPHERE (position; influence BOX or ELIPSOID x `influence_distance` through the object's matrix; `use_custom_parallax`
with its own shape and distance, else the influence), as axis-aligned boxes. Without any, the **auto-placer**: one BVH of
the render-visible meshes (no `vegetation` / `people` / `hide` role, nothing the camera does not see, nothing under 0.3 m;
objects over 200 m across, a ground to the horizon, do not stretch the grid), a grid of cells (the site's longest side /
160, 0.25-1 m), per column every upward-facing surface a ray down meets, walkable where 1.9 m is free above it (a face
facing UP above it means the column is inside a closed solid: not walkable), neighbours joined when their floors are within
0.35 m and nothing stands between their centres at 2.2 m (walls, door heads). Regions under 4 m², narrower than 1.2 m,
roofs (open regions over another floor) and regions a visitor cannot reach (no neighbour floor within 1.5 m of the main
floor's region chain: a hedge top) are dropped. Per room, tiles of at most 8 m (24 m over open ground; both grow x 1.25
until at most 32 probes), a probe per tile at 1.5 m over the floor; influence = the tile, parallax = the room's box,
floor to ceiling (open: 10 m). Job keys `place` = `probe_place.PLACE_DEFAULTS`. The export writes the rows into the
sidecar's `probes` (Blender frame; `sidecar.validate_sidecar` checks them).

**What they see** (`render_panoramas`): per probe a Cycles equirectangular panorama from its point (camera at Euler
90 / 0 / -90 deg: three.js' equirect layout in the glTF frame), the scene's own lights, world, light paths and clamps
(indirect 10 when the scene sets none), OpenImageDenoise, x `gain` (the intake's per_watt), written as Radiance RGBE
`.hdr`: 1024 x 512 (~1.4 MB) and a box-filtered 512 x 256 (~0.35 MB) for the Quest. RGBE because the viewer already
decodes it for the sky (HDRLoader: CPU to half float, Quest-safe, no float textures, no transcoder) and it keeps the
lamps' full range; pre-filtering is the viewer's PMREM, as for a live capture.

```
blender -b -Y <file.blend> --python Tools/blender/probes_blend.py -- <job.json>
```

Job keys (`probes.DEFAULT_JOB`): `out_dir` (the web export folder), `scene`, `place`, `bake` (false: placement only),
`size`, `size_quest`, `samples` (256), `clamp_indirect`, `gain`, `device`, `max_probes`. Writes `probes_blender.json`
(glTF frame: `probes[]` with `position`, `min` / `max` = the influence, `parallax`, `baked` {`hdr`, `hdr_quest`, sizes,
MB, mean luminance}; `placement` stats; `bake` device / seconds; `scenarios` {} reserved for one set per lighting
scenario) + `probes_blender/`. Last line `WEBSHIP_BLENDER_PROBES PASS|FAIL`. The web export runs it as step
`blenderprobes` (Tools/three/blender_probes.py; Docs/THREE_VIEWER.md).

## A WebShip web export back into Blender (`from_webship.py`)

To judge an Unreal scene's two lighting routes against Cycles (`Docs/PLAN_BLENDER_BAKE.md`, "Vol3 through Blender"), its
web export is turned into a .blend that Cycles renders and that this add-on can export again:

```
blender -b -Y --factory-startup --python Tools/blender/from_webship.py -- --export <project>/WebShip/three
        --out <file.blend> [--glb <scene.glb>] [--lights <lights.json>] [--per-watt 1]
        [--viewer-exposure X | --exposure <stops>] [--view-transform "ACES 1.3"] [--samples 512]
        [--weld 1e-4] [--lightmap-uv regen | unreal] [--variants <variants.json>]
```

The Unreal scene's **variants.json** (`--variants`, else the export's own copy, else `<export>/../variants.json`, where
WebShip keeps it) becomes the scene's Variants section: groups, options, default, grabbable patterns, with each Unreal
material matched by name to the Blender material the glTF made (exact, else the exporter's `<name>_SM_<mesh>`, else
`<name>_<suffix>`). An option whose material the glTF does not carry (no mesh wore it in Unreal) is listed in the report's
`variants.missing_options` and left out: never invented.

Every mesh is **welded** first (`--weld`, metres, 0 = off): glTF splits a mesh at every UV seam and hard edge (Vol3's
room walls: 49,784 vertices at 21,845 places, 7,770 loose pieces, so 10,104 lightmap islands); the corners keep their
UVs and their imported normals (put back as custom normals: the hard edges stay hard). `--lightmap-uv unreal` makes the
glTF's second UV channel (TEXCOORD_1 = Unreal's own lightmap UVs, imported as `UVMap.001`) the mesh's `wsLightmap`,
which the add-on keeps when it is clean (lightmap_uv mode auto); `regen` (default) lets the add-on lay them out.

scene.glb through Blender's glTF importer (WebShip's baked materials); sky shells (WebShip's dome, an unlit sphere
holding everything) and the actor empties removed; constant-alpha BLEND materials become Cycles glass (thin: Mix(Fresnel
1.5, Transparent, Glossy) when a user mesh is an open sheet after welding, else Principled transmission); emissive
materials stay (they light the room in Cycles, not in Lightmass); lights.json converted by the inverse of
`usd_intake`'s LIGHT TABLE (sun W/m2 = lux / k, point and spot W = 4 pi cd / k, rect W = pi cd / k; the rect's height
along the light's `up`), invisible to the camera; the sky image as the world, strength intensity / k, turned
rotation_deg - 90; a camera per tour stop plus `start` (the viewer's start view); ACES 1.3 at log2(X k / 0.6) stops, X
the viewer's exposure (three.js ACESFilmic within 0.64 8-bit levels mean). Textures are unpacked next to the .blend; a
report `<stem>_from_webship.json` lists what was removed, the glass, the emitters' flux beside the lamps', the lights and
what is lost (the attenuation radius' fade, barn doors, IES, Unreal's glass opacity, "lower hemisphere is black").

## Tests

```
python Tools/blender/tests/test_sidecar.py                                              # no Blender needed
python Tools/blender/tests/test_lightmap_uv.py                                          # no Blender needed
python Tools/blender/tests/test_light_bake.py                                           # no Blender needed
python Tools/blender/tests/test_texel_density.py                                        # L3 allocation, packer, repack, no Blender
blender -b -Y --factory-startup --python Tools/blender/tests/test_texel_density_blender.py --python-exit-code 1   # L3 end to end
python Tools/blender/tests/test_look.py                                                 # look shaper, strip, PNG, no Blender
python Tools/three/tests/test_cyclesmaps.py                                             # C3 matching + plan, no Blender
blender -b -Y --factory-startup --python Tools/blender/tests/test_export.py             # builds a scene in code
blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake.py      # the material bake
blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake_shared_image_blender.py --python-exit-code 1   # the bake never writes into a source texture
blender -b -Y --factory-startup --python Tools/blender/tests/test_light_bake_blender.py # the light bake (runner)
blender -b -Y --factory-startup --python Tools/blender/tests/test_sun_mask_blender.py --python-exit-code 1   # X1: units, mask, the sun taken out
blender -b -Y --factory-startup --python Tools/blender/tests/test_light_bake_scene_blender.py --python-exit-code 1   # the scene's render settings; each face's own material
blender -b -Y --factory-startup --python Tools/blender/tests/test_look_blender.py       # the look LUT (Standard, AgX, Filmic)
python Tools/blender/tests/test_probe_place.py                                         # probe placement rules, no Blender
python Tools/three/tests/test_blender_probes.py                                         # blenderprobes plan / stamp, no Blender
blender -b -Y --factory-startup --python Tools/blender/tests/test_probes_blender.py     # rooms, authored probe, panorama layout
python Tools/blender/tests/test_from_webship.py                                         # web export -> Blender rules, no Blender
python Tools/blender/tests/test_variants_spec.py                                        # the Variants block, swatch size, no Blender
blender -b -Y --factory-startup --python Tools/blender/tests/test_variants_blender.py --python-exit-code 1   # Variants panel, save / reload, export + headless export
blender -b -Y --factory-startup --python Tools/blender/tests/test_from_webship_blender.py --python-exit-code 1   # end to end
python Tools/blender/tests/test_veg_place.py                                            # vegetation volume rules, no Blender
python Tools/three/tests/test_veg_volume.py                                             # vegvolume plan / stamp, no Blender
blender -b -Y --factory-startup --python Tools/blender/tests/test_veg_volume_blender.py  # the volume, sun visibility, vertex occlusion
blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake_veg.py  # atlas UVs, ribbons, mixed slots, view / UV attributes
blender -b -Y --factory-startup --python Tools/blender/tests/test_smart_uv_mask_blender.py  # a mixed mesh's other slots keep their UVs
```

## Prim paths

Blender writes an object as an Xform at `/root/<parent names>/<object name>` and its mesh / light / camera as
a child named after the DATA block (`/root/sun/sun`, `/root/Chair/Mesh_002`). Every character outside
`[A-Za-z0-9_]` becomes `_` (`Cube.001` is `Cube_001`). Collection instances are an Xform with instanceable
children. The sidecar keys are those Xform paths; `mesh_prim` / `prim` give the data prim.
