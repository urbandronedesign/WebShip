"""Twinmotion intake, step 7a: where the visit starts. Works in the open editor or headless.

A PlayerStart the user placed in the map wins over the cameras and the automatic spot: place_start sets it on the floor
and takes it over (renamed WS_PlayerStart, tagged zones.BY_HAND so a later run keeps it). Before, WebShip added its own
and used that one. Only intake.json "start_point" and an explicit camera_label go first.

place_start(world): a PlayerStart (WS_PlayerStart, tag "VR" for the Quest game mode) on the floor below a
Twinmotion camera, facing the camera's direction. The camera is intake.json "start_camera" (its label) or, by
default, the camera nearest the play-zone centre. Also makes the map the project's default (GameDefaultMap,
EditorStartupMap): builds cook it and the app opens it.
"""

from __future__ import annotations

import math
from pathlib import Path

import unreal

from webship import intake as _intake
from webship import zones as _zones

LABEL = "WS_PlayerStart"
CAPSULE_HALF_HEIGHT_CM = 92.0     # PlayerStart's capsule: its origin sits this far above the floor


def cameras(world) -> list:
    return sorted(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor), key=lambda c: c.get_actor_label())


def _floor_below(world, location: unreal.Vector) -> unreal.Vector | None:
    start = location + unreal.Vector(0, 0, 50)
    end = location - unreal.Vector(0, 0, 10000)
    hit = unreal.SystemLibrary.line_trace_single(world, start, end, unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, True, [],
                                                 unreal.DrawDebugTrace.NONE, True)
    parts = hit.to_tuple() if hit is not None else None
    if parts and parts[0]:                # blocking_hit
        vectors = [p for p in parts if isinstance(p, unreal.Vector)]
        return vectors[1] if len(vectors) > 1 else vectors[0]   # (location, impact_point, ...)
    return _floor_from_bounds(world, location)


def _floor_from_bounds(world, location: unreal.Vector) -> unreal.Vector | None:
    """Without a trace hit (in a commandlet traces can miss everything: SUITE_1, 2026-11-13): the top of the LARGEST
    flat mesh (>= 1 m wide, < 40 cm thick) whose bounds cover the point and whose top is below it, ignoring backdrops
    (> 500 m). Largest, not highest: the highest was the bed (60 cm) on SUITE_1, not the floor slab."""
    best, best_area = None, 0.0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
        o, e = actor.get_actor_bounds(False)
        if max(e.x, e.y) * 2 < 100 or max(e.x, e.y, e.z) > 25000 or e.z * 2 > 40:
            continue
        top = o.z + e.z
        if o.x - e.x <= location.x <= o.x + e.x and o.y - e.y <= location.y <= o.y + e.y and top <= location.z - 30:
            area = e.x * e.y
            if area > best_area:
                best, best_area = top, area
    return unreal.Vector(location.x, location.y, best) if best is not None else None


GRID_CM = 10.0
BODY_BAND_CM = (15.0, 190.0)      # above the floor: anything here is in a standing visitor's way
CEILING_BAND_CM = (190.0, 600.0)  # a triangle here over a cell = the cell is indoors
WANT_CLEARANCE_CM = 120.0         # enough room; beyond this, prefer the spot nearest the middle
MIN_CLEARANCE_CM = 45.0           # capsule radius 34 cm + margin


def _mesh_arrays(mesh, cache: dict):
    """(vertices [(x, y, z)], triangles [(a, b, c)]) of a static mesh's LOD0 render data, local space."""
    key = mesh.get_path_name()
    if key not in cache:
        dm = unreal.DynamicMesh()
        read = unreal.GeometryScriptMeshReadLOD()
        read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
        dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
            mesh, dm, unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
        if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
            cache[key] = ([], [])
        else:
            q = unreal.GeometryScript_MeshQueries
            lists = unreal.GeometryScript_List
            verts = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])
            tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
            cache[key] = ([(v.x, v.y, v.z) for v in verts], [(t.x, t.y, t.z) for t in tris])
    return cache[key]


