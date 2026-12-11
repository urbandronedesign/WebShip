"""Headless proof of a GPU Lightmass bake: the map and its lightmaps loaded from DISK in a fresh process. Tag
WEBSHIP_GPU_VERIFY (tm-step.ps1, after Tools/editor/tm_bake_gpu.py wrote its SAVED line).

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="<this file>" -unattended -AllowCommandletRendering
    environment: WEBSHIP_GPU_MAP /Game/Maps/X (default: intake.json ship_map, else map)

Why a second process: the bake session cannot reload its own map safely (load_level from Python leaked the old world
and the editor died on its leak check, SUITE_1 copy 2026-12-11), and a leaked package would be "reloaded" from memory,
proving nothing. The count needs a renderer (WebShipLightmapLibrary reads the lightmap texture resources, as the glTF
export does), so -AllowCommandletRendering, not -nullrhi. Passes when at least one static component has a built lightmap
and the share is not below what the bake session counted in memory (its STATS line, WEBSHIP_GPU_BAKE_LIT if given).
"""

import os
import traceback

import unreal

TAG = "WEBSHIP_GPU_VERIFY"

try:
    from webship import gltf_scene, intake, vr
    m = os.environ.get("WEBSHIP_GPU_MAP")
    if not m:
        d = intake.load_intake()
        m = d.get("ship_map") or d.get("map")
    world = vr.load_map(m)
    lit = total = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.get_editor_property("mobility") != unreal.ComponentMobility.STATIC or not c.static_mesh:
                continue
            total += 1
            if gltf_scene.coefficients(c, 0) is not None:
                lit += 1
    want = int(os.environ.get("WEBSHIP_GPU_BAKE_LIT") or 1)
    if lit == 0 or lit < want:
        unreal.log_error(f"{TAG} FAIL {m}: {lit}/{total} components have a lightmap loaded from disk "
                         f"(the bake session counted {want})")
    else:
        unreal.log(f"{TAG} PASS {m}: {lit}/{total} components have a lightmap loaded from disk")
except Exception:
    unreal.log_error(f"{TAG} FAIL " + traceback.format_exc().replace("\n", " | "))
