"""Lightmap density equalisation (webship/lightmap_density.py), pure Python, no Unreal. Run with the engine Python:

    python Tests/test_lightmap_density.py

Covers the measure (the Lightmap Density view's formula on synthetic triangles, its colour ramp), the solver under each
constraint, the texel-budget loop, the spread flag, a simulated measure -> solve -> apply -> re-measure loop and the
report. The Unreal half (reading components, writing overrides, repacking) is exercised by tm-step -Step density.
"""

import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import lightmap_density as ld, profiles  # noqa: E402

THR = ld.thresholds()                     # engine defaults: 0 / 20 / 80 texels per metre
CFG = {"min_lightmap_resolution": 32, "lightmap_max": 1024, "texel_budget_m": {"web": 24}}


def quad(w_cm, h_cm, u0=0.0, v0=0.0, u1=1.0, v1=1.0, z=0.0):
    """Two triangles of a w x h cm rectangle and its lightmap UV rectangle: (uvs, pos)."""
    p = [(0, 0, z, w_cm, 0, z, w_cm, h_cm, z), (0, 0, z, w_cm, h_cm, z, 0, h_cm, z)]
    q = [(u0, v0, u1, v0, u1, v1), (u0, v0, u1, v1, u0, v1)]
    return q, p


def item(key, u50, res, **kw):
    it = {"key": key, "label": key, "u50": u50, "res": res, "instances": 1, "mesh_min": None, "gen_uvs": False}
    it.update(kw)
    return it


# ---------------------------------------------------------------------------------------------------- measure

def test_engine_thresholds_per_metre():
    assert THR == {"min": 0.0, "ideal": 20.0, "max": 80.0}, THR
    bb, ab = ld.colour_bounds(THR)
    assert abs(bb - 20 / math.sqrt(2)) < 1e-9 and abs(ab - math.sqrt((400 + 6400) / 2)) < 1e-9, (bb, ab)
    assert ld.thresholds({"ideal": 0.3})["ideal"] == 30.0


def test_formula_on_a_unit_square():
    """1 m x 1 m covering the whole UV square: one effective texel of resolution = 1 texel/m; at res 34 the engine
    drops 2 padding texels, so 32 texels/m."""
    uvs, pos = quad(100, 100)
    pairs = ld.unit_densities(uvs, pos)
    assert len(pairs) == 2 and all(abs(u - 1.0) < 1e-9 and abs(a - 0.5) < 1e-9 for u, a in pairs), pairs
    prof = ld.profile(pairs)
    m = ld.measure(prof, 34, THR)
    assert abs(m["d50"] - 32.0) < 1e-9 and m["spread"] == 1.0, m
    # a quarter of the UV square: texel area / 4 -> linear density / 2
    uvs, pos = quad(100, 100, 0, 0, 0.5, 0.5)
    assert abs(ld.measure(ld.profile(ld.unit_densities(uvs, pos)), 34, THR)["d50"] - 16.0) < 1e-9


def test_world_scale_is_applied_to_edges():
    """Scale (2, 1, 1) doubles the area of a quad in the XY plane (u / sqrt 2); scale (1, 1, 5) leaves it alone (the
    quad has no Z extent): the area follows the edges, not the scale's product."""
    uvs, pos = quad(100, 100)
    u2 = ld.profile(ld.unit_densities(uvs, pos, (2, 1, 1)))["u50"]
    assert abs(u2 - 1 / math.sqrt(2)) < 1e-9, u2
    u5 = ld.profile(ld.unit_densities(uvs, pos, (1, 1, 5)))["u50"]
    assert abs(u5 - 1.0) < 1e-9, u5


def test_colour_ramp_matches_the_shader():
    assert ld.tint(20, THR) == (0.0, 1.0, 0.0)
    assert ld.tint(0, THR) == (0.0, 0.0, 1.0)
    assert ld.tint(80, THR) == (1.0, 0.0, 0.0) and ld.tint(500, THR) == (1.0, 0.0, 0.0)   # clamped at max
    r, g, b = ld.tint(40, THR)                  # squared: (1600 - 400) / (6400 - 400) = 0.2 red
    assert abs(r - 0.2) < 1e-9 and abs(g - 0.8) < 1e-9 and b == 0, (r, g, b)
    assert [ld.colour(d, THR) for d in (5, 14, 15, 20, 40, 58, 59, 200)] == \
        ["blue", "blue", "green", "green", "green", "green", "red", "red"]


