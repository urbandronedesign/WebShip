# WebShip Export for Blender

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
- writes `webship_blender.json` (roles, lights, materials, cameras, speakers), `export_report.json` / `.md`.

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
  atlas meshes lose their colour attributes (baked in).

## Install in Blender

1. Zip the `webship_export` folder (the zip must contain `blender_manifest.toml` at its top level), or use
   `blender --command extension build --source-dir Tools/blender/webship_export`.
2. Blender: Edit > Preferences > Get Extensions > the arrow menu > Install from Disk, pick the zip.
3. 3D View sidebar (N) > WebShip tab: choose an output folder, press Export for WebShip. **Make lightmap UVs** (with
   the **Lightmaps** density profile) puts wsLightmap on the open file to inspect or edit; the export keeps a wsLightmap
   that still bakes cleanly and makes the others again.

## Run headless

```
blender -b -Y <file.blend> --python Tools/blender/export_blend.py -- --out <dir> [--scene <name>]
        [--no-bake] [--bake-cache <dir>] [--bake-device AUTO|GPU|CPU] [--bake-variants N]
        [--no-lightmap-uvs] [--lightmap-mode auto|refresh] [--lightmap-settings <profile name or .json>]
```

`-Y` keeps auto-run scripts off: a downloaded `.blend` can carry Python. The last line printed is
`WEBSHIP_BLENDER_EXPORT PASS|FAIL <summary>`; the exit code is 0 or 1.

## Output folder

`<scene>.usdc`, `textures/`, `audio/` (speaker sounds), `webship_blender.json`, `export_report.json`, `export_report.md`.

## Tests

```
python Tools/blender/tests/test_sidecar.py                                              # no Blender needed
python Tools/blender/tests/test_lightmap_uv.py                                          # no Blender needed
blender -b -Y --factory-startup --python Tools/blender/tests/test_export.py             # builds a scene in code
blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake.py      # the material bake
```

## Prim paths

Blender writes an object as an Xform at `/root/<parent names>/<object name>` and its mesh / light / camera as
a child named after the DATA block (`/root/sun/sun`, `/root/Chair/Mesh_002`). Every character outside
`[A-Za-z0-9_]` becomes `_` (`Cube.001` is `Cube_001`). Collection instances are an Xform with instanceable
children. The sidecar keys are those Xform paths; `mesh_prim` / `prim` give the data prim.