def _transform_fn(t: unreal.Transform):
    q, s, p = t.rotation, t.scale3d, t.translation
    x, y, z, w = q.x, q.y, q.z, q.w
    r = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
         (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
         (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
    sx, sy, sz, px, py, pz = s.x, s.y, s.z, p.x, p.y, p.z
    (a, b, c), (d, e, f), (g, h, i) = r

    def apply(v):
        vx, vy, vz = v[0] * sx, v[1] * sy, v[2] * sz
        return (a * vx + b * vy + c * vz + px, d * vx + e * vy + f * vz + py, g * vx + h * vy + i * vz + pz)
    return apply


def _mesh_placements(world):
    """(static mesh, world transform) for every placed mesh and instance, without backdrops."""
    out = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if mesh is None or not comp.is_visible():
                continue
            ext = mesh.get_bounds().box_extent
            if max(ext.x, ext.y, ext.z) * max(abs(comp.get_world_scale().x), 1) > 25000:
                continue                       # sky sphere, Twinmotion's 4 km ground
            if isinstance(comp, unreal.InstancedStaticMeshComponent):
                for i in range(comp.get_instance_count()):
                    t = comp.get_instance_transform(i, True)
                    out.append((mesh, t[-1] if isinstance(t, tuple) else t))
            else:
                out.append((mesh, comp.get_world_transform()))
    return out


def clear_spot(world, floor_z: float, lo, hi) -> dict | None:
    """The floor spot with the most room around it (capped at WANT_CLEARANCE_CM, then nearest the middle) inside
    lo..hi (cm, x/y). Physics traces don't work in a commandlet, so this rasterizes the meshes' triangles into a
    GRID_CM grid: 'body' = triangles 15-190 cm above the floor (furniture, walls), 'floor' = triangles within 10 cm
    of the floor, 'ceiling' = triangles 1.9-6 m above it. A cell is free if it has floor, nothing in the body band
    and (when most of the floor is covered) a ceiling: the scene centre of SUITE_1 was on a bench, and spawning in
    furniture pushed the player out of the house. Also returns the yaw with the longest free view."""
    x0, y0 = lo[0], lo[1]
    nx, ny = int((hi[0] - x0) / GRID_CM) + 1, int((hi[1] - y0) / GRID_CM) + 1
    body, floor, ceil = bytearray(nx * ny), bytearray(nx * ny), bytearray(nx * ny)
    bands = ((body, floor_z + BODY_BAND_CM[0], floor_z + BODY_BAND_CM[1]),
             (floor, floor_z - 10.0, floor_z + 10.0),
             (ceil, floor_z + CEILING_BAND_CM[0], floor_z + CEILING_BAND_CM[1]))
    half = GRID_CM / 2

    def mark(grid, x, y):
        ix, iy = int((x - x0) / GRID_CM), int((y - y0) / GRID_CM)
        if 0 <= ix < nx and 0 <= iy < ny:
            grid[iy * nx + ix] = 1

    cache = {}
    for mesh, t in _mesh_placements(world):
        verts, tris = _mesh_arrays(mesh, cache)
        if not tris:
            continue
        w = [_transform_fn(t)(v) for v in verts]
        for ia, ib, ic in tris:
            a, b, c = w[ia], w[ib], w[ic]
            zmin, zmax = min(a[2], b[2], c[2]), max(a[2], b[2], c[2])
            xmin, xmax = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
            ymin, ymax = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
            if xmax < x0 or xmin > hi[0] or ymax < y0 or ymin > hi[1] or zmax < floor_z - 10 or zmin > floor_z + 600:
                continue
            for grid, zlo, zhi in bands:
                if zmax < zlo or zmin > zhi:
                    continue
                if grid is floor and zmax - zmin > 20.0:
                    continue                   # walls and ramps aren't floor
                if xmax - xmin <= GRID_CM and ymax - ymin <= GRID_CM and zmin >= zlo and zmax <= zhi:
                    mark(grid, (xmin + xmax) / 2, (ymin + ymax) / 2)
                    continue
                n = max(1, int(max(xmax - xmin, ymax - ymin, zmax - zmin) / half) + 1)
                for i in range(n + 1):
                    for j in range(n + 1 - i):
                        u, v = i / n, j / n
                        z = a[2] + (b[2] - a[2]) * u + (c[2] - a[2]) * v
                        if zlo <= z <= zhi:
                            mark(grid, a[0] + (b[0] - a[0]) * u + (c[0] - a[0]) * v,
                                 a[1] + (b[1] - a[1]) * u + (c[1] - a[1]) * v)

    floor_cells = sum(floor)
    if not floor_cells:
        return None
    need_ceiling = sum(1 for k in range(nx * ny) if floor[k] and ceil[k]) > 0.3 * floor_cells
    free = bytearray(1 if floor[k] and not body[k] and (ceil[k] or not need_ceiling) else 0 for k in range(nx * ny))
    # distance (cm) to the nearest blocked cell: multi-source BFS, 8 neighbours
    dist = [0.0 if not free[k] else -1.0 for k in range(nx * ny)]
    frontier = [k for k in range(nx * ny) if not free[k]]
    steps = [(dx, dy, GRID_CM * (1.4142 if dx and dy else 1.0)) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
    while frontier:
        nxt = []
        for k in frontier:
            kx, ky = k % nx, k // nx
            for dx, dy, cost in steps:
                mx, my = kx + dx, ky + dy
                if 0 <= mx < nx and 0 <= my < ny:
                    m = my * nx + mx
                    if dist[m] < 0 or dist[m] > dist[k] + cost:
                        if dist[m] < 0:
                            nxt.append(m)
                        dist[m] = dist[k] + cost
        frontier = nxt
    cx = sum(k % nx for k in range(nx * ny) if free[k]) / max(1, sum(free))
    cy = sum(k // nx for k in range(nx * ny) if free[k]) / max(1, sum(free))
    best = max((k for k in range(nx * ny) if free[k]),
               key=lambda k: (min(dist[k], WANT_CLEARANCE_CM), -((k % nx - cx) ** 2 + (k // nx - cy) ** 2)), default=None)
    if best is None or dist[best] < MIN_CLEARANCE_CM:
        return None
    bx, by = best % nx, best // nx
    best_yaw, best_len = 0.0, -1
    for d in range(16):
        ang = d * math.pi / 8
        length = 0
        while True:
            px, py = int(round(bx + math.cos(ang) * (length + 1))), int(round(by + math.sin(ang) * (length + 1)))
            if not (0 <= px < nx and 0 <= py < ny) or not free[py * nx + px]:
                break
            length += 1
        if length > best_len:
            best_yaw, best_len = math.degrees(ang), length
    # plan view for the report, 20 cm per character: '#' in the way, '.' free, ',' floor outdoors, '@' the start
    fx = [k % nx for k in range(nx * ny) if floor[k]]
    fy = [k // nx for k in range(nx * ny) if floor[k]]
    rows = []
    for iy in range(max(fy), min(fy) - 1, -2):
        row = ""
        for ix in range(min(fx), max(fx) + 1, 2):
            ks = [k for k in (iy * nx + ix, iy * nx + ix + 1, (iy - 1) * nx + ix, (iy - 1) * nx + ix + 1)
                  if 0 <= k < nx * ny]
            if any(k == best for k in ks):
                row += "@"
            elif any(body[k] for k in ks):
                row += "#"
            elif any(free[k] for k in ks):
                row += "."
            elif any(floor[k] for k in ks):
                row += ","
            else:
                row += " "
        rows.append(row.rstrip())
    return {"map": "\n".join(rows),
            "location": unreal.Vector(x0 + (bx + 0.5) * GRID_CM, y0 + (by + 0.5) * GRID_CM, floor_z),
            "clearance_cm": round(dist[best]), "yaw": best_yaw, "view_m": round(best_len * GRID_CM / 100, 1),
            "free_m2": round(sum(free) * GRID_CM * GRID_CM / 1e4, 1), "indoors_only": need_ceiling}


def _take_hand_start(world) -> dict | None:
    """The user's own player start, set on the floor under it. None when there is none."""
    hand = _zones.hand_starts(world)
    if not hand:
        return None
    ps = hand[0]
    if len(hand) > 1:
        unreal.log_warning(f"WebShip start: {len(hand)} player starts placed by hand; using {ps.get_actor_label()}. "
                           "Keep one.")
    p, name = ps.get_actor_location(), ps.get_actor_label()
    feet = p.z - CAPSULE_HALF_HEIGHT_CM
    floor = _floor_below(world, p)
    if floor is None or abs(floor.z - feet) > 100.0:
        floor = unreal.Vector(p.x, p.y, feet)     # no floor close under it: the height the user chose
    return {"actor": ps, "floor": unreal.Vector(p.x, p.y, floor.z), "yaw": ps.get_actor_rotation().yaw,
            "label": "the player start placed by hand" + ("" if name == LABEL else f" ({name})")}


def place_start(world=None, camera_label: str | None = None) -> dict:
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    cams = cameras(world)
    data = _intake.load_intake()
    wanted = camera_label or data.get("start_camera")
    ignored = bool(cams) and bool(_zones.get(world).get("cameras_ignored"))   # cameras far from the scene (zones.py)
    hand = None if camera_label or data.get("start_point") else _take_hand_start(world)
    if hand:
        cam, label = None, hand["label"]
        loc, rot = hand["floor"] + unreal.Vector(0, 0, 160.0), unreal.Rotator(roll=0.0, pitch=0.0, yaw=hand["yaw"])
    elif not cams or data.get("start_point") or ignored:
        # No cameras (SketchUp models often have none) or a point set by hand (intake.json "start_point": [x, y, z],
        # cm, eye position): eye height above the floor at the middle of the scene. Move WS_PlayerStart in the
        # editor if it lands badly (in furniture), then copy its location into "start_point".
        if data.get("start_point"):
            x, y, z = data["start_point"]
            loc, label = unreal.Vector(x, y, z), "start_point (intake.json)"
        else:
            zones = _zones.get(world)
            lo, hi = zones["play"]["min"], zones["play"]["max"]
            bottom = zones.get("floor_z", 0.0)
            loc, label = (unreal.Vector((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, bottom + 160.0),
                          "scene centre (cameras ignored: far from the scene)" if ignored else "scene centre (no cameras)")
        cam = None
        rot = unreal.Rotator(0, 0, 0)
    elif wanted:
        matches = [c for c in cams if c.get_actor_label() == wanted]
        if not matches:
            raise RuntimeError(f"camera {wanted!r} not found; cameras: {[c.get_actor_label() for c in cams]}")
        cam = matches[0]
    else:
        center = _zones.center(world, _zones.get(world))
        cam = min(cams, key=lambda c: (c.get_actor_location() - center).length())
    if cam is not None:
        loc, rot, label = cam.get_actor_location(), cam.get_actor_rotation(), cam.get_actor_label()
    floor = hand["floor"] if hand else _floor_below(world, loc)
    if floor is None and cam is None and not data.get("start_point") and "floor_z" in zones:
        # no flat mesh right at the centre: the height most objects stand on (zones floor_z); clear_spot below then
        # looks for an open spot at that height across the play box
        floor = unreal.Vector(loc.x, loc.y, zones["floor_z"])
    if floor is None:
        raise RuntimeError(f"no floor found below {label} (collision on the ground?)")
    spot = None
    if cam is None and not hand and not data.get("start_point"):
        # the middle of the scene's box is often in furniture or outside (SUITE_1): take the most open floor spot
        spot = clear_spot(world, floor.z, lo, hi)
        if spot is None:
            unreal.log_warning("WebShip start: no clear floor spot found; using the scene centre. Move WS_PlayerStart "
                               "by hand and copy its location into intake.json \"start_point\".")
        else:
            floor, rot = spot["location"], unreal.Rotator(roll=0.0, pitch=0.0, yaw=spot["yaw"])
            label = f"most open floor spot ({spot['clearance_cm']} cm clear, {spot['view_m']} m view)"
            loc = floor + unreal.Vector(0, 0, 160.0)
    eye_height_m = round((loc.z - floor.z) / 100.0, 2)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    with unreal.ScopedEditorTransaction("WebShip: start point"):
        for old in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart):
            if old.get_actor_label() == LABEL and not (hand and old == hand["actor"]):
                eas.destroy_actor(old)
        at, turn = floor + unreal.Vector(0, 0, CAPSULE_HALF_HEIGHT_CM), unreal.Rotator(roll=0.0, pitch=0.0, yaw=rot.yaw)
        if hand:
            ps = hand["actor"]
            ps.set_actor_location_and_rotation(at, turn, False, True)
            ps.tags = [t for t in ps.tags if str(t) != _zones.BY_HAND] + [_zones.BY_HAND]
        else:
            ps = eas.spawn_actor_from_class(unreal.PlayerStart, at, turn)
        ps.set_actor_label(LABEL)
        ps.set_editor_property("player_start_tag", "VR")
    map_path = world.get_path_name().split(".")[0]
    unreal.EditorLoadingAndSavingUtils.save_map(world, map_path)

    from webship import config as _config
    ini = Path(_intake._project_dir()) / "Config" / "DefaultEngine.ini"
    full = f"{map_path}.{map_path.rsplit('/', 1)[-1]}"
    ship = data.get("ship_map")     # builds cook the ship map (webship.ship) when there is one: re-run ship after this
    game = f"{ship}.{ship.rsplit('/', 1)[-1]}" if ship else full
    _config.set_ini_keys(ini, "/Script/EngineSettings.GameMapsSettings", {"GameDefaultMap": game, "EditorStartupMap": full})

    if cam is not None:
        data["start_camera"] = label
    data.setdefault("steps", {})["start"] = {"camera": label, "floor": [round(floor.x), round(floor.y), round(floor.z)],
                                              "camera_eye_height_m": eye_height_m}
    if spot:
        data["steps"]["start"].update({k: spot[k] for k in ("clearance_cm", "yaw", "view_m", "free_m2", "indoors_only")})
    _intake.save_intake(data)
    unreal.log(f"WebShip start: {LABEL} below {label} (camera {eye_height_m} m above the floor), "
               f"facing yaw {round(rot.yaw)}; default map {map_path}")
    return {"camera": label, "floor": floor, "eye_height_m": eye_height_m, "map": map_path,
            "cameras": [c.get_actor_label() for c in cams]}