def test_degenerate_triangles():
    """No world area: left out (no pixel). No UV area: kept at u 0 (blue), and counted in zero_share."""
    uvs, pos = quad(100, 100)
    uvs.append((0.5, 0.5, 0.5, 0.5, 0.5, 0.5))
    pos.append((0, 0, 0, 100, 0, 0, 0, 100, 0))
    uvs.append((0, 0, 1, 0, 0, 1))
    pos.append((0, 0, 0, 0, 0, 0, 0, 0, 0))
    prof = ld.profile(ld.unit_densities(uvs, pos))
    assert abs(prof["area_m2"] - 1.5) < 1e-9 and abs(prof["zero_share"] - 1 / 3) < 1e-9, prof["zero_share"]
    sh = ld.area_shares(prof, 34, THR)
    assert abs(sh["blue"] - 1 / 3) < 1e-9 and abs(sh["green"] - 2 / 3) < 1e-9 and sh["red"] == 0, sh


def test_area_shares_and_spread_of_a_two_part_mesh():
    """Half the surface at 4x the UV area per m2 of the other half: density 2x apart; P90 / P10 = 2."""
    a_uv, a_pos = quad(100, 100, 0, 0, 0.5, 0.5)            # u = 0.5
    b_uv, b_pos = quad(100, 100, 0.5, 0, 1.0, 1.0, z=50)   # 0.5 x 1 of UV on 1 m2: u = sqrt(0.5)
    prof = ld.profile(ld.unit_densities(a_uv + b_uv, a_pos + b_pos))
    m = ld.measure(prof, 34, THR)
    assert abs(m["d10"] - 16) < 1e-9 and abs(m["d90"] - 32 / math.sqrt(2)) < 1e-9, m
    assert abs(m["spread"] - math.sqrt(2)) < 1e-9
    sh = ld.area_shares(prof, 30, THR)                     # 28 x 0.5 = 14 (blue), 28 x 0.707 = 19.8 (green)
    assert abs(sh["blue"] - 0.5) < 1e-9 and abs(sh["green"] - 0.5) < 1e-9, sh


# ------------------------------------------------------------------------------------------------------ solve

def test_solve_lands_on_the_target_in_multiples_of_four():
    # u 0.1 texels/m per texel: 20 texels/m needs 200 effective texels = res 202 -> 200 or 204: 204 gives 20.2
    res, c = ld.solve_res(0.1, 20.0, 32, 1024)
    assert res % 4 == 0 and c is None and abs(ld.effective(res) * 0.1 - 20) <= 0.4, res
    r = ld.decide(item("a", 0.1, 64), 20.0, CFG)
    assert r == {"res": res, "pin": None}, r


def test_in_band_is_left_alone():
    r = ld.decide(item("a", 0.1, 180), 20.0, CFG)         # 17.8 texels/m: inside 14-28
    assert r == {"res": 180, "pin": None}, r


def test_constraints_pin():
    # far too dense even at the minimum: 32 res, u 10 -> 300 texels/m
    assert ld.decide(item("small", 10.0, 128), 20.0, CFG) == {"res": 32, "pin": "lightmap_min"}
    # the mesh's own packing (engine-generated UVs for 64) holds it at 64
    assert ld.decide(item("packed", 10.0, 128, mesh_min=64, gen_uvs=True), 20.0, CFG) == {"res": 64, "pin": "mesh_min"}
    # ... but not when the engine does not generate its UVs (its packing is not for a grid)
    assert ld.decide(item("own_uvs", 10.0, 128, mesh_min=64, gen_uvs=False), 20.0, CFG)["res"] == 32
    # far too coarse even at the maximum
    assert ld.decide(item("huge", 0.001, 512), 20.0, CFG) == {"res": 1024, "pin": "lightmap_max"}
    # a clamp that still lands in the band is not a pin
    r = ld.decide(item("edge", 0.5, 128), 20.0, {**CFG, "min_lightmap_resolution": 48})  # wants 44; 46 x 0.5 = 23
    assert r == {"res": 48, "pin": None}, r
    # no UV area at all: nothing to solve
    assert ld.decide(item("flat", 0.0, 64), 20.0, CFG) == {"res": 64, "pin": "no_uv_area"}
    # lightmap_min wins over min_lightmap_resolution (an owner's lighting value)
    assert ld.limits({}, {"lightmap_min": 16, "min_lightmap_resolution": 32}) == (16, 1024, "lightmap_min")


