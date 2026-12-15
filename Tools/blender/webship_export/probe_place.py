"""Reflection probes from a Blender scene: the pure half (no bpy), unit-testable anywhere (Docs/PLAN_BLENDER_BAKE.md L5).

Two sources, in this order:
  - **authored**: Blender's own light probe objects of type SPHERE (Blender 4.x/5.x; "reflection cubemap" before 4.1):
    position, influence (BOX or ELIPSOID, `influence_distance` in the object's space, so the object's scale and rotation
    shape it) and parallax (`use_custom_parallax`: its own shape and distance, else the influence's);
  - **automatic** when the scene has none: rooms found in the geometry (`rooms`: a flood over the walkable floor, walls
    and a 2.2 m line of sight between neighbouring cells separate rooms), one probe per room, more along long rooms and
    over open ground (`place`: tiles of at most `spacing_m`), at eye height, the influence box = the tile, the parallax
    box = the room.

Everything here is in Blender's frame (metres, Z up); `to_gltf_*` turns it into the viewer's (x, z, -y).  The axis-aligned
boxes are what the viewer can use: an influence for `probePicker` (the smallest box holding a mesh's centre), a
parallax box for the box projection of the reflection ray.
"""
import math

# auto-placer defaults (job keys of probes.run_job: "place")
PLACE_DEFAULTS = {
    "cell_m": None,          # grid cell; None = the scene's longest side / 160, within 0.25..1.0 m
    "headroom_m": 1.9,       # a floor is walkable with this much free space above it
    "step_m": 0.35,          # neighbouring cells join when their floors are this close (stairs, kerbs)
    "sight_m": 2.2,          # ... and nothing stands between their centres at this height (walls; door heads)
    "min_room_m2": 4.0,      # smaller regions (desk tops, shelves, a car roof) are not rooms
    "spacing_m": 8.0,        # a room longer than this gets more probes, one per tile of at most spacing_m
    "open_spacing_m": 24.0,  # the same over open ground (no ceiling: the light changes slowly, the probes go to rooms)
    "min_width_m": 1.2,      # a region narrower than this (a gap between two walls) is not a room
    "climb_m": 1.5,          # a room is kept when a visitor can get there: next to the main floor or a kept room within this
    "max_probes": 32,        # tiles grow (x 1.25) until the whole scene fits
    "eye_m": 1.5,            # probe height over the floor (at most 60 % of the headroom)
    "open_m": 10.0,          # the parallax / influence top of a room with no ceiling (open ground)
    "min_object_m": 0.3,     # objects smaller than this on every axis do not shape rooms (props, leaves)
    "site_max_m": 200.0,     # objects wider than this (a ground to the horizon) do not stretch the probe grid
}


def to_gltf_point(p):
    """Blender (x, y, z) -> glTF (x, z, -y)."""
    return [float(p[0]), float(p[2]), -float(p[1])]


def to_gltf_box(lo, hi):
    """An axis-aligned Blender box -> the same box in the glTF frame (min, max)."""
    return [float(lo[0]), float(lo[2]), -float(hi[1])], [float(hi[0]), float(hi[2]), -float(lo[1])]


def aabb_of_shape(matrix, shape, distance):
    """World AABB (lo, hi) of a probe shape: the unit cube (BOX) or sphere (ELIPSOID) x distance in the object's space,
    through the 4x4 world matrix (rows).  Box: half extent_i = d * sum_j |M_ij|; ellipsoid: d * sqrt(sum_j M_ij^2)."""
    t = [matrix[i][3] for i in range(3)]
    half = []
    for i in range(3):
        row = [matrix[i][j] for j in range(3)]
        h = sum(abs(v) for v in row) if shape == "BOX" else math.sqrt(sum(v * v for v in row))
        half.append(abs(distance) * h)
    return [t[i] - half[i] for i in range(3)], [t[i] + half[i] for i in range(3)]


def authored_row(name, matrix, influence_type, influence_distance, use_custom_parallax=False,
                 parallax_type=None, parallax_distance=None):
    """One authored sphere probe -> a row (Blender frame): name, position, influence + parallax {shape, min, max}."""
    lo, hi = aabb_of_shape(matrix, influence_type, influence_distance)
    row = {"name": name, "source": "authored", "position": [float(matrix[i][3]) for i in range(3)],
           "influence": {"shape": influence_type.lower(), "min": lo, "max": hi}}
    if use_custom_parallax and parallax_distance:
        plo, phi = aabb_of_shape(matrix, parallax_type or influence_type, parallax_distance)
        row["parallax"] = {"shape": (parallax_type or influence_type).lower(), "min": plo, "max": phi}
    else:
        row["parallax"] = dict(row["influence"])
    return row


