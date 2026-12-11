"""Lightmap density equalisation: every lightmapped component into the Lightmap Density view's green band.

Why (owner, 2026-12-11, SUITE_1's Lightmap Density view): walls and ceiling green, but the bed, sofa, rugs and tiles
blue and the armchair, cabinets, shelves and frames red. bake_budget.py sizes by CLASS bands from the mesh surface; it
cannot see a component whose lightmap UVs use a tenth of the map, nor one whose class band is far from the engine's
ideal. This module measures what the view shows, per component, and solves each component's resolution for it.

THE MEASURE (the engine's own formula, read in the 5.9 source; Docs/PLAN_BAKE_AUDIT.md "Density equalisation"):
  LightMapDensityShader.usf    TexCoord = LightMapUV * LightMapResolutionScale * 2 (in texels)
                               Density = |ddx(TexCoord) x ddy(TexCoord)| / |ddx(WorldPos) x ddy(WorldPos)|
                               = texel area per world area (cm2): a SQUARED density, compared with the squares of
                               GEngine->Min/Ideal/MaxLightMapDensity (LightMapDensityRendering.cpp)
  LightMapDensityRendering.cpp LightMapResolutionScale = the component's resolution (x2 in Y for HQ lightmaps,
                               which GetLightMapCoordinates halves back: LocalVertexFactoryCommon.ush), x0.5 for the
                               2x2 grid texture, and the res minus 2 when GLightmassDebugOptions.bPadMappings (on by
                               default: EngineTypes.cpp) - the built path's atlas scale-bias drops the same 2 padding
                               texels (LightMap.cpp), so built and unbuilt read alike
  The colour ramp:             d2 <= ideal2: green = (d2 - min2) / (ideal2 - min2), blue = 1 - green
                               d2 >  ideal2: red = (min(d2, max2) - ideal2) / (max2 - ideal2), green = 1 - red
  Defaults (BaseEngine.ini [/Script/Engine.Engine]): Min 0, Ideal 0.2, Max 0.8 texels per cm = 0, 20, 80 texels/m.
A lightmap UV triangle is affine, so its screen derivatives give exactly its own texel / world area ratio: per
triangle, density = (res - 2) x sqrt(UV area / world area). Reproduced here on the CPU from LOD0's render data (the
lightmap channel, as the bake and the view read it) with the component's world scale; per component, the
world-area-weighted P10 / median / P90.

THE LOOP (equalise): measure -> solve -> apply -> re-measure, at most MAX_ITER times:
  solve      the resolution putting the component's MEDIAN density on the target (the project's IdealLightMapDensity,
             or the profile's / owner's "density_target" in texels/m), only for components outside the band
             (target x density_band, default 0.7-1.4: 0.71 is where the view turns from green to blue); a multiple
             of 4 (StaticMeshComponent::PostEditChangeProperty rounds overrides up to one; no power of two is
             required anywhere in 5.9), within [lightmap_min, lightmap_max] and not under the mesh's
             min_lightmap_resolution when the engine generates its lightmap UVs (charts are packed with gutters for
             that grid: under it neighbours bleed). A component held by a limit is "pinned" (with the limit).
  budget     the predicted total (instances x res2, every lightmapped component) over texel_budget_m["web"]: the
             target is lowered uniformly and the whole level re-solved, until within budget (or the target is a
             quarter of the ideal: then it says so)
  repack     a mesh held by its own min_lightmap_resolution when every component of it wants less: the mesh is
             repacked for the lower grid (bake_rules.act_set_min_lightmap_res, the audit's padding fix) and
             re-measured on the next pass, since the new gutters change its UV areas
  apply      override_light_map_res + overridden_light_map_res, re-read (check the effect); one undo transaction
  spread     P90 / P10 of a component's density over density_spread_max (default: the band's own ratio, 2.0): no
             single resolution puts both ends in the band. Listed for UV regeneration (bake_rules.regen_lightmap_uvs:
             xatlas, or PatchBuilder for dense meshes) and solved for the median meanwhile; regen=True regenerates
             them and runs the loop again on the new layouts.

Pure Python above the "Unreal" line (Tests/test_lightmap_density.py runs it without the editor).
"""

from __future__ import annotations

import math
import os
import time

try:                                    # plain Python (tests): measure, solve and the report work without Unreal
    import unreal
    HAS_UNREAL = True
except ImportError:                     # pragma: no cover - depends on the interpreter
    unreal = None
    HAS_UNREAL = False

TAG = "WEBSHIP_DENSITY"
# BaseEngine.ini [/Script/Engine.Engine] Min/Ideal/MaxLightMapDensity, texels per world unit (cm): x100 = per metre
ENGINE_DENSITY_CM = {"min": 0.0, "ideal": 0.2, "max": 0.8}
PAD = 2                                 # bPadMappings: the outer texel ring of every mapping is padding
RES_STEP = 4                            # overridden_light_map_res is rounded up to a multiple of 4 by the engine
BAND = (0.7, 1.4)                       # x target: green in the view (0.71 = the green / blue crossover at min 0)
MAX_ITER = 6
BUDGET_STEPS = 16                       # target lowerings per solve, a backstop: "no texel saved" stops first
TARGET_FLOOR = 0.25                     # the budget never takes the target under a quarter of the requested one
LIGHTMAP_MIN, LIGHTMAP_MAX = 32, 1024   # = lighting.DEFAULTS (lighting imports unreal): the profile's values win
BUDGET_TARGET = "web"                   # the three.js export first (owner, PLAN_BAKE_AUDIT decisions)
COLOURS = ("blue", "green", "red")
# a layout whose triangles cover less of the UV square than this is collapsed (= bake_rules.UV_COLLAPSED: Serre's four
# collapsed meshes used 0.6-2.7 %); SUITE_1's sofa, bed and cushions cover 0.1-0.5 %, which is why the view paints them
# blue at any sane resolution: a 1024 map gives Cloth_Shap 11.7 texels/m. No resolution fixes that: new UVs do.
UV_COLLAPSED = 0.05
BACKDROP_M2 = 5000.0                    # area shares leave out single components bigger than this (a ground plane:
                                        # SUITE_1's Starting_Ground is 32 km2 and would be 99.99 % of the "area")


