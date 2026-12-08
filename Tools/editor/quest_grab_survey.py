"""Read-only: list small static meshes in the map (grab candidates), grouped by mesh asset name.

UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/quest_grab_survey.py" -unattended -nullrhi
"""

import json

import unreal

from webship import vr

MAP = "/Game/ArchVizInteriorVol3/Maps/Interior"
MAX_EXTENT_CM = 30.0

world = vr.load_map(MAP)
meshes: dict[str, dict] = {}
for actor, comp in vr._mesh_components(world):
    ext = comp.static_mesh.get_bounds().box_extent * comp.get_world_scale()
    size = max(abs(ext.x), abs(ext.y), abs(ext.z)) * 2
    if size > MAX_EXTENT_CM * 2:
        continue
    name = comp.static_mesh.get_name()
    m = meshes.setdefault(name, {"mesh": name, "count": 0, "size_cm": round(size, 1),
                                 "collision": comp.static_mesh.get_editor_property("body_setup") is not None,
                                 "mobility": str(comp.mobility)})
    m["count"] += 1
for m in sorted(meshes.values(), key=lambda m: m["mesh"]):
    unreal.log("WEBSHIP_GRAB " + json.dumps(m))
unreal.log(f"WEBSHIP_GRAB done: {len(meshes)} meshes")
