"""Guided tour for a three.js build: <Project>/WebShip/three/tour.json (glTF frame: metres, (X, Z, Y)_ue / 100).

Every CameraActor is a stop (Twinmotion cameras keep their names, so a tour made in Twinmotion arrives as authored);
a camera whose label starts with "_" is skipped (working views). The PlayerStart is stop 0, "Start", when the map has
one. Per stop: name, position (the EYE, glTF metres: the viewer puts the feet on the floor under it), direction (unit
forward vector, glTF frame), fov (horizontal degrees), order (index in the list). Stops are ordered by the label's
trailing number ("Camera 2" before "Camera 10"); labels without a number come after, by label. Read-only.

The conversion is collision_export.to_gltf, the one every exporter uses, so a stop lands where the collision mesh is.
"""

from __future__ import annotations

import json
import math
import os
import re

from webship import intake as _intake
from webship.collision_export import to_gltf

START_NAME = "Start"
SKIP_PREFIX = "_"
PLAYER_START_HALF_HEIGHT_CM = 92.0     # as collision_export._start / start.CAPSULE_HALF_HEIGHT_CM
EYE_CM = 165.0                         # the viewer's standing eye height (physics.js EYE)
DEFAULT_FOV = 90.0


def order_key(label: str) -> tuple:
    """Trailing number first (numeric: 2 < 10), then the rest by label; ties by label."""
    m = re.search(r"(\d+)\s*$", label)
    return (0 if m else 1, int(m.group(1)) if m else 0, label.lower())


def _unit(v) -> list:
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def stop_from_ue(name: str, loc_cm, forward, fov: float = DEFAULT_FOV) -> dict:
    """One stop from UE data: loc_cm = eye position (cm), forward = any-length forward vector (UE frame)."""
    pos = to_gltf(*loc_cm)
    d = _unit(to_gltf(*forward))
    return {"name": name, "position": [round(c, 4) for c in pos], "direction": [round(c, 5) for c in d],
            "fov": round(float(fov), 2)}


def build_stops(cams: list, start: dict | None = None) -> list:
    """cams: [{"label", "location" (cm), "forward", "fov"}]; start: {"location" (PlayerStart, cm), "yaw" (degrees)}.
    Returns the ordered stops, Start first, each with "order"."""
    stops = []
    if start:
        x, y, z = start["location"]
        yaw = math.radians(start.get("yaw", 0.0))
        stops.append(stop_from_ue(START_NAME, (x, y, z - PLAYER_START_HALF_HEIGHT_CM + EYE_CM),
                                  (math.cos(yaw), math.sin(yaw), 0.0)))
    for c in sorted((c for c in cams if not c["label"].startswith(SKIP_PREFIX)), key=lambda c: order_key(c["label"])):
        stops.append(stop_from_ue(c["label"], c["location"], c["forward"], c.get("fov", DEFAULT_FOV)))
    for i, s in enumerate(stops):
        s["order"] = i
    return stops


def _collect(world) -> tuple:
    import unreal
    cams = []
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor):
        comp = getattr(a, "camera_component", None) or a
        loc, fwd = comp.get_world_location(), comp.get_forward_vector()
        fov = DEFAULT_FOV
        try:                                    # CineCameraActor (Datasmith / Twinmotion): derived from the lens
            fov = comp.get_horizontal_field_of_view()
        except Exception:
            try:
                fov = comp.get_editor_property("field_of_view")
            except Exception:
                pass
        cams.append({"label": a.get_actor_label(), "location": (loc.x, loc.y, loc.z), "forward": (fwd.x, fwd.y, fwd.z),
                     "fov": fov})
    starts = list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart))
    start = None
    if starts:                                  # the same pick as collision_export._start
        starts.sort(key=lambda a: (a.get_actor_label() != "WS_PlayerStart", "VR" not in [str(t) for t in a.tags],
                                   a.get_actor_label()))
        p = starts[0].get_actor_location()
        start = {"location": (p.x, p.y, p.z), "yaw": starts[0].get_actor_rotation().yaw}
    return cams, start


def export(world, out_dir: str | None = None) -> dict:
    out_dir = out_dir or os.path.join(_intake._project_dir(), "WebShip", "three")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "tour.json")
    cams, start = _collect(world)
    stops = build_stops(cams, start)
    if not stops:                               # no file = no tour in the viewer (and no stale one)
        if os.path.isfile(path):
            os.remove(path)
        return {"path": path, "count": 0}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"stops": stops, "frame": "gltf-metres"}, f, indent=1)
    return {"path": path, "count": len(stops)}
