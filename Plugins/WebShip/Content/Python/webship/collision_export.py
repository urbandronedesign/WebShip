"""Collision mesh for a three.js build (Gaussian splat or glTF scene): what the visitor walks on and bumps into.

A splat has no surfaces, so collision comes from the UE map the splat was rendered from: the same geometry, in the
same frame as the capture cameras. export(world) writes <Project>/WebShip/three/:

  collision.glb   two meshes sharing one vertex buffer:
                    "solid"    every kept triangle (walls, furniture, glass, ceilings): capsule collision, raycasts
                    "walkable" the triangles facing up within 45 degrees (floors, stairs, rugs): teleport targets
                  glTF frame = UE's glTF exporter (GLTFCoreUtilities.cpp ConvertVector): metres, Y up,
                  (x, y, z)_gltf = (X, Z, Y)_ue / 100. Splat capture cameras must use the same conversion.
  collision.json  frame, counts, bounds, start point + facing (glTF frame), what was left out.

Kept: visible static meshes and instances, at least MIN_SIZE_CM in some direction, inside the intake play box
(+ PLAY_MARGIN_CM) when the project has one. Left out: backdrops (> 250 m), small props (cups, books: a visitor
doesn't need to bump into them), the grabbable meshes from variants.json (they stay real meshes in three.js).
UE's own collision settings are ignored on purpose: Datasmith meshes have none, and prep turns small objects off.

Each mesh is read once (LOD0 render data), its attributes dropped, its UV/normal seams welded, then simplified to
TOLERANCE_CM (Geometry Script): a wall stays 2 triangles, a sofa keeps its shape within 1 cm.
Works headless (Tools/editor/ws_collision.py) or in the open editor; read-only for the map and its assets.
"""

from __future__ import annotations

import array
import fnmatch
import json
import math
import os
import struct
import time

import unreal

from webship import intake as _intake

BACKDROP_CM = 25000.0
MIN_SIZE_CM = 25.0
TOLERANCE_CM = 1.0
PLAY_MARGIN_CM = 500.0
WALKABLE_NZ = 0.7071           # cos 45 degrees
CM_TO_M = 0.01


def to_gltf(x: float, y: float, z: float) -> tuple:
    """UE point (cm, Z up, left-handed) -> glTF (m, Y up, right-handed), as UE's own glTF exporter does."""
    return (x * CM_TO_M, z * CM_TO_M, y * CM_TO_M)


# ------------------------------------------------------------------------------------------------ geometry

TOLERANCE_LADDER_CM = (1.0, 0.3, 0.1)     # tried in order after the requested tolerance (those below it); then planar
DEVIATION_MAX_CM = 2.0                    # a raw point may end up at most 2 cm from the result (walking can't tell)...
DEVIATION_PER_TOLERANCE = 1.5             # ...or 1.5 x a coarser requested tolerance (5 cm: 7.5 cm)


def tolerance_ladder(tolerance: float) -> list[float]:
    """Tolerances to try, coarsest first: the requested one, then the finer rungs of the ladder. The ladder used to
    be filtered to rungs <= the request and START at 1 cm, so a coarser request (Serre_GRP01: 5 cm) was never tried and
    every asset came out at 1 cm whatever intake.json said."""
    return [tolerance] + [t for t in TOLERANCE_LADDER_CM if t < tolerance]


def deviation_max(tolerance: float) -> float:
    """How far a raw point may end up from the simplified mesh: 2 cm, or more when a coarser tolerance was asked for
    (a deviation check at 2 cm would reject every 5 cm result and fall back to the finer rungs, i.e. ignore the request
    again). The walker's capsule stops at the simplified surface: a wall 5 cm off is a step 5 cm shorter."""
    return max(DEVIATION_MAX_CM, DEVIATION_PER_TOLERANCE * tolerance)


