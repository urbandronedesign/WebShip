"""Lights for a three.js build: <Project>/WebShip/three/lights.json (glTF frame: metres, (X, Z, Y)_ue / 100).

Only what the lightmaps don't hold matters to the viewer: Static lights are fully baked (direct + bounce);
Stationary lights have their bounce baked but their DIRECT light computed at runtime in UE; Movable lights are not
baked at all. Every light is listed with its mobility so the viewer can add the unbaked direct light.

Per light: type (spot | point | rect | directional | sky), mobility, position, direction (forward, glTF frame),
color (linear 0-1), intensity + units as set in UE (converted in the viewer), range
(attenuation radius, m), inner/outer cone (degrees, spot), source radius / width / height (m), cast_shadows,
ies (texture name if any), use_temperature/temperature. Read-only.
"""

from __future__ import annotations

import json
import math
import os

import unreal

from webship import intake as _intake
from webship.collision_export import to_gltf


def _vec(v):
    return list(to_gltf(v.x, v.y, v.z))


def _dir(v):
    d = to_gltf(v.x * 100, v.y * 100, v.z * 100)
    n = math.sqrt(sum(c * c for c in d)) or 1.0
    return [c / n for c in d]


def _enum_name(v) -> str:
    """'STATIC' from an unreal enum value (str() gives '<ComponentMobility.STATIC: 0>')."""
    n = getattr(v, "name", None)
    if isinstance(n, str):
        return n
    return str(v).split(".")[-1].split(":")[0].strip("<> ")


def export(world, out_dir: str | None = None) -> dict:
    out_dir = out_dir or os.path.join(_intake._project_dir(), "WebShip", "three")
    os.makedirs(out_dir, exist_ok=True)
    lights = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.LightComponentBase):
            if not comp.is_visible():
                continue
            mob = _enum_name(comp.get_editor_property("mobility")).lower()     # static | stationary | movable
            e = {"name": actor.get_actor_label(), "mobility": mob}
            if isinstance(comp, unreal.SkyLightComponent):
                e["type"] = "sky"
                e["intensity"] = comp.get_editor_property("intensity")
                lights.append(e)
                continue
            c = comp.get_editor_property("light_color")
            e["color"] = [round((c.r / 255.0) ** 2.2, 4), round((c.g / 255.0) ** 2.2, 4), round((c.b / 255.0) ** 2.2, 4)]
            e["intensity"] = comp.get_editor_property("intensity")
            e["cast_shadows"] = bool(comp.get_editor_property("cast_shadows"))
            try:
                e["use_temperature"] = bool(comp.get_editor_property("use_temperature"))
                e["temperature"] = comp.get_editor_property("temperature")
            except Exception:
                pass
            e["position"] = _vec(comp.get_world_location())
            e["direction"] = _dir(comp.get_forward_vector())
            if isinstance(comp, unreal.DirectionalLightComponent):
                e["type"] = "directional"
            elif isinstance(comp, unreal.RectLightComponent):
                e["type"] = "rect"
                e["width"] = comp.get_editor_property("source_width") / 100.0
                e["height"] = comp.get_editor_property("source_height") / 100.0
                e["range"] = comp.get_editor_property("attenuation_radius") / 100.0
                e["units"] = _enum_name(comp.get_editor_property("intensity_units"))
            elif isinstance(comp, unreal.PointLightComponent):      # SpotLightComponent derives from it
                e["type"] = "spot" if isinstance(comp, unreal.SpotLightComponent) else "point"
                e["range"] = comp.get_editor_property("attenuation_radius") / 100.0
                e["source_radius"] = comp.get_editor_property("source_radius") / 100.0
                e["units"] = _enum_name(comp.get_editor_property("intensity_units"))
                if e["type"] == "spot":
                    e["inner_cone"] = comp.get_editor_property("inner_cone_angle")
                    e["outer_cone"] = comp.get_editor_property("outer_cone_angle")
                ies = comp.get_editor_property("ies_texture")
                e["ies"] = ies.get_name() if ies else None
                try:
                    e["use_ies_brightness"] = bool(comp.get_editor_property("use_ies_brightness"))
                except Exception:
                    pass
            else:
                e["type"] = comp.get_class().get_name()
            lights.append(e)
    data = {"frame": "glTF, metres, Y up; (x, y, z) = (X, Z, Y)_ue / 100", "map": world.get_path_name().split(".")[0],
            "lights": lights}
    path = os.path.join(out_dir, "lights.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    summary = {}
    for l in lights:
        k = f"{l['type']}/{l['mobility']}"
        summary[k] = summary.get(k, 0) + 1
    return {"path": path, "count": len(lights), "by_type": summary}
