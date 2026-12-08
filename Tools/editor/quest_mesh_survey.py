"""Read-only: static meshes used by the map, with triangles, LOD count and Nanite state (Quest renders the Nanite
fallback mesh). Prints the heaviest by triangles x instances.

UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/quest_mesh_survey.py" -unattended -nullrhi
"""

import json

import unreal

from webship import vr

MAP = "/Game/ArchVizInteriorVol3/Maps/Interior"

world = vr.load_map(MAP)
meshes: dict[str, dict] = {}
for _actor, comp in vr._mesh_components(world):
    mesh = comp.static_mesh
    path = mesh.get_path_name()
    m = meshes.get(path)
    if m is None:
        nanite = mesh.get_editor_property("nanite_settings")
        m = meshes[path] = {
            "mesh": mesh.get_name(),
            "instances": 0,
            "lods": mesh.get_num_lods(),
            "tris_lod0": mesh.get_num_triangles(0),
            "nanite": bool(nanite.get_editor_property("enabled")),
            "fallback_pct": round(nanite.get_editor_property("fallback_percent_triangles") * 100, 1)
                if hasattr(nanite, "fallback_percent_triangles") else None,
        }
    m["instances"] += 1

rows = sorted(meshes.values(), key=lambda m: m["tris_lod0"] * m["instances"], reverse=True)
total = sum(m["tris_lod0"] * m["instances"] for m in rows)
unreal.log(f"WEBSHIP_MESH total {len(rows)} meshes, {total} LOD0 triangles placed, "
           f"{sum(1 for m in rows if m['nanite'])} Nanite, {sum(1 for m in rows if m['lods'] > 1)} with LODs")
for m in rows[:25]:
    unreal.log("WEBSHIP_MESH " + json.dumps(m))
