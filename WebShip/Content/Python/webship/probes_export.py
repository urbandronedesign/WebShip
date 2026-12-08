"""Reflection probes for a three.js build: the map's reflection captures, written to <Project>/WebShip/three/probes.json
(glTF frame like scene.glb: metres, (X, Z, Y)_ue / 100). The viewer renders its own cube map at each probe position
(from the lightmapped scene) and box-projects it, so only placement and shape come from UE.

  box     BoxReflectionCapture: the box is the actor's transform (DrawBox extent 1 x actor scale = half size in cm,
          as the glTF exporter's "non-uniform parent scale" warnings show); rotation ignored (axis-aligned box)
  sphere  SphereReflectionCapture: influence_radius
  planar  PlanarReflection actors: position + normal, listed for information (the viewer may treat them separately)
Read-only. Works headless (-nullrhi is fine) or in the editor.
"""

from __future__ import annotations

import json
import os

import unreal

from webship import intake as _intake
from webship.collision_export import to_gltf


def _box(actor) -> dict:
    t = actor.get_actor_transform()
    p, s = t.translation, t.scale3d
    lo = to_gltf(p.x - abs(s.x), p.y - abs(s.y), p.z - abs(s.z))
    hi = to_gltf(p.x + abs(s.x), p.y + abs(s.y), p.z + abs(s.z))
    return {"min": [min(a, b) for a, b in zip(lo, hi)], "max": [max(a, b) for a, b in zip(lo, hi)]}


def export(world, out_dir: str | None = None) -> dict:
    out_dir = out_dir or os.path.join(_intake._project_dir(), "WebShip", "three")
    os.makedirs(out_dir, exist_ok=True)
    probes, planars = [], []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        cls = actor.get_class().get_name()
        p = actor.get_actor_location()
        if isinstance(actor, unreal.BoxReflectionCapture):
            probes.append({"name": actor.get_actor_label(), "type": "box", "position": list(to_gltf(p.x, p.y, p.z)),
                           **_box(actor)})
        elif isinstance(actor, unreal.SphereReflectionCapture):
            comp = actor.get_component_by_class(unreal.SphereReflectionCaptureComponent)
            r = comp.get_editor_property("influence_radius") if comp else 3000.0
            probes.append({"name": actor.get_actor_label(), "type": "sphere", "position": list(to_gltf(p.x, p.y, p.z)),
                           "radius": r / 100.0})
        elif cls == "PlanarReflection" or isinstance(actor, getattr(unreal, "PlanarReflection", ())):
            up = actor.get_actor_up_vector()
            planars.append({"name": actor.get_actor_label(), "position": list(to_gltf(p.x, p.y, p.z)),
                            "normal": list(to_gltf(up.x * 100, up.y * 100, up.z * 100))})
    data = {"frame": "glTF, metres, Y up; (x, y, z) = (X, Z, Y)_ue / 100", "map": world.get_path_name().split(".")[0],
            "probes": probes, "planar": planars}
    path = os.path.join(out_dir, "probes.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return {"path": path, "probes": len(probes), "box": sum(1 for p in probes if p["type"] == "box"),
            "sphere": sum(1 for p in probes if p["type"] == "sphere"), "planar": len(planars)}