def simplify_checked(tolerance: float, hint: dict | None, attempt) -> tuple:
    """The coarsest rung whose result stays close enough: (result, rung, losses); (None, None, losses) = none does,
    simplify losslessly. attempt(tol) -> (result, deviation in cm).
    hint = what the last export found for this same mesh ({"tol": rung or None, "losses": [...]}): its rung goes first,
    so the attempts that failed last time are not repeated (Serre_GRP01: 127 of 259 s). The result is still checked; when
    it fails, the whole ladder runs as without a hint."""
    if hint:
        losses = list(hint["losses"])
        if hint["tol"] is None:
            return None, None, losses
        dm, worst = attempt(hint["tol"])
        if worst <= deviation_max(tolerance):
            return dm, hint["tol"], losses
    losses = []
    for tol in tolerance_ladder(tolerance):
        dm, worst = attempt(tol)
        if worst <= deviation_max(tolerance):
            return dm, tol, losses
        losses.append(f"{tol} cm: off by {worst:.1f} cm")
    return None, None, losses


def _hints_path() -> str:
    """A cache, safe to delete: the next export then tries every rung again."""
    return os.path.join(_intake._project_dir(), "Saved", "WebShip", "collision_hints.json")


def hint_rule(tolerance: float) -> list:
    """What a hint depends on besides the mesh: another tolerance, ladder or limit makes the saved hints void."""
    return [tolerance_ladder(tolerance), deviation_max(tolerance)]


