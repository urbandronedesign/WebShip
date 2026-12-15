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
check(not p and o["budget"] == "auto" and o["max_drop"] == 2 and o["margin_drop"] == 0 and o["repack"], "defaults: %s" % p)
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

# --- the automatic budget (2b): per tier, the knee of the error curve under the caps; Quest derived from desktop
import random
tiers = T.tiers_from(None)
check(T.tiers_from({"quest": {"resident_mb": 48}})["quest"]["resident_mb"] == 48.0, "tier overrides")
for bad in ({"vr": {}}, {"quest": {"nope": 1}}, {"quest": {"max_tex": 0}}):
    try:
        T.tiers_from(bad)
        check(False, "a bad tier override is refused: %s" % bad)
    except ValueError:
        pass
lq, ld = T.lambda_min(tiers["quest"]), T.lambda_min(tiers["desktop"])
check(lq > 0 and ld > 0, "prices per byte: desktop %.4g, quest %.4g" % (ld, lq))
check(T.useful_ceiling([100.0] * 10, [1.0] * 10, hi=4096) == 128, "useful ceiling: 100 px per UV unit -> 128 texels")
check(T.useful_ceiling([100.0] * 10, [1.0] * 10, hi=64) == 64, "useful ceiling: capped")


def surface(rng, side_m, dist_m, contrast, theta):
    """A synthetic placement: candidates over a square of side_m seen from dist_m (D = 1 / (dist theta)), light
    complexity contrast stops / m; samples (w, x1, chart) as texel_density.error_at takes them."""
    out = []
    n = 64
    for _ in range(n):
        d = dist_m * (1.0 + rng.random())
        D = 1.0 / (d * theta)
        a = side_m * side_m / n
        out.append((a * (contrast + 0.1) * D, side_m * D, 0))
    return out


def scene(n_rooms, far=0, seed=1):
    rng = random.Random(seed)
    th = T.DEFAULTS["theta_px"]
    pl = []
    for _ in range(n_rooms):          # a room: 4 walls, floor, ceiling, a lamp's falloff on one wall, a few props
        pl += [surface(rng, 4.0, 2.5, 0.2, th) for _ in range(5)] + [surface(rng, 4.0, 2.0, 3.0, th)]
        pl += [surface(rng, 0.6, 1.5, 1.0, th) for _ in range(8)]
    pl += [surface(rng, 40.0, 60.0, 0.1, th) for _ in range(far)]   # a site's far ground and facades
    return pl


def budget_of(pl, tier_name="desktop", tiers_=tiers):
    rs = T.levels(4, 4096)
    tb = [T.error_table(x, rs) for x in pl]
    tier = tiers_[tier_name]
    k = T.DEFAULTS["theta_px"] / T.theta_of(tier)
    tb_t = [T.error_table([(w, x1 * k, c) for w, x1, c in x], rs) for x in pl]
    ceils = [max(16, T.useful_ceiling([x1 * k for _, x1, _ in x], [w for w, _, _ in x], hi=2048)) for x in pl]
    floors = [16] * len(pl)
    bpt = T.bytes_per_texel()
    res, info = T.allocate_auto(tb_t, floors, ceils, bpt, T.lambda_min(tier), tier["resident_mb"] * 2 ** 20,
                                int(tier["max_atlases"] * 2048 * 2048 * T.PACK_FILL))
    return res, info, tb_t, floors, ceils


small, apart, site = scene(1), scene(6), scene(6, far=40)
rs_s, i_s, _, _, _ = budget_of(small)
rs_a, i_a, tb_a, fl_a, ce_a = budget_of(apart)
rs_x, i_x, _, _, _ = budget_of(site)
check(i_s["stop"] == "knee" and i_s["texels"] < i_a["texels"] < i_x["texels"],
      "budgets scale with the scene: room %d, apartment %d, site %d texels (%s / %s / %s)"
      % (i_s["texels"], i_a["texels"], i_x["texels"], i_s["stop"], i_a["stop"], i_x["stop"]))
check(all(r <= c for r, c in zip(rs_a, ce_a)), "never over the useful ceiling")
lamp = [r for i, r in enumerate(rs_a) if i % 14 == 5]
plain = [r for i, r in enumerate(rs_a) if i % 14 == 0]
check(min(lamp) >= max(plain), "the lamp's lit wall gets at least what a plain wall gets: %s vs %s" % (lamp, plain))
tight = T.tiers_from({"desktop": {"resident_mb": 4}})
_, i_c, _, _, _ = budget_of(site, "desktop", tight)
check(i_c["stop"].startswith("cap") and i_c["resident_mb"] <= 4.0, "a cap stops it: %s" % i_c)
# Quest derived from desktop by the error curve: under its cap, every chart at most desktop's, the cheapest lowered
qt = T.tiers_from({"quest": {"resident_mb": 3}})["quest"]
kq = T.DEFAULTS["theta_px"] / T.theta_of(qt)
tq = [T.error_table([(w, x1 * kq, c) for w, x1, c in x], T.levels(4, 4096)) for x in apart]
rq, iq = T.derive_tier(tq, rs_a, fl_a, [min(c, 2048) for c in ce_a], T.bytes_per_texel(), T.lambda_min(qt),
                       qt["resident_mb"] * 2 ** 20, 10 ** 9)
check(iq["resident_mb"] <= 3.0 and all(q <= d for q, d in zip(rq, rs_a)) and iq["halvings"] > 0,
      "Quest derived under its cap: %s" % iq)
uniform = [max(f, d // 2) for d, f in zip(rs_a, fl_a)]
eq = sum(t[r] for t, r in zip(tq, rq))
eu = sum(t[r] for t, r in zip(tq, uniform))
tex_u = sum(r * r for r in uniform)
check(iq["texels"] <= tex_u or eq <= eu, "derived by the error curve beats a uniform halving at the same or less memory")

print("WEBSHIP_TEXEL_DENSITY_TEST %s (%d failed)" % ("FAIL" if fails else "PASS", len(fails)))
sys.exit(1 if fails else 0)
