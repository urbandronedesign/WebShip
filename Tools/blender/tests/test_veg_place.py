"""Pure-Python tests (no bpy, no numpy) for the vegetation irradiance volume's rules (webship_export/veg_place.py,
Docs/PLAN_BLENDER_BAKE.md X2): the frames, the cascades and their growth under the probe budget, the texture layout, the
L1 fit (exact on an L1 field, the sun's share taken out), the encoding round trip, the invalid-probe fill and the
material stem both sides share.

    python Tools/blender/tests/test_veg_place.py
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


vp = load("veg_place")
fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def near(a, b, e=1e-6):
    return abs(a - b) <= e


# frames
check(vp.to_blender((1.0, 2.0, 3.0)) == (1.0, -3.0, 2.0), "glTF -> Blender")
check(vp.to_gltf(vp.to_blender((1.0, 2.0, 3.0))) == (1.0, 2.0, 3.0), "round trip of the frames")

# directions: 14 unit vectors, balanced (their sum is 0)
D = vp.directions()
check(len(D) == 14 and all(near(math.sqrt(sum(c * c for c in d)), 1.0) for d in D), "14 unit directions")
check(all(near(sum(d[a] for d in D), 0.0) for a in range(3)), "balanced directions")

# cascades: the plants' box padded; the fine one inside the play zone and below fine_height_m
cs, info = vp.plan_cascades([-10.0, 0.0, -5.0], [10.0, 8.0, 5.0], {"minX": -4.0, "maxX": 4.0, "minZ": -2.0, "maxZ": 20.0},
                            {"cell_m": 1.0, "fine_cell_m": 0.5, "pad_m": 1.0, "top_pad_m": 0.5, "fine_height_m": 3.0})
check(len(cs) == 2 and info["fine"], "two cascades: %s" % info)
fine, coarse = cs
check(coarse["origin"] == [-11.0, -1.0, -6.0] and coarse["cell"] == [1.0, 1.0, 1.0], "coarse origin = box - pad: %s" % coarse)
check(coarse["dims"] == [23, 11, 13], "coarse covers the padded box (last probe at or past hi): %s" % coarse["dims"])
check(fine["origin"] == [-4.0, -1.0, -2.0] and fine["dims"] == [17, 9, 17], "fine clipped to the play zone and the height: %s" % fine)
check(info["probes"] == vp.count(cs) == 23 * 11 * 13 + 17 * 9 * 17, "probe count")
# no play zone (or one outside the plants): one cascade
cs1, i1 = vp.plan_cascades([0, 0, 0], [4, 2, 4], None)
check(len(cs1) == 1 and not i1["fine"], "no fine cascade without a play zone")
cs2, _ = vp.plan_cascades([0, 0, 0], [4, 2, 4], {"minX": 50, "maxX": 60, "minZ": 0, "maxZ": 4})
check(len(cs2) == 1, "a play zone off the plants: no fine cascade")
# the budget: cells grow x 1.25 until it holds
csb, ib = vp.plan_cascades([0, 0, 0], [100, 10, 100], None, {"cell_m": 0.5, "max_probes": 20000})
check(vp.count(csb) <= 20000 and ib["grown"] > 0 and ib["cell_m"] > 0.5, "budget: %s" % ib)

# positions and layout: i fastest, then k, then j; two slabs per cascade
pos = vp.positions({"origin": [1.0, 2.0, 3.0], "cell": [0.5, 0.5, 0.5], "dims": [2, 2, 3]})
check(len(pos) == 12 and pos[0] == (1.0, 2.0, 3.0) and pos[1] == (1.5, 2.0, 3.0) and pos[2] == (1.0, 2.0, 3.5)
      and pos[6] == (1.0, 2.5, 3.0), "texture order: %s" % pos[:7])
W, H, Dp, offs = vp.layout(cs)
check((W, H, Dp) == (23, 17, 2 * 9 + 2 * 11) and offs == [0, 18], "layout: %s" % (((W, H, Dp), offs),))

# the fit: exact on an L1 field with no sun
to_sun = (0.0, 0.6, 0.8)
rgb0, d0 = [0.30, 0.40, 0.50], [0.2, 0.5, -0.1]
E = [[c * (1.0 + sum(dd * nn for dd, nn in zip(d0, n))) for c in rgb0] for n in D]
rgb, d = vp.fit_probe(E, D)
L0 = sum(c * w for c, w in zip(rgb0, vp.LUMA))
check(all(near(a, b, 2e-3) for a, b in zip(d, d0)), "L1 direction recovered: %s" % d)
check(all(near(a, b, 2e-3) for a, b in zip(rgb, rgb0)), "colour recovered: %s" % rgb)
# ... and with a sun on top, taken out by its visibility
sun = [2.0, 1.9, 1.8]
S = vp.sun_part(D, to_sun, sun, 0.7)
E2 = [[e[c] + s[c] for c in range(3)] for e, s in zip(E, S)]
rgb2, d2 = vp.fit_probe(E2, D, to_sun=to_sun, sun_rgb=sun, v=0.7)
check(all(near(a, b, 2e-3) for a, b in zip(rgb2, rgb0)) and all(near(a, b, 2e-3) for a, b in zip(d2, d0)),
      "the sun's direct share taken out: %s %s" % (rgb2, d2))
# what the viewer evaluates equals the bake along a direction (both terms)
for n in D:
    e = vp.eval_probe(rgb0, d0, 0.7, n, to_sun, sun)
    ref = [E2[D.index(n)][c] for c in range(3)]
    check(all(near(a, b, 1e-9) for a, b in zip(e, ref)), "eval_probe = the bake at %s" % (n,))
# |d| is capped (an L1 can go negative past 1)
E3 = [[max(0.0, 1.0 + 2.0 * n[1])] * 3 for n in D]
_, d3 = vp.fit_probe(E3, D)
check(near(math.sqrt(sum(x * x for x in d3)), vp.DIR_MAX, 1e-9), "|d| capped at DIR_MAX: %s" % d3)
check(vp.fit_probe([[0.0] * 3] * 14, D) == ([0.0, 0.0, 0.0], [0.0, 0.0, 0.0]), "a black probe: no direction")

# encoding round trip: sqrt colour (8 bits), direction, visibility
s0, s1 = vp.encode_probe([0.25, 0.5, 1.0], [0.5, -0.5, 0.0], 0.6, 1.0)
check(s0 == [128, 180, 255, 153] and s1 == [191, 64, 128, 255], "encode: %s %s" % (s0, s1))
r, dd, v = vp.decode_probe(s0, s1, 1.0)
check(near(r[0], 0.25, 3e-3) and near(r[1], 0.5, 3e-3) and near(r[2], 1.0) and near(v, 0.6) and near(dd[0], 0.5, 5e-3),
      "decode: %s %s %s" % (r, dd, v))
# 8-bit steps under 3.6 % of the level down to 5 % of the scale (under 2 % above 15 %)
lv = 0.05
q = round(math.sqrt(lv) * 255)
check(((q + 1) / 255.0) ** 2 / ((q / 255.0) ** 2) - 1 < 0.036, "sqrt steps at 5 %")

# fill: invalid probes take their valid neighbours' mean, ring after ring
dims = (3, 1, 1)
vals = [[1.0], [0.0], [0.0]]
n = vp.fill_invalid([True, False, False], dims, vals)
check(n == 2 and vals == [[1.0], [1.0], [1.0]], "fill rings: %s" % vals)
vals = [[2.0], [0.0], [4.0]]
vp.fill_invalid([True, False, True], dims, vals)
check(vals[1] == [3.0], "fill: the mean of both sides")
check(vp.fill_invalid([False, False], (2, 1, 1), [[0.0], [0.0]]) == 0, "nothing valid: nothing filled")

# the material stem both sides share
check(vp.material_stem("jacaranda_tree.leaves") == "jacaranda_tree_leaves", "stem: %s" % vp.material_stem("jacaranda_tree.leaves"))
for name, stem in (("MI_shrub_02_0_TwoSided", "shrub_02"), ("MI_grass_bermuda_01__Plane_027_0_TwoSided", "grass_bermuda_01"),
                   ("MI_jacaranda_tree_trunk__jakaranda_01_remesh_003_v1_0_TwoSided", "jacaranda_tree_trunk"),
                   ("MI_fern_02_0", "fern_02")):
    check(vp.stem_of_gltf_material(name) == stem, "glTF stem %s -> %s" % (name, vp.stem_of_gltf_material(name)))

st = {"island_tree_02_leaves", "shrub_02"}
check(vp.stem_match("MI_island_tree_02_leaves_v3_0_TwoSided", st) == "island_tree_02_leaves", "stem_match: a variant")
check(vp.stem_match("MI_shrub_02_i2_v1_0_TwoSided", st) == "shrub_02", "stem_match: index + variant")
check(vp.stem_match("MI_marble_v1_0_TwoSided", st) is None, "stem_match: not a plant")

if fails:
    print("WEBSHIP_VEGPLACE_TEST FAIL (%d)" % len(fails))
    sys.exit(1)
print("WEBSHIP_VEGPLACE_TEST PASS")