def test_collapsed_layout_is_not_sized():
    """SUITE_1's sofa: lightmap UVs covering 0.2 % of the map. A resolution cannot make it green (1024 gives 11.7
    texels/m) and would cost 64x the texels: left at its resolution, pinned uv_collapsed, flagged for new UVs."""
    uvs, pos = quad(300, 300, 0, 0, 0.045, 0.045)           # 0.2 % of the UV square on 9 m2
    prof = ld.profile(ld.unit_densities(uvs, pos))
    assert abs(prof["uv_area"] - 0.045 ** 2) < 1e-12, prof["uv_area"]
    it = item("sofa", prof["u50"], 128, uv_area=prof["uv_area"])
    assert ld.decide(it, 20.0, CFG) == {"res": 128, "pin": "uv_collapsed"}
    rows = ld.measure_rows([{"key": "sofa", "label": "sofa", "prof": "p", "res": 128}], {"p": prof}, THR, 20.0)
    assert rows[0]["collapsed"] and ld.needs_uvs(rows[0]) and rows[0]["colour"] == "blue", rows[0]


def test_backdrops_leave_the_area_shares():
    """A 32 km2 ground plane (SUITE_1's Starting_Ground) would be 99.99 % of the area: counted, not area-weighted."""
    big = {"colour": "blue", "shares": {"blue": 1.0, "green": 0.0, "red": 0.0}, "area_m2": 3.2e7, "in_band": False,
           "pin": "lightmap_max"}
    wall = {"colour": "green", "shares": {"blue": 0.0, "green": 1.0, "red": 0.0}, "area_m2": 30.0, "in_band": True}
    s = ld.summary([big, wall], THR)
    assert s["backdrops"] == 1 and s["area_share"]["green"] == 1.0 and s["count"]["blue"] == 1, s


def test_budget_lowers_the_target_until_within():
    items = [item(f"c{i}", 0.02, 64) for i in range(100)]          # each wants 1004 at 20 texels/m
    p = ld.plan(items, 20.0, {**CFG, "texel_budget_m": {"web": 24}})
    assert p["total"] > 24e6 and not p["within"] or p["within"]
    # 100 x 1004^2 = 100.8 M > 24 M: the target must come down to about 20 x sqrt(24 / 100.8) ~ 9.8
    assert p["within"] and p["total"] <= 24e6, p["total"]
    assert p["steps"] and p["target"] < 20.0 and p["target"] > 20 * ld.TARGET_FLOOR, (p["target"], p["steps"])
    assert all(r % 4 == 0 for r in p["res"].values())
    # within budget from the start: the requested target, no step
    q = ld.plan(items[:2], 20.0, CFG)
    assert q["target"] == 20.0 and not q["steps"] and q["within"]


def test_budget_stops_when_everything_is_pinned():
    items = [item(f"s{i}", 50.0, 32) for i in range(30000)]       # all at lightmap_min: 30.7 M > 24 M, cannot shrink
    p = ld.plan(items, 20.0, CFG)
    assert not p["within"] and p["total"] == 30000 * 32 * 32 and len(p["steps"]) <= 1, (p["total"], p["steps"])


def test_spread_flag():
    a_uv, a_pos = quad(100, 100, 0, 0, 0.1, 0.1)              # u 0.1
    b_uv, b_pos = quad(100, 100, 0.1, 0, 1.0, 1.0, z=50)      # u ~0.95
    profs = {"p": ld.profile(ld.unit_densities(a_uv + b_uv, a_pos + b_pos))}
    rows = ld.measure_rows([{"key": "k", "label": "k", "prof": "p", "res": 64}], profs, THR, 20.0,
                           spread_max=ld.spread_limit({}))
    assert ld.spread_limit({}) == 2.0 and ld.spread_limit({"density_spread_max": 3}) == 3.0
    assert rows[0]["spread_flag"] and rows[0]["spread"] > 9, rows[0]


# ------------------------------------------------------------------------------------------------------- loop