# ----------------------------------------------------------------------------------------- the measure (pure)

def tri_uv_area(q) -> float:
    u0, v0, u1, v1, u2, v2 = q
    return abs((u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0)) / 2


def tri_world_m2(p, scale=(1.0, 1.0, 1.0)) -> float:
    """Area in m2 of a triangle given in the mesh's local cm, after the component's world scale (rotation and
    translation keep areas; a non-uniform scale does not, so it is applied to the edges, not to the area)."""
    sx, sy, sz = scale
    ax, ay, az = (p[3] - p[0]) * sx, (p[4] - p[1]) * sy, (p[5] - p[2]) * sz
    bx, by, bz = (p[6] - p[0]) * sx, (p[7] - p[1]) * sy, (p[8] - p[2]) * sz
    cx, cy, cz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    return math.sqrt(cx * cx + cy * cy + cz * cz) / 2 / 1e4


def unit_densities(uvs: list, pos: list, scale=(1.0, 1.0, 1.0)) -> list:
    """[(u, m2)] per triangle: u = sqrt(UV area / world m2), the texels per metre ONE effective texel of resolution
    gives that triangle (density = (res - PAD) x u). Triangles with no world area are left out (the view draws no
    pixel for them); triangles with no UV area stay in at u = 0 (the view paints them at the minimum: blue)."""
    out = []
    for q, p in zip(uvs, pos):
        a = tri_world_m2(p, scale)
        if a > 1e-12:
            out.append((math.sqrt(tri_uv_area(q) / a), a))
    return out


def weighted_quantile(pairs_sorted: list, q: float) -> float:
    """Area-weighted quantile of [(value, weight)] sorted by value."""
    total = sum(w for _v, w in pairs_sorted)
    if total <= 0:
        return 0.0
    acc, goal = 0.0, q * total
    for v, w in pairs_sorted:
        acc += w
        if acc >= goal:
            return v
    return pairs_sorted[-1][0]


def profile(pairs: list) -> dict | None:
    """The resolution-independent density profile of one mesh at one scale: u10 / u50 / u90 (area-weighted), the
    world area, and the sorted unit densities with their cumulative areas (per-colour area shares at any resolution
    are then two bisections: a level has thousands of components and millions of triangles). None: no triangle."""
    if not pairs:
        return None
    s = sorted(pairs)
    cum, acc = [], 0.0
    for _u, w in s:
        acc += w
        cum.append(acc)
    return {"u10": weighted_quantile(s, 0.1), "u50": weighted_quantile(s, 0.5), "u90": weighted_quantile(s, 0.9),
            "area_m2": acc, "zero_share": sum(w for u, w in s if u <= 0) / acc if acc else 0.0,
            "uv_area": sum(u * u * w for u, w in s),       # share of the UV square the triangles cover (overlaps twice)
            "us": [u for u, _w in s], "cum": cum}


def effective(res: int) -> int:
    """Texels that carry the UVs: the engine drops 2 for padding (above 2)."""
    return res - PAD if res > PAD else res


def thresholds(ini: dict | None = None) -> dict:
    """{"min", "ideal", "max"} in texels per METRE from per-cm values (the ini's / GEngine's), engine defaults for
    what is missing."""
    v = dict(ENGINE_DENSITY_CM)
    v.update({k: float(x) for k, x in (ini or {}).items() if x is not None and k in v})
    return {k: x * 100.0 for k, x in v.items()}


def tint(d: float, thr: dict) -> tuple:
    """(r, g, b) the Lightmap Density view gives density d (texels/m): LightMapDensityShader.usf on SQUARED
    densities, clamped to max (the grid texture's grey lines aside)."""
    lo, ideal, hi = thr["min"] ** 2, thr["ideal"] ** 2, thr["max"] ** 2
    d2 = min(d * d, hi)
    if d2 > ideal:
        r = (d2 - ideal) / (hi - ideal) if hi > ideal else 1.0
        return (r, 1 - r, 0.0)
    g = (d2 - lo) / (ideal - lo) if ideal > lo else 1.0
    g = max(0.0, g)
    return (0.0, g, 1 - g)


def colour(d: float, thr: dict) -> str:
    """"blue" / "green" / "red": the view's dominant channel at density d (blue under ideal / sqrt(2) with min 0, red
    over sqrt((ideal2 + max2) / 2) = 58 texels/m with the defaults; green between, yellow-orange near the top)."""
    r, g, b = tint(d, thr)
    if b > g:
        return "blue"
    return "red" if r > g else "green"


def colour_bounds(thr: dict) -> tuple:
    """(blue below, red above) in texels/m: where colour() changes."""
    lo, ideal, hi = thr["min"] ** 2, thr["ideal"] ** 2, thr["max"] ** 2
    return math.sqrt((lo + ideal) / 2), math.sqrt((ideal + hi) / 2)


