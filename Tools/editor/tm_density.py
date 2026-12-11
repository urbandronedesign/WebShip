"""Headless Twinmotion intake step: lightmap density equalisation (tm-step.ps1 -Step density). Not part of "all": run it
after audit (which sends the small, detailed and foliage meshes to the volumetric lightmap, so they are not sized here)
and before bake. Log lines tagged WEBSHIP_DENSITY.

1. lightmap_density.run on the EDIT map (intake "map", like audit: resolution overrides are component properties, and
   the ship step re-makes <map>_Ship from the edit map, so they travel with it): measure every lightmapped component as
   the Lightmap Density view colours it, solve, apply, re-measure, at most 6 passes (webship/lightmap_density.py)
2. WEBSHIP_DENSITY_REGEN=1: the components flagged for uneven texel density get new lightmap UVs (xatlas / PatchBuilder,
   measured before writing) and the loop runs again; off by default, because it rewrites mesh assets
3. save the map, and check the .umap on disk is newer than the start (check the effect, not the call)
4. the PASS line only when the report is written and the map saved; any exception is a FAIL with its traceback.
"""

import os
import time
import traceback

import unreal

from webship import intake, lightmap_density, vr

TAG = lightmap_density.TAG
try:
    t0 = time.time()
    map_path = intake.load_intake()["map"]
    world = vr.load_map(map_path)
    regen = os.environ.get("WEBSHIP_DENSITY_REGEN", "") in ("1", "true", "yes")
    # no undo transaction headless: nobody can undo a commandlet, and the map is saved below
    result = lightmap_density.run(world, apply=True, regen=regen, transaction=None)
    umap = os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir()),
                        *(map_path[len("/Game/"):] + ".umap").split("/"))
    if result["changed"] or result["repacked"] or result["regen"]:
        if not unreal.EditorLoadingAndSavingUtils.save_map(world, map_path):
            raise RuntimeError(f"save_map({map_path}) returned False")
        if not os.path.isfile(umap) or os.path.getmtime(umap) < t0:
            raise RuntimeError(f"{umap} was not written by the save")
    if not os.path.isfile(result["report"]):
        raise RuntimeError(f"no report at {result['report']}")
    unreal.log(f"{TAG} PASS {result['outcome']} ({result['seconds']:.0f} s). Report: {result['report']}")
except Exception:
    unreal.log_error(f"{TAG} FAIL " + traceback.format_exc().replace("\n", " | "))