def load_hints(path: str, tolerance: float) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return dict(d["meshes"]) if d["rule"] == hint_rule(tolerance) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def save_hints(path: str, tolerance: float, hints: dict) -> None:
    """Never fails the export: without the file the next one is only slower."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"rule": hint_rule(tolerance), "meshes": hints}, f, indent=1)
        os.replace(path + ".tmp", path)
    except OSError as e:
        unreal.log_warning(f"WebShip collision: {path} not written ({e})")


PROBES_MAX = 20000


def _vector_lists(r):
    return [x for x in (r if isinstance(r, tuple) else (r,)) if isinstance(x, unreal.GeometryScriptVectorList)]


def _probe_points(dm) -> "unreal.GeometryScriptVectorList":
    """The mesh's vertices and triangle centres (evenly thinned to PROBES_MAX): a part the simplifier drops leaves
    probes far from the result."""
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    verts = lists.convert_vector_list_to_array(_vector_lists(q.get_all_vertex_positions(dm, False))[0])
    tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
    # only vertices some triangle uses: welding leaves unused vertices behind, and the simplified mesh has none, so
    # they read as huge drift (first run: SM_Floor "off by 367 cm" at every tolerance)
    used = sorted({i for t in tris for i in (t.x, t.y, t.z)})
    pts = [verts[i] for i in used]
    for t in tris:
        a, b, c = verts[t.x], verts[t.y], verts[t.z]
        pts.append(unreal.Vector((a.x + b.x + c.x) / 3, (a.y + b.y + c.y) / 3, (a.z + b.z + c.z) / 3))
    if len(pts) > PROBES_MAX:
        step = len(pts) / PROBES_MAX
        pts = [pts[int(i * step)] for i in range(PROBES_MAX)]
    r = lists.convert_array_to_vector_list(pts)
    return _vector_lists(r)[0]


def _deviation(dm, probes) -> float:
    """Largest distance (cm) from a probe point to the mesh."""
    spatial, lists = unreal.GeometryScript_MeshSpatial, unreal.GeometryScript_List
    r = spatial.build_bvh_for_mesh(dm)
    bvh = next(x for x in (r if isinstance(r, tuple) else (r,)) if isinstance(x, unreal.GeometryScriptDynamicMeshBVH))
    r = spatial.find_nearest_points_on_mesh(dm, bvh, probes, unreal.GeometryScriptSpatialQueryOptions())
    nearest = lists.convert_vector_list_to_array(_vector_lists(r)[0])
    src = lists.convert_vector_list_to_array(probes)
    if len(nearest) != len(src):
        raise RuntimeError(f"find_nearest_points_on_mesh: {len(nearest)} results for {len(src)} points")
    return max(((p.x - n.x) ** 2 + (p.y - n.y) ** 2 + (p.z - n.z) ** 2) ** 0.5 for p, n in zip(src, nearest))


def _area(dm) -> float:
    """Surface area (cm2) of a DynamicMesh (Python returns the out params as a tuple, possibly with the mesh)."""
    r = unreal.GeometryScript_MeshQueries.get_mesh_volume_area(dm)
    floats = [x for x in (r if isinstance(r, tuple) else (r,)) if isinstance(x, float)]
    if not floats:
        raise RuntimeError(f"get_mesh_volume_area returned {r!r}")
    return floats[0]


def _read_simplified(mesh, cache: dict, stats: dict):
    key = mesh.get_path_name()
    if key in cache:
        return cache[key]
    gs_asset = unreal.GeometryScript_AssetUtils
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    dm = unreal.DynamicMesh()
    dm, outcome = gs_asset.copy_mesh_from_static_mesh(mesh, dm, unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        stats["unreadable"].append(mesh.get_name())
        cache[key] = None
        return None
    before = unreal.GeometryScript_MeshQueries.get_num_triangle_i_ds(dm)
    unreal.GeometryScript_MeshEdits.discard_mesh_attributes(dm)
    weld = unreal.GeometryScriptWeldEdgesOptions()
    weld.set_editor_property("tolerance", 0.01)
    weld.set_editor_property("only_unique_pairs", True)
    unreal.GeometryScript_MeshRepair.weld_mesh_edges(dm, weld)
    tolerance = stats["tolerance_cm"]
    if tolerance > 0:
        # Simplifying to a tolerance can collapse thin parts (Vol3, first version: the floor and walls lost 55% / 19%
        # of their surface, gaps up to 63 cm). Check the effect: the raw mesh's vertices and triangle centres must all
        # stay close to the simplified mesh (_deviation), else try a finer tolerance, else the lossless planar
        # simplification (merges coplanar triangles only). Not an area test: SketchUp's double-sided faces halve the
        # area when merged without changing the shape (SUITE_1: 498 assets wrongly rejected that way).
        raw = dm
        area_before = _area(raw)
        probes = _probe_points(raw)
        simplify = unreal.GeometryScriptSimplifyMeshOptions()
        simplify.set_editor_property("allow_seam_collapse", True)

        def attempt(tol):
            part = unreal.DynamicMesh()
            unreal.GeometryScript_MeshEdits.append_mesh(part, raw, unreal.Transform())
            unreal.GeometryScript_MeshSimplification.apply_simplify_to_tolerance(part, tol, simplify)
            return part, _deviation(part, probes)

        e = mesh.get_bounds().box_extent
        same_mesh = [before, round(area_before, 1), round(e.x, 2), round(e.y, 2), round(e.z, 2)]
        hint = stats["hints"].get(key)
        if hint and hint.get("mesh") != same_mesh:
            hint = None                # the asset changed since the last export
        dm, tol, losses = simplify_checked(tolerance, hint, attempt)
        stats["hints"][key] = {"mesh": same_mesh, "tol": tol, "losses": losses}
        stats["hinted"] += bool(hint)
        if dm is not None:
            if losses:
                stats["finer_tolerance"].append(f"{mesh.get_name()} {tol} cm")
        else:
            stats["planar_fallback"].append(f"{mesh.get_name()} ({', '.join(losses)})")
            dm = raw
            unreal.GeometryScript_MeshSimplification.apply_simplify_to_planar(
                dm, unreal.GeometryScriptPlanarSimplifyOptions())
        stats["area_before_m2"] += area_before / 1e4
        stats["area_after_m2"] += _area(dm) / 1e4
    unreal.GeometryScript_MeshRepair.compact_mesh(dm)
    after = unreal.GeometryScript_MeshQueries.get_num_triangle_i_ds(dm)
    stats["meshes"] += 1
    stats["mesh_tris_before"] += before
    stats["mesh_tris_after"] += after
    cache[key] = dm
    return dm


def _grab_patterns() -> list[str]:
    path = os.path.join(_intake._project_dir(), "WebShip", "variants.json")
    try:
        with open(path, encoding="utf-8") as f:
            return list(json.load(f).get("grabbable", []))
    except (OSError, ValueError):
        return []


def _play_box() -> tuple | None:
    zones = _intake.load_intake().get("zones") or {}
    play = zones.get("play")
    if not play:
        return None
    lo, hi = play["min"], play["max"]
    return (lo[0] - PLAY_MARGIN_CM, lo[1] - PLAY_MARGIN_CM, hi[0] + PLAY_MARGIN_CM, hi[1] + PLAY_MARGIN_CM)


VEGETATION_TAG = "webship-role-vegetation"    # usd_intake.ROLE_TAG_PREFIX + "vegetation": a Blender scene's plants


def vegetation_tagged(tags) -> bool:
    """An actor the Blender intake tagged with the vegetation role (the sidecar's roles: webship_role, else a collection
    name). Its plants are on M_WS_Masked, not M_WS_Foliage, so the material test alone missed them: the Pavilion garden's
    collision was 17.6 M triangles, 481 MB, 12 min, nearly all flowers and grass. Pure."""
    return any(str(t) == VEGETATION_TAG for t in (tags or []))


def _is_plant(comp, actor=None) -> bool:
    if actor is not None and vegetation_tagged(actor.tags):
        return True
    from webship import impostors
    return impostors.FOLIAGE_MASTER in {impostors._root_name(x) for x in comp.get_materials() if x}


def _placements(world, stats: dict):
    """(static mesh, world transform) to keep, with the reasons for what's left out counted in stats."""
    grab = _grab_patterns()
    box = _play_box()
    stats["play_box_cm"] = box
    out = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if mesh is None or not comp.is_visible():
                continue
            # plants (any M_WS_Foliage material, or a Blender actor tagged with the vegetation role): walked through, and their leaves were most of the triangles
            # (Serre_GRP01: 19.8 M with trees and 17k grass clumps)
            if _is_plant(comp, actor):
                stats["left_out"]["plant"] += 1
                continue
            name = mesh.get_name()
            if any(fnmatch.fnmatchcase(name, p) for p in grab):
                stats["left_out"]["grabbable"] += 1
                continue
            ext = mesh.get_bounds().box_extent
            instanced = isinstance(comp, unreal.InstancedStaticMeshComponent)
            transforms = []
            if instanced:
                for i in range(comp.get_instance_count()):
                    t = comp.get_instance_transform(i, True)
                    transforms.append(t[-1] if isinstance(t, tuple) else t)
            else:
                transforms.append(comp.get_world_transform())
            for t in transforms:
                s = t.scale3d
                size = 2 * max(abs(ext.x * s.x), abs(ext.y * s.y), abs(ext.z * s.z))
                if size > 2 * BACKDROP_CM:
                    stats["left_out"]["backdrop"] += 1
                    continue
                if size < MIN_SIZE_CM:
                    stats["left_out"]["small"] += 1
                    continue
                if box is not None:
                    p = t.translation
                    r = size / 2
                    if p.x + r < box[0] or p.x - r > box[2] or p.y + r < box[1] or p.y - r > box[3]:
                        stats["left_out"]["outside play zone"] += 1
                        continue
                out.append((mesh, t))
    return out