def area_shares(prof: dict, res: int, thr: dict) -> dict:
    """{colour: world-area share} of one component at res: what fraction of its surface the view paints each way
    (each triangle at its own density; colour() changes at colour_bounds, so the shares are prefix sums)."""
    import bisect
    k = effective(res)
    a = prof["area_m2"] or 1.0
    bb, ab = colour_bounds(thr)
    us, cum = prof["us"], prof["cum"]
    i = bisect.bisect_left(us, bb / k)            # u * k < bb: blue
    j = bisect.bisect_right(us, ab / k)           # u * k > ab: red
    blue = cum[i - 1] if i else 0.0
    red = (cum[-1] - cum[j - 1]) if j else cum[-1]
    return {"blue": blue / a, "green": max(0.0, (a - blue - red) / a), "red": red / a}


def measure(prof: dict, res: int, thr: dict) -> dict:
    """The component at res: P10 / median / P90 density (texels/m), spread P90 / P10, the median's colour."""
    k = effective(res)
    d10, d50, d90 = k * prof["u10"], k * prof["u50"], k * prof["u90"]
    spread = d90 / d10 if d10 > 0 else float("inf")
    return {"res": int(res), "d10": d10, "d50": d50, "d90": d90, "spread": spread, "colour": colour(d50, thr)}


# --------------------------------------------------------------------------------------------- the solver (pure)

def in_band(d: float, target: float, band=BAND) -> bool:
    return band[0] * target <= d <= band[1] * target


