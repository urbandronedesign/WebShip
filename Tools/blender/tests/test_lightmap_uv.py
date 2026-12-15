"""Pure-Python tests (no bpy) for the lightmap UV rules of the add-on (webship_export/lightmap_uv.py,
Docs/PLAN_BLENDER_BAKE.md C1): resolution from the density bands, islands, the texel check, Unreal's UV order.

    python Tools/blender/tests/test_lightmap_uv.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "ws_lightmap_uv", os.path.join(HERE, "..", "webship_export", "lightmap_uv.py"))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def quad(u0, v0, u1, v1, base=0):
    """Two triangles sharing an edge: vertex ids base..base+3."""
    vids = [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    uvs = [(u0, v0, u1, v0, u1, v1), (u0, v0, u1, v1, u0, v1)]
    return vids, uvs


# --- settings
cfg = L.settings_from(None)
check(cfg["lightmap_min"] == 32 and cfg["density_texels_per_m"]["structure"] == [16, 40], "defaults = interior")
c2 = L.settings_from({"bake": {"density_texels_per_m": {"structure": [8, 40], "prop": [4, 16], "foliage": None},
                               "min_lightmap_resolution": 64}})
check(c2["lightmap_min"] == 64 and "foliage" not in c2["density_texels_per_m"], "a profile's bake block: %s" % c2)
check(L.settings_from("exterior")["density_texels_per_m"]["prop"] == [4, 16], "a profile name")
try:
    L.settings_from("nope")
    check(False, "an unknown profile name is refused")
except ValueError:
    pass

# --- band_res: the lighting step's rule (bake_budget.band_res), mirrored
check(L.band_res(32, 10.0, (16, 40), 32, 1024) == 256, "under the band: the smallest power reaching 16/m on 10 m: 256")
check(L.band_res(256, 10.0, (16, 40), 32, 1024) == 256, "inside the band: kept")
check(L.band_res(1024, 10.0, (16, 40), 32, 1024) == 256, "over the band: the largest power under 40/m")
check(L.band_res(256, 1.0, (16, 40), 32, 1024) == 32, "a 1 m placement of a 256 mesh: lowered to 32 (never under min)")

# --- plan_resolution: the largest placement sizes the mesh, the smallest decides the margin
p = L.plan_resolution(100.0, [{"scale_area": 1.0, "size_m": 10.0}], cfg)        # a 10 x 10 m floor
check(p["res"] == 256 and p["res_min"] == 256 and p["class"] == "structure" and p["density"] == 25.6, "a floor: %s" % p)
p = L.plan_resolution(1.0, [{"scale_area": 1.0, "size_m": 1.0}], cfg)            # a 1 m2 prop
check(p["res"] == 32 and p["class"] == "prop", "a 1 m2 prop at the 8-20 band: 32 (min): %s" % p)
p = L.plan_resolution(1.0, [{"scale_area": 16.0, "size_m": 4.0}, {"scale_area": 1.0, "size_m": 1.0}], cfg)
check(p["res"] == 64 and p["res_min"] == 32 and p["placements"] == 2,
      "one mesh placed at 4x and 1x: res for the big one, res_min for the small one: %s" % p)
check(L.plan_resolution(0.0, [], cfg)["res"] == 32, "no surface: the minimum")
check(L.scale_area(2, 2, 2) == 4.0 and L.scale_area(-1, 1, 1) == 1 / 3, "scale_area as bake_rules.comp_facts")

# --- margin: 2 texels of the res - 2 Lightmass bakes
check(abs(L.margin_fraction(64) - 2 / 62) < 1e-12 and L.texels_across(64) == 62, "margin from the padded resolution")

# --- islands
v1, q1 = quad(0.1, 0.1, 0.4, 0.4, 0)
v2, q2 = quad(0.6, 0.6, 0.9, 0.9, 4)
ids = L.islands(v1 + v2, q1 + q2)
check(ids[0] == ids[1] and ids[2] == ids[3] and ids[0] != ids[2], "two quads, two islands: %s" % ids)
seam = L.islands([(0, 1, 2), (0, 2, 3)], [(0.1, 0.1, 0.4, 0.1, 0.4, 0.4), (0.6, 0.6, 0.9, 0.9, 0.6, 0.9)])
check(seam[0] != seam[1], "a shared edge with different UVs (a seam) splits")
copies = L.islands(v1 + [(4, 5, 6), (4, 6, 7)], q1 + q1)
check(copies[0] != copies[2], "a face copy (other vertices, same UVs) is another island")
check(abs(L.uv_area(q1) - 0.09) < 1e-9, "UV area")

# --- the texel check at the resolution Lightmass bakes
far = L.texel_check(q1 + q2, L.islands(v1 + v2, q1 + q2), 64)
check(far["ok"] and far["overlap"] == 0 and far["tight"] == 0 and far["islands"] == 2, "apart: clean: %s" % far)
over = L.texel_check(q1 + q1, L.islands(v1 + [(4, 5, 6), (4, 6, 7)], q1 + q1), 64)
check(not over["ok"] and over["overlap"] > 0, "two islands on one spot: overlap: %s" % over)
# 1/62 apart at 64 (one texel): conservative footprints touch -> no overlap only if a texel separates them
va, qa = quad(0.1, 0.1, 0.3, 0.3, 0)
g = 62.0
vb, qb = quad(0.3 + 0.2 / g, 0.1, 0.5, 0.3, 4)            # 0.2 texel away, inside one texel (18.6 -> 18.8)
part = L.texel_check(qa + qb, L.islands(va + vb, qa + qb), 64)
check(not part["ok"] and part["overlap"] > 0, "a fifth of a texel apart, in one texel: overlap: %s" % part)
vc, qc = quad(0.3 + 2.0 / g, 0.1, 0.5, 0.3, 4)            # the margin: two texels
two = L.texel_check(qa + qc, L.islands(va + vc, qa + qc), 64)
check(two["ok"] and two["tight"] == 0, "two texels apart: clean, not tight: %s" % two)
vd, qd = quad(0.3 + 1.0 / g, 0.1, 0.5, 0.3, 4)            # one texel: clean but tight
one = L.texel_check(qa + qd, L.islands(va + vd, qa + qd), 64)
check(one["overlap"] == 0 and one["tight"] > 0, "one texel apart: no overlap, tight: %s" % one)
fold = L.texel_check([(0.1, 0.1, 0.5, 0.1, 0.5, 0.5), (0.1, 0.1, 0.5, 0.5, 0.5, 0.1)], [0, 0], 64)
check(fold["folds"] > 0 and not fold["ok"], "a layout folded over itself: %s" % fold)
outr = L.texel_check([(0.1, 0.1, 1.2, 0.1, 0.5, 0.5)], [0], 64)
check(outr["out_of_range"] == 1 and not outr["ok"], "outside 0..1")
check(L.texel_check([(0.1, 0.1, 0.1, 0.1, 0.1, 0.1)], [0], 64)["degenerate"] == 1, "no UV area: degenerate")
edge = L.texel_check([(0.0, 0.0, 1.0, 0.0, 1.0, 1.0)], [0], 64)
check(edge["ok"] and edge["covered"] == 62 * 63 // 2, "half the square: the diagonal's texels once: %s" % edge)

stack = L.texel_check([(0.1, 0.1, 0.11, 0.1, 0.11, 0.11), (0.1, 0.1, 0.11, 0.11, 0.11, 0.1)], [0, 0], 32)
check(stack["folds"] > 0 and not stack["ok"], "two stacked sub-texel faces (text glyphs) are caught by the fine grid")
check(abs(far["uv_area"] - 0.18) < 1e-9, "the check reports the UV area")

# --- raising res_min when the margins eat the square
check(L.raise_levels({"res": 32, "res_min": 32}, cfg) == [32, 64, 128], "32 -> up to 4x")
check(L.raise_levels({"res": 512, "res_min": 256}, cfg) == [256, 512, 1024], "capped by lightmap_max")
check(L.raise_levels({"res": 1024, "res_min": 1024}, cfg) == [1024], "nothing above the max")

# --- USD faces -> triangles
vids, quv = L.fan_triangles([4, 3], [0, 1, 2, 3, 2, 1, 4],
                            [(0, 0), (1, 0), (1, 1), (0, 1), (1, 1), (1, 0), (2, 2)])
check(vids == [(0, 1, 2), (0, 2, 3), (2, 1, 4)] and quv[2] == (1.0, 1.0, 1.0, 0.0, 2.0, 2.0), "fan: %s %s" % (vids, quv))

# --- Unreal's UV order (case-insensitive by name): st before wsLightmap
check(L.unreal_uv_order(["wsLightmap", "st"]) == ["st", "wsLightmap"], "st first")
check(L.unreal_uv_order(["wsLightmap", "st", "UVMap_001"]) == ["UVMap_001", "st", "wsLightmap"], "case-sensitive: upper case first")
check(L.unreal_uv_order(["WSLightmap", "st"]) == ["WSLightmap", "st"], "why not WSLightmap: it would be channel 0")
row = L.finish_row({"res": 64, "res_min": 32, "uv_area": 0.4}, ["wsLightmap", "st"])
check(row["channel"] == 1 and row["uv_sets"] == ["wsLightmap", "st"], "finish_row: %s" % row)
sec = L.section({"Cube": row}, {}, cfg)
check(sec["uv_set"] == "wsLightmap" and sec["margin_texels"] == 2 and sec["settings"]["lightmap_min"] == 32, "section")

# --- the order-free layout signature (C3 compares it with the channel Unreal exported) and the cache's hash
sig = L.uv_signature([(0, 0, 1, 0, 0, 1), (1, 0, 1, 1, 0, 1)])
check(sig == {"area": 1.0, "centroid": [0.5, 0.5]}, "unit square: %s" % sig)
check(L.uv_signature([(1, 0, 1, 1, 0, 1), (0, 1, 0, 0, 1, 0)]) == sig, "triangle and corner order do not matter")
check(L.uv_signature([(0.5, 0, 1, 0, 0.5, 1)])["centroid"] == [round(2 / 3, 6), round(1 / 3, 6)], "a triangle's centroid")
check(L.uv_signature([])["area"] == 0, "no triangles")
check(L.uv_hash_of([0.1, 0.2]) == L.uv_hash_of([0.100001, 0.2]) and L.uv_hash_of([0.1, 0.2]) != L.uv_hash_of([0.2, 0.1]),
      "uv_hash_of: 1e-5 grid, loop order matters")
check(L.load_layout_cache(None) is None and L.load_layout_cache(os.path.join(HERE, "nope")) is None, "no cache: None")

# --- C3b: the sidecar row gets the WRITTEN STAGE's areas (subdivision evaluated by the USD writer moves them)
r = L.stage_area_row({"res": 64, "uv_area": 0.12545}, [0.12239])
check(r["uv_area"] == 0.12239 and r["uv_areas"] == [0.12239] and r["layout_area"] == 0.12545, "stage area: %s" % r)
r = L.stage_area_row({"res": 64, "uv_area": 0.2994}, [0.2797, 0.2994])
check(r["uv_areas"] == [0.2797, 0.2994], "two geometries under one name: %s" % r)
check(L.stage_area_row({"uv_area": 0.3}, None) == {"uv_area": 0.3}, "no stage areas: the row as it was")

# --- C3b: the ladder keeps the best clean layout, never the first (a clean layout of UV area 0.0002 was kept for the
#     alphabet, and Unreal's half-float UVs flattened it)
ok = lambda a, tight=0: {"ok": True, "tight": tight, "uv_area": a}
check(L.better_layout(ok(0.098), ok(0.0005)) and not L.better_layout(ok(0.0005), ok(0.098)), "larger area wins")
check(L.better_layout(ok(0.05), ok(0.3, tight=4)), "no tight texel beats a larger tight layout")
check(L.better_layout(ok(0.01), {"ok": False, "tight": 0, "uv_area": 0.9}), "clean beats a folded layout")
check(L.better_layout(ok(0.01), None), "anything beats nothing")
check(L.better_layout(ok(0.12), dict(ok(0.3), same_place=12)), "no stacked coplanar faces beats a larger stacked layout")
check(L.better_layout(dict(ok(0.15), same_place=40), ok(0.0002)), "but never a layout packed to dust (the alphabet)")

# --- C3b: a many-island mesh gets more resolution past raise_levels' cap (its margins, not its size, need texels)
check(L.island_levels(128, 889, cfg) == [256, 512], "889 islands: up to 512: %s" % L.island_levels(128, 889, cfg))
check(L.island_levels(128, 26, cfg) == [], "26 islands: 128 is enough")
check(L.island_levels(512, 100000, cfg)[-1] <= cfg["lightmap_max"], "never over lightmap_max")
# fail fast: the Pavilion garden's jacaranda (509 k leaf islands) can never be clean at lightmap_max; the Classroom's
# alphabet (889) and a 20 k-island mesh still get the whole ladder
check(L.too_many_islands(509298, cfg) and not L.too_many_islands(889, cfg) and not L.too_many_islands(20000, cfg),
      "too_many_islands: %s" % [L.island_need(n) for n in (509298, 889, 20000)])
check(L.too_many_islands(20000, dict(cfg, lightmap_max=512)), "the cap follows lightmap_max")

# --- C3b: overlapping COPLANAR faces in one island (a glyph's overlapping contours) are not folds: one light
tris_uv = [(0.1, 0.1, 0.6, 0.1, 0.1, 0.6), (0.2, 0.2, 0.7, 0.2, 0.2, 0.7)]
flat = [(0.1, 0.1, 0, 0.6, 0.1, 0, 0.1, 0.6, 0), (0.2, 0.2, 0, 0.7, 0.2, 0, 0.2, 0.7, 0)]
lifted = [flat[0], (0.2, 0.2, 0.5, 0.7, 0.2, 0.5, 0.2, 0.7, 0.5)]
c0 = L.texel_check(tris_uv, [0, 0], 64)
c1 = L.texel_check(tris_uv, [0, 0], 64, tri_pos=flat)
c2 = L.texel_check(tris_uv, [0, 0], 64, tri_pos=lifted)
check(c0["folds"] > 0 and not c0["ok"], "no positions: a fold")
check(c1["folds"] == 0 and c1["same_place"] > 0 and c1["ok"], "same place in 3D: not a fold: %s" % c1)
check(c2["folds"] > 0 and not c2["ok"], "the overlap 0.5 apart in 3D: a fold")

# Unreal's collapsed rule: most real triangles without UV area -> not ok (another method lays it out)
good = (0.1, 0.1, 0.4, 0.1, 0.1, 0.4)
sliver = (0.5, 0.5, 0.6, 0.6, 0.7, 0.7)          # collinear: no area
pos = (0, 0, 0, 1, 0, 0, 0, 1, 0)
c1 = L.texel_check([good, sliver, sliver], [0, 1, 2], 64, tri_pos=[pos] * 3)
c2 = L.texel_check([good, good, sliver], [0, 0, 1], 64, tri_pos=[pos] * 3)
check(c1["collapsed"] and not c1["ok"] and not c2["collapsed"], "a mostly-sliver layout reads collapsed: %s %s" % (c1["collapsed"], c2["collapsed"]))

print("WEBSHIP_LIGHTMAP_UV_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