# ------------------------------------------------------------------------------------------------ start point

def _start(world) -> dict | None:
    starts = list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart))
    if not starts:
        return None
    starts.sort(key=lambda a: (a.get_actor_label() != "WS_PlayerStart", "VR" not in [str(t) for t in a.tags],
                               a.get_actor_label()))
    a = starts[0]
    p = a.get_actor_location()
    yaw = math.radians(a.get_actor_rotation().yaw)
    floor_z = p.z - 92.0       # PlayerStart capsule half height (start.CAPSULE_HALF_HEIGHT_CM)
    return {"label": a.get_actor_label(), "ue_cm": [p.x, p.y, p.z],
            "floor_gltf": list(to_gltf(p.x, p.y, floor_z)),
            "forward_gltf": list(to_gltf(math.cos(yaw) * 100, math.sin(yaw) * 100, 0.0))}


def _floor_under(point_ue, positions, walkable) -> float | None:
    """Highest walkable triangle under a UE point (x, y; z = search from), in UE cm; None if there is none."""
    px, py, pz = point_ue
    best = None
    for i in range(0, len(walkable), 3):
        a, b, c = walkable[i], walkable[i + 1], walkable[i + 2]
        ax, ay, az = positions[a]
        bx, by, bz = positions[b]
        cx, cy, cz = positions[c]
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-9:
            continue
        l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
        l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
        l3 = 1 - l1 - l2
        if min(l1, l2, l3) < -1e-6:
            continue
        z = l1 * az + l2 * bz + l3 * cz
        if z <= pz + 1.0 and (best is None or z > best):
            best = z
    return best


# ------------------------------------------------------------------------------------------------ GLB