def default_cell(bounds_lo, bounds_hi):
    """Grid cell from the scene's horizontal size: longest side / 160, 0.25..1.0 m."""
    longest = max(bounds_hi[0] - bounds_lo[0], bounds_hi[1] - bounds_lo[1])
    return min(max(longest / 160.0, 0.25), 1.0)


def walkable_levels(hits_down, headroom_at, headroom_m):
    """One column's walkable floors: `hits_down` = the z of every upward-facing surface a ray down the column met (top
    first); `headroom_at(z)` = the free height over z (None = nothing above: open sky; negative = the column is inside
    a closed solid).  A floor is walkable when the headroom is at least headroom_m.  -> [(floor z, ceiling z or None)]."""
    out = []
    for z in hits_down:
        h = headroom_at(z)
        if h is None or h >= headroom_m:
            out.append((float(z), None if h is None else float(z + h)))
    return out


def rooms(columns, step_m, joined):
    """Flood the walkable floors into rooms.  columns: {(ix, iy): [(floor z, ceiling z | None), ...]}; a node is
    (ix, iy, k); 4-neighbours whose floors are within step_m join when joined(node_a, node_b) says nothing stands between
    them (a wall).  -> list of rooms, each a list of nodes, largest first."""
    parent = {}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for (ix, iy), levels in columns.items():
        for k in range(len(levels)):
            parent[(ix, iy, k)] = (ix, iy, k)
    for (ix, iy), levels in columns.items():
        for k, (z, _c) in enumerate(levels):
            a = (ix, iy, k)
            for dx, dy in ((1, 0), (0, 1)):
                nb = columns.get((ix + dx, iy + dy))
                if not nb:
                    continue
                for k2, (z2, _c2) in enumerate(nb):
                    b = (ix + dx, iy + dy, k2)
                    if abs(z - z2) <= step_m and find(a) != find(b) and joined(a, b):
                        parent[find(a)] = find(b)
    groups = {}
    for n in parent:
        groups.setdefault(find(n), []).append(n)
    return sorted(groups.values(), key=len, reverse=True)


def is_roof(columns, room):
    """An open region (no ceiling over most of it) lying over another walkable floor in most of its columns is a roof,
    not a place a visitor walks (Classroom: the roof over the room).  Open ground (a garden) has nothing under it."""
    open_n = sum(1 for n in room if columns[(n[0], n[1])][n[2]][1] is None)
    if open_n * 2 <= len(room):
        return False
    over = sum(1 for n in room if n[2] + 1 < len(columns[(n[0], n[1])]))     # levels are top first
    return over * 2 > len(room)


def reachable(columns, room_list, keep, climb_m):
    """The kept rooms a visitor can reach from the largest one: regions are linked where neighbouring columns hold floors
    within climb_m of each other (a podium's steps, a doorway; not a hedge top 3 m over the lawn), through any region
    (a dropped landing included).  Order kept."""
    if not keep:
        return keep
    rid = {}
    for i, r in enumerate(room_list):
        for n in r:
            rid[n] = i
    links = {}
    for (ix, iy), levels in columns.items():
        for k, lv in enumerate(levels):
            a = rid.get((ix, iy, k))
            for dx, dy in ((1, 0), (0, 1)):
                for k2, lv2 in enumerate(columns.get((ix + dx, iy + dy)) or ()):
                    b = rid.get((ix + dx, iy + dy, k2))
                    if a is not None and b is not None and a != b and abs(lv[0] - lv2[0]) <= climb_m:
                        links.setdefault(a, set()).add(b)
                        links.setdefault(b, set()).add(a)
    start = room_list.index(keep[0])
    seen, todo = {start}, [start]
    while todo:
        for b in links.get(todo.pop(), ()):
            if b not in seen:
                seen.add(b)
                todo.append(b)
    return [r for r in keep if room_list.index(r) in seen]


