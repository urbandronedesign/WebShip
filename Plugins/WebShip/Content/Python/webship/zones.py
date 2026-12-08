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


def _cameras(world) -> list:
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor))


def propose(world, margin_m: float = DEFAULTS["play_margin_m"]) -> dict:
    """Play box from the cameras (XY) + margin; falls back to the PlayerStarts, then to the world origin +- 50 m."""
    points = [a.get_actor_location() for a in _cameras(world)]
    source = "cameras"
    if not points:
        points = [a.get_actor_location() for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart)]
        source = "player starts"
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
    cams = _cameras(world)
    z = sum(c.get_actor_location().z for c in cams) / len(cams) if cams else zones.get("floor_z", 0.0) + 160.0
    return unreal.Vector((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, z)
