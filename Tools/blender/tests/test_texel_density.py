"""Pure-Python tests (no bpy, no numpy) for L3, importance-driven texel density (webship_export/texel_density.py,
Docs/PLAN_BLENDER_BAKE.md "L3 texel density"): options, the error model, the greedy allocation, floors / ceilings, the
shelf packer, chart scales, the repack in both UV conventions, and the light bake job's density keys.

    python Tools/blender/tests/test_texel_density.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import light_bake as B  # noqa: E402
from webship_export import texel_density as T  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- options
o, p = T.opts_from(None)
check(not p and o["budget"] == "atlas" and o["max_drop"] == 2 and o["margin_drop"] == 0 and o["repack"], "defaults: %s" % p)
o, p = T.opts_from({"c0": 0.3, "budget": "allocated", "delta_m": [0.01, 1.0], "eye_m": 1.7})
check(not p and o["c0"] == 0.3 and o["budget"] == "allocated" and o["delta_m"] == [0.01, 1.0] and o["eye_m"] == 1.7,
      "overrides: %s %s" % (p, o))
_, p = T.opts_from({"bogus": 1, "budget": "all", "c0": -1, "delta_m": [1, 0]})
for want in ("unknown keys", "budget", "c0", "delta_m"):
    check(any(want in x for x in p), "bad options name %s: %s" % (want, p))
check(T.opts_from([])[1] == ["density_opts must be an object"], "options must be an object")

# --- the error model: g ~ x^2 under a pixel, ~ x over many; error falls as the tile grows; a repack factor > 1 on a chart
# lowers its error like a larger tile
check(abs(T.g(0.01) - 0.0001) < 2e-6 and abs(T.g(100.0) / 100.0 - 1) < 0.02 and T.g(0) == 0, "g")
check(T.levels(4, 64) == [4, 8, 16, 32, 64] and T.levels(16, 64) == [16, 32, 64], "levels")
S = [(2.0, 300.0, 0), (1.0, 50.0, 1)]
tb = T.error_table(S, [16, 32, 64])
check(tb[16] > tb[32] > tb[64] > 0, "error falls with resolution: %s" % tb)
check(abs(T.error_at(S, 32, {0: 2.0, 1: 2.0}) - T.error_at(S, 62)) < 1e-9, "a UV factor 2 on every chart = (r - 2) x 2")

# --- the greedy: the budget is never exceeded, the biggest error drop per texel goes first, a doubling that does not fit
# is skipped and a smaller one can still take the texels
tables = [{4: 10.0, 8: 5.0, 16: 2.0, 32: 1.0}, {4: 3.0, 8: 2.5, 16: 2.4, 32: 2.39}]
res, used, n = T.allocate(tables, [4, 4], [32, 32], 16 + 16 + 48 + 192)
check(res == [16, 4] and used == 272 and n == 2, "greedy spends on the steep placement: %s %s" % (res, used))
res, used, _ = T.allocate(tables, [4, 4], [32, 32], 16 + 16 + 48 + 48)
check(res == [8, 8] and used <= 128, "a doubling that does not fit is skipped, a smaller one is taken: %s %s" % (res, used))
res, used, _ = T.allocate(tables, [8, 4], [8, 32], 10 ** 9)
check(res[0] == 8 and res[1] == 32, "the ceiling holds: %s" % res)
res, used, _ = T.allocate([{4: 1.0, 8: 1.0}], [4], [8], 10 ** 6)
check(res == [4], "no gain, no texels: %s" % res)

# --- floors and ceilings: under the band rule by at most max_drop halvings, never under res_min / 2^margin_drop, never
# under min_res, never over the band rule x 2^max_raise or the atlas
D = dict(T.DEFAULTS)
check(T.bounds(256, 64, D, 2048) == (64, 2048), "floor = band / 4 over res_min: %s" % (T.bounds(256, 64, D, 2048),))
check(T.bounds(64, 64, D, 2048) == (64, 512), "res_min = band: no drop by default: %s" % (T.bounds(64, 64, D, 2048),))
D1 = dict(D, margin_drop=1)
check(T.bounds(64, 64, D1, 2048) == (32, 512), "margin_drop 1: one halving under res_min: %s" % (T.bounds(64, 64, D1, 2048),))
check(T.bounds(32, 32, D1, 2048)[0] == 16 and T.bounds(16, 16, D1, 2048)[0] == 16, "min_res 16")
check(T.bounds(1024, 32, D, 2048) == (256, 2048), "the atlas caps the ceiling: %s" % (T.bounds(1024, 32, D, 2048),))
check(T.bounds(8, 64, D, 2048)[0] == 8, "the floor is never over the band rule (a scaled-down budget)")
check(T.fits([(2048, 2048)], [(2048, 2048)]) and T.fits([(2048, 1024)], [(2048, 2048)])
      and not T.fits([(2048, 2048), (64, 64)], [(2048, 2048)]) and not T.fits([(2048, 2048)], [(2048, 1024), (512, 512)]),
      "fits: no more atlases, no more atlas texels")

# --- the shelf packer: in the square, margin apart, the largest scale
rects = [(0.1, 0.12), (0.9, 0.9), (0.3, 0.05)]
k, corners = T.shelf_pack(rects, 0.01)
boxes = [(x, y, x + w * k, y + h * k) for (x, y), (w, h) in zip(corners, rects)]
check(0.9 < k < 1.2 and all(b[0] >= 0.005 - 1e-9 and b[1] >= 0.005 - 1e-9 and b[2] <= 0.995 + 1e-9 and b[3] <= 0.995 + 1e-9
                            for b in boxes), "packed inside the square with half margins: %s %s" % (k, boxes))
for i in range(len(boxes)):
    for j in range(i + 1, len(boxes)):
        a, b = boxes[i], boxes[j]
        sep = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])
        check(sep >= 0.01 - 1e-9, "boxes %d %d a margin apart: %s" % (i, j, sep))
check(T.shelf_fits(rects, k * 1.05, 0.01) is None, "the binary search found the largest scale")
check(T.shelf_pack([], 0.01) == (0.0, []), "nothing to pack")

# --- chart scales: density ~ (K / A)^(1/3) over the layout's own; the densest 1, none under min_scale; a chart with no
# candidate takes the median
s = T.chart_scales([8.0, 1.0, 0.0], [1.0, 1.0, 1.0], [0.01, 0.01, 0.01], 0.0625)
check(abs(s[0] - 1.0) < 1e-9 and abs(s[1] - 0.5) < 1e-9 and abs(s[2] - 0.5) < 1e-9, "chart scales: %s" % s)
s = T.chart_scales([1.0, 1e-9], [1.0, 1.0], [0.01, 0.01], 0.0625)
check(s[1] == 0.0625, "min_scale: %s" % s)
# the Pavilion's ground: a garden chart of 1 % of the square next to a horizon ring of 79 %
pav = [[0.8997, 0.8751, 0.998, 0.998], [0.002, 0.1042, 0.8958, 0.998]]
xf, k = T.repack_charts(pav, [1.0, 0.0625], 0.004)
check(xf is not None and xf[0][0] > 5.0 and abs(xf[1][0] / xf[0][0] - 0.0625) < 1e-9,
      "the garden chart grows over 5 x, the ring keeps 1/16 of its density: %s" % xf)
for b, (f, ou, ov) in zip(pav, xf):
    lo = T.apply_xf(b[0], b[1], (f, ou, ov))
    hi = T.apply_xf(b[2], b[3], (f, ou, ov))
    check(min(lo) >= 0 and max(hi) <= 1.0 + 1e-9, "repacked chart inside the square: %s %s" % (lo, hi))
g = T.repack_gltf(pav, xf)
for b, c, x in zip(pav, g, xf):
    # the same point mapped in Blender (v up) and in glTF (v down = 1 - v) agrees
    u, v = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    ub, vb = T.apply_xf(u, v, x)
    ug, vg = c["s"] * u + c["o"][0], c["s"] * (1 - v) + c["o"][1]
    check(abs(ub - ug) < 1e-5 and abs((1 - vb) - vg) < 1e-5, "glTF convention of the repack: %s %s" % ((ub, vb), (ug, vg)))
    check(abs(c["box"][1] - (1 - b[3])) < 1e-6 and abs(c["box"][3] - (1 - b[1])) < 1e-6, "glTF box flips v: %s" % c["box"])

# --- movers: the biggest change first, with why
mv = T.movers(["a", "b", "c"], [64, 64, 64], [256, 32, 64], [{"D_mean": 100.0, "C_mean": 2.0}, {}, {}])
check([m["key"] for m in mv] == ["a", "b"] and mv[0]["log2"] == 4.0 and mv[1]["log2"] == -2.0
      and mv[0]["D_px_per_m"] == 100.0, "movers: %s" % mv)

# --- the light bake job: density per preset, the keys checked
check(B.PRESETS["preview"]["density"] == "bands" and B.PRESETS["production"]["density"] == "importance"
      and B.PRESETS["final"]["density"] == "importance", "density per preset")
job, probs = B.job_from({"out_dir": "x", "preset": "production"})
check(not probs and B.density_of(job) == "importance", "production bakes by importance")
job, probs = B.job_from({"out_dir": "x", "preset": "production", "density": "bands"})
check(not probs and B.density_of(job) == "bands", "the job's own density wins")
_, probs = B.job_from({"out_dir": "x", "density": "smart", "density_opts": {"nope": 1}, "views": [{"pos": [1, 2]}]})
for want in ("density 'smart'", "density_opts: unknown keys", "views"):
    check(any(want in x for x in probs), "a bad density job names %s: %s" % (want, probs))
_, probs = B.job_from({"out_dir": "x", "views": [{"pos": [1, 2, 3], "weight": 0.5}], "density_opts": {"c0": 0.2}})
check(not probs, "views and density_opts accepted: %s" % probs)

# --- bake.json: a repack must keep every chart in the square
base = {"schema": B.SCHEMA, "kind": B.KIND, "preset": "production", "samples": 8, "device": {"type": "CPU"},
        "atlases": [{"index": 0, "width": 64, "height": 64, "file": "a.exr"}], "meshes": {"m": {}}, "times": {},
        "texels": {"allocated": 64 * 64}, "warnings": [], "settings": {"atlas_max": 2048}, "uv_set": "wsLightmap"}
row = {"key": "k", "object": "o", "mesh": "m", "atlas": 0, "tile": [0, 0, 64, 64], "res": 64,
       "scale_bias": B.scale_bias(0, 0, 64, 64, 64)["gltf"], "scale_bias_blender": B.scale_bias(0, 0, 64, 64, 64)["blender"]}
ok = {"charts": [{"box": [0, 0, 0.5, 0.5], "s": 1.5, "o": [0.1, 0.1]}, {"box": [0.6, 0.6, 1, 1], "s": 0.2, "o": [0.0, 0.0]}],
      "tol": 0.004}
check(B.validate_bake(dict(base, placements=[dict(row, uv_repack=ok)])) == [], "a valid repack: %s" %
      B.validate_bake(dict(base, placements=[dict(row, uv_repack=ok)])))
bad = {"charts": [{"box": [0, 0, 0.5, 0.5], "s": 2.5, "o": [0.1, 0.1]}, ok["charts"][1]], "tol": 0.004}
check(any("outside" in x for x in B.validate_bake(dict(base, placements=[dict(row, uv_repack=bad)]))),
      "a repack moving a chart out of the square is refused")
check(any("uv_repack" in x for x in B.validate_bake(dict(base, placements=[dict(row, uv_repack={"charts": []})]))),
      "a repack needs charts")

print("WEBSHIP_TEXEL_DENSITY_TEST %s (%d failed)" % ("FAIL" if fails else "PASS", len(fails)))
sys.exit(1 if fails else 0)