def _write_glb(path: str, positions_gltf: list, groups: dict) -> int:
    """One POSITION accessor shared by one mesh per group (name -> flat uint32 index list). Returns bytes written."""
    flat = array.array("f", [c for p in positions_gltf for c in p])
    pos_bytes = flat.tobytes()
    blobs, views, accessors, meshes, nodes = [pos_bytes], [], [], [], []
    mins = [min(p[i] for p in positions_gltf) for i in range(3)]
    maxs = [max(p[i] for p in positions_gltf) for i in range(3)]
    views.append({"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "target": 34962})
    accessors.append({"bufferView": 0, "componentType": 5126, "count": len(positions_gltf), "type": "VEC3",
                      "min": mins, "max": maxs})
    offset = len(pos_bytes)
    for name, idx in groups.items():
        data = array.array("I", idx).tobytes()
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data), "target": 34963})
        accessors.append({"bufferView": len(views) - 1, "componentType": 5125, "count": len(idx), "type": "SCALAR"})
        meshes.append({"name": name, "primitives": [{"attributes": {"POSITION": 0}, "indices": len(accessors) - 1,
                                                     "mode": 4}]})
        nodes.append({"name": name, "mesh": len(meshes) - 1})
        blobs.append(data)
        offset += len(data)            # uint32 data: offsets stay 4-byte aligned
    binary = b"".join(blobs)
    gltf = {"asset": {"version": "2.0", "generator": "WebShip collision_export"},
            "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": meshes,
            "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(binary)}],
            "extras": {"frame": "UE glTF exporter: metres, Y up, (X, Z, Y)_ue / 100"}}
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    binary += b"\0" * (-len(binary) % 4)
    total = 12 + 8 + len(js) + 8 + len(binary)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        f.write(struct.pack("<II", len(binary), 0x004E4942) + binary)
    return total


# ------------------------------------------------------------------------------------------------ main

