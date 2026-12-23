"""Zones for exterior (and large) scenes: what to keep at full detail where (Twinmotion intake strategy).

  play  where people walk: the box around the scene's cameras + play_margin_m (adjustable in intake.json).
        Full detail, LODs, collision (teleport / NavMesh), baked lightmaps.
  mid   up to mid_radius_m from the play zone. Reduced meshes, no collision, small lightmaps, vegetation thinned on
        Quest and culled by distance.
  far   beyond. Web: heavily reduced meshes. Quest: not created (component detail mode High, Quest runs
        r.DetailMode=1); the horizon is a captured panorama instead (lighting step).

The zone of an object is the distance from its bounds to the play box, in the horizontal plane. Objects whose bounds
overlap the play box (the ground, a road crossing it) are "play".
"""

from __future__ import annotations

import math

import unreal

from webship import intake as _intake

DEFAULTS = {"play_margin_m": 30.0, "mid_radius_m": 400.0}
WS_START = "WS_PlayerStart"       # the start step's own player start (start.LABEL)
BY_HAND = "WebShipByHand"         # tag of a player start the user placed and the start step took over
START_MARGIN_M = 15.0             # an area known only from player starts: at least this much around them


def hand_starts(world) -> list:
    """The player starts the user placed (not the one WebShip made). One not taken over yet comes first: it is newer."""
    def tags(a):
        return [str(t) for t in a.tags]
    own = [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart)
           if a.get_actor_label() != WS_START or BY_HAND in tags(a)]
    return sorted(own, key=lambda a: (BY_HAND in tags(a), a.get_actor_label()))


def _cameras(world) -> list:
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor))


MIN_OBJECTS_SEEN = 0.05    # the cameras' play box must overlap at least this share of the scene's objects


def _scene_boxes(world) -> list[tuple]:
    """(origin, extent) of every placed mesh actor, backdrops (> 500 m) left out."""
    out = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
        origin, extent = actor.get_actor_bounds(False)
        if max(extent.x, extent.y, extent.z) <= 25000 and max(extent.x, extent.y) > 0:
            out.append((origin, extent))
    return out


def _percentile(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def _scene_cluster(boxes: list[tuple]) -> tuple[list, list, float]:
    """Where the objects are: the 10th-90th percentile box of their centres (stray props far away don't stretch it),
    and the floor height most of them stand on (median of their bottoms: a terrain block reaching down to 0 is one
    object, the props on its top are many)."""
    xs, ys = [o.x for o, _e in boxes], [o.y for o, _e in boxes]
    lo = [_percentile(xs, 0.10), _percentile(ys, 0.10)]
    hi = [_percentile(xs, 0.90), _percentile(ys, 0.90)]
    inside = [(o, e) for o, e in boxes if lo[0] <= o.x <= hi[0] and lo[1] <= o.y <= hi[1]] or boxes
    floor_z = _percentile([o.z - e.z for o, e in inside], 0.5)
    return lo, hi, floor_z


def propose(world, margin_m: float = DEFAULTS["play_margin_m"]) -> dict:
    """Play box from the cameras (XY) + margin; falls back to the PlayerStarts, then to the world origin +- 50 m.

    Cameras that look at nothing are ignored (Serre_GRP01, 2026-12-08: Twinmotion's 5 cameras sat 190 m from the site
    and 75 m below it; their play box held 0 of 930 objects, so the whole site was optimized as distant scenery, its
    collision removed, and the start step found no floor). When the cameras' box overlaps fewer than MIN_OBJECTS_SEEN
    of the scene's objects, the play box is the scene's own cluster instead, and "cameras_ignored" tells the start
    step not to stand the visitor below a camera."""
    points = [a.get_actor_location() for a in _cameras(world)]
    source = "cameras"
    if points:
        boxes = _scene_boxes(world)
        m = margin_m * 100.0
        cam_zone = {"play": {"min": [min(p.x for p in points) - m, min(p.y for p in points) - m],
                             "max": [max(p.x for p in points) + m, max(p.y for p in points) + m]}}
        seen = sum(1 for o, e in boxes if distance_cm(o, e, cam_zone) <= 0)
        if boxes and seen < MIN_OBJECTS_SEEN * len(boxes):
            lo, hi, floor_z = _scene_cluster(boxes)
            return {"play": {"min": [lo[0] - m, lo[1] - m], "max": [hi[0] + m, hi[1] + m]},
                    "play_margin_m": margin_m, "mid_radius_m": DEFAULTS["mid_radius_m"], "floor_z": floor_z,
                    "cameras_ignored": True,
                    "source": f"the scene's objects (the {len(points)} cameras' area holds {seen} of {len(boxes)} "
                              f"objects: cameras ignored, check them in Twinmotion)"}
    if not points:
        points = [a.get_actor_location() for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart)]
        source = "player starts"
        margin_m = max(margin_m, START_MARGIN_M)     # 5 m (the interior profile) around one point is not a room
    else:
        # cameras, and a start placed by hand somewhere else: the visitor walks there too
        hand = [a.get_actor_location() for a in hand_starts(world)[:1]]
        if hand:
            points, source = points + hand, "cameras and the player start"
    floor_z = None
    if not points:
        # no cameras / starts (SketchUp models): the scene's own bounds (meshes under 500 m: no backdrops)
        lo, hi = [1e18] * 3, [-1e18] * 3
        for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
            origin, extent = actor.get_actor_bounds(False)
            if max(extent.x, extent.y, extent.z) > 25000:
                continue
            for i, (o, e) in enumerate(((origin.x, extent.x), (origin.y, extent.y), (origin.z, extent.z))):
                lo[i], hi[i] = min(lo[i], o - e), max(hi[i], o + e)
        if hi[0] > lo[0]:
            points = [unreal.Vector(lo[0], lo[1], lo[2]), unreal.Vector(hi[0], hi[1], hi[2])]
            source, floor_z = "scene bounds (no cameras)", lo[2]
    if not points:
        points, source = [unreal.Vector(0, 0, 0)], "origin"
        margin_m = max(margin_m, 50.0)
    m = margin_m * 100.0
    xs, ys = [p.x for p in points], [p.y for p in points]
    out = {"play": {"min": [min(xs) - m, min(ys) - m], "max": [max(xs) + m, max(ys) + m]},
           "play_margin_m": margin_m, "mid_radius_m": DEFAULTS["mid_radius_m"], "source": f"{len(points)} {source}"}
    if floor_z is not None:
        out["floor_z"] = floor_z
        out["source"] = source
    return out


