"""Headless or in the editor: lift actors whose static mesh name matches a pattern by a few millimetres, then save.
Fixes z-fighting where an object's underside lies exactly on another surface (Vol3 rugs on the floor: their bottom
faces at z = 0 like the floor gave a dotted black line along the rug edge on Quest, 2026-11-13). Moved static
objects need a re-bake. Tag WEBSHIP_LIFT.

    env WEBSHIP_MAP=/Game/...  WEBSHIP_LIFT_MESH=SM_Carpet*  WEBSHIP_LIFT_CM=0.5
"""
import fnmatch
import os
import traceback

import unreal

try:
    map_path = os.environ["WEBSHIP_MAP"]
    pattern = os.environ.get("WEBSHIP_LIFT_MESH", "SM_Carpet*")
    lift = float(os.environ.get("WEBSHIP_LIFT_CM", "0.5"))
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    moved = []
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
        mesh = a.static_mesh_component.static_mesh
        if mesh and fnmatch.fnmatch(mesh.get_name(), pattern):
            loc = a.get_actor_location()
            a.modify()
            a.set_actor_location(unreal.Vector(loc.x, loc.y, loc.z + lift), False, False)
            moved.append(f"{a.get_actor_label()} z {loc.z:.2f} -> {a.get_actor_location().z:.2f}")
    if not moved:
        raise RuntimeError(f"no actor with a mesh matching {pattern}")
    unreal.EditorLoadingAndSavingUtils.save_map(world, map_path)
    unreal.log(f"WEBSHIP_LIFT {moved}")
    unreal.log("WEBSHIP_LIFT PASS")
except Exception:
    unreal.log_error("WEBSHIP_LIFT FAIL " + traceback.format_exc().replace("\n", " | "))