def _median(v):
    s = sorted(v)
    return s[len(s) // 2] if s else None


def place(columns, room_list, cell, opts=None, origin=(0.0, 0.0)):
    """Probes for the rooms: per room, tiles of at most spacing_m (a room no longer than that gets one probe), each tile's
    probe at the room cell nearest the tile's centroid, eye_m over its floor; influence = the tile's cells (+ half a
    cell), floor to ceiling; parallax = the room's box.  Rooms under min_room_m2 are dropped; tiles under a quarter of
    min_room_m2 too, unless the room would be left without a probe.  The tile size grows x 1.25 until every room's tiles
    fit max_probes.  `origin` = the world position of cell (0, 0)'s corner.  -> rows (Blender frame) with room ids."""
    o = dict(PLACE_DEFAULTS)
    o.update(opts or {})
    area = cell * cell
    def width(r):
        return min(max(n[0] for n in r) - min(n[0] for n in r), max(n[1] for n in r) - min(n[1] for n in r)) * cell + cell

    def is_open(r):
        return sum(1 for n in r if columns[(n[0], n[1])][n[2]][1] is None) * 2 > len(r)
    keep = [r for r in room_list if len(r) * area >= o["min_room_m2"] and width(r) >= o["min_width_m"]
            and not is_roof(columns, r)]
    keep = reachable(columns, room_list, keep, o["climb_m"])
    if not keep:
        return []
    ox, oy = origin
    cx = lambda n: ox + (n[0] + 0.5) * cell
    cy = lambda n: oy + (n[1] + 0.5) * cell
    floor = lambda n: columns[(n[0], n[1])][n[2]][0]
    ceil = lambda n: columns[(n[0], n[1])][n[2]][1]

    def tiles_for(r, spacing):
        xs, ys = [cx(n) for n in r], [cy(n) for n in r]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        nx = max(1, math.ceil((x1 - x0 + cell) / spacing - 1e-9))
        ny = max(1, math.ceil((y1 - y0 + cell) / spacing - 1e-9))
        tw, th = (x1 - x0 + cell) / nx, (y1 - y0 + cell) / ny
        t = {}
        for n in r:
            i = min(int((cx(n) - x0 + cell / 2) / tw), nx - 1)
            j = min(int((cy(n) - y0 + cell / 2) / th), ny - 1)
            t.setdefault((i, j), []).append(n)
        out = [v for v in t.values() if len(v) * area >= o["min_room_m2"] / 4]
        return out or [max(t.values(), key=len)]

    spacing = float(o["spacing_m"])
    while True:
        plan = [(r, tiles_for(r, spacing * (o["open_spacing_m"] / o["spacing_m"] if is_open(r) else 1.0))) for r in keep]
        if sum(len(t) for _, t in plan) <= o["max_probes"] or spacing > 1e4:
            break
        spacing *= 1.25
    rows = []
    for ri, (r, tiles) in enumerate(plan):
        fl = [floor(n) for n in r]
        cs = [ceil(n) for n in r]
        open_room = is_open(r)
        rf = min(fl)
        rc = (_median([c for c in cs if c is not None]) if not open_room else None)
        rtop = rc if rc is not None else _median(fl) + o["open_m"]
        par_lo = [min(cx(n) for n in r) - cell / 2, min(cy(n) for n in r) - cell / 2, rf - 0.05]
        par_hi = [max(cx(n) for n in r) + cell / 2, max(cy(n) for n in r) + cell / 2, rtop]
        for ti, t in enumerate(tiles):
            mx = sum(cx(n) for n in t) / len(t)
            my = sum(cy(n) for n in t) / len(t)
            best = min(t, key=lambda n: (cx(n) - mx) ** 2 + (cy(n) - my) ** 2)
            f = floor(best)
            c = ceil(best)
            head = (c - f) if c is not None else o["open_m"]
            pz = f + min(o["eye_m"], 0.6 * head)
            tf = min(floor(n) for n in t)
            tcs = [ceil(n) for n in t if ceil(n) is not None]
            ttop = max(tcs) if tcs and not open_room else max(floor(n) for n in t) + o["open_m"]
            rows.append({
                "name": "auto_room%d_%d" % (ri, ti), "source": "auto", "room": ri, "open": open_room,
                "position": [cx(best), cy(best), pz],
                "influence": {"shape": "box", "min": [min(cx(n) for n in t) - cell / 2, min(cy(n) for n in t) - cell / 2, tf - 0.05],
                              "max": [max(cx(n) for n in t) + cell / 2, max(cy(n) for n in t) + cell / 2, ttop]},
                "parallax": {"shape": "box", "min": list(par_lo), "max": list(par_hi)},
                "room_m2": round(len(r) * area, 2),
            })
    return rows


def to_viewer(rows):
    """Rows (Blender frame) -> probes_blender.json "probes" entries (glTF frame): name, source, position, min / max (the
    influence box), parallax {min, max}; plus room / open for the automatic ones."""
    out = []
    for r in rows:
        lo, hi = to_gltf_box(r["influence"]["min"], r["influence"]["max"])
        plo, phi = to_gltf_box(r["parallax"]["min"], r["parallax"]["max"])
        e = {"name": r["name"], "source": r["source"], "type": "box",
             "position": [round(v, 4) for v in to_gltf_point(r["position"])],
             "min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi],
             "parallax": {"min": [round(v, 4) for v in plo], "max": [round(v, 4) for v in phi]}}
        for k in ("room", "open", "room_m2"):
            if k in r:
                e[k] = r[k]
        out.append(e)
    return out


def validate_probes(rows):
    """Problems of a sidecar `probes` block (Blender frame rows; empty list = valid)."""
    errs = []
    if not isinstance(rows, list):
        return ["probes must be a list"]
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            errs.append("probes[%d] is not an object" % i)
            continue
        if r.get("source") not in ("authored", "auto"):
            errs.append("probes[%d]: source must be authored or auto" % i)
        p = r.get("position")
        if not (isinstance(p, list) and len(p) == 3 and all(isinstance(v, (int, float)) for v in p)):
            errs.append("probes[%d]: position must be 3 numbers" % i)
        for k in ("influence", "parallax"):
            b = r.get(k)
            if not (isinstance(b, dict) and len(b.get("min") or []) == 3 and len(b.get("max") or [])== 3
                    and all(lo <= hi for lo, hi in zip(b["min"], b["max"]))):
                errs.append("probes[%d]: %s needs min <= max (3 numbers each)" % (i, k))
    return errs


# ---------- planar mirrors (Docs/PLAN_BLENDER_BAKE.md "Vol3 with the owner's render settings", 5.) ----------
# A Blender scene's mirror (a flat, smooth, metallic surface) becomes a "planar" entry of probes_blender.json, the same
# record as a PlanarReflection actor in probes.json (probes_export.py): the viewer (mirrors.js) finds the mirror's mesh
# there and draws a real-time planar reflection in its place. One extra scene render per mirror per frame (per eye in
# VR), so the largest MIRROR_MAX only. Measured on Vol3: the bedroom mirror (metallic 1, roughness 0.1) -1.7 stops
# without it, against the Lightmass route's planar reflection.
MIRROR_METALLIC = 0.9           # at least (mirrors.js: >= 0.9)
MIRROR_ROUGHNESS = 0.1          # at most (mirrors.js finds <= 0.15; chrome trim at 0.15 stays a probe reflection)
MIRROR_MIN_M2 = 0.05            # mirrors.js: area >= 0.05
MIRROR_FLAT_M = 0.02            # every face centre within this of the plane (metres)
MIRROR_ALIGN = 0.98             # |area-weighted mean normal|: all faces facing one way
MIRROR_MAX = 4


def mirror_material(metallic, roughness):
    """A material is mirror-like: metallic >= MIRROR_METALLIC and roughness <= MIRROR_ROUGHNESS (None = driven by a
    texture: not a mirror).  1e-4 of slack: Blender stores 0.1 as 0.10000000149."""
    return (metallic is not None and roughness is not None and metallic >= MIRROR_METALLIC - 1e-4
            and roughness <= MIRROR_ROUGHNESS + 1e-4)


def mirror_plane(centres, normals, areas):
    """The plane of a set of faces (world, metres): {position, normal, area_m2} when they are one flat mirror (aligned
    normals, centres on one plane, area >= MIRROR_MIN_M2), else None.  Pure."""
    tot = float(sum(areas))
    if tot < MIRROR_MIN_M2 or not centres:
        return None
    n = [sum(a * v[i] for a, v in zip(areas, normals)) / tot for i in range(3)]
    ln = math.sqrt(sum(x * x for x in n))
    if ln < MIRROR_ALIGN:
        return None
    n = [x / ln for x in n]
    c = [sum(a * p[i] for a, p in zip(areas, centres)) / tot for i in range(3)]
    if max(abs(sum((p[i] - c[i]) * n[i] for i in range(3))) for p in centres) > MIRROR_FLAT_M:
        return None
    return {"position": c, "normal": n, "area_m2": tot}


def to_viewer_planar(rows):
    """Mirror rows (Blender frame) -> probes_blender.json "planar" entries (glTF frame, as probes.json's), largest
    MIRROR_MAX first."""
    out = []
    for r in sorted(rows, key=lambda r: -r["area_m2"])[:MIRROR_MAX]:
        out.append({"name": r["name"], "source": "blender", "material": r.get("material"),
                    "position": [round(v, 5) for v in to_gltf_point(r["position"])],
                    "normal": [round(v, 6) for v in to_gltf_point(r["normal"])],
                    "area_m2": round(r["area_m2"], 4)})
    return out