def export(world, out_dir: str | None = None, tolerance_cm: float | None = None, name: str = "collision") -> dict:
    """tolerance_cm 0 = no simplification (reference export for checking the simplified one); None = intake.json
    "web": {"collision_tolerance_cm"}, else TOLERANCE_CM."""
    if tolerance_cm is None:
        tolerance_cm = float((_intake.load_intake().get("web") or {}).get("collision_tolerance_cm", TOLERANCE_CM))
    t0 = time.time()
    if not hasattr(unreal, "GeometryScript_MeshSimplification"):
        raise RuntimeError("Geometry Script is missing: enable the GeometryScripting plugin (editor-only) in the project")
    out_dir = out_dir or os.path.join(_intake._project_dir(), "WebShip", "three")
    stats = {"meshes": 0, "mesh_tris_before": 0, "mesh_tris_after": 0, "unreadable": [], "tolerance_cm": tolerance_cm,
             "hints": load_hints(_hints_path(), tolerance_cm) if tolerance_cm > 0 else {}, "hinted": 0,
             "planar_fallback": [], "finer_tolerance": [], "area_before_m2": 0.0, "area_after_m2": 0.0,
             "left_out": {"plant": 0, "grabbable": 0, "backdrop": 0, "small": 0, "outside play zone": 0}}
    placements = _placements(world, stats)
    if not placements:
        raise RuntimeError("no mesh to build collision from (all left out: " + json.dumps(stats["left_out"]) + ")")

    cache: dict = {}
    combined = unreal.DynamicMesh()
    edits = unreal.GeometryScript_MeshEdits
    for mesh, t in placements:
        part = _read_simplified(mesh, cache, stats)
        if part is not None:
            edits.append_mesh(combined, part, t)
    if tolerance_cm > 0:
        save_hints(_hints_path(), tolerance_cm, stats["hints"])
    unreal.GeometryScript_MeshRepair.compact_mesh(combined)

    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    verts = lists.convert_vector_list_to_array(q.get_all_vertex_positions(combined, False)[1])
    tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(combined, False)[1])
    positions = [(v.x, v.y, v.z) for v in verts]
    if not tris:
        raise RuntimeError("the combined collision mesh is empty")

    # which way is "out" for these indices: compare the cross product with Geometry Script's face normal once
    sign = 0.0
    for tid, tri in enumerate(tris[:2000]):
        a, b, c = positions[tri.x], positions[tri.y], positions[tri.z]
        n = ((b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]),
             (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
             (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        if math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) < 1e-3:
            continue
        gn = q.get_triangle_face_normal(combined, tid)
        gn = gn[0] if isinstance(gn, tuple) else gn
        dot = n[0] * gn.x + n[1] * gn.y + n[2] * gn.z
        if abs(dot) > 1e-6:
            sign = 1.0 if dot > 0 else -1.0
            break
    if sign == 0.0:
        raise RuntimeError("could not tell which way the triangles face")

    solid, walkable = [], []
    for tri in tris:
        a, b, c = positions[tri.x], positions[tri.y], positions[tri.z]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length < 1e-6:
            continue                   # degenerate
        solid += (tri.x, tri.y, tri.z)
        if sign * nz / length >= WALKABLE_NZ:
            walkable += (tri.x, tri.y, tri.z)

    start = _start(world)
    if start is not None:
        ue = start["ue_cm"]
        floor = _floor_under((ue[0], ue[1], ue[2]), positions, walkable)
        start["walkable_under_start"] = floor is not None
        if floor is not None:
            start["floor_gltf"] = list(to_gltf(ue[0], ue[1], floor))

    glb = os.path.join(out_dir, f"{name}.glb")
    size = _write_glb(glb, [to_gltf(*p) for p in positions], {"solid": solid, "walkable": walkable})
    lo = [min(p[i] for p in positions) for i in range(3)]
    hi = [max(p[i] for p in positions) for i in range(3)]
    info = {
        "frame": "glTF, metres, Y up; (x, y, z) = (X, Z, Y)_ue / 100 (same as UE's glTF exporter)",
        "map": world.get_path_name().split(".")[0],
        "glb": glb, "bytes": size,
        "placements": len(placements), "unique_meshes": stats["meshes"],
        "mesh_triangles_before": stats["mesh_tris_before"], "mesh_triangles_after": stats["mesh_tris_after"],
        "solid_triangles": len(solid) // 3, "walkable_triangles": len(walkable) // 3,
        "bounds_gltf": {"min": list(to_gltf(*lo)), "max": list(to_gltf(*hi))},
        "start": start, "left_out": stats["left_out"], "unreadable": stats["unreadable"],
        "play_box_cm": stats["play_box_cm"], "tolerance_cm": tolerance_cm, "min_size_cm": MIN_SIZE_CM,
        "unique_mesh_area_m2": {"before": round(stats["area_before_m2"], 1), "after": round(stats["area_after_m2"], 1)},
        "planar_fallback": stats["planar_fallback"], "finer_tolerance": stats["finer_tolerance"],
        "meshes_from_last_export": stats["hinted"], "seconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(out_dir, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
        f.write("\n")
    _intake.write_report(name, _report(info))
    return info


def _report(info: dict) -> str:
    s = info.get("start") or {}
    lines = [
        "# Collision mesh (three.js)", "",
        f"- Map: `{info['map']}`",
        f"- File: `{info['glb']}` ({info['bytes'] / 1e6:.1f} MB), frame: {info['frame']}",
        f"- {info['placements']} placed meshes from {info['unique_meshes']} assets; mesh triangles "
        f"{info['mesh_triangles_before']:,} -> {info['mesh_triangles_after']:,} (simplified to {info['tolerance_cm']} cm)",
        f"- Solid: {info['solid_triangles']:,} triangles; walkable (floor, stairs): {info['walkable_triangles']:,}",
        f"- Left out: " + ", ".join(f"{k} {v}" for k, v in info["left_out"].items()),
        f"- Start: {s.get('label', 'none')}; walkable floor under it: {s.get('walkable_under_start', '-')}",
        f"- {info['seconds']} s; {info['meshes_from_last_export']} of {info['unique_meshes']} assets started at the tolerance "
        "the last export found",
    ]
    if info["tolerance_cm"] > 0:
        a = info["unique_mesh_area_m2"]
        lines.append(f"- Surface area of the assets (once each): {a['before']} -> {a['after']} m2; "
                     f"{len(info['finer_tolerance'])} assets needed a finer tolerance"
                     + (" (" + ", ".join(info["finer_tolerance"][:15]) + ")" if info["finer_tolerance"] else "")
                     + f"; {len(info['planar_fallback'])} drifted > {deviation_max(info['tolerance_cm']):g} cm at every tolerance and "
                     f"were simplified losslessly" + (": " + "; ".join(info["planar_fallback"][:15]) if info["planar_fallback"] else ""))
    if info["unreadable"]:
        lines.append(f"- Unreadable meshes: {', '.join(info['unreadable'][:20])}")
    return "\n".join(lines) + "\n"
