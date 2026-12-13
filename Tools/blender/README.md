# WebShip Export for Blender

Turns the open Blender scene into a USD file plus a sidecar (`webship_blender.json`) that WebShip's
Unreal intake reads. Plan and contract: `Docs/PLAN_BLENDER.md`. Blender 4.2 and newer (tested on 5.1, 5.2, 5.3).

What it does, in memory (it never saves your `.blend`, and puts back what it touched):

- stops with a clear error if a linked library file is missing;
- freezes rigs: every mesh deformed by an armature, hook, lattice or shape keys becomes a static mesh at the
  current frame; armatures and lattices are left out; curves and text with a surface become meshes;
- gives every mesh without a UV map one (smart UV project); linked meshes that cannot be edited are
  instanced from a local copy;
- exports USD (instancing kept, render evaluation, lights, cameras, textures) and checks every USD argument
  against the running Blender's operator; arguments it does not have are listed in the report;
- writes `webship_blender.json` (roles, lights, materials, cameras, speakers), `export_report.json` / `.md`.

Materials are not baked yet: every material is listed as `principled` or `other`.

## Install in Blender

1. Zip the `webship_export` folder (the zip must contain `blender_manifest.toml` at its top level), or use
   `blender --command extension build --source-dir Tools/blender/webship_export`.
2. Blender: Edit > Preferences > Get Extensions > the arrow menu > Install from Disk, pick the zip.
3. 3D View sidebar (N) > WebShip tab: choose an output folder, press Export for WebShip.

## Run headless

```
blender -b -Y <file.blend> --python Tools/blender/export_blend.py -- --out <dir> [--scene <name>]
```

`-Y` keeps auto-run scripts off: a downloaded `.blend` can carry Python. The last line printed is
`WEBSHIP_BLENDER_EXPORT PASS|FAIL <summary>`; the exit code is 0 or 1.

## Output folder

`<scene>.usdc`, `textures/`, `audio/` (speaker sounds), `webship_blender.json`, `export_report.json`, `export_report.md`.

## Tests

```
python Tools/blender/tests/test_sidecar.py                                              # no Blender needed
blender -b -Y --factory-startup --python Tools/blender/tests/test_export.py             # builds a scene in code
```

## Prim paths

Blender writes an object as an Xform at `/root/<parent names>/<object name>` and its mesh / light / camera as
a child named after the DATA block (`/root/sun/sun`, `/root/Chair/Mesh_002`). Every character outside
`[A-Za-z0-9_]` becomes `_` (`Cube.001` is `Cube_001`). Collection instances are an Xform with instanceable
children. The sidecar keys are those Xform paths; `mesh_prim` / `prim` give the data prim.