def _simulate(items, profs, target, cfg, passes=ld.MAX_ITER):
    """The equalise() loop without Unreal: apply = write the planned res into the item."""
    log = []
    for n in range(1, passes + 1):
        for it in items:
            it["u50"] = profs[it["prof"]]["u50"]
        p = ld.plan(items, target, cfg)
        changed = sum(1 for it in items if p["res"][it["key"]] != it["res"])
        for it in items:
            it["res"] = p["res"][it["key"]]
        rows = ld.measure_rows(items, profs, THR, p["target"], pins=p["pin"])
        log.append((n, changed, ld.summary(rows, THR)))
        if not changed or ld.converged(rows):
            return rows, log, p
    return rows, log, p


def test_loop_converges_and_reports():
    """A room: a floor at 64 (blue), a cabinet at 512 (red), a frame too small for the minimum (red, pinned), a wall
    already green. One pass fixes the first two, the second changes nothing; the report is written."""
    def prof_of(w, h, uv=1.0):
        q, p = quad(w, h, 0, 0, uv, uv)
        return ld.profile(ld.unit_densities(q, p))
    profs = {"floor": prof_of(500, 400), "cab": prof_of(80, 200, 0.7), "frame": prof_of(20, 30), "wall": prof_of(400, 250)}
    items = [{"key": k, "label": k, "mesh_name": k, "prof": k, "res": r, "instances": 1, "mesh_min": None,
              "gen_uvs": False, "u50": 0.0} for k, r in (("floor", 64), ("cab", 512), ("frame", 64), ("wall", 72))]
    before = ld.measure_rows(items, profs, THR, 20.0)
    assert [r["colour"] for r in before] == ["blue", "red", "red", "green"], [(r["label"], r["d50"]) for r in before]
    rows, log, p = _simulate(items, profs, 20.0, CFG)
    assert ld.converged(rows), [(r["label"], r["d50"], r["pin"]) for r in rows]
    by = {r["label"]: r for r in rows}
    assert by["floor"]["in_band"] and by["cab"]["in_band"] and by["wall"]["res"] == 72, by
    assert by["frame"]["pin"] == "lightmap_min" and by["frame"]["res"] == 32
    assert log[0][1] == 3 and len(log) <= 2, log                   # floor, cab, frame moved; nothing after
    after = ld.summary(rows, THR)
    assert after["count"]["blue"] == 0 and after["in_band"] == 3 and after["pinned"] == 1, after
    result = {"world": "/Game/Test", "thresholds": THR, "thresholds_source": "engine defaults", "requested": 20.0,
              "target": p["target"], "target_source": "test", "band": list(ld.BAND), "limits": [32, 1024],
              "spread_max": 2.0, "budget_m": 24, "budget_steps": [], "texels_before": 1, "texels_after": 1,
              "texels_fixed": 0, "before": ld.summary(before, THR), "after": after, "rows_before": before,
              "rows_after": rows, "iterations": [{"n": n, "target": 20.0, "changed": c, "repacked": 0, "summary": s,
                                                   "texels": 1} for n, c, s in log],
              "by_class": {}, "outcome": "test", "skipped": {"instanced": 0}}
    with tempfile.TemporaryDirectory() as d:
        path = ld.write_report(str(Path(d) / "lightmap_density.md"), result)
        text = Path(path).read_text(encoding="utf-8")
    assert "## Before / after" in text and "| After | 4 | 0 |" in text and "lightmap_min: 1" in text, text[:1500]


def test_view_sizing_silences_the_class_bands():
    """After the density step (density_sizing "view") the audit's class-band rule proposes no resize: on the SUITE_1
    copy an audit after the equalisation proposed 240 resizes back to the bands before this guard."""
    from webship import bake_budget, bake_rules
    ctx = bake_rules.load(str(ROOT / "Tests" / "fixtures" / "bake_facts_mini.json"),
                          profiles.bake_settings("interior", overrides={}))
    ctx.components.append({**ctx.components[0], "label": "Floor_Coarse"})
    base = len(bake_budget.rule_density(ctx))
    ctx.cfg = {**ctx.cfg, "density_sizing": "view"}
    assert bake_budget.rule_density(ctx) == [], base
    p = bake_budget.plan_texel_budget(ctx, "web")
    assert p["rows"] == [] and p["current_m"] == p["after_m"], p


def test_profiles_carry_the_density_keys():
    for name in profiles.names():
        b = profiles.load(name)["bake"]
        assert b["density_band"] == [0.7, 1.4] and b["density_target"] is None and b["density_spread_max"] is None, name
        assert b["density_sizing"] == "class", name
    s = profiles.bake_settings("interior", overrides={"density_target": 25})
    assert s["density_target"] == 25


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
