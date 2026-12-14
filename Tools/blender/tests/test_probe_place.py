"""Pure-Python tests (no bpy) for the probe placement rules (webship_export/probe_place.py, Docs/PLAN_BLENDER_BAKE.md L5).

    python Tools/blender/tests/test_probe_place.py
"""
import importlib.util
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    spec = importlib.util.spec_from_file_location("ws_" + name, os.path.join(HERE, "..", "webship_export", name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pp = load("probe_place")
sc = load("sidecar")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def near(a, b, eps=1e-6):
    return all(abs(x - y) <= eps for x, y in zip(a, b))


# --- frames
check(pp.to_gltf_point([1, 2, 3]) == [1.0, 3.0, -2.0], "Blender (x, y, z) -> glTF (x, z, -y)")
lo, hi = pp.to_gltf_box([0, 1, 2], [4, 5, 6])
check(lo == [0.0, 2.0, -5.0] and hi == [4.0, 6.0, -1.0], "a box keeps min <= max in the glTF frame")

# --- shapes: a probe scaled (2, 1, 1) and turned 90 deg about Z, at (10, 0, 1)
c, s = 0.0, 1.0
M = [[2 * c, -s, 0, 10], [2 * s, c, 0, 0], [0, 0, 1, 1], [0, 0, 0, 1]]
blo, bhi = pp.aabb_of_shape(M, "BOX", 1.5)
check(near(blo, [8.5, -3.0, -0.5]) and near(bhi, [11.5, 3.0, 2.5]), "BOX: the turned, scaled cube's AABB %s %s" % (blo, bhi))
elo, ehi = pp.aabb_of_shape([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], "ELIPSOID", 2.0)
check(near(elo, [-2, -2, -2]) and near(ehi, [2, 2, 2]), "ELIPSOID: a sphere's AABB")
r45 = math.sqrt(0.5)
elo, ehi = pp.aabb_of_shape([[r45, -r45, 0, 0], [r45, r45, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], "BOX", 1.0)
check(near(ehi, [2 * r45, 2 * r45, 1]), "BOX turned 45 deg: its AABB grows to the diagonal")

row = pp.authored_row("P", M, "BOX", 1.5)
check(row["source"] == "authored" and row["parallax"] == row["influence"], "no custom parallax: the influence")
row = pp.authored_row("P", M, "ELIPSOID", 1.0, True, "BOX", 3.0)
check(row["influence"]["shape"] == "elipsoid" and row["parallax"]["shape"] == "box", "custom parallax kept apart")
check(near(row["parallax"]["max"], [10 + 3 * 1, 3 * 2, 1 + 3]), "parallax distance through the matrix: %s" % row["parallax"]["max"])
check(row["position"] == [10.0, 0.0, 1.0], "position = the matrix's translation")

# --- columns: walkable levels
hits = [3.1, 0.75, 0.0]                               # a roof, a desk top, the floor (top first)
head = {3.1: None, 0.75: 2.3, 0.0: 0.7}               # open sky over the roof, the ceiling over the desk, the desk over the floor
lv = pp.walkable_levels(hits, lambda z: head[z], 1.9)
check(lv == [(3.1, None), (0.75, 3.05)], "only floors with 1.9 m of headroom: %s" % lv)
check(pp.walkable_levels([0.0], lambda z: -1.0, 1.9) == [], "inside a closed solid (a hedge): not walkable")


# --- rooms: a 10 x 4 grid of 1 m cells, a wall between x = 4 and 5 with a door at y = 0
def grid(nx=10, ny=4, z=0.0, ceil=3.0):
    return {(ix, iy): [(z, ceil)] for ix in range(nx) for iy in range(ny)}


cols = grid()
wall = lambda a, b: not ({a[0], b[0]} == {4, 5} and a[1] != 0)
rs = pp.rooms(cols, 0.35, wall)
check(len(rs) == 1, "a door joins the two rooms: %d" % len(rs))
rs = pp.rooms(cols, 0.35, lambda a, b: {a[0], b[0]} != {4, 5})
check(len(rs) == 2 and sorted(len(r) for r in rs) == [20, 20], "a closed wall: two rooms")
step = dict(cols)
for iy in range(4):
    step[(9, iy)] = [(1.0, 3.0)]                       # a 1 m high platform: not a step
check(len(pp.rooms(step, 0.35, lambda a, b: True)) == 2, "floors more than step_m apart do not join")

# --- place: one probe per small room, tiles along a long room, influence = tile, parallax = room
rows = pp.place(cols, pp.rooms(cols, 0.35, lambda a, b: {a[0], b[0]} != {4, 5}), 1.0, {"min_room_m2": 4})
check(len(rows) == 2, "two 5 x 4 m rooms: one probe each: %d" % len(rows))
check(all(abs(r["position"][2] - 1.5) < 1e-9 for r in rows), "eye height over the floor")
r0 = [r for r in rows if r["position"][0] < 5][0]
check(near(r0["parallax"]["min"][:2], [0, 0]) and near(r0["parallax"]["max"][:2], [5, 4]), "parallax = the room's box %s" % r0["parallax"])
check(r0["parallax"]["max"][2] == 3.0 and r0["open"] is False, "the room's ceiling tops the parallax box")
long_cols = grid(nx=20, ny=4)
rows = pp.place(long_cols, pp.rooms(long_cols, 0.35, lambda a, b: True), 1.0, {"spacing_m": 8})
check(len(rows) == 3, "a 20 m room at 8 m spacing: three probes: %d" % len(rows))
check(all(r["influence"]["max"][0] - r["influence"]["min"][0] <= 8.0 + 1e-9 for r in rows), "tiles of at most spacing_m")
check(all(r["parallax"] == rows[0]["parallax"] for r in rows), "every tile shares the room's parallax box")
rows = pp.place(long_cols, pp.rooms(long_cols, 0.35, lambda a, b: True), 1.0, {"spacing_m": 2, "max_probes": 4})
check(len(rows) <= 4, "max_probes: the tiles grow until they fit: %d" % len(rows))

# open ground: the larger open spacing; a roof over a room and a hedge top are dropped
og = {(ix, iy): [(0.0, None)] for ix in range(40) for iy in range(10)}
rows = pp.place(og, pp.rooms(og, 0.35, lambda a, b: True), 1.0, {"spacing_m": 8, "open_spacing_m": 24})
check(len(rows) == 2 and rows[0]["open"], "40 m of open ground at 24 m: two probes: %d" % len(rows))
check(near([rows[0]["parallax"]["max"][2]], [10.0]), "open: the parallax top is open_m over the ground")
roofed = {(ix, iy): [(3.0, None), (0.0, 2.8)] for ix in range(6) for iy in range(6)}
rr = pp.rooms(roofed, 0.35, lambda a, b: True)
rows = pp.place(roofed, rr, 1.0)
check(len(rows) == 1 and rows[0]["position"][2] < 2.0, "the roof over the room is not a room")
hedge = {(ix, iy): [(0.0, None)] for ix in range(10) for iy in range(10)}
for ix in range(10):
    hedge[(ix, 10)] = [(3.0, None)]
    hedge[(ix, 11)] = [(3.0, None)]
rows = pp.place(hedge, pp.rooms(hedge, 0.35, lambda a, b: True), 1.0, {"min_room_m2": 4, "min_width_m": 1.0})
check(len(rows) == 1 and rows[0]["position"][2] < 2.0, "a hedge top 3 m over the lawn cannot be reached: dropped")
narrow = {(0, iy): [(0.0, 3.0)] for iy in range(20)}
check(pp.place(narrow, pp.rooms(narrow, 0.35, lambda a, b: True), 0.5, {"min_width_m": 1.2}) == [],
      "a 0.5 m gap between walls is not a room")

# --- viewer rows and validation
v = pp.to_viewer(pp.place(cols, pp.rooms(cols, 0.35, lambda a, b: True), 1.0))
check(v and v[0]["type"] == "box" and all(lo <= hi for lo, hi in zip(v[0]["min"], v[0]["max"])), "viewer rows: a box, min <= max")
check(v[0]["position"][1] == 1.5, "viewer rows in the glTF frame (eye height on y)")
check(pp.validate_probes(rows) == [], "placer rows validate")
check(pp.validate_probes([{"source": "x", "position": [0, 0], "influence": {}, "parallax": {}}]) != [], "bad rows are caught")
good = {"schema": 1, "blender": "5.3", "scene": "S", "units": {"system": "METRIC", "scale_length": 1.0}, "exported_at": "t",
        "usd": "s.usdc", "objects": {}, "lights": {}, "materials": {}, "cameras": [], "sounds": [], "probes": rows}
check(sc.validate_sidecar(good) == [], "a sidecar with probes validates: %s" % sc.validate_sidecar(good))
good["probes"] = [{"source": "auto"}]
check(any("probes" in e for e in sc.validate_sidecar(good)), "a bad probes block fails the sidecar")

# --- planar mirrors: flat, smooth, metallic
check(pp.mirror_material(1.0, 0.1) and pp.mirror_material(0.95, 0.0) and not pp.mirror_material(1.0, 0.15)
      and not pp.mirror_material(0.5, 0.0) and not pp.mirror_material(None, 0.0), "mirror material: metallic >= 0.9, rough <= 0.1")
quad = ([(0.0, 0.25, 0.5), (0.0, 0.75, 0.5), (0.0, 0.25, 1.5), (0.0, 0.75, 1.5)], [(1.0, 0.0, 0.0)] * 4, [0.25] * 4)
m = pp.mirror_plane(*quad)
check(m and abs(m["area_m2"] - 1.0) < 1e-9 and m["normal"] == [1.0, 0.0, 0.0] and abs(m["position"][1] - 0.5) < 1e-9,
      "a 1 m2 wall mirror facing +X: %s" % m)
check(pp.mirror_plane(quad[0], quad[1], [0.01] * 4) is None, "under 0.05 m2: not a mirror")
check(pp.mirror_plane(quad[0][:2] + [(0.1, 0.25, 1.5), (0.1, 0.75, 1.5)], quad[1], quad[2]) is None, "not flat: not a mirror")
check(pp.mirror_plane(quad[0], [(1, 0, 0), (1, 0, 0), (0, 1, 0), (0, 1, 0)], quad[2]) is None, "a box corner: not a mirror")
vp = pp.to_viewer_planar([dict(m, name="Mirror", material="M")] + [dict(m, name="m%d" % i, area_m2=0.1) for i in range(5)])
check(len(vp) == pp.MIRROR_MAX and vp[0]["name"] == "Mirror" and vp[0]["normal"] == [1.0, 0.0, -0.0]
      and vp[0]["position"] == [0.0, 1.0, -0.5], "viewer planar rows: glTF frame, largest first, capped: %s" % vp[:1])

print("test_probe_place: %s" % ("PASS" if not fails else "FAIL %d" % len(fails)))
sys.exit(1 if fails else 0)
