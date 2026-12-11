"""Guided tour for a three.js build: <Project>/WebShip/three/tour.json (glTF frame: metres, (X, Z, Y)_ue / 100).

Every CameraActor is a stop (Twinmotion cameras keep their names, so a tour made in Twinmotion arrives as authored);
a camera whose label starts with "_" is skipped (working views). The PlayerStart is stop 0, "Start", when the map has
one. Per stop: name, position (the EYE, glTF metres: the viewer puts the feet on the floor under it), direction (unit
forward vector, glTF frame), fov (horizontal degrees), order (index in the list). Stops are ordered by the label's
trailing number ("Camera 2" before "Camera 10"); labels without a number come after, by label. A camera that looks at
no scene (scene_verdict) is not a stop: it is listed under "skipped" (name, reason) in tour.json and in the log. Read-only.

The conversion is collision_export.to_gltf, the one every exporter uses, so a stop lands where the collision mesh is.
"""

from __future__ import annotations

import json
import math
import os
import re

from webship import intake as _intake
from webship import zones as _zones
from webship.collision_export import to_gltf

START_NAME = "Start"
SKIP_PREFIX = "_"
PLAYER_START_HALF_HEIGHT_CM = 92.0     # as collision_export._start / start.CAPSULE_HALF_HEIGHT_CM
EYE_CM = 165.0                         # the viewer's standing eye height (physics.js EYE)
DEFAULT_FOV = 90.0
# A camera is a stop only if the scene is there (Serre_GRP01, 2026-12-11: Twinmotion's Image1..Image5 sat 150-200 m
# from the site, at (-19..-32, 2..14, 67..89) m; their 30 m area held 0 of 944 objects. A visitor who pressed 2 was
# teleported into the void). Needs MIN_OBJECTS mesh origins within RADIUS_M of the camera (the site has hundreds in
# that disc; a lone prop or a sky sphere does not make a scene) and a mesh box directly under the eye, top at most
# FLOOR_M below it (something to stand on). A camera inside intake "zones".play with a floor under it also passes.
MIN_OBJECTS = 5
RADIUS_M = 30.0
FLOOR_M = 6.0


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


def scene_verdict(loc_cm, boxes, play: dict | None = None, min_objects: int = MIN_OBJECTS, radius_m: float = RADIUS_M,
                  floor_m: float = FLOOR_M) -> str | None:
    """None when a camera at loc_cm has a scene to look at; else the reason it is skipped. boxes: (origin, extent)
    of the placed mesh actors (zones._scene_boxes, cm). The floor test is the zones helper distance_cm with the
    camera as a zero-size box: 0 means the mesh's footprint covers the eye."""
    x, y, z = loc_cm
    radius = radius_m * 100.0
    near = 0
    floor = False
    for o, e in boxes:
        if math.hypot(o.x - x, o.y - y) <= radius:
            near += 1
        if not floor and o.z + e.z <= z and z - (o.z + e.z) <= floor_m * 100.0:
            floor = _zones.distance_cm(o, e, {"play": {"min": [x, y], "max": [x, y]}}) <= 0
    in_play = bool(play) and all(lo <= v <= hi for v, lo, hi in zip((x, y), play["min"], play["max"]))
    if near < min_objects and not in_play:
        return f"no scene within {radius_m:g} m"
    if not floor:
        return f"no floor within {floor_m:g} m below"
    return None


def build_stops(cams: list, start: dict | None = None, boxes: list = (), play: dict | None = None) -> tuple:
    """cams: [{"label", "location" (cm), "forward", "fov"}]; start: {"location" (PlayerStart, cm), "yaw" (degrees)};
    boxes/play: the scene (scene_verdict). Returns (stops, skipped): the ordered stops, Start first, each with
    "order"; skipped: [{"name", "reason"}] for the cameras that look at nothing."""
    stops, skipped = [], []
    if start:
        x, y, z = start["location"]
        yaw = math.radians(start.get("yaw", 0.0))
        stops.append(stop_from_ue(START_NAME, (x, y, z - PLAYER_START_HALF_HEIGHT_CM + EYE_CM),
                                  (math.cos(yaw), math.sin(yaw), 0.0)))
    for c in sorted((c for c in cams if not c["label"].startswith(SKIP_PREFIX)), key=lambda c: order_key(c["label"])):
        reason = scene_verdict(c["location"], boxes, play)
        if reason:
            skipped.append({"name": c["label"], "reason": reason})
            continue
        stops.append(stop_from_ue(c["label"], c["location"], c["forward"], c.get("fov", DEFAULT_FOV)))
    for i, s in enumerate(stops):
        s["order"] = i
    return stops, skipped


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
    # read, not zones.get(): an export must not write intake.json. Absent = no play box, the objects test alone.
    play = (_intake.load_intake().get("zones") or {}).get("play")
    return cams, start, _zones._scene_boxes(world), play


def export(world, out_dir: str | None = None) -> dict:
    import unreal
    out_dir = out_dir or os.path.join(_intake._project_dir(), "WebShip", "three")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "tour.json")
    cams, start, boxes, play = _collect(world)
    stops, skipped = build_stops(cams, start, boxes, play)
    if skipped:                                 # the operator sees why a camera is not a stop
        unreal.log("WEBSHIP_TOUR skipped: " + ", ".join(f"{s['name']} ({s['reason']})" for s in skipped))
    if not stops:                               # no file = no tour in the viewer (and no stale one)
        if os.path.isfile(path):
            os.remove(path)
        return {"path": path, "count": 0, "skipped": skipped}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"stops": stops, "frame": "gltf-metres", "skipped": skipped}, f, indent=1)
    return {"path": path, "count": len(stops), "skipped": skipped}