def get(world, save: bool = True, margin_m: float | None = None) -> dict:
    """The project's zones: from intake.json if set (the user may have edited them), else proposed (margin_m from the
    scene profile, else the default) and saved."""
    data = _intake.load_intake()
    zones = data.get("zones")
    if not zones:
        zones = propose(world, margin_m if margin_m is not None else DEFAULTS["play_margin_m"])
        if save:
            data["zones"] = zones
            _intake.save_intake(data)
    return zones


def distance_cm(origin, extent, zones: dict) -> float:
    """Horizontal distance from a bounds box (origin, half extent) to the play box; 0 if they overlap."""
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    dx = max(lo[0] - (origin.x + extent.x), (origin.x - extent.x) - hi[0], 0.0)
    dy = max(lo[1] - (origin.y + extent.y), (origin.y - extent.y) - hi[1], 0.0)
    return math.hypot(dx, dy)


def zone_of(origin, extent, zones: dict) -> str:
    d = distance_cm(origin, extent, zones)
    if d <= 0:
        return "play"
    return "mid" if d <= zones["mid_radius_m"] * 100.0 else "far"


def actor_zone(actor, zones: dict) -> str:
    """Zone of an actor from its bounds (StaticMeshComponent.bounds isn't exposed to Python). For an actor holding
    instanced vegetation the bounds span all instances, so it's usually "play": vegetation is handled per instance
    (cull distance, Quest thinning), not by zone."""
    origin, extent = actor.get_actor_bounds(False)
    return zone_of(origin, extent, zones)


def describe(zones: dict) -> str:
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    return (f"play zone {round((hi[0] - lo[0]) / 100)} x {round((hi[1] - lo[1]) / 100)} m "
            f"(from {zones.get('source', '?')}, margin {zones['play_margin_m']} m), mid zone out to "
            f"{zones['mid_radius_m']} m, far beyond")


def center(world, zones: dict) -> unreal.Vector:
    """Middle of the play zone, at the cameras' average height (eye level) or 170 cm."""
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    cams = [] if zones.get("cameras_ignored") else _cameras(world)
    z = sum(c.get_actor_location().z for c in cams) / len(cams) if cams else zones.get("floor_z", 0.0) + 160.0
    return unreal.Vector((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, z)