def round_res(raw: float) -> tuple:
    """(floor, ceil) multiples of RES_STEP around raw (at least RES_STEP)."""
    f = max(RES_STEP, int(raw // RES_STEP) * RES_STEP)
    return f, f + RES_STEP


def limits(item: dict, cfg: dict) -> tuple:
    """(lo, hi, why_lo): lightmap_min (or the bake min_lightmap_resolution), lightmap_max, and the mesh's own
    min_lightmap_resolution when the engine generates its lightmap UVs (charts packed with gutters for that grid)."""
    lo = int(cfg.get("lightmap_min") or cfg.get("min_lightmap_resolution") or LIGHTMAP_MIN)
    hi = int(cfg.get("lightmap_max") or LIGHTMAP_MAX)
    why = "lightmap_min"
    mm = item.get("mesh_min")
    if mm and item.get("gen_uvs") and int(mm) > lo:
        lo, why = int(mm), "mesh_min"
    return lo, max(lo, hi), why


def solve_res(u50: float, target: float, lo: int, hi: int) -> tuple:
    """(res, clamped) putting the median density nearest the target: the multiple of 4 on either side of
    target / u50 + PAD with the smaller log error, then held to [lo, hi]. clamped: "lo" / "hi" / None."""
    if u50 <= 0:
        return None, None
    raw = target / u50 + PAD
    a, b = round_res(raw)
    err = lambda r: abs(math.log(max(effective(r), 1) * u50 / target))  # noqa: E731
    res = a if err(a) <= err(b) else b
    if res < lo:
        return lo, "lo"
    if res > hi:
        return hi, "hi"
    return res, None


def decide(item: dict, target: float, cfg: dict, band=BAND) -> dict:
    """What one component should be at `target`: {"res", "pin"}. In the band already: its own resolution, never
    moved (no churn). Out of it: solve_res; a clamp that leaves it out of the band pins it (pin = the limit's name:
    "lightmap_min" / "mesh_min" / "lightmap_max"). No UV area at all: pin "no_uv_area", unchanged. A collapsed layout
    (uv_area under UV_COLLAPSED): pin "uv_collapsed", unchanged - its fix is new lightmap UVs, and sizing it would
    spend up to 64x the texels for a component that still shows blue, and through the budget lower everyone's target."""
    res = int(item["res"])
    u50 = item["u50"]
    if u50 <= 0:
        return {"res": res, "pin": "no_uv_area"}
    if in_band(effective(res) * u50, target, band):       # green is green, whatever the layout
        return {"res": res, "pin": None}
    if item.get("uv_area") is not None and item["uv_area"] < UV_COLLAPSED:
        return {"res": res, "pin": "uv_collapsed"}
    lo, hi, why_lo = limits(item, cfg)
    new, clamped = solve_res(u50, target, lo, hi)
    pin = None
    if clamped and not in_band(effective(new) * u50, target, band):
        pin = why_lo if clamped == "lo" else "lightmap_max"
    return {"res": new, "pin": pin}


def texel_total(items: list, res_by: dict, fixed: int = 0) -> int:
    return int(fixed) + sum(int(it.get("instances") or 1) * int(res_by[it["key"]]) ** 2 for it in items)


def plan(items: list, target: float, cfg: dict, fixed: int = 0, band=BAND) -> dict:
    """Every component decided at `target`; over the texel budget (cfg texel_budget_m[BUDGET_TARGET], millions)
    the target is lowered uniformly - by sqrt(budget / total), the factor that would fit if every component scaled -
    and the WHOLE level re-decided (the band moves with the target, so in-band components move too), until within
    budget, until a lowering saves nothing (everything left is pinned), or until TARGET_FLOOR of the request.
    -> {"target", "requested", "res": {key: res}, "pin": {key: pin}, "total", "budget", "within", "steps"}."""
    budget_m = (cfg.get("texel_budget_m") or {}).get(BUDGET_TARGET)
    budget = None if budget_m is None else float(budget_m) * 1e6
    t, steps = float(target), []

    def run(tt):
        ds = {it["key"]: decide(it, tt, cfg, band) for it in items}
        return ds, texel_total(items, {k: d["res"] for k, d in ds.items()}, fixed)

    ds, total = run(t)
    for _ in range(BUDGET_STEPS):
        if budget is None or total <= budget or t <= target * TARGET_FLOOR:
            break
        nt = max(target * TARGET_FLOOR, t * min(0.97, math.sqrt(budget / total)))
        nds, ntotal = run(nt)
        steps.append({"from": round(t, 3), "to": round(nt, 3), "total_m": round(ntotal / 1e6, 3)})
        if ntotal >= total:                      # everything that could shrink is pinned: stop here
            break
        t, ds, total = nt, nds, ntotal
    return {"target": t, "requested": float(target), "res": {k: d["res"] for k, d in ds.items()},
            "pin": {k: d["pin"] for k, d in ds.items()}, "total": total,
            "budget": budget, "within": budget is None or total <= budget, "steps": steps}


def spread_limit(cfg: dict, band=BAND) -> float:
    v = cfg.get("density_spread_max")
    return float(v) if v else band[1] / band[0]


def summary(rows: list, thr: dict) -> dict:
    """Counts of components per median colour, and the WORLD-AREA share of all measured surface per colour
    (each triangle at its own density: the view's picture), plus in-band / out / pinned counts."""
    count = dict.fromkeys(COLOURS, 0)
    area = dict.fromkeys(COLOURS, 0.0)
    total, backdrops = 0.0, 0
    for r in rows:
        count[r["colour"]] += 1
        if r["area_m2"] > BACKDROP_M2:
            backdrops += 1
            continue
        for c, s in r["shares"].items():
            area[c] += s * r["area_m2"]
        total += r["area_m2"]
    return {"components": len(rows), "count": count, "backdrops": backdrops,
            "area_share": {c: (v / total if total else 0.0) for c, v in area.items()}, "area_m2": total,
            "in_band": sum(1 for r in rows if r["in_band"]), "pinned": sum(1 for r in rows if r.get("pin")),
            "out": sum(1 for r in rows if not r["in_band"] and not r.get("pin"))}


def measure_rows(items: list, profiles: dict, thr: dict, target: float, band=BAND, spread_max: float = 2.0,
                 pins: dict | None = None) -> list:
    """One row per component at its CURRENT resolution (items' "res": re-read from the component in Unreal)."""
    out = []
    for it in items:
        prof = profiles[it["prof"]]
        m = measure(prof, it["res"], thr)
        m.update({"key": it["key"], "label": it["label"], "mesh": it.get("mesh_name", ""), "area_m2": prof["area_m2"],
                  "shares": area_shares(prof, it["res"], thr), "in_band": in_band(m["d50"], target, band),
                  "spread_flag": m["spread"] > spread_max, "pin": (pins or {}).get(it["key"]),
                  "uv_area": prof.get("uv_area"),
                  "zero_share": prof["zero_share"], "instances": it.get("instances") or 1})
        # collapsed only matters off the band: a collapsed layout already shown green needs nothing
        m["collapsed"] = (prof.get("uv_area") or 0) < UV_COLLAPSED and not m["in_band"]
        if m["in_band"]:
            m["pin"] = None
        out.append(m)
    return out


def needs_uvs(r: dict) -> bool:
    """A component whose lightmap UVs, not its resolution, keep it off green: collapsed or uneven."""
    return bool(r.get("collapsed") or r.get("spread_flag"))


def converged(rows: list) -> bool:
    return all(r["in_band"] or r.get("pin") for r in rows)


# ------------------------------------------------------------------------------------------------- report (pure)

def _f(x, n=1) -> str:
    return "inf" if x == float("inf") else f"{x:.{n}f}"


def _summary_line(s: dict) -> str:
    c, a = s["count"], s["area_share"]
    return (f"{s['components']} components: blue {c['blue']} / green {c['green']} / red {c['red']} "
            f"(area {a['blue']:.0%} / {a['green']:.0%} / {a['red']:.0%}); in band {s['in_band']}, "
            f"pinned {s['pinned']}, out {s['out']}")


def write_report(path: str, result: dict) -> str:
    """reports/lightmap_density.md: settings, before / after per colour and per class, the iterations, the budget,
    the worst components before and after, the pinned and the flagged ones."""
    thr, tgt = result["thresholds"], result["target"]
    bb, ab = colour_bounds(thr)
    before, after = result["before"], result["after"]
    lines = [f"# Lightmap density: {result.get('world', '')}", "",
             f"{time.strftime('%Y-%m-%d %H:%M')}. {result.get('outcome', '')}", "",
             "## Settings", "",
             f"- View thresholds ({result['thresholds_source']}): min {thr['min']:g}, ideal {thr['ideal']:g}, max "
             f"{thr['max']:g} texels/m; the view paints blue under {bb:.1f}, red over {ab:.1f} texels/m.",
             f"- Target {result['requested']:g} texels/m ({result['target_source']}), band "
             f"{result['band'][0]:g}-{result['band'][1]:g} x target"
             + (f"; lowered to {tgt:.2f} for the texel budget" if abs(tgt - result['requested']) > 1e-6 else "") + ".",
             f"- Resolution: multiples of {RES_STEP}, {result['limits'][0]}-{result['limits'][1]}, not under a mesh's "
             f"min_lightmap_resolution when the engine generates its lightmap UVs. Spread flag over "
             f"{result['spread_max']:g} (P90 / P10).",
             f"- Texel budget ({BUDGET_TARGET}): "
             + (f"{result['budget_m']:g} M; " if result.get("budget_m") is not None else "none; ")
             + f"{result['texels_before'] / 1e6:.2f} M before, {result['texels_after'] / 1e6:.2f} M after"
             + (f" ({result['texels_fixed'] / 1e6:.2f} M in components not sized here)" if result.get("texels_fixed")
                else "") + ".",
             "", "## Before / after", "", "| | Components | Blue | Green | Red | Area blue | Area green | Area red | "
             "In band | Pinned | Out |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, s in (("Before", before), ("After", after)):
        c, a = s["count"], s["area_share"]
        lines.append(f"| {name} | {s['components']} | {c['blue']} | {c['green']} | {c['red']} | {a['blue']:.1%} | "
                     f"{a['green']:.1%} | {a['red']:.1%} | {s['in_band']} | {s['pinned']} | {s['out']} |")
    if result.get("by_class"):
        lines += ["", "### By class (after)", "", "| Class | Components | Blue | Green | Red | Median texels/m |",
                  "|---|---:|---:|---:|---:|---:|"]
        for cls, v in sorted(result["by_class"].items()):
            lines.append(f"| {cls} | {v['n']} | {v['blue']} | {v['green']} | {v['red']} | {v['median']:.1f} |")
    lines += ["", "## Iterations", "", "| Pass | Target | Changed | Repacked meshes | Blue | Green | Red | In band | "
              "Pinned | Out | Texels |", "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for it in result["iterations"]:
        c = it["summary"]["count"]
        lines.append(f"| {it['n']} | {it['target']:.2f} | {it['changed']} | {it['repacked']} | {c['blue']} | "
                     f"{c['green']} | {c['red']} | {it['summary']['in_band']} | {it['summary']['pinned']} | "
                     f"{it['summary']['out']} | {it['texels'] / 1e6:.2f} M |")
    if result.get("budget_steps"):
        lines += ["", "Budget: " + "; ".join(f"target {s['from']:g} -> {s['to']:g} ({s['total_m']:g} M)"
                                             for s in result["budget_steps"])]

    def table(title, rows, n=15):
        out = ["", f"## {title}", "", "| Component | Mesh | Res | Median | P10 | P90 | Spread | Colour | Pin |",
               "|---|---|---:|---:|---:|---:|---:|---|---|"]
        for r in rows[:n]:
            out.append(f"| {r['label']} | {r['mesh']} | {r['res']} | {_f(r['d50'])} | {_f(r['d10'])} | "
                       f"{_f(r['d90'])} | {_f(r['spread'])} | {r['colour']} | {r.get('pin') or ''} |")
        if not rows:
            out.append("| (none) | | | | | | | | |")
        return out

    worst = lambda rows: sorted(rows, key=lambda r: -abs(math.log(max(r["d50"], 1e-6) / tgt)))  # noqa: E731
    lines += table("Worst before", worst(result["rows_before"]))
    lines += table("Worst after", worst(result["rows_after"]))
    pinned = [r for r in result["rows_after"] if r.get("pin")]
    by_pin: dict = {}
    for r in pinned:
        by_pin[r["pin"]] = by_pin.get(r["pin"], 0) + 1
    lines += ["", "## Pinned at a limit", "",
              ("; ".join(f"{k}: {v}" for k, v in sorted(by_pin.items())) or "none") +
              (". lightmap_min: too small for the minimum (a smaller lightmap would bleed); the audit's `small` rule "
               "sends objects under volumetric_below_m to the volumetric lightmap instead. mesh_min: the mesh is "
               "packed for a finer grid and a repack was not possible." if pinned else "")]
    lines += table("Pinned (worst first)", worst(pinned), 25)
    flagged = [r for r in result["rows_after"] if needs_uvs(r)]
    nc = sum(1 for r in flagged if r.get("collapsed"))
    lines += ["", "## Flagged: lightmap UVs no resolution can fix (regenerate them)", "",
              f"{len(flagged)} components: {nc} with a collapsed layout (their triangles cover under "
              f"{UV_COLLAPSED:.0%} of the lightmap: blue at any resolution, left at their resolution, pin "
              f"uv_collapsed) and {len(flagged) - nc} with uneven texel density (P90 / P10 over "
              f"{result['spread_max']:g}: no single resolution puts both ends in the band; solved for the median). "
              "Fix: new lightmap UVs (bake_rules.regen_lightmap_uvs: xatlas, PatchBuilder for dense meshes, measured "
              "before anything is written; the menu entry offers it, headless WEBSHIP_DENSITY_REGEN=1), then this again. "
              "The bake audit's UV rules (uv-utilisation, uv-islands-tiny) regenerate most collapsed layouts too."]
    lines += table("Flagged (largest first)", sorted(flagged, key=lambda r: -r["area_m2"]), 25)
    if result.get("regen"):
        lines += ["", "### UV regeneration", ""] + [f"- {k}: {v}" for k, v in sorted(result["regen"].items())]
    if result.get("skipped"):
        lines += ["", "## Not sized", ""] + [f"- {k}: {v}" for k, v in sorted(result["skipped"].items()) if v]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


# =================================================================================================== Unreal

def engine_thresholds() -> tuple:
    """({"min", "ideal", "max"} texels/m, source): the project's [/Script/Engine.Engine] Min/Ideal/MaxLightMapDensity
    (Config/DefaultEngine.ini, then the user's Saved/Config/WindowsEditor/Engine.ini, which the editor writes when
    the density view's options are changed), else BaseEngine's defaults. The ini is read as text: those UPROPERTYs
    are globalconfig, not exposed to Python as editor properties of the engine object."""
    from webship import intake
    proj = intake._project_dir()
    keys = {"MinLightMapDensity": "min", "IdealLightMapDensity": "ideal", "MaxLightMapDensity": "max"}
    got, src = {}, []
    for rel in (("Config", "DefaultEngine.ini"), ("Saved", "Config", "WindowsEditor", "Engine.ini")):
        p = os.path.join(proj, *rel)
        if not os.path.isfile(p):
            continue
        section = None
        with open(p, encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                s = line.strip()
                if s.startswith("["):
                    section = s
                elif section == "[/Script/Engine.Engine]" and "=" in s:
                    k, v = s.split("=", 1)
                    if k.strip() in keys:
                        try:
                            got[keys[k.strip()]] = float(v)
                            src.append("/".join(rel))
                        except ValueError:
                            pass
    return thresholds(got), ("project ini: " + ", ".join(sorted(set(src))) if src else "engine defaults")


def _cfg() -> dict:
    from webship import bake_rules
    return bake_rules.settings()


def _components(world, cfg: dict) -> tuple:
    """(items, comps, meshes, fixed_texels, skipped). items: the components sized here, plain data (+ "prof" key);
    comps: key -> component; meshes: mesh path -> MeshFacts. Sized: plain StaticMeshComponents, Static or Stationary,
    not Force volumetric, with a mesh, a resolution over the padding and the lightmap channel readable. Instanced
    components are counted in the budget at their resolution (fixed) and not sized (one res for all instances)."""
    from webship import bake_rules, bake_rules_scene
    items, comps, meshes, fixed = [], {}, {}, 0
    skipped = {"instanced (counted in the budget, not sized)": 0, "Blueprint-built (writes revert on load)": 0,
               "movable or Force volumetric": 0, "no lightmap UV channel": 0, "resolution under 4": 0}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m:
                continue
            movable = c.get_editor_property("mobility") == unreal.ComponentMobility.MOVABLE
            vol = c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC
            override = bool(c.get_editor_property("override_light_map_res"))
            res = int(c.get_editor_property("overridden_light_map_res") if override
                      else m.get_editor_property("light_map_resolution"))
            if isinstance(c, unreal.InstancedStaticMeshComponent):
                if not movable:                      # Lightmass ignores Force volumetric on instances (bake_rules)
                    fixed += c.get_instance_count() * res * res
                    skipped["instanced (counted in the budget, not sized)"] += 1
                continue
            if movable or vol:
                skipped["movable or Force volumetric"] += 1
                continue
            if bake_rules_scene._bp_built(c):
                fixed += res * res
                skipped["Blueprint-built (writes revert on load)"] += 1
                continue
            if res < RES_STEP:
                skipped["resolution under 4"] += 1
                continue
            key = m.get_path_name()
            if key not in meshes:
                meshes[key] = bake_rules.MeshFacts(key, m)
            s = c.get_world_scale()
            scale = (round(abs(s.x), 4), round(abs(s.y), 4), round(abs(s.z), 4))
            ck = c.get_path_name()
            comps[ck] = c
            items.append({"key": ck, "label": f"{actor.get_actor_label()}.{c.get_name()}", "mesh_name": m.get_name(),
                          "mesh_key": key, "scale": scale, "prof": (key, scale), "res": res, "instances": 1,
                          "class": None, "size_m": None})
    return items, comps, meshes, fixed, skipped


def _profiles(items: list, meshes: dict, cache: dict, skipped: dict) -> list:
    """Fill cache[(mesh, scale)] for every item (one triangle read per mesh, released after its scales); returns the
    items that have a profile (the others are counted in skipped)."""
    by_mesh: dict = {}
    for it in items:
        by_mesh.setdefault(it["mesh_key"], set()).add(it["scale"])
    for key, scales in by_mesh.items():
        todo = [s for s in scales if (key, s) not in cache]
        if not todo:
            continue
        mf = meshes[key]
        data = mf._uv_data()
        for s in todo:
            cache[(key, s)] = profile(unit_densities(data[0], data[1], s)) if data else None
        mf.release()
    keep = []
    for it in items:
        if cache.get(it["prof"]) is None:
            skipped["no lightmap UV channel"] = skipped.get("no lightmap UV channel", 0) + 1
        else:
            it["u50"] = cache[it["prof"]]["u50"]     # what the solver reads (re-set after a repack / regen)
            it["uv_area"] = cache[it["prof"]]["uv_area"]
            keep.append(it)
    return keep


def _mesh_min(items: list, meshes: dict) -> None:
    for it in items:
        mf = meshes[it["mesh_key"]]
        mf._d.pop("min_lm_res", None)            # re-read: a repack changes it
        mf._d.pop("gen_lm_uvs", None)
        it["mesh_min"], it["gen_uvs"] = mf.min_lm_res, mf.gen_lm_uvs


def _reread_res(items: list, comps: dict) -> None:
    """The resolution each component HAS (check the effect, not the call)."""
    for it in items:
        c = comps[it["key"]]
        override = bool(c.get_editor_property("override_light_map_res"))
        it["res"] = int(c.get_editor_property("overridden_light_map_res") if override
                        else c.static_mesh.get_editor_property("light_map_resolution"))


def _apply(items: list, comps: dict, res_by: dict) -> int:
    n = 0
    for it in items:
        want = int(res_by[it["key"]])
        if want == it["res"]:
            continue
        c = comps[it["key"]]
        c.modify()
        c.set_editor_property("override_light_map_res", True)
        c.set_editor_property("overridden_light_map_res", want)
        got = (bool(c.get_editor_property("override_light_map_res")), int(c.get_editor_property("overridden_light_map_res")))
        if got != (True, want):
            raise RuntimeError(f"{it['label']}: lightmap resolution reads {got} after setting {want}")
        n += 1
    return n


def _repack(items: list, plan_: dict, meshes: dict, cache: dict, cfg: dict, done: set) -> list:
    """Meshes held by their own min_lightmap_resolution (pin mesh_min) where EVERY component of the mesh wants less:
    their min_lightmap_resolution lowered to the largest resolution any of them wants (not under lightmap_min), by
    the audit's own action (rebuild, re-read, save). Their cached profiles are dropped: new gutters, new UV areas.
    A mesh is repacked once per run."""
    from webship import bake_rules
    lo_cfg = int(cfg.get("lightmap_min") or cfg.get("min_lightmap_resolution") or LIGHTMAP_MIN)
    want: dict = {}
    for it in items:
        k = it["mesh_key"]
        if k in done or not it.get("gen_uvs") or not it.get("mesh_min"):
            continue
        u50 = cache[it["prof"]]["u50"]
        if plan_["pin"].get(it["key"]) == "mesh_min":
            r, _c = solve_res(u50, plan_["target"], lo_cfg, int(cfg.get("lightmap_max") or LIGHTMAP_MAX))
            want.setdefault(k, []).append(max(lo_cfg, r))
        else:
            want.setdefault(k, []).append(None)          # a component already fine at the current packing
    todo = {k: max(v) for k, v in want.items() if v and all(x is not None for x in v)}
    todo = {k: t for k, t in todo.items() if t < int(meshes[k].min_lm_res or 0)}
    if not todo:
        return []
    row = {"action": "set_min_lightmap_res", "meshes": [meshes[k].mesh for k in todo],
           "metrics": {"meshes": [{"mesh": k, "target_min_res": t} for k, t in todo.items()]}}
    bake_rules.act_set_min_lightmap_res(row)
    for k in todo:
        done.add(k)
        for key in [x for x in cache if x[0] == k]:
            cache.pop(key)
    return sorted(meshes[k].name for k in todo)


def _by_class(rows: list, items: list, cfg: dict) -> dict:
    """Per bake_rules class (structure / prop / ...), from the component's bounds: the report's class table."""
    out: dict = {}
    cls_of = {it["key"]: it.get("class") or "?" for it in items}
    for r in rows:
        v = out.setdefault(cls_of.get(r["key"], "?"), {"n": 0, "blue": 0, "green": 0, "red": 0, "d": []})
        v["n"] += 1
        v[r["colour"]] += 1
        v["d"].append(r["d50"])
    for v in out.values():
        d = sorted(v.pop("d"))
        v["median"] = d[len(d) // 2] if d else 0.0
    return out


def _classify(items: list, comps: dict, cfg: dict) -> None:
    """structure / prop by size (bake_rules' structure_min_m), mid / far by zone when intake has zones: for the
    report only (the target is one number: the view has one ideal)."""
    for it in items:
        c = comps[it["key"]]
        _o, e, _r = unreal.SystemLibrary.get_component_bounds(c)
        size = 2 * max(e.x, e.y, e.z) / 100.0
        it["size_m"] = size
        it["class"] = "structure" if size >= float(cfg.get("structure_min_m", 2.0)) else "prop"


def equalise(world=None, cfg: dict | None = None, apply: bool = True, regen: bool = False,
             max_iter: int = MAX_ITER, transaction: str | None = "WebShip: equalise lightmap density",
             log=None) -> dict:
    """The loop (module doc). apply False: measure and plan only (nothing written). transaction None: inside the
    caller's (the headless step has none to undo). Returns the result dict write_report() takes, plus "changed"
    (components whose resolution was written), "repacked" and "regen" (mesh -> outcome)."""
    log = log or (lambda s: unreal.log(f"{TAG} {s}"))
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    cfg = dict(cfg if cfg is not None else _cfg())
    thr, thr_src = engine_thresholds()
    band = tuple(cfg.get("density_band") or BAND)
    requested = float(cfg.get("density_target") or thr["ideal"])
    target_src = "profile / intake density_target" if cfg.get("density_target") else "the view's ideal density"
    spread_max = spread_limit(cfg, band)
    t0 = time.time()
    items, comps, meshes, fixed, skipped = _components(world, cfg)
    cache: dict = {}
    items = _profiles(items, meshes, cache, skipped)
    _mesh_min(items, meshes)
    _classify(items, comps, cfg)
    log(f"measured {len(items)} components ({len(meshes)} meshes) in {time.time() - t0:.0f} s; target {requested:g} "
        f"texels/m ({target_src}), band {band[0]:g}-{band[1]:g}, view thresholds {thr_src}")
    rows_before = measure_rows(items, cache, thr, requested, band, spread_max)
    texels_before = texel_total(items, {it["key"]: it["res"] for it in items}, fixed)
    iterations, changed_total, repacked, regen_out, done_repack = [], 0, [], {}, set()
    pins: dict = {}
    p = plan(items, requested, cfg, fixed, band)

    def run_loop(start_n: int) -> int:
        nonlocal p, changed_total, pins
        n = start_n
        while n < start_n + max_iter:
            n += 1
            p = plan(items, requested, cfg, fixed, band)
            pins = p["pin"]
            rows = measure_rows(items, cache, thr, p["target"], band, spread_max, pins)
            # converged at THIS target and nothing left to move: done (a pass that changes nothing is the proof)
            changes = sum(1 for it in items if p["res"][it["key"]] != it["res"])
            rp = [] if not apply else _repack(items, p, meshes, cache, cfg, done_repack)
            if rp:
                repacked.extend(rp)
                items[:] = _profiles(items, meshes, cache, skipped)
                _mesh_min(items, meshes)
                p = plan(items, requested, cfg, fixed, band)
                pins = p["pin"]
                changes = sum(1 for it in items if p["res"][it["key"]] != it["res"])
            written = _apply(items, comps, p["res"]) if apply and changes else 0
            changed_total += written
            _reread_res(items, comps) if apply else None
            rows = measure_rows(items, cache, thr, p["target"], band, spread_max, pins)
            s = summary(rows, thr)
            tex = texel_total(items, {it["key"]: it["res"] for it in items}, fixed)
            iterations.append({"n": n, "target": p["target"], "changed": written, "repacked": len(rp), "summary": s,
                               "texels": tex})
            log(f"pass {n}: target {p['target']:.2f}, {written} written, {len(rp)} meshes repacked; "
                + _summary_line(s) + f"; {tex / 1e6:.2f} M texels")
            if not apply or (not written and not rp) or converged(rows):
                break
        return n

    n = run_loop(0)
    if regen and apply:
        rows = measure_rows(items, cache, thr, p["target"], band, spread_max, pins)
        regen_out = _regen_flagged(rows, items, meshes, cache, cfg)
        if any(v.startswith("regenerated") for v in regen_out.values()):
            items[:] = _profiles(items, meshes, cache, skipped)
            _mesh_min(items, meshes)
            run_loop(n)
    rows_after = measure_rows(items, cache, thr, p["target"], band, spread_max, pins)
    texels_after = texel_total(items, {it["key"]: it["res"] for it in items}, fixed)
    budget_m = (cfg.get("texel_budget_m") or {}).get(BUDGET_TARGET)
    lo, hi, _w = limits({}, cfg)
    return {"world": world.get_path_name().split(".")[0], "thresholds": thr, "thresholds_source": thr_src,
            "requested": requested, "target": p["target"], "target_source": target_src, "band": list(band),
            "limits": [lo, hi], "spread_max": spread_max, "budget_m": budget_m, "budget_steps": p["steps"],
            "texels_before": texels_before, "texels_after": texels_after, "texels_fixed": fixed,
            "before": summary(rows_before, thr), "after": summary(rows_after, thr),
            "rows_before": rows_before, "rows_after": rows_after, "iterations": iterations,
            "by_class": _by_class(rows_after, items, cfg), "changed": changed_total, "repacked": repacked,
            "regen": regen_out, "skipped": skipped, "converged": converged(rows_after),
            "seconds": round(time.time() - t0, 1)}


def _regen_flagged(rows: list, items: list, meshes: dict, cache: dict, cfg: dict) -> dict:
    """Regenerate the lightmap UVs of the meshes of flagged components (bake_rules.regen_lightmap_uvs: measured before
    it writes, restored on any failed check), packed for the smallest resolution its components use, saved. -> {mesh
    name: outcome}. Failures leave the mesh as it was and are reported (the flag stays)."""
    from webship import bake_rules
    flagged = {r["key"] for r in rows if r.get("spread_flag") or r.get("collapsed")}
    res_of: dict = {}
    for it in items:
        res_of.setdefault(it["mesh_key"], []).append(it["res"])
    out = {}
    for key in sorted({it["mesh_key"] for it in items if it["key"] in flagged}):
        mf = meshes[key]
        info: dict = {}
        try:
            bake_rules.regen_lightmap_uvs(mf.mesh, min(res_of[key]), float(cfg.get("tiny_island_texels") or 2), info,
                                          cfg.get("overlap_max", bake_rules.OVERLAP_MAX_DEFAULT), min(res_of[key]))
            if not unreal.EditorAssetLibrary.save_loaded_asset(mf.mesh, False):
                raise RuntimeError("cannot save it")
            out[mf.name] = f"regenerated ({info.get('generator')}, {info.get('generated')})"
            for k in [x for x in cache if x[0] == key]:
                cache.pop(k)
            mf._d.clear()
        except Exception as e:  # noqa: BLE001 - reported per mesh; the mesh keeps its UVs
            out[mf.name] = f"kept ({type(e).__name__}: {e})"
    return out


def report_path() -> str:
    from webship import intake
    return os.path.join(intake._project_dir(), "WebShip", "reports", "lightmap_density.md")


def outcome_line(result: dict) -> str:
    a = result["after"]
    return (f"{a['components']} components, {result['changed']} resized in {len(result['iterations'])} passes"
            + (f", {len(result['repacked'])} meshes repacked" if result["repacked"] else "")
            + f": blue {result['before']['count']['blue']} -> {a['count']['blue']}, green "
            f"{result['before']['count']['green']} -> {a['count']['green']}, red {result['before']['count']['red']} -> "
            f"{a['count']['red']}; in band {a['in_band']}, pinned {a['pinned']}, out {a['out']}; "
            f"{sum(1 for r in result['rows_after'] if needs_uvs(r))} flagged for new lightmap UVs")


def run(world=None, apply: bool = True, regen: bool = False, transaction: str | None = "WebShip: equalise lightmap "
        "density") -> dict:
    """equalise() in one undo transaction (transaction None: none), report written, intake steps.density recorded.
    -> the result with "report" (the path)."""
    from webship import intake
    if transaction and apply:
        with unreal.ScopedEditorTransaction(transaction):
            result = equalise(world, apply=apply, regen=regen)
    else:
        result = equalise(world, apply=apply, regen=regen)
    result["outcome"] = outcome_line(result)
    result["report"] = write_report(report_path(), result)
    if apply:
        data = intake.load_intake()
        # from now on the view's sizing owns the resolutions: the audit's class-band rule and lighting setup keep them
        # (bake_budget._sized, lighting._lightmap_density); delete the key to go back to the class bands
        data.setdefault("lighting", {})["density_sizing"] = "view"
        data.setdefault("steps", {})["density"] = {
            "done": time.strftime("%Y-%m-%d %H:%M"), "target": round(result["target"], 3),
            "requested": result["requested"], "changed": result["changed"], "passes": len(result["iterations"]),
            "repacked": result["repacked"], "before": {k: result["before"][k] for k in ("count", "in_band", "pinned",
                                                                                         "out")},
            "after": {k: result["after"][k] for k in ("count", "in_band", "pinned", "out")},
            "area_share_after": {k: round(v, 4) for k, v in result["after"]["area_share"].items()},
            "flagged": sum(1 for r in result["rows_after"] if needs_uvs(r)),
            "texels_m": round(result["texels_after"] / 1e6, 3), "report": result["report"]}
        intake.save_intake(data)
    return result
