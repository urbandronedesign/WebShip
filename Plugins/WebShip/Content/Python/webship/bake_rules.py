"""Bake rules: the ONE place that decides what stays in the light bake, what goes to the volumetric lightmap, and why.

Every rule is a problem met on a real project. On Serre_GRP01 (December 2026) each one was found only after a 20 min
to 2 h Production bake: 8192 x 8192 per-instance grass atlases, 1024 x 1024 lightmaps on soda cans, blotchy people,
props exported unlit, and four meshes whose lightmap UVs Lightmass reported 12-33 % overlapping (Rock_5, Rock_3,
Kids_Game_P7Z, Bridge_01) that the old bake_audit missed: it `continue`d on instanced components before the UV check.

Three layers, so the same rules run in Unreal and on recorded data (Tests/test_bake_rules.py):
  facts    collect(world) -> Ctx is the only code reading the level (plus MeshFacts' lazy reads of a mesh). A Ctx is
           plain data: dump(world, path) records it as JSON, load(path) gives it back without Unreal.
  rules    RULES: functions ctx -> [Row], reading only the Ctx. Thresholds come from the scene profile's "bake" key
           (profiles.bake_settings), not from code.
  actions  ACTIONS: id -> fn(row), each re-reading the property it set and raising if it didn't change (check the
           effect, not the call). apply_safe() runs them in one undo step; gate() lists what only the source (DCC)
           can fix.

audit(ctx) -> {"rows", "summary", "by_severity", "fails"}; write_report(world_name, result, path) -> path.
lighting.setup() takes its volumetric decisions from here too (apply_safe_for_setup, volumetric_category).
"""

from __future__ import annotations

import json
import math
import os
import time

try:                                    # plain Python (tests): the rules and the report work without Unreal
    import unreal
    HAS_UNREAL = True
except ImportError:                     # pragma: no cover - depends on the interpreter
    unreal = None
    HAS_UNREAL = False

INSTANCER_PREFIX = "BP_WebShipInstances"     # prep's instanced actors (merged rocks, repeated props)
FOLIAGE_MASTER = "M_WS_Foliage"              # = impostors.FOLIAGE_MASTER (collect() asserts it)
SEVERITIES = ("fail", "warn", "info")
UV_MEASURE = 2     # recorded with each mesh's facts: overlap values of an older measure (the 128-grid one) are dropped

# report groups, in report order (bake_audit.CATEGORY_LABEL is this dict: menu.py labels rows with it)
CATEGORY_LABEL = {
    "vegetation": "Instanced vegetation",
    "foliage": "Foliage",
    "small": "Small objects",
    "detailed": "Detailed objects (people...)",
    "bad_uvs": "Broken lightmap UVs",
    "web_props": "Lightmapped instancers (web export)",
    "outside_volume": "Outside the Lightmass Importance Volume",
    "uv_layout": "Lightmap UV layout",
    "texels": "Lightmap texel total",
}
ACTION_LABEL = {
    "movable": "make Movable (volumetric lightmap)", "volumetric": "Force volumetric lightmap",
    "lower_res": "lower the lightmap resolution", "raise_res": "raise the lightmap resolution",
    "regen_uvs": "regenerate the lightmap UVs", "two_sided_lighting": "two-sided lighting",
    "lod_uv_copy": "copy LOD0's lightmap UVs to the LODs", "fix_mirrored": "fix mirrored instances",
    "hide_duplicate": "hide the duplicate", "set_min_lightmap_res": "pack the lightmap UVs for the resolution used",
    None: "information",
}
# actions that keep a component IN the bake (they change its UVs or resolution): its texels stay counted as baked
KEEPS_BAKE = {"regen_uvs", "raise_res", "lower_res", "set_min_lightmap_res"}



# ------------------------------------------------------------------------------------------- lightmap UV geometry
# Pure functions over plain arrays, so the measures are tested without Unreal (Tests/test_bake_uv.py) and calibrated on
# real meshes (Tests/fixtures/uv_serre_four.json.gz). A mesh is `uvs`: one (u0, v0, u1, v1, u2, v2) per triangle in
# its LIGHTMAP channel, and `pos`: one (x0, y0, z0, ..., z2) per triangle in cm (LOD0 render data, what Lightmass is
# sent). Calibration (Docs/notes/bake-audit-spike-2026-12-11.md, "Calibration"): Lightmass' "overlapping by N %" could
# NOT be reproduced from the UVs and the resolution: Rock_5 and Rock_5_2 have identical UVs, triangles and resolution
# and Lightmass reported one at 14.2 % and not the other; texel-footprint measures put an unflagged table at 23-31 %.
# What every flagged mesh DOES share is a collapsed layout: 1-3 % of the square used, ~1,000 charts shrunk to sub-texel
# dots on a 2-texel grid. So overlap() measures real overlap (no false alarm) and the collapse is caught by
# tiny_islands() + utilisation (rule_uv_islands_tiny), which flag all four meshes Lightmass reported.
# Step 3e (notes "3e", Tests/fixtures/uv_serre_3e.json.gz): the next bake warned on three meshes at 8-32 % whose charts
# share at most 1.5 % of their texel footprints under every fill rule tried (80 variants, best worst-case error 30.8
# points on seven meshes): still no parity, so the measure is unchanged and the engine's warnings the audit did not
# act on are listed after each bake (bake_log.oracle_left).
UV_GRID = 256                 # utilisation and overlap sampling grid (overlap: max(UV_GRID, res), at most UV_GRID_MAX)
UV_GRID_MAX = 512             # above: overlap sampled coarser than the texels (real overlap, so still the same answer)
UV_RANGE_TOL = 1e-4
UV_KEY = 6                    # decimals of the UV / position keys joining triangles into islands
UV_COLLAPSED = 0.05           # utilisation under this = a collapsed layout (Serre's four: 0.6-2.7 %; tables 35 %+)
TINY_SHARE_MAX = 0.4          # share of the surface (m2) in tiny islands over which uv-islands-tiny warns (Serre's four
                              # at their resolution: 61-100 %; unflagged meshes at theirs: 0-27 %)
STRETCH_MIN_TRIS = 8          # fewer triangles: no stretch statistic (a quad has nothing to compare)
STRETCH_CAP = 1e6             # P90 / P10 when P10 is 0 (JSON has no Infinity)


def _tri_area2(u0, v0, u1, v1, u2, v2) -> float:
    return (u1 - u0) * (v2 - v0) - (v1 - v0) * (u2 - u0)


def _tri_m2(p) -> float:
    ux, uy, uz = p[3] - p[0], p[4] - p[1], p[5] - p[2]
    vx, vy, vz = p[6] - p[0], p[7] - p[1], p[8] - p[2]
    return 0.5 * ((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2) ** 0.5 / 1e4


def uv_islands(uvs: list, pos: list | None = None) -> list:
    """Island (chart) id per triangle: triangles joined through a shared edge with the same UVs at both ends (union-find
    over edge keys rounded to UV_KEY decimals). With `pos`, an edge key also holds the 3D corners, so two charts that
    a packer stacked on the same UV spot stay two islands (Serre's collapsed layouts stack charts at identical UVs)."""
    par = list(range(len(uvs)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    owner: dict = {}
    for t, q in enumerate(uvs):
        if pos is None:
            ks = [(round(q[2 * i], UV_KEY), round(q[2 * i + 1], UV_KEY)) for i in range(3)]
        else:
            p = pos[t]
            ks = [(round(q[2 * i], UV_KEY), round(q[2 * i + 1], UV_KEY), round(p[3 * i], 2), round(p[3 * i + 1], 2),
                   round(p[3 * i + 2], 2)) for i in range(3)]
        for i in range(3):
            a, b = ks[i], ks[(i + 1) % 3]
            e = (a, b) if a < b else (b, a)
            o = owner.setdefault(e, t)
            if o != t:
                ra, rb = find(o), find(t)
                if ra != rb:
                    par[ra] = rb
    return [find(t) for t in range(len(uvs))]


def uv_raster(uvs: list, grid: int) -> tuple:
    """(covered, overlapped) sample counts on a grid x grid lattice of the 0..1 square, sampled at cell centres.
    Scanline: per sample row, the triangle's span is cut analytically from its three edges, with a half-open rule in
    both directions ([x_left, x_right), edges crossing the row in [y_low, y_high)), so a sample on an edge two
    triangles share belongs to exactly one of them: `overlapped` is real overlap (two charts on one spot, a chart
    folded over itself), not neighbourhood. Cost O(rows + covered samples) per triangle: a sliver costs its rows, not
    its bounding box. Raises ValueError / OverflowError on NaN / infinite UVs (the caller records uv_nan)."""
    hits = bytearray(grid * grid)
    for q in uvs:
        ax, ay, bx, by, cx, cy = (x * grid for x in q)
        d = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if d != d or d in (math.inf, -math.inf):
            raise ValueError("NaN or infinite lightmap UVs")
        if d == 0:
            continue
        # each edge from its lower end (then its left end): two triangles sharing an edge cut it with the same
        # arithmetic, so the half-open rule gives a sample on it to exactly one of them
        edges = [(x0, e0, x1, e1) if (e0, x0) <= (e1, x1) else (x1, e1, x0, e0)
                 for x0, e0, x1, e1 in ((ax, ay, bx, by), (bx, by, cx, cy), (cx, cy, ax, ay))]
        y0 = max(0, math.ceil(min(ay, by, cy) - 0.5))
        y1 = min(grid - 1, math.ceil(max(ay, by, cy) - 0.5) - 1)
        for gy in range(y0, y1 + 1):
            py = gy + 0.5
            xs = []
            for x0, e0, x1, e1 in edges:
                if e0 <= py < e1:
                    xs.append(x0 + (py - e0) * (x1 - x0) / (e1 - e0))
            if len(xs) < 2:
                continue
            xl, xr = min(xs), max(xs)
            g0 = max(0, math.ceil(xl - 0.5))          # first centre >= xl
            g1 = min(grid - 1, math.ceil(xr - 0.5) - 1)   # last centre < xr
            row_ = gy * grid
            for k in range(row_ + g0, row_ + g1 + 1):
                if hits[k] < 2:
                    hits[k] += 1
    covered = grid * grid - hits.count(0)
    return covered, hits.count(2)


def overlap_grid(res: int) -> int:
    """Sampling grid for overlap(res): UV_GRID (sub-texel up to 256) or the texel grid above, at most UV_GRID_MAX."""
    return min(UV_GRID_MAX, max(UV_GRID, int(res or 0)))


def uv_overlap_share(uvs: list, grid: int) -> float:
    covered, over = uv_raster(uvs, grid)
    return over / max(1, covered)


def uv_summary(uvs: list, pos: list | None) -> dict:
    """The res-independent UV facts of one mesh (MeshFacts records them). islands_uv: per island [UV area, m2] (m2
    None without pos), rounded; tiny_islands(res) reads it. No triangle: every fact None (no "uses 0 %" row)."""
    keys = ("uv_range_ok", "utilisation", "overlap_256", "islands", "islands_uv", "stretch_p90_p10",
            "degenerate_share")
    n = len(uvs)
    if not n:
        return dict.fromkeys(keys)
    out = {"uv_range_ok": all(-UV_RANGE_TOL <= x <= 1 + UV_RANGE_TOL for q in uvs for x in q)}
    covered, over = uv_raster(uvs, UV_GRID)
    out["utilisation"] = round(covered / UV_GRID ** 2, 4)
    out["overlap_256"] = over / max(1, covered)
    ids = uv_islands(uvs, pos)
    uv_a: dict = {}
    m2: dict = {}
    for t, q in enumerate(uvs):
        uv_a[ids[t]] = uv_a.get(ids[t], 0.0) + abs(_tri_area2(*q)) / 2
        if pos is not None:
            m2[ids[t]] = m2.get(ids[t], 0.0) + _tri_m2(pos[t])
    out["islands"] = len(uv_a)
    out["islands_uv"] = [[float(f"{a:.3g}"), float(f"{m2[i]:.3g}") if pos is not None else None]
                         for i, a in uv_a.items()]
    out["stretch_p90_p10"] = out["degenerate_share"] = None
    if pos is not None:
        m2s = [_tri_m2(p) for p in pos]
        out["degenerate_share"] = round(sum(1 for a in m2s if a <= 1e-10) / n, 4)
        ratios = [abs(_tri_area2(*q)) / 2 / a for q, a in zip(uvs, m2s) if a > 1e-10]
        if len(ratios) >= STRETCH_MIN_TRIS:
            mean = sum(ratios) / len(ratios)
            if mean <= 0:
                # every triangle has zero UV area: the lightmap UVs are collapsed to points (a Blender mesh exported with
                # no UV map: USD writes a zero channel). Worst stretch, so the regen rule picks it up; was a
                # ZeroDivisionError that failed the whole audit (Blender Classroom, 2026-12-13)
                out["stretch_p90_p10"] = STRETCH_CAP
                return out
            ratios.sort()
            p10, p90 = ratios[int(0.1 * (len(ratios) - 1))] / mean, ratios[int(0.9 * (len(ratios) - 1))] / mean
            out["stretch_p90_p10"] = round(min(p90 / p10, STRETCH_CAP), 2) if p10 > 0 else STRETCH_CAP
    return out


def tiny_islands_of(islands_uv: list, res: int, min_texels: float) -> tuple:
    """(count, m2 share) of islands whose footprint at res (UV area x res^2) is under min_texels^2 texels. The share
    is of the mesh's surface (UV share when no m2 was recorded). By AREA: a long strip 0.3 texel wide and 40 texels
    long is not "tiny" here although it bakes from texels its neighbours share too (Serre's collapsed charts are
    dots, so area is enough for the case that motivated it; a strip test needs the island's width, not recorded)."""
    lim = (min_texels / float(res)) ** 2
    tiny = [(a, m) for a, m in islands_uv if a < lim]
    if all(m is not None for _a, m in islands_uv):
        tot = sum(m for _a, m in islands_uv)
        share = sum(m for _a, m in tiny) / tot if tot > 0 else 0.0
    else:
        tot = sum(a for a, _m in islands_uv)
        share = sum(a for a, _m in tiny) / tot if tot > 0 else 0.0
    return len(tiny), share


# ------------------------------------------------------------------------------- LOD lightmap UVs (lod_uv_copy, 3f)
# Lightmass bakes one mapping per (component, LOD) and rates each one (Serre_GRP01 12-11: Cabinet_028's five values per
# component; Rock_5's 1.6 / 1.1 % with an untouched imported LOD1-3 behind a regenerated LOD0). regen_uvs writes LOD0
# only, so the LODs keep a layout of their own: imported (a DCC's LODs) or generated by the build. lod_uv_copy makes
# each LOD n >= 1 FOLLOW LOD0: each LOD n triangle picks one LOD0 chart (its centroid's nearest LOD0 triangle facing
# its way) and each corner takes LOD0's lightmap UV at its nearest point on that chart (closest point on a LOD0
# triangle, the triangle's three UVs interpolated by the barycentrics); a squeezed or flipped result counts as off. Pure functions over the (uvs, pos) per-triangle arrays of "lightmap UV
# geometry", so the maths is tested without Unreal (Tests/test_bake_uv.py). Gate and numbers: notes "3f".
LOD_FOLLOW_UV = 0.02          # = web_trim.LM_UV_MATCH: a LOD triangle whose centroid UV is farther than this from
                              # LOD0's UV there is "off" (0.64 texel at 32, 2.6 at 128)
LOD_FOLLOW_SHARE = 0.05       # a LOD follows when at most this share of its surface is off (Bridge_01's LODs:
                              # 0.1-1.3 %; Rock_5's imported ones 97-100 %; Rock_5 LOD3 after the copy 26 %)
LOD_NOT_DECIMATION = 0.1      # P90 corner distance to LOD0's surface over this share of LOD0's bounding diagonal:
                              # not a decimation (cards, another shape): nothing to copy from. Rock_5's 140-triangle
                              # LOD3 of a 13,998-triangle LOD0 sits at 8.5 % and still gains (100 % off -> 27 %)


def _closest_on_tri(px, py, pz, t):
    """(squared distance, b0, b1, b2) of point p to triangle t = (x0, y0, z0, ..., z2): the closest point is
    b0 * A + b1 * B + b2 * C (Ericson, Real-Time Collision Detection 5.1.5, the Voronoi regions in order)."""
    ax, ay, az, bx, by, bz, cx, cy, cz = t
    abx, aby, abz = bx - ax, by - ay, bz - az
    acx, acy, acz = cx - ax, cy - ay, cz - az
    apx, apy, apz = px - ax, py - ay, pz - az
    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    if d1 <= 0 and d2 <= 0:
        b = (1.0, 0.0, 0.0)
    else:
        bpx, bpy, bpz = px - bx, py - by, pz - bz
        d3 = abx * bpx + aby * bpy + abz * bpz
        d4 = acx * bpx + acy * bpy + acz * bpz
        vc = d1 * d4 - d3 * d2
        if d3 >= 0 and d4 <= d3:
            b = (0.0, 1.0, 0.0)
        elif vc <= 0 and d1 >= 0 and d3 <= 0:
            v = d1 / (d1 - d3)
            b = (1.0 - v, v, 0.0)
        else:
            cpx, cpy, cpz = px - cx, py - cy, pz - cz
            d5 = abx * cpx + aby * cpy + abz * cpz
            d6 = acx * cpx + acy * cpy + acz * cpz
            vb = d5 * d2 - d1 * d6
            va = d3 * d6 - d5 * d4
            if d6 >= 0 and d5 <= d6:
                b = (0.0, 0.0, 1.0)
            elif vb <= 0 and d2 >= 0 and d6 <= 0:
                w = d2 / (d2 - d6)
                b = (1.0 - w, 0.0, w)
            elif va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
                w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
                b = (0.0, 1.0 - w, w)
            else:
                den = va + vb + vc
                v, w = vb / den, vc / den
                b = (1.0 - v - w, v, w)
    qx = b[0] * ax + b[1] * bx + b[2] * cx
    qy = b[0] * ay + b[1] * by + b[2] * cy
    qz = b[0] * az + b[1] * bz + b[2] * cz
    return (px - qx) ** 2 + (py - qy) ** 2 + (pz - qz) ** 2, b[0], b[1], b[2]


def _uv_at(q, b) -> tuple:
    return (b[0] * q[0] + b[1] * q[2] + b[2] * q[4], b[0] * q[1] + b[1] * q[3] + b[2] * q[5])


def _tri_normal(p) -> tuple | None:
    """Unit normal of a 3D triangle (x0, ..., z2), None when it has no area."""
    ux, uy, uz = p[3] - p[0], p[4] - p[1], p[5] - p[2]
    vx, vy, vz = p[6] - p[0], p[7] - p[1], p[8] - p[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    n = (nx * nx + ny * ny + nz * nz) ** 0.5
    return None if n <= 1e-12 else (nx / n, ny / n, nz / n)


LOD_FACING_CM = 1.0           # among LOD0 triangles within this (cm, or 10 % of a grid cell if more, at most 2 % of
                              # the diagonal) of the nearest, prefer one facing the LOD triangle's way: a thin slab's
                              # decimated face can sit nearer the BACK face (a 2 cm shelf, a book, a leaf)
SURFACE_BIG_CELLS = 4000      # a LOD0 triangle whose box covers more grid cells than this is tested on every query
                              # instead (a floor plate under a dense prop would fill thousands of cells)


class SurfaceIndex:
    """Closest-point queries on a triangle soup (LOD0's lightmap triangles): a uniform grid of cells about two median
    triangle edges wide, each triangle in every cell its box touches (the few huge ones in a "big" list tested on every
    query), searched ring by ring from the first ring that reaches the grid until no unvisited cell can hold a nearer
    point; a triangle whose box is farther than the best so far is not tested. `only`: index just these triangle ids
    (a chart's sub-index). Zero-area triangles are left out (no barycentrics; they bake nothing,
    rule_degenerate_tris). Cost (Kids_Game_P7Z's 85,717 triangles): index ~1 s, ~0.2 ms a query."""

    def __init__(self, pos: list, cell: float | None = None, only=None):
        self.pos = pos
        ids = range(len(pos)) if only is None else sorted(only)
        keep = [t for t in ids if _tri_m2(pos[t]) > 1e-14]
        xs = [c for t in keep for c in pos[t][0::3]] or [0.0]
        ys = [c for t in keep for c in pos[t][1::3]] or [0.0]
        zs = [c for t in keep for c in pos[t][2::3]] or [0.0]
        self.lo = (min(xs), min(ys), min(zs))
        hi = (max(xs), max(ys), max(zs))
        self.diag = max(1e-6, sum((h - lo) ** 2 for h, lo in zip(hi, self.lo)) ** 0.5)
        edges = sorted(((p[3] - p[0]) ** 2 + (p[4] - p[1]) ** 2 + (p[5] - p[2]) ** 2) ** 0.5 for p in
                       (pos[t] for t in keep)) or [1.0]
        # the median edge (not the mean: a few long slivers would make every cell hold hundreds of small triangles),
        # at most 128 cells a side
        self.h = cell or max(edges[len(edges) // 2] * 2.0, self.diag / 128, 1e-4)
        self.n = tuple(int((h - lo) / self.h) + 1 for h, lo in zip(hi, self.lo))
        self.facing_tol = min(max(LOD_FACING_CM, 0.1 * self.h), 0.02 * self.diag)
        self.cells: dict = {}
        self.box: dict = {}
        self.normal: dict = {}
        self.big: list = []
        for t in keep:
            p = pos[t]
            mn = (min(p[0::3]), min(p[1::3]), min(p[2::3]))
            mx = (max(p[0::3]), max(p[1::3]), max(p[2::3]))
            self.box[t] = mn + mx
            self.normal[t] = _tri_normal(p)
            a = [self._c(mn[i], i) for i in range(3)]
            b = [self._c(mx[i], i) for i in range(3)]
            if (b[0] - a[0] + 1) * (b[1] - a[1] + 1) * (b[2] - a[2] + 1) > SURFACE_BIG_CELLS:
                self.big.append(t)
                continue
            for x in range(a[0], b[0] + 1):
                for y in range(a[1], b[1] + 1):
                    for z in range(a[2], b[2] + 1):
                        self.cells.setdefault((x, y, z), []).append(t)

    def _c(self, v, i) -> int:
        return int((v - self.lo[i]) // self.h)

    def nearest(self, p, allow=None, eps: float = 0.0, normal=None) -> list:
        """[(squared distance, triangle, b0, b1, b2)] of the closest triangle(s) to p (allow: a set of triangle ids, or
        None for all), every one within eps (a length) of the first: on a UV seam two LOD0 triangles are equally
        close with different UVs. normal (a unit vector, the LOD triangle's): among the triangles within facing_tol
        of the closest, those facing the same way (dot > 0) win; none facing -> the closest as without it. [] when no
        allowed triangle exists."""
        px, py, pz = p[0], p[1], p[2]
        reach = max(eps, self.facing_tol if normal is not None else 0.0)
        c = [self._c(p[i], i) for i in range(3)]
        # how far p is inside its own cell: unvisited cells after ring r are at least r * h + wall away (0 outside)
        wall = max(0.0, min(min(p[i] - (self.lo[i] + c[i] * self.h), self.lo[i] + (c[i] + 1) * self.h - p[i])
                            for i in range(3)))
        # rings before r0 hold no cell of the grid; rmax: the last ring that still does
        r0 = max(max(0, -c[i], c[i] - (self.n[i] - 1)) for i in range(3))
        rmax = max(max(abs(c[i]), abs(c[i] - (self.n[i] - 1))) for i in range(3))
        best, found, seen = None, [], set()
        box, tris, cells = self.box, self.pos, self.cells
        lim = float("inf")                    # best's distance + reach: a box farther than this cannot win

        def scan(lst):
            nonlocal best, lim
            for t in lst:
                if t in seen or (allow is not None and t not in allow):
                    continue
                seen.add(t)
                b = box[t]                     # box test first: most candidates end here
                dx = b[0] - px if px < b[0] else px - b[3] if px > b[3] else 0.0
                dy = b[1] - py if py < b[1] else py - b[4] if py > b[4] else 0.0
                dz = b[2] - pz if pz < b[2] else pz - b[5] if pz > b[5] else 0.0
                if dx * dx + dy * dy + dz * dz > lim:
                    continue
                d, b0, b1, b2 = _closest_on_tri(px, py, pz, tris[t])
                found.append((d, t, b0, b1, b2))
                if best is None or d < best:
                    best = d
                    lim = (d ** 0.5 + reach) ** 2
        scan(self.big)
        nx, ny, nz = self.n
        r = r0
        while r <= rmax:
            for x in range(max(0, c[0] - r), min(nx - 1, c[0] + r) + 1):
                for y in range(max(0, c[1] - r), min(ny - 1, c[1] + r) + 1):
                    if abs(x - c[0]) == r or abs(y - c[1]) == r:
                        zs = range(max(0, c[2] - r), min(nz - 1, c[2] + r) + 1)
                    else:
                        zs = [z for z in ((c[2] - r, c[2] + r) if r else (c[2],)) if 0 <= z < nz]
                    for z in zs:
                        lst = cells.get((x, y, z))
                        if lst:
                            scan(lst)
            if best is not None and best ** 0.5 + reach <= r * self.h + wall:
                break                          # every unvisited cell is farther than the best (plus the reach)
            r += 1
        if best is None:
            return []
        pick = best
        if normal is not None:
            def dot(t):
                m = self.normal.get(t)
                return m[0] * normal[0] + m[1] * normal[1] + m[2] * normal[2] if m else 0.0
            lim = (best ** 0.5 + self.facing_tol) ** 2
            facing = [f for f in found if f[0] <= lim and dot(f[1]) > 0]
            if facing:                         # only same-facing answers (both sides of a seam on that face)
                found = facing
                pick = min(f[0] for f in facing)
        lim = max(pick, (pick ** 0.5 + eps) ** 2)     # max: (sqrt(d))^2 can round under d (eps 0 lost the best)
        return sorted(f for f in found if f[0] <= lim)


def chart_density(uvs0: list, pos0: list, islands0: list) -> dict:
    """island -> (UV area per m2, orientation sign) of LOD0's charts: the density a LOD triangle mapped into the chart
    should have (its 3D area x it = the UV area expected) and the winding the chart's triangles have (area-weighted
    sign of the signed UV area; a chart mirrored by the packer is -1)."""
    uv: dict = {}
    m2: dict = {}
    sgn: dict = {}
    for q, p, i in zip(uvs0, pos0, islands0):
        a = _tri_area2(*q) / 2
        uv[i] = uv.get(i, 0.0) + abs(a)
        m2[i] = m2.get(i, 0.0) + _tri_m2(p)
        sgn[i] = sgn.get(i, 0.0) + a
    return {i: (uv[i] / m2[i] if m2[i] > 0 else 0.0, 1 if sgn[i] >= 0 else -1) for i in uv}


LOD_COLLAPSED_AREA = 0.01     # a LOD triangle whose UV area is under 1 % of its expected area is collapsed
LOD_COLLAPSED_MAX = 0.05      # lod_copy_verdict refuses new UVs with more of the surface collapsed or flipped


def _collapsed(q, p, dens: tuple | None) -> bool:
    """A LOD triangle's UVs squeezed to a sliver (UV area under LOD_COLLAPSED_AREA of its 3D area x the chart's
    density) or flipped (wound against its chart). dens: chart_density()'s (density, sign); None: not judged."""
    if not dens or dens[0] <= 0:
        return False
    a = _tri_area2(*q) / 2
    return abs(a) < LOD_COLLAPSED_AREA * _tri_m2(p) * dens[0] or a * dens[1] < 0


def lod_follow(uvs0: list, pos0: list, uvs_n: list, pos_n: list, index: SurfaceIndex | None = None,
               islands0: list | None = None, charts: dict | None = None) -> dict:
    """How far LOD n's lightmap UVs are from LOD0's at the same places, measured at each LOD n triangle's CENTROID:
    |LOD n's UV there (the mean of its corners') - LOD0's UV at the nearest point of LOD0's surface facing the same way
    (SurfaceIndex.nearest with the triangle's normal; the smallest over equally near LOD0 triangles)|. Centroids, not
    corners: a decimated LOD's vertices sit on LOD0's seams, where a corner has as many right answers as charts meet
    there; a centroid is inside one chart unless the triangle straddles a seam. A triangle is also "off" when its UVs
    are collapsed or flipped against the chart its centroid lies in (_collapsed): following LOD0 at the centroid
    while squeezed to a sliver is no lightmap. Weighted by 3D area. {tris, median, p90 (UV distance,
    area-weighted), off_share (area share over LOD_FOLLOW_UV or collapsed), collapsed_share, dist_p90 (centroid
    distance to LOD0's surface, share of LOD0's bounding diagonal), follows (off_share <= LOD_FOLLOW_SHARE)};
    zero-area LOD n triangles are skipped. islands0 / charts: LOD0's (computed when not given)."""
    index = index or SurfaceIndex(pos0)
    islands0 = islands0 if islands0 is not None else uv_islands(uvs0, pos0)
    charts = charts if charts is not None else chart_density(uvs0, pos0, islands0)
    eps = 1e-5 * index.diag
    rows = []
    for q, p in zip(uvs_n, pos_n):
        a = _tri_m2(p)
        if a <= 1e-14:
            continue
        cen = ((p[0] + p[3] + p[6]) / 3, (p[1] + p[4] + p[7]) / 3, (p[2] + p[5] + p[8]) / 3)
        hits = index.nearest(cen, eps=eps, normal=_tri_normal(p))
        if not hits:
            continue
        cu, cv = (q[0] + q[2] + q[4]) / 3, (q[1] + q[3] + q[5]) / 3
        d = min(math.hypot(cu - u, cv - v) for u, v in (_uv_at(uvs0[t], (b0, b1, b2)) for _d, t, b0, b1, b2 in hits))
        col = _collapsed(q, p, charts.get(islands0[hits[0][1]]))
        rows.append((d, a, hits[0][0] ** 0.5 / index.diag, col))
    if not rows:
        return {"tris": 0, "median": None, "p90": None, "off_share": None, "collapsed_share": None, "dist_p90": None,
                "follows": None}
    tot = sum(r[1] for r in rows)

    def wq(vals, f):                         # area-weighted quantile
        acc = 0.0
        for v, a in sorted(vals):
            acc += a
            if acc >= f * tot:
                return v
        return max(vals)[0]
    off = sum(a for d, a, _x, col in rows if d > LOD_FOLLOW_UV or col) / tot
    return {"tris": len(rows), "median": round(wq([(r[0], r[1]) for r in rows], 0.5), 5),
            "p90": round(wq([(r[0], r[1]) for r in rows], 0.9), 5), "off_share": round(off, 4),
            "collapsed_share": round(sum(r[1] for r in rows if r[3]) / tot, 4),
            "dist_p90": round(wq([(r[2], r[1]) for r in rows], 0.9), 5), "follows": off <= LOD_FOLLOW_SHARE}


LOD_DECIMATION_SAMPLE = 200   # LOD triangles whose corners decide "a decimation of LOD0?" before projecting them all


def lod_uv_transfer(uvs0: list, pos0: list, pos_n: list, index: SurfaceIndex | None = None,
                    islands0: list | None = None) -> tuple:
    """LOD n's lightmap UVs from LOD0's, per LOD n triangle (pos_n: one (x0, ..., z2) per triangle): the triangle's
    centroid picks the nearest LOD0 triangle FACING ITS WAY (SurfaceIndex.nearest with its normal: a decimated face of
    a thin slab can sit nearer the back face) and so ONE LOD0 chart (island, uv_islands with 3D corners); each corner
    then takes LOD0's interpolated UV at its nearest point ON THAT CHART (a sub-index per chart). Per-corner nearest
    points would hand a triangle that straddles a seam corners in two charts, which stretches it across the atlas
    over other charts; kept in one chart, a corner past the chart's edge is clamped onto it (squeezed: lod_follow
    counts such a sliver or a flipped triangle as off, lod_copy_verdict refuses too many). First, the corners of up to
    LOD_DECIMATION_SAMPLE triangles decide whether the LOD is a decimation at all (their P90 distance to LOD0's
    surface over LOD_NOT_DECIMATION of its diagonal: cards, another shape -> ([], stats) without projecting).
    Returns (uvs_n, stats): stats {"tris", "corner_queries", "dist_p90" (share of the diagonal), "decimation",
    "clamped_share" (corners nearer another chart than their own by over 1e-3 of the diagonal)}. A LOD with more
    vertices than LOD0 works the same (each corner is projected); LOD0's zero-area triangles are not in the index."""
    index = index or SurfaceIndex(pos0)
    islands0 = islands0 if islands0 is not None else uv_islands(uvs0, pos0)

    def p90(xs):
        xs = sorted(xs)
        return xs[int(0.9 * (len(xs) - 1))] if xs else None
    step = max(1, len(pos_n) // LOD_DECIMATION_SAMPLE)
    probe = [index.nearest(p[3 * i:3 * i + 3]) for p in pos_n[::step] for i in range(3)]
    pp90 = p90([h[0][0] ** 0.5 / index.diag for h in probe if h])
    if pp90 is None or pp90 > LOD_NOT_DECIMATION:
        return [], {"tris": len(pos_n), "corner_queries": len(probe), "dist_p90": None if pp90 is None else
                    round(pp90, 5), "decimation": False, "clamped_share": None, "sampled": True}
    members: dict = {}
    for t, i in enumerate(islands0):
        members.setdefault(i, set()).add(t)
    subs: dict = {}
    eps = 1e-5 * index.diag
    cache: dict = {}
    out, dist, clamped, queries = [], [], 0, 0
    for p in pos_n:
        cen = ((p[0] + p[3] + p[6]) / 3, (p[1] + p[4] + p[7]) / 3, (p[2] + p[5] + p[8]) / 3)
        nrm = _tri_normal(p)
        hits = index.nearest(cen, eps=eps, normal=nrm)
        if not hits:
            out.append((0.0,) * 6)
            continue
        isl = islands0[hits[0][1]]
        tri = []
        for i in range(3):
            c = (p[3 * i], p[3 * i + 1], p[3 * i + 2])
            key = (round(c[0], 4), round(c[1], 4), round(c[2], 4), isl)
            if key not in cache:
                queries += 1
                near = index.nearest(c, eps=eps)
                own = [h for h in near if islands0[h[1]] == isl]
                if not own:
                    if isl not in subs:
                        subs[isl] = SurfaceIndex(pos0, cell=index.h, only=members[isl])
                    own = subs[isl].nearest(c, eps=eps)
                d, t, b0, b1, b2 = own[0]
                cache[key] = (_uv_at(uvs0[t], (b0, b1, b2)), d ** 0.5 / index.diag,
                              d ** 0.5 - near[0][0] ** 0.5 > 1e-3 * index.diag)
            uv, dd, cl = cache[key]
            tri.extend(uv)
            dist.append(dd)
            clamped += cl
        out.append(tuple(tri))
    dp90 = p90(dist)
    return out, {"tris": len(pos_n), "corner_queries": queries, "dist_p90": None if dp90 is None else round(dp90, 5),
                 "decimation": dp90 is not None and dp90 <= LOD_NOT_DECIMATION,
                 "clamped_share": round(clamped / max(1, len(dist)), 4)}


def read_lightmap_triangles(dm, ch: int) -> tuple:
    """(uvs, pos) of a DynamicMesh's UV set `ch` (Unreal). Positions and triangle indices come in two bulk calls (as
    web_trim did before 3f); UVs too when the channel has one UV per vertex (no seams), checked against the per-triangle
    read on the first triangles, else one get_triangle_u_vs per triangle (~20 k triangles/s, ws_uv_dump on Serre)."""
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
    vp = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])
    pos = [(vp[t.x].x, vp[t.x].y, vp[t.x].z, vp[t.y].x, vp[t.y].y, vp[t.y].z, vp[t.z].x, vp[t.z].y, vp[t.z].z)
           for t in tris]
    uvs = None
    try:
        _dm, uv_list, valid, gaps, split = unreal.GeometryScript_UVs.get_mesh_per_vertex_u_vs(dm, ch)
        if valid and not gaps and not split:
            vu = lists.convert_uv_list_to_array(uv_list)
            cand = [(vu[t.x].x, vu[t.x].y, vu[t.y].x, vu[t.y].y, vu[t.z].x, vu[t.z].y) for t in tris]
            for i in range(min(32, len(tris))):          # check the effect: the bulk read matches the per-triangle one
                a, b, c, ok = q.get_triangle_u_vs(dm, ch, i)
                if not ok or max(abs(x - y) for x, y in zip(cand[i], (a.x, a.y, b.x, b.y, c.x, c.y))) > 1e-6:
                    break
            else:
                uvs = cand
    except Exception:  # noqa: BLE001 - the per-triangle read below is the reference
        uvs = None
    if uvs is None:
        uvs, keep = [], []
        for i in range(len(tris)):
            a, b, c, ok = q.get_triangle_u_vs(dm, ch, i)
            if ok:
                uvs.append((a.x, a.y, b.x, b.y, c.x, c.y))
                keep.append(pos[i])
        pos = keep
    return uvs, pos


# ------------------------------------------------------------------------------------------------------- facts

_SME: list = []


def _mesh_subsystem():
    """StaticMeshEditorSubsystem for READS (cached; its module loaded when a commandlet has not). Writes go through
    prep._mesh_lib(), which also makes mesh builds synchronous so a re-read sees the rebuilt mesh."""
    if not _SME or _SME[0] is None:
        sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        if sub is None:
            unreal.load_module("StaticMeshEditor")
            sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        _SME[:] = [sub]
    return _SME[0]


class MeshFacts:
    """What the rules need to know about one static mesh, read lazily (a DynamicMesh copy costs ~0.1-3 s) and once.
    From a recorded fixture the values are already there and `mesh` is None: a value never recorded reads as None
    and the rule that needs it stays quiet."""

    FIELDS = ("name", "num_tris", "lods", "lm_channel", "n_uv_sets", "base_res", "surface_m2", "uv_nan", "foliage",
              "instancer_bp", "min_lm_res", "gen_lm_uvs") + ("uv_range_ok", "islands", "islands_uv", "utilisation",
                                                            "stretch_p90_p10", "degenerate_share")
    UV_FIELDS = ("uv_range_ok", "islands", "islands_uv", "utilisation", "stretch_p90_p10", "degenerate_share")

    def __init__(self, key: str, mesh=None, data: dict | None = None, area_cache: dict | None = None):
        self.key, self.mesh = key, mesh
        d = dict(data or {})
        ov = d.pop("overlap", None) or {}
        # an older fixture's overlap is the 128-grid measure: not this one, so it is not replayed (the rule stays quiet)
        self._overlap = {int(k): v for k, v in ov.items()} if d.pop("uv_v", None) == UV_MEASURE else {}
        self._d = d
        self._dm = None
        self._uv = None                      # (uvs, pos) of LOD0's lightmap channel, until release()
        self._ov_grid: dict = {}             # sampling grid -> overlap (several resolutions share a grid)
        self._area_cache = area_cache if area_cache is not None else {}

    # -- unreal reads (only when self.mesh is set)
    def _dynamic_mesh(self):
        """LOD0 render data as a DynamicMesh: the copy bake_audit._uv_problem made (lightmap UVs as the bake sees
        them, after build settings). Kept until release()."""
        if self._dm is None:
            read = unreal.GeometryScriptMeshReadLOD()
            read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
            dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
                self.mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
            self._dm = dm if outcome == unreal.GeometryScriptOutcomePins.SUCCESS else False
        return self._dm or None

    def _read(self, k):
        m = self.mesh
        if k == "name":
            return m.get_name()
        if k == "num_tris":
            return m.get_num_triangles(0)
        if k == "lods":
            return m.get_num_lods()
        if k == "lm_channel":
            return m.get_editor_property("light_map_coordinate_index")
        if k == "base_res":
            return m.get_editor_property("light_map_resolution")
        if k == "n_uv_sets":
            dm = self._dynamic_mesh()
            return unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) if dm else None
        if k == "surface_m2":
            from webship import lighting
            return lighting._surface_m2(m, self._area_cache)
        if k == "uv_nan":
            self._uv_data()                  # sets it when the lightmap UVs hold NaN / infinite values
            return self._d.get("uv_nan", False)
        if k in MeshFacts.UV_FIELDS:
            self._uv_facts()
            return self._d.get(k)
        if k in ("min_lm_res", "gen_lm_uvs"):
            try:                             # a read: not prep._mesh_lib(), which makes mesh builds synchronous
                s = _mesh_subsystem().get_lod_build_settings(m, 0)
                self._d["min_lm_res"] = int(s.get_editor_property("min_lightmap_resolution"))
                self._d["gen_lm_uvs"] = bool(s.get_editor_property("generate_lightmap_u_vs"))
            except Exception:  # noqa: BLE001 - not readable: the padding rule stays quiet
                self._d["min_lm_res"] = self._d["gen_lm_uvs"] = None
            return self._d[k]
        if k == "foliage":
            from webship import impostors
            return any(impostors._root_name(s.get_editor_property("material_interface")) == FOLIAGE_MASTER
                       for s in m.get_editor_property("static_materials"))
        if k == "instancer_bp":
            return False                     # collect() sets it
        raise KeyError(k)

    def get(self, k):
        if k not in self._d:
            if self.mesh is None:
                return None
            self._d[k] = self._read(k)
        return self._d[k]

    def set(self, k, v):
        self._d[k] = v

    def __getattr__(self, k):
        if k in MeshFacts.FIELDS:
            return self.get(k)
        raise AttributeError(k)

    def _uv_data(self):
        """(uvs, pos) of LOD0's lightmap channel (see "lightmap UV geometry"), read once from the render-data
        DynamicMesh; None when unreadable (no channel, NaN / infinite UVs: uv_nan is then set)."""
        if self._uv is None and self.mesh is not None:
            self._uv = False
            dm, ch, n = self._dynamic_mesh(), self.get("lm_channel"), self.get("n_uv_sets")
            if dm and n is not None and ch is not None and ch < n:
                uvs, pos = read_lightmap_triangles(dm, ch)
                if any(x != x or x in (float("inf"), float("-inf")) for q in uvs for x in q):
                    self._d["uv_nan"] = True
                else:
                    self._uv = (uvs, pos)
            self._d.setdefault("uv_nan", False)
        return self._uv or None

    def _uv_facts(self) -> None:
        """Fill the UV_FIELDS (and the 256-grid overlap) from one read of the triangles: None each when unreadable."""
        if "utilisation" in self._d or self.mesh is None:
            return
        data = self._uv_data()
        summary = uv_summary(*data) if data else {}
        for k in MeshFacts.UV_FIELDS:
            self._d[k] = summary.get(k)
        if data:
            self._ov_grid[UV_GRID] = summary.get("overlap_256")

    def overlap(self, res: int | None = None) -> float | None:
        """Share of the covered lightmap UV samples that two triangles claim (uv_raster): real overlap, sampled on
        overlap_grid(res) (UV_GRID up to res 256, the texel grid above). It does NOT reproduce Lightmass' "overlapping
        by N %" (see "lightmap UV geometry" and the calibration note): Serre's 12-33 % meshes measure 0.2-0.9 % here,
        and what Lightmass reported there is caught by tiny_islands() / utilisation. Memoised per res. None: not
        measured (no mesh, NaN or infinite UVs, no such channel)."""
        res = int(res or 0)
        if res not in self._overlap:
            if self.mesh is None:
                return None
            g = overlap_grid(res)
            self._uv_facts()                 # every UV fact from the same read, before uv_problem releases it
            if g not in self._ov_grid:       # one raster per grid: res 16-256 share the 256 one
                data = self._uv_data()
                self._ov_grid[g] = uv_overlap_share(data[0], g) if data else None
            self._overlap[res] = self._ov_grid[g]
        return self._overlap[res]

    def prime(self, resolutions) -> None:
        """Measure every resolution this mesh is used at while its triangles are in memory, then release them: a mesh
        lit at 32 and 512 is read once (uv_problem calls it with the mesh's resolutions in the Ctx)."""
        for res in resolutions:
            self.overlap(res)
        self.release()

    def tiny_islands(self, res: int, min_texels: float) -> tuple | None:
        """(count, share of the surface) of islands under min_texels x min_texels texels at res; None if unknown."""
        isl = self.get("islands_uv")
        return tiny_islands_of(isl, res, min_texels) if isl and res else None

    def release(self) -> None:
        self._dm = None
        self._uv = None

    def to_json(self, full: bool = False) -> dict:
        if full and self.mesh is not None:
            for k in MeshFacts.FIELDS:
                self.get(k)
        out = {k: v for k, v in self._d.items()}
        out["overlap"] = {str(k): v for k, v in sorted(self._overlap.items())}
        out["uv_v"] = UV_MEASURE
        return out


class Ctx:
    """Everything the rules read. components: list of CompFacts dicts (see collect); meshes: mesh_key -> MeshFacts;
    world_facts: {"lightmass": {...}, "compress_lightmaps", "importance_volume", "lights": [...]};
    purpose "audit" (the menu / report) or "setup" (lighting.setup's own pass)."""

    def __init__(self, cfg: dict, zones: dict | None = None, play_box=None, importance_volume_bounds=None,
                 components: list | None = None, world_facts: dict | None = None, meshes: dict | None = None,
                 world_name: str = "", deep: bool = True, purpose: str = "audit", seconds: float = 0.0):
        self.cfg, self.zones, self.play_box = cfg, zones, play_box
        self.importance_volume_bounds = importance_volume_bounds or []
        self.components = components or []
        self.world_facts = world_facts or {}
        self.meshes = meshes or {}
        self.world_name, self.deep, self.purpose, self.seconds = world_name, deep, purpose, seconds

    def release(self) -> None:
        for mf in self.meshes.values():
            mf.release()


# CompFacts keys written to JSON (the "_actor" / "_component" / "_mesh" unreal refs and "mf" never are)
COMP_KEYS = ("label", "mesh_name", "mesh_key", "instanced", "instancer", "instances", "mobility", "lightmap_type",
             "res", "override", "size_m", "bounds", "zone", "scale_area", "class", "materials", "foliage")


def facts_to_json(ctx: Ctx, full: bool = False) -> dict:
    return {"version": 1, "world": ctx.world_name, "deep": ctx.deep, "purpose": ctx.purpose, "cfg": ctx.cfg,
            "zones": ctx.zones, "play_box": ctx.play_box, "importance_volume_bounds": ctx.importance_volume_bounds,
            "world_facts": ctx.world_facts,
            "meshes": {k: mf.to_json(full) for k, mf in sorted(ctx.meshes.items())},
            "components": [{k: cf.get(k) for k in COMP_KEYS} for cf in ctx.components]}


def facts_from_json(d: dict, cfg: dict | None = None) -> Ctx:
    """A Ctx from facts_to_json / a fixture. cfg replaces the recorded settings (e.g. another profile's)."""
    meshes = {k: MeshFacts(k, None, v) for k, v in (d.get("meshes") or {}).items()}
    comps = []
    for c in d.get("components") or []:
        cf = {k: c.get(k) for k in COMP_KEYS}
        cf["mf"] = meshes.get(cf["mesh_key"]) or MeshFacts(cf["mesh_key"] or "", None, {})
        comps.append(cf)
    return Ctx(cfg if cfg is not None else (d.get("cfg") or {}), d.get("zones"), d.get("play_box"),
               d.get("importance_volume_bounds"), comps, d.get("world_facts"), meshes, d.get("world", ""),
               d.get("deep", True), d.get("purpose", "audit"))


def load(path: str, cfg: dict | None = None) -> Ctx:
    with open(path, encoding="utf-8") as f:
        return facts_from_json(json.load(f), cfg)


def settings() -> dict:
    """The project's bake settings: its scene profile's "bake" under intake.json "lighting" (profiles.bake_settings)."""
    from webship import intake, profiles
    return profiles.bake_settings(intake.load_intake().get("profile"))


def _mobility(v) -> str:
    if v == unreal.ComponentMobility.MOVABLE:
        return "movable"
    return "stationary" if v == unreal.ComponentMobility.STATIONARY else "static"


def comp_facts(actor, c, meshes: dict, cfg: dict | None = None, zones: dict | None = None,
               area_cache: dict | None = None) -> dict:
    """CompFacts of one StaticMeshComponent (Unreal). meshes: mesh_key -> MeshFacts, shared so a mesh is read once.
    cfg given: "class" is filled (may read the mesh's surface for small dense meshes, as the old audit did)."""
    from webship import impostors
    m = c.static_mesh
    inst = isinstance(c, unreal.InstancedStaticMeshComponent)
    instancer = actor.get_class().get_name().startswith(INSTANCER_PREFIX)
    key = m.get_path_name() if m else ""
    if m and key not in meshes:
        meshes[key] = MeshFacts(key, m, area_cache=area_cache)
    mf = meshes.get(key) or MeshFacts("", None, {})
    if instancer and m:
        mf.set("instancer_bp", True)
    override = bool(c.get_editor_property("override_light_map_res"))
    res = (c.get_editor_property("overridden_light_map_res") if override
           else (m.get_editor_property("light_map_resolution") if m else 0))
    origin, extent, _r = unreal.SystemLibrary.get_component_bounds(c)
    scale = c.get_world_scale()
    mats = sorted({n for n in (impostors._root_name(x) for x in c.get_materials() if x) if n})
    cf = {"label": actor.get_actor_label(), "mesh_name": m.get_name() if m else "", "mesh_key": key,
          "instanced": inst, "instancer": instancer, "instances": c.get_instance_count() if inst else 1,
          "mobility": _mobility(c.get_editor_property("mobility")),
          "lightmap_type": "volumetric" if c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC
          else "default",
          "res": int(res), "override": override, "size_m": 2 * max(extent.x, extent.y, extent.z) / 100.0,
          "bounds": [origin.x, origin.y, origin.z, extent.x, extent.y, extent.z],
          "zone": "play", "scale_area": abs(scale.x * scale.y + scale.y * scale.z + scale.x * scale.z) / 3,
          "class": None, "materials": mats, "foliage": FOLIAGE_MASTER in mats,
          "mf": mf, "_actor": actor, "_component": c, "_mesh": m}
    if zones and zones.get("play"):
        from webship import zones as _zones
        cf["zone"] = _zones.zone_of(origin, extent, zones)
    if cfg is not None and m:
        cf["class"] = component_class(cf, cfg)
    return cf


def _lightmass_facts(ws) -> dict:
    keys = ("static_lighting_level_scale", "indirect_lighting_quality", "indirect_lighting_smoothness",
            "num_indirect_lighting_bounces", "num_sky_lighting_bounces", "use_ambient_occlusion",
            "volumetric_lightmap_detail_cell_size")
    out = {}
    try:
        ls = ws.get_editor_property("lightmass_settings")
        for k in keys:
            v = ls.get_editor_property(k)
            out[k] = v if isinstance(v, (bool, int, float)) else str(v)
    except Exception as e:  # noqa: BLE001 - facts, not a failure
        out["error"] = str(e)
    return out


def _compress_lightmaps(ws):
    """LightmassWorldInfoSettings.compress_lightmaps (present in 5.9 Python, API spike 2026-12). None if unreadable."""
    try:
        return bool(ws.get_editor_property("lightmass_settings").get_editor_property("compress_lightmaps"))
    except Exception:  # noqa: BLE001
        return None


def _light_facts(world) -> list:
    from webship import effects
    out = []
    for a in list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Light)) + \
            list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SkyLight)):
        if effects.is_fx(a):
            continue            # an effect's light (effects.place): movable, never baked. Same skip in both enumerations
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight) \
            else a.get_component_by_class(unreal.LightComponent)
        if not comp:
            continue
        e = {"label": a.get_actor_label(), "type": a.get_class().get_name(),
             "mobility": _mobility(comp.get_editor_property("mobility")),
             "intensity": float(comp.get_editor_property("intensity")), "radius": None}
        try:                                 # point / spot / rect only (lights_export reads it the same way)
            e["radius"] = float(comp.get_editor_property("attenuation_radius")) / 100.0
        except Exception:  # noqa: BLE001
            pass
        out.append(e)
    return out


def collect(world=None, cfg: dict | None = None, deep: bool = True, purpose: str = "audit") -> Ctx:
    """The only function reading the level. purpose "audit": every StaticMeshComponent with a mesh; "setup": only
    instanced components outside prep's instancers, with or without a mesh (what lighting._vegetation_volumetric
    visited: lighting.setup's vegetation pass needs nothing else and must stay fast)."""
    from webship import impostors, intake
    assert impostors.FOLIAGE_MASTER == FOLIAGE_MASTER
    t0 = time.time()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    cfg = cfg if cfg is not None else settings()
    zones = intake.load_intake().get("zones")       # never proposed here: the audit must not write intake.json
    meshes: dict = {}
    area_cache: dict = {}
    comps = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if purpose == "setup":
            if actor.get_class().get_name().startswith(INSTANCER_PREFIX):
                continue
            for c in actor.get_components_by_class(unreal.InstancedStaticMeshComponent):
                if c.static_mesh:            # no cfg: rule_vegetation reads no threshold, no class needed
                    comps.append(comp_facts(actor, c, meshes, None, None, area_cache))
                else:                        # a meshless ISM: _vegetation_volumetric changed those too
                    comps.append(_meshless_ism(actor, c))
            continue
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.static_mesh:
                cf = comp_facts(actor, c, meshes, None, zones, area_cache)
                if _baked_single(cf):        # class may read the mesh surface (a DynamicMesh copy): only on
                    # plain lightmapped components, where the old audit read it too; never on instanced ones
                    cf["class"] = component_class(cf, cfg)
                comps.append(cf)
    ivb, play_box, wf = [], None, {}
    if purpose == "audit":
        for v in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.LightmassImportanceVolume):
            o, e = v.get_actor_bounds(False)
            ivb.append([[o.x - e.x, o.y - e.y, o.z - e.z], [o.x + e.x, o.y + e.y, o.z + e.z]])
        if zones and zones.get("play"):
            play_box = [list(zones["play"]["min"]), list(zones["play"]["max"])]
        ws = world.get_world_settings()
        wf = {"lightmass": _lightmass_facts(ws), "compress_lightmaps": _compress_lightmaps(ws),
              "importance_volume": bool(ivb), "lights": _light_facts(world)}
    ctx = Ctx(cfg, zones, play_box, ivb, comps, wf, meshes, world.get_path_name().split(".")[0], deep, purpose,
              time.time() - t0)
    from webship import bake_rules_scene         # scene-level facts (lights, materials, poses): its own module
    bake_rules_scene.scene_facts(world, ctx)
    return ctx


def _meshless_ism(actor, c) -> dict:
    return {"label": actor.get_actor_label(), "mesh_name": "", "mesh_key": "", "instanced": True, "instancer": False,
            "instances": c.get_instance_count(),
            "mobility": _mobility(c.get_editor_property("mobility")),
            "lightmap_type": "volumetric" if c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC
            else "default", "res": 0, "override": False, "size_m": 0.0, "bounds": None, "zone": "play",
            "scale_area": 1.0, "class": None, "materials": [], "foliage": False, "mf": MeshFacts("", None, {}),
            "_actor": actor, "_component": c, "_mesh": None}


def dump(world, path: str, cfg: dict | None = None) -> str:
    """Record the facts of a level as a JSON fixture (no unreal objects): every mesh's facts read in full (the UV
    facts too: one triangle read per mesh, ~20 k triangles/s, so a whole level takes minutes) and its UV overlap
    measured at each lightmapped component's resolution, so the rules replay exactly without Unreal."""
    ctx = collect(world, cfg, deep=True)
    for cf in ctx.components:
        if _lightmapped(cf) and cf["mf"].mesh is not None:
            cf["mf"].overlap(cf["res"])
    data = facts_to_json(ctx, full=True)
    ctx.release()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, default=str)
        f.write("\n")
    return path


# ------------------------------------------------------------------------------------------------ predicates

def _lightmapped(cf: dict) -> bool:
    """Would Lightmass give it a lightmap? Movable: never. Instanced: yes even with Force volumetric (Lightmass
    ignores it on instanced components, Serre_GRP01 2026-12-09). Otherwise unless Force volumetric."""
    if cf["mobility"] == "movable":
        return False
    return bool(cf["instanced"]) or cf["lightmap_type"] != "volumetric"


def _baked_single(cf: dict) -> bool:
    """A plain (not instanced) component that would get a lightmap: the old audit's foliage/small/detailed/UV set."""
    return not cf["instanced"] and cf["mobility"] != "movable" and cf["lightmap_type"] != "volumetric"


def texels(cf: dict) -> int:
    return int(cf["instances"] or 0) * int(cf["res"] or 0) ** 2


def is_detailed(cf: dict, cfg: dict) -> bool:
    """Dense object up to person size: under detail_below_m, at least detail_min_tris, over detail_tris_m2 per m2 of
    surface. The surface (a mesh copy) is read last and only for candidates: the same short-circuit order as
    lighting._lightmap_density had, so the same meshes are read."""
    mf = cf["mf"]
    tris = mf.num_tris
    if tris is None or not cf["size_m"] < cfg["detail_below_m"] or not tris >= cfg["detail_min_tris"]:
        return False
    area = mf.surface_m2
    return area is not None and tris / max(area, 1e-3) > cfg["detail_tris_m2"]


def volumetric_category(cf: dict, cfg: dict) -> tuple | None:
    """("foliage" | "small" | "detailed", reason) for a component that should be lit by the volumetric lightmap
    instead of its own lightmap, else None. THE decision: the bake audit and lighting.setup's quest bake
    (_lightmap_density) both call it. Order as the old audit: plant material, then size, then density.
      foliage   M_WS_Foliage: trees' lightmap UVs overlapped up to 83 % (Serre_GRP01, 2026-12-09)
      small     under volumetric_below_m: Datasmith gave 10 cm soda cans 1024 x 1024 (Serre_GRP01, 2026-12-09)
      detailed  Twinmotion's people: 32 x 32 by surface for 40-160 k triangles, blotchy; 256-512 only sharpened the
                blotches (Serre_GRP01, 2026-12-10)"""
    if cf["foliage"]:
        return "foliage", "plant material (overlapping lightmap UVs)"
    if cf["size_m"] < cfg["volumetric_below_m"]:
        return "small", f"{cf['size_m']:.2f} m"
    if is_detailed(cf, cfg):
        mf = cf["mf"]
        dens = mf.num_tris / max(mf.surface_m2, 1e-3)
        return "detailed", f"{mf.num_tris:,} triangles, {dens:,.0f} per m2, {cf['size_m']:.1f} m"
    return None


def component_class(cf: dict, cfg: dict) -> str:
    """structure / prop / mid / far / foliage / small / detailed: the band of density_texels_per_m it belongs to
    (step 4 sizes lightmaps by it). structure = 2 m and over (lighting's big_mesh_m)."""
    vc = volumetric_category(cf, cfg)
    if vc and vc[0] == "foliage":
        return "foliage"
    if cf.get("zone") in ("mid", "far"):
        return cf["zone"]
    if vc:
        return vc[0]
    return "structure" if cf["size_m"] >= cfg.get("structure_min_m", 2.0) else "prop"


def uv_problem(cf: dict, ctx: Ctx) -> tuple | None:
    """(rule, reason, metrics) for broken lightmap UVs, else None. Not checked in a quick audit (deep False)."""
    if not ctx.deep:
        return None
    mf = cf["mf"]
    ch, n = mf.lm_channel, mf.n_uv_sets
    ov = mf.overlap(cf["res"]) if ch is not None and n is not None and ch < n else None
    # measure every resolution the mesh is used at while its triangles are read, then drop them and its render-LOD
    # DynamicMesh, so a 600-mesh audit never holds hundreds of them (Ctx.release() stays as the backstop)
    mf.prime(_mesh_res(ctx).get(cf["mesh_key"], ()))
    if ch is not None and n is not None and ch >= n:
        return "uv-channel", f"no lightmap UV channel (index {ch}, {n} channels)", {"lm_channel": ch, "n_uv_sets": n}
    if ov is None and mf.uv_nan:
        return "uv-nan", "NaN lightmap UVs", {}
    if ov is not None and ov > ctx.cfg["overlap_max"]:
        return "uv-overlap", f"lightmap UVs overlap {ov:.0%}", {"overlap": round(ov, 4),
                                                               "grid": overlap_grid(cf["res"]),
                                                               "limit": ctx.cfg["overlap_max"]}
    return None


def _outside_volume(cf: dict, ctx: Ctx) -> bool:
    if not ctx.importance_volume_bounds or not cf.get("bounds"):
        return False
    ox, oy, oz, ex, ey, ez = cf["bounds"]
    lo, hi = (ox - ex, oy - ey, oz - ez), (ox + ex, oy + ey, oz + ez)
    for vlo, vhi in ctx.importance_volume_bounds:
        if all(lo[i] <= vhi[i] and hi[i] >= vlo[i] for i in range(3)):
            return False
    return True


def _vegetation_due(cf: dict, ctx: Ctx) -> bool:
    if not cf["instanced"] or cf["instancer"]:
        return False
    if cf["mobility"] != "movable":
        return True
    # setup also fixes a Movable one left without Force volumetric (what _vegetation_volumetric did); the audit
    # skipped Movable components (no lightmap either way), so its output is unchanged
    return ctx.purpose == "setup" and cf["lightmap_type"] != "volumetric"


# ----------------------------------------------------------------------------------------------------- rows

def row(cf: dict | None, index: int | None, rule: str, category: str, severity: str, scope: str, reason: str,
        action: str | None, metrics: dict | None = None) -> dict:
    cf = cf or {}
    return {"actor": cf.get("_actor"), "component": cf.get("_component"), "mesh": cf.get("_mesh"),
            "label": cf.get("label", ""), "mesh_name": cf.get("mesh_name", ""), "rule": rule, "category": category,
            "severity": severity, "scope": scope, "reason": reason, "action": action,
            "metrics": {"instances": cf.get("instances"), "res": cf.get("res"), **(metrics or {})},
            "texels": texels(cf) if cf else 0, "index": index}


def rule_vegetation(ctx: Ctx) -> list:
    """Instanced vegetation (HISM / ISM outside prep's instancers) not Movable -> Movable. Lightmass ignores
    "Force volumetric" on instanced components and gives each instance its own lightmap (Serre_GRP01, 2026-12-09:
    5 grass HISMs of 3,387 instances = three 8192 x 8192 atlases, 400 of 555 MB of _BuiltData; Desert's 809 MB
    before). Movable is never lightmapped; with a Static sun it casts no dynamic shadow: no runtime cost on Quest."""
    return [row(cf, i, "instanced-vegetation", "vegetation", "warn", "both",
                f"{cf['instances']} instances, each would get a {cf['res']} x {cf['res']} lightmap", "movable")
            for i, cf in enumerate(ctx.components) if _vegetation_due(cf, ctx)]


def rule_web_props(ctx: Ctx) -> list:
    """prep's lightmapped instancers (BP_WebShipInstances): their per-instance lightmap tile can't be read from Python
    nor exported to glTF, so the props came out unlit on the web (Serre_GRP01, 2026-12-09: 253 tables, benches,
    counters). Information: the "quest" bake expands them (lighting._expand_instancers)."""
    return [row(cf, i, "instancer-web", "web_props", "info", "web",
                f"{cf['instances']} lightmapped copies; the quest bake expands them for the web export", None)
            for i, cf in enumerate(ctx.components)
            if cf["instanced"] and cf["instancer"] and cf["mobility"] != "movable"]


def _rule_volumetric(cat: str):
    def rule(ctx: Ctx) -> list:
        out = []
        for i, cf in enumerate(ctx.components):
            if _baked_single(cf):
                vc = volumetric_category(cf, ctx.cfg)
                if vc and vc[0] == cat:
                    out.append(row(cf, i, cat, cat, "info" if cat == "small" else "warn", "both", vc[1], "volumetric"))
        return out
    return rule


rule_foliage = _rule_volumetric("foliage")
rule_foliage.__name__ = "rule_foliage"
rule_foliage.__doc__ = ("Plants on M_WS_Foliage -> volumetric lightmap: their lightmap UVs overlap (trees up to 83 %, "
                        "Serre_GRP01, 2026-12-09).")
rule_small = _rule_volumetric("small")
rule_small.__name__ = "rule_small"
rule_small.__doc__ = ("Objects under volumetric_below_m -> volumetric lightmap: a 10 cm can doesn't need its own map "
                      "(Datasmith gave Serre_GRP01's soda cans 1024 x 1024, 2026-12-09).")
rule_detailed = _rule_volumetric("detailed")
rule_detailed.__name__ = "rule_detailed"
rule_detailed.__doc__ = ("Dense objects up to person size -> volumetric lightmap: Twinmotion's people got 32 x 32 by "
                         "surface for 40-160 k triangles and hundreds of UV islands, blotchy; bigger maps only sharpened "
                         "the blotches (Serre_GRP01, 2026-12-10).")


def rule_bad_uvs(ctx: Ctx) -> list:
    """Broken lightmap UVs: a channel the mesh doesn't have, NaN UVs, or overlap over overlap_max. Checked on plain
    components left in the bake AND on prep's instancers: the old audit `continue`d on instanced components before
    this check and missed Serre_GRP01's Rock_5, Rock_3, Kids_Game_P7Z and Bridge_01 (Lightmass: 12-33 % overlap,
    2026-12; that turned out to be a collapsed layout, which rule_uv_islands_tiny reports, see "lightmap UV geometry").
    Overlap -> regen_uvs (plain and instanced: it fixes the mesh, so every component using it). No channel / NaN: plain
    component -> volumetric lightmap (as before), instanced -> no action (Force volumetric is ignored on instanced
    components).
    Instanced components outside prep's instancers (Twinmotion's ISM / HISM vegetation) get no UV check: rule_vegetation
    makes them Movable, so they have no lightmap. A mesh they share with a plain lightmapped component is checked
    through that component."""
    out = []
    for i, cf in enumerate(ctx.components):
        single = _baked_single(cf) and volumetric_category(cf, ctx.cfg) is None
        inst = cf["instanced"] and cf["instancer"] and cf["mobility"] != "movable"
        if not (single or inst):
            continue
        p = uv_problem(cf, ctx)
        if p:
            rule, reason, metrics = p
            act = "regen_uvs" if rule == "uv-overlap" else (None if inst else "volumetric")
            if rule == "uv-overlap":
                metrics = dict(metrics, mesh_res=_pack_res(ctx, cf["mesh_key"]) or [cf["res"]], **_regen_extras(ctx))
            r = row(cf, i, rule, "bad_uvs", "warn", "both", reason, act, metrics)
            if act == "regen_uvs":
                r["targets"] = [_target(i, cf, "inst" if inst else "single")]
            out.append(r)
    return out


def _uv_kind(cf: dict, ctx: Ctx) -> str | None:
    """"single" / "inst" for the components the UV rules check (plain baked, not volumetric; prep's lightmapped
    instancers), else None. Deep audits only."""
    if not ctx.deep:
        return None
    if _baked_single(cf) and volumetric_category(cf, ctx.cfg) is None:
        return "single"
    if cf["instanced"] and cf["instancer"] and cf["mobility"] != "movable":
        return "inst"
    return None


def _mesh_res(ctx: Ctx) -> dict:
    """mesh_key -> sorted distinct resolutions of the components the UV rules check (cached on the Ctx): uv_problem
    measures them all in one read of the mesh (MeshFacts.prime); regen_uvs re-measures each (see _pack_res)."""
    got = getattr(ctx, "_uv_res", None)
    if got is None:
        got = {}
        for cf in ctx.components:
            if cf["mesh_key"] and cf["res"] and _uv_kind(cf, ctx):
                got.setdefault(cf["mesh_key"], set()).add(int(cf["res"]))
        got = {k: sorted(v) for k, v in got.items()}
        ctx._uv_res = got
    return got


def _uv_checked(cf: dict, ctx: Ctx) -> str | None:
    """_uv_kind, and quiet when the channel / NaN check already fired."""
    kind = _uv_kind(cf, ctx)
    if not kind:
        return None
    p = uv_problem(cf, ctx)
    return None if p and p[0] in ("uv-channel", "uv-nan") else kind


def _next_pow2(n: int) -> int:
    p = 4
    while p <= n:
        p *= 2
    return p


def _density_sized(cf: dict, ctx: Ctx) -> bool:
    """Does bake_budget's density rule size this component's lightmap? Then the UV rules propose no resolution change
    of their own (two rules moving one lightmap two ways would both run: run_actions dedupes per action)."""
    from webship import bake_budget
    return bool(bake_budget._eligible(cf) and bake_budget.class_band(cf, ctx.cfg) and bake_budget._side(cf))


def _pack_res(ctx: Ctx, key: str) -> list:
    """The resolutions regen_uvs packs and re-measures a mesh for: those its components are lit at now, plus the one
    the density rule will move each to (a table the density rule takes from 128 to 32 must be packed for 32)."""
    out = set(_mesh_res(ctx).get(key, ()))
    from webship import bake_budget
    for cf in ctx.components:
        if cf["mesh_key"] == key and _uv_kind(cf, ctx) and _density_sized(cf, ctx):
            out.add(int(bake_budget.band_res(int(cf["res"]), bake_budget._side(cf),
                                             bake_budget.class_band(cf, ctx.cfg), ctx.cfg)))
    return sorted(out)


# component-level actions: one row per component; every other UV row is one per (mesh, rule)
COMPONENT_ACTIONS = ("raise_res", "lower_res", "volumetric")
HARD_UV_RULES = ("uv-overlap", "uv-range", "uv-islands-tiny")   # regen_uvs may turn their rows "fail"
_SEV_RANK = {"fail": 0, "warn": 1, "info": 2}


def _target(i: int, cf: dict, kind: str) -> dict:
    """What a regen_uvs row needs of one component it covers, should the mesh go volumetric instead (act_regen_uvs'
    fallback): row()'s keys, without the MeshFacts (rows are plain data, test_round_trip compares them)."""
    return {"index": i, "kind": kind, **{k: cf.get(k) for k in ("_actor", "_component", "_mesh", "mesh_name",
                                                                  "instances", "res")}, "label": cf.get("label") or ""}


def _regen_extras(ctx: Ctx) -> dict:
    """Metrics every regen_uvs row carries: lightmap_max, the biggest map the density target ever gives (act_regen_uvs
    goes volumetric without trying when the mesh is too dense even there), and overlap_max (a generated layout over
    it is rejected, whatever rule fired: _generate_lightmap_uvs)."""
    return {"lightmap_max": int(ctx.cfg.get("lightmap_max") or 1024),
            "overlap_max": ctx.cfg.get("overlap_max", OVERLAP_MAX_DEFAULT)}


def _grouped_rows(ctx: Ctx, rule: str, category: str, fire) -> list:
    """Rows of a per-component UV check, deduplicated: fire(cf, kind) -> (severity, reason, action, metrics) | None.
    A mesh-level outcome (no action, regen_uvs) is ONE row per mesh, on its first component (Select still works),
    with the component count, the instances and the resolution range in its metrics (Datasmith scenes place one
    mesh dozens of times). Component-level actions still need every component: one row each, reason suffixed
    "(x N components)" so the report reads them as one group."""
    hits: dict = {}
    for i, cf in enumerate(ctx.components):
        kind = _uv_checked(cf, ctx)
        f = fire(cf, kind) if kind else None
        if f:
            hits.setdefault(cf["mesh_key"], []).append((i, cf, f, kind))
    out = []
    for key, lst in hits.items():
        n = len(lst)
        suffix = f" (x {n} components)" if n > 1 else ""
        mesh_level = [h for h in lst if h[2][2] not in COMPONENT_ACTIONS]
        if mesh_level:
            i, cf, (_sev, reason, act, m), _kind = mesh_level[0]
            sev = min((h[2][0] for h in mesh_level), key=_SEV_RANK.get)
            res = [int(h[1]["res"] or 0) for h in mesh_level]
            m = dict(m, components=len(mesh_level),
                     instances_total=sum(int(h[1]["instances"] or 0) for h in mesh_level), res_min=min(res), res_max=max(res), mesh_res=_pack_res(ctx, key) or res)
            if act == "regen_uvs":
                m.update(_regen_extras(ctx))
            r = row(cf, i, rule, category, sev, "both", reason + suffix, act, m)
            if act == "regen_uvs":           # every component it covers: the volumetric fallback needs them all
                r["targets"] = [_target(h[0], h[1], h[3]) for h in mesh_level]
            out.append(r)
        for i, cf, (sev, reason, act, m), _kind in lst:
            if act in COMPONENT_ACTIONS:
                out.append(row(cf, i, rule, category, sev, "both", reason + suffix, act, m))
    return out


def _tiny_due(cf: dict, ctx: Ctx) -> tuple | None:
    """(count, share) when its islands under tiny_island_texels^2 hold over TINY_SHARE_MAX of its surface."""
    t = cf["mf"].tiny_islands(cf["res"], ctx.cfg.get("tiny_island_texels", 2))
    return t if t is not None and t[1] > TINY_SHARE_MAX else None


def rule_uv_range(ctx: Ctx) -> list:
    """Lightmap UVs outside 0..1 (UV_RANGE_TOL): "Object has wrapping UVs", the texels wrap onto the other side of the
    map. Warn -> regen_uvs. One row per mesh."""
    return _grouped_rows(ctx, "uv-range", "bad_uvs", lambda cf, kind: (
        ("warn", "lightmap UVs outside 0..1 (wrapping)", "regen_uvs", {"limit": 0})
        if cf["mf"].uv_range_ok is False else None))


def rule_uv_islands_tiny(ctx: Ctx) -> list:
    """Most of the surface in islands smaller than tiny_island_texels x tiny_island_texels texels at the component's
    resolution: each tiny island bakes from one or two texels shared with its neighbours, so it bleeds or comes out
    black. THE Serre_GRP01 case Lightmass reported as 12-33 % "overlapping" (Rock_5, Rock_3, Kids_Game_P7Z,
    Bridge_01, 2026-12): ~1,000 charts each shrunk to a sub-texel dot, 0.6-2.7 % of the map used (a collapsed layout).
    Collapsed (utilisation under UV_COLLAPSED) -> regen_uvs, one row per mesh: a bigger map does not help (at twice
    the resolution 47-100 % of their surface is still in tiny islands). Otherwise raise_res one power of two (up to
    lightmap_max), else volumetric (plain) / nothing (instanced); and nothing on a component the density rule sizes
    (bake_budget decides its resolution).
    Step 3e kept those information rows on purpose: Serre_GRP01's 2026-12-11 bake warned on two of them
    (DishCabinet01Washer 85 % tiny at 32 -> 32.3 %, Cabinet_028 48 % -> 21.7 %) but baked 14 tables at 100 % tiny
    silent, so the engine's overlap warning does not follow this share and acting on it would regenerate (or send to
    the volumetric lightmap) meshes the engine has no complaint about. The likelier source of the remaining warnings
    is the LODs' lightmap UVs (Rock_5's untouched imported LOD1-3): rule lod-uv-follow / act_lod_uv_copy (step 3f)."""
    top = int(ctx.cfg.get("lightmap_max") or 1024)
    k = ctx.cfg.get("tiny_island_texels", 2)

    def fire(cf, kind):
        t = _tiny_due(cf, ctx)
        if not t:
            return None
        mf = cf["mf"]
        util = mf.utilisation
        m = {"tiny_islands": t[0], "islands": mf.islands, "tiny_share": round(t[1], 3), "limit": TINY_SHARE_MAX,
             "utilisation": util, "tiny_texels": k}
        why = f"{t[1]:.0%} of the surface in {t[0]:,} of {mf.islands or '?'} UV islands under {k} x {k} texels"
        if util is not None and util < UV_COLLAPSED:
            return "warn", f"collapsed lightmap layout: {util:.1%} of the map used, {why}", "regen_uvs", m
        why = f"{why} at {cf['res']}: they bleed or bake black"
        if _density_sized(cf, ctx):
            return "warn", why + (" (its lightmap size is the density rule's; the engine's overlap warning does not "
                                  "follow this share (3e: 14 tables at 100 % tiny baked silent))"), None, m
        up = _next_pow2(int(cf["res"] or 0))
        if up <= top:
            m["target_res"] = up
            return "warn", why, "raise_res", m
        return "warn", why, "volumetric" if kind == "single" else None, m
    return _grouped_rows(ctx, "uv-islands-tiny", "bad_uvs", fire)


def _density(cf: dict, res: int) -> float | None:
    """Lightmap texels per metre actually used: res x sqrt(utilisation) / sqrt(surface in m2 at the component's
    scale)."""
    mf = cf["mf"]
    util, area = mf.utilisation, mf.surface_m2
    if util is None or not area:
        return None
    return res * util ** 0.5 / max(area * (cf.get("scale_area") or 1.0), 1e-6) ** 0.5


def rule_uv_utilisation(ctx: Ctx) -> list:
    """Lightmap UVs using under utilisation_min of the map: the rest is paid for and never lit. Information; lower_res
    one step when the texel density then stays at or above the bottom of the component's class band
    (density_texels_per_m), on components the density rule does not size (prep's instancers). Not on components
    rule_uv_islands_tiny reports (a collapsed layout is that rule's)."""
    lo_util = ctx.cfg.get("utilisation_min")
    if lo_util is None:
        return []
    bands = ctx.cfg.get("density_texels_per_m") or {}

    def fire(cf, kind):
        util = cf["mf"].utilisation
        if util is None or util >= lo_util or _tiny_due(cf, ctx):
            return None
        res = int(cf["res"] or 0)
        m = {"utilisation": util, "limit": lo_util}
        band = bands.get(cf.get("class") or component_class(cf, ctx.cfg))
        dens = _density(cf, res // 2) if res >= 8 else None
        if band and dens is not None and dens >= band[0] and not _density_sized(cf, ctx):
            m["target_res"], m["density_after"] = res // 2, round(dens, 1)
            return "info", f"lightmap UVs use {util:.0%} of the map", "lower_res", m
        return "info", f"lightmap UVs use {util:.0%} of the map", None, m
    return _grouped_rows(ctx, "uv-utilisation", "uv_layout", fire)


def rule_uv_stretch(ctx: Ctx) -> list:
    """Uneven texel density across the mesh: P90 / P10 of (UV area / 3D area) per triangle over stretch_p90_p10_max:
    some parts get many texels, others a few. Advisory (no action): uneven density is often deliberate (a floor gets
    more than its underside) and regenerating for it alone would change good layouts."""
    lim = ctx.cfg.get("stretch_p90_p10_max")
    if lim is None:
        return []
    return _grouped_rows(ctx, "uv-stretch", "uv_layout", lambda cf, kind: (
        ("info", f"uneven lightmap texel density (P90 / P10 {cf['mf'].stretch_p90_p10:.1f})", None,
         {"stretch_p90_p10": cf["mf"].stretch_p90_p10, "limit": lim})
        if (cf["mf"].stretch_p90_p10 or 0) > lim else None))


DEGENERATE_WARN, DEGENERATE_FAIL = 0.001, 0.25


def rule_degenerate_tris(ctx: Ctx) -> list:
    """Zero-area triangles in 3D: they take lightmap texels and bake nothing (xatlas and Lightmass skip them, mostly
    harmless). Over DEGENERATE_WARN: warn; over DEGENERATE_FAIL: "fail", clean the model in the source (DCC) and
    re-export. One row per mesh."""
    def fire(cf, kind):
        d = cf["mf"].degenerate_share
        if d is None or d <= DEGENERATE_WARN:
            return None
        sev = "fail" if d > DEGENERATE_FAIL else "warn"
        return (sev, f"{d:.1%} zero-area triangles" + (": clean the model in the source" if sev == "fail" else ""),
                None, {"degenerate_share": d})
    return _grouped_rows(ctx, "degenerate-tris", "uv_layout", fire)


def _regen_meshes(ctx: Ctx) -> set:
    return {ctx.components[r["index"]]["mesh_key"]
            for rule in (rule_bad_uvs, rule_uv_range, rule_uv_islands_tiny) for r in rule(ctx)
            if r["action"] == "regen_uvs" and r["index"] is not None}


def rule_padding(ctx: Ctx) -> list:
    """Lightmap UVs generated for a finer grid than they are lit with: the mesh's build settings pack charts for
    min_lightmap_resolution (Datasmith: 64 on every mesh) and a component uses it at less, so the gutters packed
    for 64 are half a texel at 32 and neighbouring charts share texels. ONE world row for the level (a Datasmith
    scene has it on most meshes lit at 32), its meshes in metrics; information -> set_min_lightmap_res, one batch,
    each mesh to its smallest resolution (not under the profile's min_lightmap_resolution). Only meshes whose
    lightmap UVs the engine generates, and not those regen_uvs rewrites (it turns the generation off)."""
    smallest: dict = {}
    for i, cf in enumerate(ctx.components):
        if cf["mesh_key"] and cf["res"] and _uv_checked(cf, ctx):
            if cf["mesh_key"] not in smallest or cf["res"] < ctx.components[smallest[cf["mesh_key"]]]["res"]:
                smallest[cf["mesh_key"]] = i
    floor = int(ctx.cfg.get("min_lightmap_resolution") or 4)
    regen = _regen_meshes(ctx) if smallest else set()
    items, meshes, kinds = [], [], {}
    for key, i in smallest.items():
        cf = ctx.components[i]
        mf = cf["mf"]
        target = max(int(cf["res"]), floor)
        if key in regen or mf.gen_lm_uvs is not True or mf.min_lm_res is None or mf.min_lm_res <= target:
            continue
        items.append({"mesh": key, "name": cf["mesh_name"], "min_lm_res": mf.min_lm_res, "target_min_res": target})
        meshes.append(cf.get("_mesh"))
        kinds[(mf.min_lm_res, target)] = kinds.get((mf.min_lm_res, target), 0) + 1
    if not items:
        return []
    what = ", ".join(f"{n} mesh{'es' if n > 1 else ''} packed for {a} and lit at {b}"
                     for (a, b), n in sorted(kinds.items()))
    r = row(None, None, "padding", "uv_layout", "info", "both", f"lightmap UVs packed for a finer grid: {what}",
            "set_min_lightmap_res", {"meshes": items})
    r["metrics"].pop("instances"), r["metrics"].pop("res")
    r["label"] = "(level)"
    r["meshes"] = [m for m in meshes if m is not None]
    return [r]


def rule_outside_volume(ctx: Ctx) -> list:
    """A lightmapped Static component entirely outside the Lightmass Importance Volume: Lightmass bakes it at low
    quality (lighting._volumes puts the volume over the play zone only: one over Desert's backdrops made 2.5 GB).
    Information only, no action: the volumetric lightmap exists only inside the volume, so forcing it volumetric
    would leave it lit by the sky alone."""
    out = []
    for i, cf in enumerate(ctx.components):
        if not _baked_single(cf) or cf["mobility"] != "static" or volumetric_category(cf, ctx.cfg) is not None \
                or uv_problem(cf, ctx) is not None or not _outside_volume(cf, ctx):
            continue
        out.append(row(cf, i, "outside-importance-volume", "outside_volume", "info", "both",
                       "lightmapped outside the Lightmass Importance Volume: baked at low quality (volumetric "
                       "lightmap exists only inside the volume)", None))
    return out


def rule_texel_total(ctx: Ctx) -> list:
    """One world row: lightmap texels left in the bake vs the profile's texel_budget_m (web / apk). Serre_GRP01's
    fast bake was 65 M texels for 807 MB of _BuiltData (2026-12-09). Information only for now: step 5b adds the
    levers that bring it under budget."""
    rows = [r for rule in RULES if rule is not rule_texel_total for r in rule(ctx)]
    claimed = {r["index"] for r in rows if r["action"] and r["action"] not in KEEPS_BAKE and r["index"] is not None}
    # a resize (raise_res / lower_res, here or bake_budget's density rows, which carry their component as "slot")
    # counts at its target: the total is what the bake will hold once the rows are applied
    target = {}
    for r in rows:
        slot = r["index"] if r["index"] is not None else r.get("slot")
        if r["action"] in ("raise_res", "lower_res") and slot is not None and r["metrics"].get("target_res"):
            target[slot] = int(r["metrics"]["target_res"])
    kept = sum(texels(cf) for i, cf in enumerate(ctx.components) if _lightmapped(cf) and i not in claimed)
    after = sum(int(cf["instances"] or 0) * target[i] ** 2 if i in target else texels(cf)
                for i, cf in enumerate(ctx.components) if _lightmapped(cf) and i not in claimed)
    saved = sum(texels(ctx.components[i]) for i in claimed)
    budget = ctx.cfg.get("texel_budget_m") or {}
    parts = [f"{t} budget {budget[t]} M{' (over)' if after / 1e6 > budget[t] else ''}" for t in ("web", "apk")
             if t in budget]
    r = row(None, None, "texel-total", "texels", "info", "both",
            f"{kept / 1e6:.1f} M lightmap texels stay baked"
            + (f" today, {after / 1e6:.1f} M once the resizes apply" if after != kept else "")
            + f" ({saved / 1e6:.1f} M kept out)"
            + (": " + ", ".join(parts) if parts else ""), None,
            {"texels_kept": kept, "texels_after": after, "texels_saved": saved, "budget_web_m": budget.get("web"),
             "budget_apk_m": budget.get("apk")})
    r["metrics"].pop("instances"), r["metrics"].pop("res")
    return [r]


RULES = [rule_vegetation, rule_web_props, rule_foliage, rule_small, rule_detailed, rule_bad_uvs, rule_uv_range,
         rule_uv_islands_tiny, rule_uv_utilisation, rule_uv_stretch, rule_degenerate_tris, rule_padding,
         rule_outside_volume, rule_texel_total]


# --------------------------------------------------------------------------------------------------- actions

def _check(c, prop: str, want, action: str):
    got = c.get_editor_property(prop)
    if got != want:
        raise RuntimeError(f"{action}: {prop} is still {got} after setting {want} on {c.get_path_name()}")


def act_movable(r: dict) -> None:
    c = r["component"]
    c.modify()
    c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
    c.set_mobility(unreal.ComponentMobility.MOVABLE)
    _check(c, "lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC, "movable")
    _check(c, "mobility", unreal.ComponentMobility.MOVABLE, "movable")


def act_volumetric(r: dict) -> None:
    c = r["component"]
    c.modify()
    c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
    _check(c, "lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC, "volumetric")


def act_set_res(r: dict) -> None:
    """lower_res / raise_res: override the component's lightmap resolution with metrics["target_res"]."""
    c, target = r["component"], int(r["metrics"]["target_res"])
    c.modify()
    c.set_editor_property("override_light_map_res", True)
    c.set_editor_property("overridden_light_map_res", target)
    _check(c, "override_light_map_res", True, r["action"])
    _check(c, "overridden_light_map_res", target, r["action"])


_REGEN_DONE: dict = {}       # mesh path -> {"after": scores} or {"error": text}, per run_actions(): a mesh is
                             # regenerated (or fails) once, its other rows read the outcome


def _uv_scores(mf: MeshFacts, resolutions, k: float) -> dict:
    """{res: {rule: value}} for the hard rules (and stretch), read now on mf (lower is better); releases its read."""
    out = {}
    for res in resolutions:
        t = mf.tiny_islands(res, k)
        out[res] = {"uv-overlap": mf.overlap(res), "uv-islands-tiny": None if t is None else t[1],
                    "uv-range": None if mf.uv_range_ok is None else (0.0 if mf.uv_range_ok else 1.0),
                    "uv-stretch": mf.stretch_p90_p10}
    mf.release()
    return out


def _worst(scores: dict, rule: str):
    vals = [s[rule] for s in scores.values() if s.get(rule) is not None]
    return max(vals) if vals else None


def _read_source_lod0(mesh):
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.SOURCE_MODEL)
    read.set_editor_property("lod_index", 0)
    dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"cannot read {mesh.get_name()} LOD0 ({outcome})")
    return dm


def _write_lod0(mesh, dm) -> None:
    """LOD0's source model from dm. bUseSectionMaterials False: the read was SOURCE_MODEL, whose material IDs are
    already slot indices (True would remap them through the sections and can permute the materials)."""
    write = unreal.GeometryScriptMeshWriteLOD()
    write.set_editor_property("lod_index", 0)
    opts = unreal.GeometryScriptCopyMeshToAssetOptions()
    opts.set_editor_property("enable_recompute_normals", False)
    opts.set_editor_property("enable_recompute_tangents", False)
    _dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_to_static_mesh(dm, mesh, opts, write, False)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"cannot write {mesh.get_name()} LOD0 ({outcome})")


def _slot_names(mesh) -> list:
    return [str(m.get_editor_property("material_slot_name")) for m in mesh.get_editor_property("static_materials")]


# Which UV generator a resolution can carry (gate 2026-12-11, a copy of Serre's Rock_5 at 64: xatlas gave its 13,998
# triangles 1,000 charts, every one sub-texel on 4,096 texels, tiny share 61 % -> 100 %; a collapsed layout stays
# collapsed while the chart COUNT is over what the map can hold). Over res^2 / UV_XATLAS_TRI_TEXELS triangles the
# charts must be few and large: PatchBuilder, its initial patch count one patch per PATCH_TEXELS x PATCH_TEXELS
# texels, then merged aggressively. Under it xatlas (it cuts fewer seams on a low-poly mesh).
UV_XATLAS_TRI_TEXELS = 8      # triangles over res^2 / 8 -> PatchBuilder (64 px: 512 triangles)
PATCH_TEXELS = 8              # initial_patch_count = (res / 8)^2, clamped: 64 px -> 64 patches, 128 -> 256
PATCH_MIN, PATCH_MAX = 6, 256
PATCH_RETRY_MIN = 4           # the retry halves the count, not under this
PATCH_TRI_TEXELS = 2          # triangles over res^2 / 2: even PATCH_MIN patches cannot work at res (pack bigger)
PATCH_MERGE_METRIC = 3.0      # PatchMergingMetricThresh (default 1.5: joins under it, refuses over 4x it)
PATCH_MERGE_ANGLE = 90.0      # PatchMergingAngleThresh, degrees (default 45: a rock's patches stay apart)


def patch_count(res: int) -> int:
    return max(PATCH_MIN, min(PATCH_MAX, (int(res) // PATCH_TEXELS) ** 2))


def uv_generator(tris: int, res: int) -> tuple:
    """("xatlas", None) or ("patchbuilder", initial patch count) for `tris` triangles on a res x res lightmap."""
    if tris > res * res / UV_XATLAS_TRI_TEXELS:
        return "patchbuilder", patch_count(res)
    return "xatlas", None


def regen_pack_res(tris: int, resolutions: list) -> tuple:
    """(res to pack for, raised): the smallest of `resolutions` (sorted; mesh_res: where the mesh is lit now and where
    the density rule will light it, see _pack_res) at which PatchBuilder's charts fit (no more triangles than
    res^2 / PATCH_TRI_TEXELS), stepping up through them; none fits -> the largest. raised: it is not the smallest.
    Packing for a bigger map than a component is baked at does NOT make the layout fit that component: the generated
    layout is judged at the SMALLEST resolution (_generate_lightmap_uvs' tiny_res), so a mesh too dense for its
    smallest map comes back collapsed and takes the volumetric fallback (step 3e, see act_regen_uvs)."""
    lo = resolutions[0]
    for r in resolutions:
        if tris <= r * r / PATCH_TRI_TEXELS:
            return r, r > lo
    return resolutions[-1], resolutions[-1] > lo


class UVCollapsed(RuntimeError):
    """Every generator tried left the layout collapsed (or overlapping over overlap_max) at the packing resolution
    (or the mesh is too dense for any map lightmap_max allows, act_regen_uvs' pre-check): nothing was written."""


class UVNotFixed(RuntimeError):
    """Regenerating could not fix the mesh and the original is in place (a source-side problem by the plan, not an
    action error): the generators give back the layout the mesh already has, the engine did not apply the written
    UVs (the render data re-read does not show them), or the hard rule's metric did not get lower."""


# overlap_max without a profile (profiles.py's fallback): a generated layout over it is rejected like a collapsed one
OVERLAP_MAX_DEFAULT = 0.05


def _uvs_on(dm, ch: int) -> list | None:
    """dm's UV set ch, per triangle, rounded (an exact layout comparison); None when dm has no such set (Unreal)."""
    if dm is None or unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) <= ch:
        return None
    return [tuple(round(x, 6) for x in t) for t in read_lightmap_triangles(dm, ch)[0]]


def _render_layout(mesh, ch: int) -> dict | None:
    """{islands, utilisation} of LOD0's RENDER DATA on channel ch (what the bake reads; Unreal), None if unreadable."""
    mf = MeshFacts(mesh.get_path_name(), mesh)
    dm = mf._dynamic_mesh()
    if not dm or unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) <= ch:
        return None
    s = uv_summary(*read_lightmap_triangles(dm, ch))
    mf.release()
    return {"islands": s["islands"], "utilisation": s["utilisation"]}


def same_layout(a: dict | None, b: dict | None) -> bool:
    """Two {islands, utilisation} reads of one layout (a: the render data after the write, b: the generated mesh):
    the island count within max(2, 1 %) and utilisation within 0.01 (the render data re-orders vertices, so it is
    compared by these, not UV by UV). Not exact: the engine's build drops degenerate (zero-area) triangles, which can
    split or remove an island (write_check already tolerates 0.1 % of them gone), so an exact count would restore a
    write that is the generated layout."""
    if not a or not b or a.get("islands") is None or a.get("utilisation") is None or b.get("islands") is None:
        return False
    want = b["islands"]
    return (abs(a["islands"] - want) <= max(2, math.ceil(0.01 * want))
            and abs(a["utilisation"] - (b.get("utilisation") or 0.0)) <= 0.01)


# The write drops degenerate triangles: Serre_GRP01's Kids_Game_S25 came back with 68,654 of its 68,672 (18 fewer,
# 0.03 %), the old strict "triangles equal" check restored it and stopped the run (tm-step all, 2026-12-11). Zero-area
# triangles bake nothing (rule_degenerate_tris), so losing them changes no look; more than this share is a real change.
TRI_DROP_MAX = 0.001


def write_check(slots: list, tris: int, slots_after: list, tris_after: int) -> tuple:
    """(dropped triangles, None) when a rewritten LOD0 still looks the same: the material slots EQUAL (names, order),
    at most TRI_DROP_MAX of the triangles gone and none added; else (dropped, why)."""
    dropped = int(tris) - int(tris_after)
    if list(slots_after) != list(slots):
        return dropped, "changed its material slots"
    if dropped < 0 or dropped > tris * TRI_DROP_MAX:
        return dropped, f"changed its triangle count by {-dropped:+,} (more than {TRI_DROP_MAX:.1%} dropped, or added)"
    return dropped, None


def _uv_tries_text(info: dict) -> str:
    tried = info.get("tried") or []
    out = " then ".join("xatlas" if t["generator"] == "xatlas" else f"PatchBuilder {t['patches']} patches"
                        for t in tried) or "nothing"
    if info.get("pack_res"):
        out += f", packed for {info['pack_res']}"
        if info.get("raised_from"):
            out += (f" (not {info['raised_from']}: {info.get('tris', 0):,} triangles cannot get their own texels on "
                    f"{info['raised_from']} x {info['raised_from']})")
    return out


def _overlapped(info: dict) -> bool:
    """Was a try rejected for its overlap (not its tiny islands)? Then the fallback's reason says "overlapping"."""
    return any(t.get("rejected") == "overlap" for t in info.get("tried") or [])


def _generate_lightmap_uvs(dm, ch: int, res: int, tris: int, min_texels: float, info: dict,
                           overlap_max: float | None = OVERLAP_MAX_DEFAULT, tiny_res: int | None = None) -> None:
    """New UVs into dm's channel ch (Unreal, in memory: the asset is not touched), packed for res x res, MEASURED
    before anything is written: islands and their tiny share at res (tiny_islands_of, min_texels) AND their real
    overlap at res (uv_overlap_share on overlap_grid(res)). Tries the generator uv_generator() picks; a try still
    collapsed (tiny share over TINY_SHARE_MAX) or overlapping (over overlap_max) is rejected -> PatchBuilder at
    patch_count(res) (xatlas' fallback) and once more at half that (not under PATCH_RETRY_MIN); when a PatchBuilder
    try was rejected for its OVERLAP, xatlas last (its charts never overlap; it cuts more of them).
    Why the overlap gate (2026-12-11, Serre_GRP01): PatchBuilder's exponential-map charts fold over themselves on
    thin / twisted shapes, and with merging raised (PATCH_MERGE_*) more so: Bridge_01 at 128 came out of PatchBuilder
    256 with 10.4 % real overlap (xatlas: 0 %, 8 % tiny), Triangle_Net_01 at 64 with 74 % (xatlas 0 %, 7 % tiny),
    Rope_3D_Model_01 at 32 with 53 % (xatlas 100 % tiny). An earlier run measured only the tiny share, so it SAVED
    those layouts (the fired rule, uv-islands-tiny, did improve); the next audit fired uv-overlap on them and the
    deterministic PatchBuilder gave back the very same layout ("0.1039 after regenerating (was 0.1039)").
    Each try is appended to info["tried"] ({generator, patches, islands, tiny_share, overlap[, rejected]});
    info["generator"] / ["patches"] are the one kept, info["generated"] its {islands, utilisation} (regen_lightmap_uvs
    checks the render data against it). All rejected -> UVCollapsed.
    tiny_res (step 3e): the tiny share is judged at the SMALLEST resolution a component bakes the mesh at, not at the
    packing res. Serre_GRP01 2026-12-11: an earlier run saved PatchBuilder layouts for DishCabinet01Washer and
    Cabinet_028 that were fine where they were measured and 85 % / 48 % tiny at the 32 px they are baked at; the
    next audit could only "inform", and the Production bake warned on them (32.3 % / 21.7 % "overlapping")."""
    uvf = unreal.GeometryScript_UVs
    tiny_res = int(tiny_res or res)
    gen, n = uv_generator(tris, res)
    n = n or patch_count(res)
    plan = ([("xatlas", None)] if gen == "xatlas" else []) + [("patchbuilder", n),
                                                              ("patchbuilder", max(PATCH_RETRY_MIN, n // 2))]
    info["tried"] = []
    repack = unreal.GeometryScriptRepackUVsOptions()
    repack.set_editor_property("target_image_width", max(16, int(res or 64)))
    repack.set_editor_property("optimize_island_rotation", True)
    i = 0
    while i < len(plan):
        g, count = plan[i]
        i += 1
        if g == "xatlas":
            uvf.auto_generate_x_atlas_mesh_u_vs(dm, ch, unreal.GeometryScriptXAtlasOptions())
        else:
            # FGeometryScriptPatchBuilderOptions (GeometryScript/MeshUVFunctions.h, UE 5.9): InitialPatchCount (100),
            # MinPatchSize (2, triangles), PatchCurvatureAlignmentWeight (1.0), PatchMergingMetricThresh (1.5),
            # PatchMergingAngleThresh (45), ExpMapOptions {NormalSmoothingRounds 0, NormalSmoothingAlpha 0.25},
            # bRespectInputGroups (false), GroupLayer, bAutoPack (true), PackingOptions {TargetImageWidth 512,
            # bOptimizeIslandRotation true}. Merging (FPatchBasedMeshUVGenerator::ComputeIslandsByRegionMerging)
            # joins two patches whose joined distortion is under MergingThresh and whose normals deviate under
            # the angle (tried at 1/8, 1/4, 1/2 then all of it): both raised so patches merge aggressively; a
            # 64 px map has no texels to spare for low-distortion charts. ExpMapOptions keep their defaults.
            # (The defaults 1.5 / 45 do not cure the overlap: Bridge_01 PatchBuilder 256 at them, 10.0 %.)
            o = unreal.GeometryScriptPatchBuilderOptions()
            o.set_editor_property("initial_patch_count", int(count))
            o.set_editor_property("min_patch_size", max(2, int(tris) // (4 * int(count))))
            o.set_editor_property("patch_curvature_alignment_weight", 1.0)
            o.set_editor_property("patch_merging_metric_thresh", PATCH_MERGE_METRIC)
            o.set_editor_property("patch_merging_angle_thresh", PATCH_MERGE_ANGLE)
            o.set_editor_property("respect_input_groups", False)
            o.set_editor_property("auto_pack", True)
            o.set_editor_property("packing_options", repack)
            uvf.auto_generate_patch_builder_mesh_u_vs(dm, ch, o)
        uvf.repack_mesh_u_vs(dm, ch, repack)
        uvs, pos = read_lightmap_triangles(dm, ch)
        s = uv_summary(uvs, pos)
        cnt, share = tiny_islands_of(s["islands_uv"] or [], tiny_res, min_texels)
        # the summary already rasterised at UV_GRID: reuse it (a pure-Python O(tris) raster per try, 100k triangles)
        ov = ((s["overlap_256"] if overlap_grid(res) == UV_GRID else uv_overlap_share(uvs, overlap_grid(res)))
              if uvs else 0.0)
        t = {"generator": g, "patches": count, "islands": s["islands"], "tiny_share": round(share, 3),
             "overlap": round(ov, 4)}
        if tiny_res != res:
            t["tiny_res"] = tiny_res
        info["tried"].append(t)
        if share > TINY_SHARE_MAX:
            t["rejected"] = "tiny"
        elif overlap_max is not None and ov > overlap_max:
            t["rejected"] = "overlap"
            if ("xatlas", None) not in plan:
                plan.append(("xatlas", None))
        else:
            info["generator"], info["patches"] = g, count
            info["generated"] = {"islands": s["islands"], "utilisation": s["utilisation"]}
            return
    last = info["tried"][-1]
    what = (f"{last['tiny_share']:.0%} of the surface in tiny islands" if last.get("rejected") == "tiny" else
            f"{last['overlap']:.0%} overlap, over {overlap_max:.0%}")
    raise UVCollapsed(f"still collapsed{' or overlapping' if _overlapped(info) else ''} at {tiny_res} "
                      f"({_uv_tries_text(info)}: {what}): fix in the source")


def regen_lightmap_uvs(mesh, res: int, min_texels: float = 2, info: dict | None = None,
                       overlap_max: float | None = OVERLAP_MAX_DEFAULT, tiny_res: int | None = None):
    """New lightmap UVs for a StaticMesh asset (Unreal), IN MEMORY: LOD0's source model into a DynamicMesh, charts
    into the lightmap channel (created when missing; never UV0, the texture UVs) by xatlas or PatchBuilder, repacked
    for a res x res map and measured there before anything is written (_generate_lightmap_uvs: still collapsed or
    overlapping over overlap_max -> UVCollapsed, the asset untouched; `info` gets the tries, generator and patch
    count). The SAME layout the mesh already has (the generators are deterministic: an earlier run's own output comes
    back bit for bit) -> UVNotFixed, nothing written. Else the build is told not to generate lightmap UVs over them
    (generate_lightmap_u_vs False, src = dst = that channel, set ONCE, before the write: each set_lod_build_settings
    rebuilds the mesh), written back to LOD0, and the effect checked, not the call: the RENDER DATA (what the bake
    reads) is re-read and must show the generated layout (same_layout), else restored + UVNotFixed ("the engine did
    not apply"). Its look does not change: write_check (material slots equal, at most TRI_DROP_MAX of the triangles
    dropped by the write: the degenerate ones; info["dropped_tris"] gets the count). Other LODs keep their
    UVs: lod-uv-follow fires on them and act_lod_uv_copy makes them follow (step 3f). Nothing is saved here.
    Returns restore(why, exc=RuntimeError): puts the original source mesh,
    build settings and lightmap index back, then raises exc(why) (RuntimeError when the restore itself failed).
    Raises (after restoring) when a step did not take. tiny_res: where the tiny share is judged (the smallest
    resolution the mesh is baked at; default res), see _generate_lightmap_uvs."""
    from webship import prep
    info = info if info is not None else {}
    lib = prep._mesh_lib()                    # writes: synchronous builds, so the re-read sees the rebuilt mesh
    uvf = unreal.GeometryScript_UVs
    orig_dm = _read_source_lod0(mesh)
    orig_build = lib.get_lod_build_settings(mesh, 0)
    orig_ch = int(mesh.get_editor_property("light_map_coordinate_index"))
    slots, tris = _slot_names(mesh), mesh.get_num_triangles(0)

    def restore(why: str, exc=RuntimeError):
        try:
            lib.set_lod_build_settings(mesh, 0, orig_build)
            _write_lod0(mesh, orig_dm)
            mesh.set_editor_property("light_map_coordinate_index", orig_ch)
        except Exception as e:  # noqa: BLE001 - reported with the cause
            why += f"; RESTORING {mesh.get_path_name()} FAILED ({type(e).__name__}: {e}): reload it without saving"
            exc = RuntimeError                # not a source-side outcome any more: the asset is in an unknown state
        raise exc(why)

    ch = orig_ch if orig_ch >= 1 else 1
    dm = _read_source_lod0(mesh)
    if unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) <= ch:
        uvf.set_num_uv_sets(dm, ch + 1)
    _generate_lightmap_uvs(dm, ch, res, tris, min_texels, info, overlap_max, tiny_res)
    if ch == orig_ch and _uvs_on(dm, ch) == _uvs_on(orig_dm, ch):
        raise UVNotFixed(f"regenerating gives the layout {mesh.get_name()} already has ({_uv_tries_text(info)}): "
                         "nothing to write")
    try:
        s = lib.get_lod_build_settings(mesh, 0)
        s.set_editor_property("generate_lightmap_u_vs", False)
        s.set_editor_property("src_lightmap_index", ch)
        s.set_editor_property("dst_lightmap_index", ch)
        lib.set_lod_build_settings(mesh, 0, s)
        _write_lod0(mesh, dm)
        mesh.set_editor_property("light_map_coordinate_index", ch)
    except Exception as e:  # noqa: BLE001
        restore(f"regen_uvs: {type(e).__name__}: {e}")
    got = lib.get_lod_build_settings(mesh, 0)
    if got.get_editor_property("generate_lightmap_u_vs") or \
            mesh.get_editor_property("light_map_coordinate_index") != ch:
        restore(f"regen_uvs: {mesh.get_name()} still generates its lightmap UVs / uses another channel")
    slots_after, tris_after = _slot_names(mesh), int(mesh.get_num_triangles(0))
    dropped, bad = write_check(slots, tris, slots_after, tris_after)
    if bad:
        restore(f"regen_uvs: {mesh.get_name()} {bad} ({slots} / {tris:,} -> {slots_after} / {tris_after:,})")
    rendered, want = _render_layout(mesh, ch), info.get("generated")
    info["rendered"] = rendered
    info["dropped_tris"] = dropped      # before the check: the row keeps the note whichever way it goes
    if not same_layout(rendered, want):
        restore(f"the engine did not apply the written lightmap UVs to {mesh.get_name()} (render data channel {ch}: "
                f"{rendered}, written {want}; the write dropped {dropped:,} triangles)", UVNotFixed)
    return restore


def _regressed(before: dict, after: dict, limits: dict) -> list:
    """Hard rules (HARD_UV_RULES) the regen pushed OVER their limit at some resolution while making them worse there:
    [(rule, res, before, after)]. The fired rule improving is not enough: Serre_GRP01's Bridge_01 was saved with
    10.4 % overlap because its tiny share improved (see _generate_lightmap_uvs).
    Hysteresis: over the limit AND worse than before by max(0.005, 10 %) - the accept test in _generate_lightmap_uvs
    runs on the packing grid, the audit measures on each component's own grid (finer above 256), so a layout accepted
    at 0.048 can read 0.052 later; that is the same layout, not a regression."""
    out = []
    for res, a in after.items():
        b = before.get(res) or {}
        for rule, lim in limits.items():
            va, vb = a.get(rule), b.get(rule)
            if lim is None or va is None or va <= lim:
                continue
            if vb is None or va > vb + max(0.005, 0.1 * (vb or 0)):
                out.append((rule, res, vb, va))
    return out


def act_regen_uvs(r: dict) -> None:
    """Regenerate the row's mesh's lightmap UVs ONCE per run, packed for the SMALLEST resolution any component uses
    it at (metrics mesh_res: where footprints collide; stepping up to the first one PatchBuilder's charts fit when the
    mesh has too many triangles for the smallest, regen_pack_res) and judged for tiny islands at that smallest one
    (tiny_res, step 3e), then re-measure at every one of those resolutions on the rebuilt mesh. Saved only
    when the metric the first row fired on got lower AND no hard rule went over its limit by it (_regressed: overlap
    at metrics overlap_max, tiny share at TINY_SHARE_MAX, range); otherwise, or when the save fails (read-only,
    outside /Game), the original is put back. Each row then gets its outcome: the generator and patch count in its
    metrics ("generator", "patches", "uv_tries", "pack_res", "dropped_tris") and reason; a hard rule (HARD_UV_RULES)
    still over its limit at some resolution turns "fail" (fix in the source).
    Not fixed (UVNotFixed: no lower metric, the generators give back the layout the mesh has, or the engine did not
    apply the write) is NOT an action error either: by the plan it is a DCC-side problem (the hard UV rule stays over
    its limit and WebShip could not fix it). The original is in place, every row of the mesh keeps its metric and
    turns "fail" with "...: fix in the source" and r["not_fixed"] (run_actions counts no fix, carried_rows keeps it
    for the post-fix report, the gate lists it under "Fix in the source", tm_audit FAILs on it). Serre_GRP01
    2026-12-11 stopped with "3 of 9 bake changes failed" on exactly this (Bridge_01, Triangle_Net_01,
    Rope_3D_Model_01: identical before and after, see _generate_lightmap_uvs).
    Every generator leaving the layout collapsed (UVCollapsed: nothing written) is NOT a stop (the owner's rule,
    Docs/PLAN_BAKE_AUDIT.md: only what the source must fix stops the run): Serre_GRP01's Kids_Game_P7Z (85,717
    triangles at 64, 46 % tiny after PatchBuilder 64 then 32) and Group_2_2 (100 % tiny at 32) have no lightmap layout
    at any sane size, and the old audit's answer for such dense objects (Twinmotion's people) was the volumetric
    lightmap. So _collapse_fallback: plain components -> volumetric (run_actions applies it right away), instancers
    -> warn without action; "fail" + raise only for a row that covers no component. Pre-check: more triangles than
    lightmap_max^2 / PATCH_TRI_TEXELS (even PATCH_MIN patches sub-texel on the biggest map the density target gives)
    -> the same fallback without generating anything. A mesh that failed makes its other rows take the same outcome
    without a retry. Only a real failure raises (cannot save, a step that did not take, a restore that failed)."""
    mesh, m = r["mesh"], r["metrics"]
    key = mesh.get_path_name()
    k = m.get("tiny_texels", 2)
    done = _REGEN_DONE.get(key)
    if done is None:
        resolutions = sorted({int(x) for x in (m.get("mesh_res") or [m.get("res")]) if x})
        ov_max = m.get("overlap_max", m.get("limit") if r["rule"] == "uv-overlap" else OVERLAP_MAX_DEFAULT)
        info: dict = {}
        try:
            tris = int(mesh.get_num_triangles(0))
            top = int(m.get("lightmap_max") or 0)
            if top and tris > top * top / PATCH_TRI_TEXELS:
                info.update(tris=tris, too_dense=top)
                raise UVCollapsed(f"{tris:,} triangles: no layout fits even {top} x {top} (lightmap_max): "
                                  "not regenerated")
            pack, raised = regen_pack_res(tris, resolutions)
            info.update(pack_res=pack, tris=tris, raised_from=resolutions[0] if raised else None)
            before = _uv_scores(MeshFacts(key, mesh), resolutions, k)
            restore = regen_lightmap_uvs(mesh, pack, k, info, overlap_max=ov_max, tiny_res=resolutions[0])
            after = _uv_scores(MeshFacts(key, mesh), resolutions, k)
            b, a = _worst(before, r["rule"]), _worst(after, r["rule"])
            if a is None or (b is not None and a >= b):
                restore(f"{r['rule']} is {a} after regenerating (was {b}; {_uv_tries_text(info)}): no lower, "
                        "original kept", UVNotFixed)
            worse = _regressed(before, after, {"uv-overlap": ov_max, "uv-islands-tiny": TINY_SHARE_MAX,
                                               "uv-range": 0.0})
            if worse:
                restore("regenerating would push " + ", ".join(
                    f"{rule} to {va:.3g} at {res} (was {vb if vb is None else round(vb, 3)})"
                    for rule, res, vb, va in worse) + f" ({_uv_tries_text(info)}): original kept", UVNotFixed)
            if not unreal.EditorAssetLibrary.save_loaded_asset(mesh, False):
                restore(f"cannot save {key} (read-only or outside /Game): original kept")
            done = {"after": after}
        except Exception as e:  # noqa: BLE001 - recorded: the mesh's other rows skip the retry
            info.pop("dropped_tris", None)    # the write was undone (no improvement / cannot save): nothing dropped
            done = {"error": f"{type(e).__name__}: {e}", "why": str(e), "collapsed": isinstance(e, UVCollapsed),
                    "not_fixed": isinstance(e, UVNotFixed)}
        done["info"] = info
        _REGEN_DONE[key] = done
    info = done["info"]
    m.update(generator=info.get("generator"), patches=info.get("patches"), uv_tries=info.get("tried") or [],
             pack_res=info.get("pack_res"))
    if "dropped_tris" in info:
        m["dropped_tris"] = info["dropped_tris"]
    if "error" in done:
        if done.get("not_fixed"):
            if r["rule"] in HARD_UV_RULES:      # like the collapsed branch: the mesh's other rows keep their severity
                r["severity"], r["not_fixed"] = "fail", True
            r["reason"] += f"; regenerating the lightmap UVs did not fix it ({done['why']}): fix in the source"
            return
        if done["collapsed"] and r["rule"] in HARD_UV_RULES:
            if _collapse_fallback(r, info):
                return
            r["severity"] = "fail"
            r["reason"] += (f"; regenerating the lightmap UVs left them "
                            f"{'collapsed or overlapping' if _overlapped(info) else 'collapsed'} "
                            f"({_uv_tries_text(info)}): fix in the source")
        raise RuntimeError(f"regen_uvs on {mesh.get_name()}: {done['error']}")
    r["reason"] += f"; lightmap UVs regenerated ({_uv_tries_text(info)})"
    if info.get("dropped_tris"):
        r["reason"] += f"; the write dropped {info['dropped_tris']:,} degenerate triangles"
    lim = m.get("limit")
    if r["rule"] in HARD_UV_RULES and lim is not None:
        over = {res: v[r["rule"]] for res, v in done["after"].items() if v.get(r["rule"]) is not None
                and v[r["rule"]] > lim}
        if over:
            r["severity"] = "fail"
            at = ", ".join(f"{v:.3g} at {res}" for res, v in sorted(over.items()))
            r["reason"] += f"; still over after regenerating the lightmap UVs ({at}): fix in the source"


def _collapse_fallback(r: dict, info: dict) -> bool:
    """A collapsed (or too dense) mesh's row -> its fallback, False when it covers no component (targets, set by the
    rules: row-built rows without them stay "fail"). r["fallback"] = "volumetric" when one of its components is a
    plain one (run_actions applies it to each: fallback_rows), else "none" (instancers only: Lightmass ignores Force
    volumetric on instanced components, Serre_GRP01 2026-12-09, so nothing can be done here). Severity "warn" either
    way: the bake runs, the object is lit, just not by its own map."""
    targets = r.get("targets") or []
    if not targets:
        return False
    if info.get("too_dense"):
        top = info["too_dense"]
        r["fallback_why"] = (f"{info.get('tris', 0):,} triangles: their charts cannot fit a lightmap even at {top} "
                             f"x {top} (lightmap_max), not regenerated")
    else:
        state = "collapsed or overlapping" if _overlapped(info) else "collapsed"
        r["fallback_why"] = (f"regenerating the lightmap UVs left them {state} ({_uv_tries_text(info)}): their "
                             f"charts cannot fit a lightmap at {info.get('pack_res')}")
    r["severity"] = "warn"
    r["fallback"] = "volumetric" if any(t["kind"] == "single" for t in targets) else "none"
    return True


FALLBACK_PLAIN = ": lit by the volumetric lightmap"
# the first component's / the mesh row's aggregates (_grouped_rows): a fallback row on another component gets its own
_MESH_LEVEL_METRICS = ("instances", "res", "components", "instances_total", "res_min", "res_max", "mesh_res")
FALLBACK_INST = (": an instancer, and Lightmass ignores Force volumetric on instanced components, so it keeps this "
                 "lightmap (re-export the mesh from the source for a clean bake)")


def fallback_rows(r: dict) -> list:
    """One row per component a fallen-back regen row covers (r["targets"]), r itself standing for the first: plain ->
    action "volumetric", instancer -> no action, both "warn", fallback True (the report labels them "(fallback)"),
    category and rule kept (they stay under their UV group)."""
    base = r["reason"]
    m = {k: v for k, v in r["metrics"].items() if k not in _MESH_LEVEL_METRICS}
    out = []
    for n, t in enumerate(r["targets"]):
        plain = t["kind"] == "single"
        why = f"{base}; {r['fallback_why']}" + (FALLBACK_PLAIN if plain else FALLBACK_INST)
        if n == 0:
            fr = r
            r.update(actor=t["_actor"], component=t["_component"], label=t.get("label") or r["label"], reason=why,
                     index=t["index"])
        else:
            fr = row(t, t["index"], r["rule"], r["category"], "warn", r["scope"], why, None, m)
        fr["action"], fr["severity"], fr["fallback"] = ("volumetric" if plain else None), "warn", True
        out.append(fr)
    return out


def act_set_min_lightmap_res(r: dict) -> None:
    """The padding row's batch: per mesh, MeshBuildSettings.min_lightmap_resolution = its target on every LOD (the mesh
    rebuilds and its generated lightmap UVs are packed for that grid), re-read on LOD0, saved once. Every mesh is
    tried; ONE error lists those that failed."""
    from webship import prep
    lib = prep._mesh_lib()
    want = {it["mesh"]: int(it["target_min_res"]) for it in r["metrics"].get("meshes") or []}
    failed = []
    for mesh in r.get("meshes") or []:
        key = mesh.get_path_name()
        target = want.get(key)
        if target is None:
            continue
        try:
            for lod in range(max(1, mesh.get_num_lods())):
                s = lib.get_lod_build_settings(mesh, lod)
                s.set_editor_property("min_lightmap_resolution", target)
                lib.set_lod_build_settings(mesh, lod, s)
            got = lib.get_lod_build_settings(mesh, 0).get_editor_property("min_lightmap_resolution")
            if got != target:
                raise RuntimeError(f"min_lightmap_resolution is still {got}, not {target}")
            if not unreal.EditorAssetLibrary.save_loaded_asset(mesh, False):
                raise RuntimeError("cannot save it (read-only or outside /Game)")
        except Exception as e:  # noqa: BLE001 - collected
            failed.append(f"{mesh.get_name()}: {e}")
    if failed:
        raise RuntimeError(f"set_min_lightmap_res: {len(failed)} of {len(want)} meshes failed: "
                           + "; ".join(failed[:10]))


# ------------------------------------------------------------------------------------ lod_uv_copy (Unreal, step 3f)
LOD_FOLLOW_SAMPLE = 400       # LOD n triangles sampled by the audit's follow fact (lod_follow_of); the action
                              # measures every triangle
LOD_COPY_MAX_TRIS = 60_000    # LOD n triangles projected per LOD at most (pure Python, ~5 k triangles/s on Serre)
_LOD_COPY_DONE: dict = {}     # mesh path -> outcome, per run_actions(): a mesh is copied once, its other rows read it


def _read_lod(mesh, lod: int, source: bool):
    """LOD `lod` of mesh as a DynamicMesh: its SOURCE model (what a write replaces) or its RENDER data (what the bake
    reads). None when it has none (a LOD the build reduces from LOD0 has no source model)."""
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.SOURCE_MODEL if source
                             else unreal.GeometryScriptLODType.RENDER_DATA)
    read.set_editor_property("lod_index", int(lod))
    dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    return dm if outcome == unreal.GeometryScriptOutcomePins.SUCCESS else None


def _lod_triangles(mesh, lod: int, ch: int):
    """(uvs, pos) of LOD lod's RENDER data on lightmap channel ch, None when unreadable or without that channel."""
    dm = _read_lod(mesh, lod, False)
    if dm is None or unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) <= ch:
        return None
    return read_lightmap_triangles(dm, ch)


def _ref_lod0(mesh, ch: int, cache: dict | None = None):
    """(uvs0, pos0, SurfaceIndex, islands0, chart_density) of LOD0's render data on channel ch, cached per mesh path
    and channel (the caller pops ("lod0ref", path, ch) when done with the mesh)."""
    key = ("lod0ref", mesh.get_path_name(), ch)
    if cache is not None and key in cache:
        return cache[key]
    t = _lod_triangles(mesh, 0, ch)
    ref = None
    if t and t[0]:
        isl = uv_islands(t[0], t[1])
        ref = (t[0], t[1], SurfaceIndex(t[1]), isl, chart_density(t[0], t[1], isl))
    if cache is not None:
        cache[key] = ref
    return ref


def _sampled(uvs: list, pos: list, n: int | None) -> tuple:
    if not n or len(uvs) <= n:
        return uvs, pos
    step = len(uvs) / float(n)
    idx = [int(i * step) for i in range(n)]
    return [uvs[i] for i in idx], [pos[i] for i in idx]


def lod_follow_of(mesh, lod: int, cache: dict | None = None, sample: int | None = LOD_FOLLOW_SAMPLE) -> dict | None:
    """lod_follow() of LOD lod against LOD0, both from the RENDER data on the mesh's lightmap channel (Unreal), on
    `sample` LOD n triangles spread over the mesh (None: all). None when either LOD is unreadable."""
    ch = int(mesh.get_editor_property("light_map_coordinate_index"))
    ref = _ref_lod0(mesh, ch, cache)
    t = _lod_triangles(mesh, lod, ch)
    if ref is None or not t or not t[0]:
        return None
    return lod_follow(ref[0], ref[1], *_sampled(t[0], t[1], sample), ref[2], ref[3], ref[4])


def _lod_layout(uvs: list, pos: list, res_list: list, k: float) -> dict:
    """The LOD's own layout facts at each baked resolution: islands, utilisation, overlap and tiny share per res."""
    s = uv_summary(uvs, pos)
    return {"islands": s["islands"], "utilisation": s["utilisation"],
            "overlap": {r: round(uv_overlap_share(uvs, overlap_grid(r)), 4) for r in res_list},
            "tiny": {r: round(tiny_islands_of(s["islands_uv"] or [], r, k)[1], 3) for r in res_list}}


def _write_lod(mesh, dm, lod: int, like=None) -> None:
    """LOD lod's SOURCE model from dm (as _write_lod0). like: that LOD's MeshBuildSettings, whose recompute normals /
    tangents and remove degenerates the write keeps (CopyMeshToStaticMesh sets the LOD's build settings from its
    options, and an imported LOD may rely on recomputed normals); None: both recomputes off, as _write_lod0."""
    write = unreal.GeometryScriptMeshWriteLOD()
    write.set_editor_property("lod_index", int(lod))
    opts = unreal.GeometryScriptCopyMeshToAssetOptions()
    rn = bool(like.get_editor_property("recompute_normals")) if like is not None else False
    rt = bool(like.get_editor_property("recompute_tangents")) if like is not None else False
    opts.set_editor_property("enable_recompute_normals", rn)
    opts.set_editor_property("enable_recompute_tangents", rt)
    if like is not None:
        opts.set_editor_property("enable_remove_degenerates", bool(like.get_editor_property("remove_degenerates")))
    _dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_to_static_mesh(dm, mesh, opts, write, False)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"cannot write {mesh.get_name()} LOD{lod} ({outcome})")


def _project_lod(dm, ref: tuple) -> tuple:
    """(triangle ids, pos, new UVs, stats) of LOD0's lightmap UVs (ref) projected onto dm's triangles
    (lod_uv_transfer)."""
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
    vp = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])
    ids, pos = [], []
    for tid, t in enumerate(tris):
        if min(t.x, t.y, t.z) < 0:
            continue
        a, b, c = vp[t.x], vp[t.y], vp[t.z]
        ids.append(tid)
        pos.append((a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z))
    new, stats = lod_uv_transfer(ref[0], ref[1], pos, ref[2], ref[3])
    return ids, pos, new, stats


def _write_lod_uvs(dm, ch: int, ids: list, new: list) -> int:
    """new UVs into dm's UV set ch (created when missing), per triangle: SetMeshTriangleUVs gives each triangle its
    own UV elements (the mesh build welds equal ones). Returns the triangles set."""
    uvf = unreal.GeometryScript_UVs
    if unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm) <= ch:
        uvf.set_num_uv_sets(dm, ch + 1)
    n = 0
    for tid, w in zip(ids, new):
        t = unreal.GeometryScriptUVTriangle()
        t.set_editor_property("uv0", unreal.Vector2D(w[0], w[1]))
        t.set_editor_property("uv1", unreal.Vector2D(w[2], w[3]))
        t.set_editor_property("uv2", unreal.Vector2D(w[4], w[5]))
        res = uvf.set_mesh_triangle_u_vs(dm, ch, tid, t, True)
        n += bool(res[-1] if isinstance(res, tuple) else True)
    return n


def lod_copy_verdict(before: dict | None, after: dict, overlap_max: float | None) -> str | None:
    """Why a LOD's new lightmap UVs must not be kept, None when they may: `after` must follow LOD0 better (a lower
    off_share than `before`, a LOD with no lightmap channel counting as 100 % off), must not have over
    LOD_COLLAPSED_MAX of its surface collapsed or flipped in UV (lod_follow's collapsed_share: corners clamped onto one
    chart can squeeze a triangle to a sliver or turn it over; those also count as off), and must not push the overlap
    at a baked resolution over overlap_max where it was under, or worse by more than max(0.005, 10 %) (_regressed's
    hysteresis). before / after: lod_follow() merged with the layout facts {"overlap": {res: share}, ...}. Pure."""
    b_off = 1.0 if before is None or before.get("off_share") is None else before["off_share"]
    if after.get("off_share") is None or after["off_share"] >= b_off:
        a = after.get("off_share")
        return f"follows LOD0 no better (off {b_off:.0%} -> {'?' if a is None else format(a, '.0%')})"
    col = after.get("collapsed_share")
    if col is not None and col > LOD_COLLAPSED_MAX:
        return (f"{col:.0%} of its surface would be squeezed to slivers or flipped in UV (over "
                f"{LOD_COLLAPSED_MAX:.0%}: triangles straddling LOD0's seams)")
    worse = []
    for r, v in (after.get("overlap") or {}).items():
        was = ((before or {}).get("overlap") or {}).get(r)
        if overlap_max is not None and v > overlap_max and (was is None or v > was + max(0.005, 0.1 * was)):
            worse.append(f"{v:.1%} at {r}")
    if worse:
        return f"would push its overlap to {', '.join(worse)} (over {overlap_max:.0%})"
    return None


def copy_lod_lightmap_uvs(mesh, lods: list | None = None, res_list: list | None = None, k: float = 2,
                          overlap_max: float | None = OVERLAP_MAX_DEFAULT, info: dict | None = None) -> list:
    """Make LOD n >= 1 (all, or `lods`) of a StaticMesh asset follow LOD0's lightmap UVs (Unreal; nothing is saved
    here). Per LOD, measured first on the RENDER data (lod_follow on every triangle, plus islands / overlap / tiny
    share at each baked resolution in res_list): one that already follows, our impostor cards
    (impostors._impostor_lod: lit by their baked texture), one over LOD_COPY_MAX_TRIS or one that cannot be read is
    left as it is, nothing written.
    An IMPORTED LOD (it has a source model): LOD0's UVs are projected onto its source triangles (lod_uv_transfer:
    per triangle the chart its centroid's nearest same-facing LOD0 triangle is in, each corner's nearest point on that
    chart); not a decimation of LOD0 (corners far from LOD0's surface: cards, another shape) -> left as it is; then
    the projected UVs are JUDGED before anything is written (lod_copy_verdict: they must follow better, not be
    collapsed / flipped over LOD_COLLAPSED_MAX of the surface, not push the overlap over overlap_max), and every
    triangle must have taken its UVs in the DynamicMesh. Kept -> written to that LOD's source model with
    generate_lightmap_u_vs False and src = dst = the lightmap channel (set before the write and asserted again after
    it; the write keeps that LOD's recompute normals / tangents / remove degenerates).
    A LOD the BUILD reduces from LOD0 (no source model): only its build settings (generation off), so it keeps the
    lightmap channel the reduction carries over from LOD0 (writing it would freeze the reduction: CopyMeshToStaticMesh
    resets a written LOD's reduction settings).
    Then the effect, not the call, on the RENDER data: the build settings as set, write_check against the triangles
    written (material slots unchanged, none added, at most TRI_DROP_MAX dropped), lod_copy_verdict on the re-read.
    A failure there is NOT undone by re-writing the original source model (the engine does not give it back bit for
    bit: a restored Kids_Game_P7Z LOD3 read 1,520 islands, not 1,499): the asset is RELOADED from disk
    (_reload_mesh), which drops every unsaved change, and the pass runs again without that LOD. A reload that fails
    sets info["do_not_save"]: the caller must not save the mesh (its in-memory state is not one that was checked).
    The LOD's tiny share is reported, not judged: following LOD0 means LOD0's charts (regen_uvs' business).
    Returns one dict per LOD considered: {lod, outcome ("copied" | "settings" | "follows" | "skipped" |
    "reverted"), why, before, predicted, after, stats, dropped_tris, render_tris_before, seconds}. info gets
    "lm_channel", "seconds", "mesh" (the asset object to save: a reload replaces it), "reloads", "do_not_save"."""
    info = info if info is not None else {}
    t_all = time.time()
    want = sorted(int(x) for x in (lods or range(1, mesh.get_num_lods())))
    reverted: dict = {}
    info["reloads"], info["do_not_save"] = 0, False
    while True:
        out, failed = _copy_pass(mesh, [x for x in want if x not in reverted], res_list, k, overlap_max, info)
        if failed is None:
            break
        fresh = _reload_mesh(mesh)
        if fresh is None:
            failed["why"] += "; reloading the mesh from disk FAILED: it must not be saved (left unsaved, in memory)"
            failed["outcome"] = "reverted"
            info["do_not_save"] = True
            reverted[failed["lod"]] = failed
            break
        info["reloads"] += 1
        failed["outcome"] = "reverted"
        failed["why"] += ("; undone by reloading the mesh from disk (every unsaved change dropped), the other LODs "
                          "copied again")
        reverted[failed["lod"]] = failed
        mesh = fresh
    info["mesh"] = mesh
    info["seconds"] = round(time.time() - t_all, 2)
    done = {e["lod"]: e for e in out}
    done.update(reverted)
    return [done[x] for x in sorted(done)]


def _reload_mesh(mesh):
    """The mesh asset reloaded from disk, every unsaved change dropped (EditorLoadingAndSavingUtils.reload_packages),
    None when it could not be reloaded."""
    path = mesh.get_path_name().split(".")[0]
    try:
        pkg = mesh.get_outermost()
        got = unreal.EditorLoadingAndSavingUtils.reload_packages(
            [pkg], unreal.ReloadPackagesInteractionMode.ASSUME_POSITIVE)
        ok = got[0] if isinstance(got, tuple) else bool(got)
        if not ok:
            return None
        fresh = unreal.load_asset(path)
        return fresh if isinstance(fresh, unreal.StaticMesh) else None
    except Exception:  # noqa: BLE001 - not reloadable: the caller must not save
        return None


def _copy_pass(mesh, lods: list, res_list, k, overlap_max, info) -> tuple:
    """One pass of copy_lod_lightmap_uvs over `lods`: (entries, the entry of the first LOD whose post-write check
    failed, or None). The pass stops at that LOD (the caller reloads the asset)."""
    from webship import impostors, prep
    lib = prep._mesh_lib()
    ch = int(mesh.get_editor_property("light_map_coordinate_index"))
    info["lm_channel"] = ch
    res_list = sorted({int(r) for r in (res_list or []) if r}) or [int(mesh.get_editor_property("light_map_resolution")
                                                                       or 64)]
    out = []
    ref = _ref_lod0(mesh, ch)
    if ref is None:
        for lod in lods:
            out.append({"lod": int(lod), "outcome": "skipped", "why": f"LOD0 has no lightmap channel {ch} to copy from",
                        "before": None, "predicted": None, "after": None, "stats": None})
        return out, None
    try:
        cards = impostors._impostor_lod(mesh, impostors.DEFAULTS["views"])
    except Exception:  # noqa: BLE001 - not our cards
        cards = -1
    slots = _slot_names(mesh)
    for lod in lods:
        t0 = time.time()
        e = {"lod": int(lod), "outcome": "skipped", "why": None, "before": None, "predicted": None, "after": None,
             "stats": None}
        out.append(e)
        if cards >= 1 and lod >= cards:
            e["why"] = "impostor cards (lit by their baked texture, not a lightmap)"
            continue
        tris = int(mesh.get_num_triangles(lod))
        if tris > LOD_COPY_MAX_TRIS:
            e["why"] = f"{tris:,} triangles, over the {LOD_COPY_MAX_TRIS:,} the copy projects"
            continue
        try:                                   # every read before anything is written: unreadable -> kept
            cur = _lod_triangles(mesh, lod, ch)
            before = None
            if cur and cur[0]:
                before = dict(lod_follow(ref[0], ref[1], cur[0], cur[1], ref[2], ref[3], ref[4]),
                              **_lod_layout(*cur, res_list, k))
            e["before"] = before
            if before is not None and before["follows"]:
                e["outcome"], e["why"] = "follows", "already follows LOD0"
                continue
            orig_build = lib.get_lod_build_settings(mesh, lod)
            src = _read_lod(mesh, lod, True)
            stats = ids = new = None
            if src is not None:
                ids, pos, new, stats = _project_lod(src, ref)
                e["stats"] = stats
                if not stats["decimation"]:
                    e["why"] = (f"not a decimation of LOD0 (corners {stats['dist_p90']:.1%} of the size away from its "
                                "surface at P90): nothing to copy from")
                    continue
                # judged BEFORE the write on the projected UVs: a post-write failure costs a reload from disk
                predicted = dict(lod_follow(ref[0], ref[1], new, pos, ref[2], ref[3], ref[4]),
                                 **_lod_layout(new, pos, res_list, k))
                e["predicted"] = {kk: predicted[kk] for kk in ("off_share", "collapsed_share", "overlap")}
                why = lod_copy_verdict(before, predicted, overlap_max)
                if why:
                    e["why"] = why + " (predicted: nothing written)"
                    continue
                stats["written"] = _write_lod_uvs(src, ch, ids, new)
                if stats["written"] < len(ids):
                    e["why"] = (f"only {stats['written']:,} of {len(ids):,} triangles took the new UVs in memory: "
                                "nothing written")
                    continue
        except Exception as x:  # noqa: BLE001 - nothing was written yet
            e["why"] = f"could not be read ({type(x).__name__}: {x}): nothing written"
            continue

        def fail(why: str) -> tuple:
            e["why"] = why
            e["seconds"] = round(time.time() - t0, 2)
            return out, e

        try:
            s = lib.get_lod_build_settings(mesh, lod)
            s.set_editor_property("generate_lightmap_u_vs", False)
            s.set_editor_property("src_lightmap_index", ch)
            s.set_editor_property("dst_lightmap_index", ch)
            lib.set_lod_build_settings(mesh, lod, s)
            if src is not None:
                _write_lod(mesh, src, lod, orig_build)
                s2 = lib.get_lod_build_settings(mesh, lod)     # the write sets build settings from its options
                if s2.get_editor_property("generate_lightmap_u_vs") or \
                        s2.get_editor_property("src_lightmap_index") != ch or \
                        s2.get_editor_property("dst_lightmap_index") != ch:
                    s2.set_editor_property("generate_lightmap_u_vs", False)
                    s2.set_editor_property("src_lightmap_index", ch)
                    s2.set_editor_property("dst_lightmap_index", ch)
                    lib.set_lod_build_settings(mesh, lod, s2)
        except Exception as x:  # noqa: BLE001
            return fail(f"the write failed ({type(x).__name__}: {x})")
        got = lib.get_lod_build_settings(mesh, lod)
        if got.get_editor_property("generate_lightmap_u_vs") or got.get_editor_property("src_lightmap_index") != ch \
                or got.get_editor_property("dst_lightmap_index") != ch:
            return fail(f"the build settings did not take (generation still on, or src / dst not channel {ch})")
        # what the write kept of what was WRITTEN: an imported LOD's render data can hold more triangles than its
        # source model (Kids_Game_P7Z, LOD1-4: 22 / 17 / 17 / 17 more, the same before any write), so the count
        # before the write is not the reference; a build-reduced LOD (nothing written) keeps its own count
        ref_tris = stats["tris"] if stats else tris
        dropped, bad = write_check(slots, ref_tris, _slot_names(mesh), int(mesh.get_num_triangles(lod)))
        e["dropped_tris"], e["render_tris_before"] = dropped, tris
        if bad:
            return fail(f"the write {bad}")
        now = _lod_triangles(mesh, lod, ch)
        if not now or not now[0]:
            return fail(f"the render data has no lightmap channel {ch} after the write")
        after = dict(lod_follow(ref[0], ref[1], now[0], now[1], ref[2], ref[3], ref[4]),
                     **_lod_layout(*now, res_list, k))
        e["after"] = after
        why = lod_copy_verdict(before, after, overlap_max)
        if why:
            return fail(why)
        e["outcome"] = "copied" if src is not None else "settings"
        e["seconds"] = round(time.time() - t0, 2)
    return out, None


def _lod_text(e: dict) -> str:
    """One LOD's outcome for the row's reason: "LOD1 follows LOD0 (projected from LOD0: off 99% -> 1% of its
    surface)", "LOD3 nearer LOD0 (...: off 100% -> 26% ...)" (better, not yet following), "LOD2 kept (why)"."""
    b, a = e.get("before") or {}, e.get("after") or {}
    if e["outcome"] in ("copied", "settings"):
        how = "projected from LOD0" if e["outcome"] == "copied" else "build generation off"
        was = 1.0 if b.get("off_share") is None else b["off_share"]
        verb = "follows" if a.get("follows") else "nearer"
        return f"LOD{e['lod']} {verb} LOD0 ({how}: off {was:.0%} -> {a.get('off_share') or 0:.0%} of its surface)"
    return f"LOD{e['lod']} kept ({e['why']})"


def act_lod_uv_copy(r: dict) -> None:
    """Copy LOD0's lightmap UVs to the row's mesh's LODs ONCE per run (copy_lod_lightmap_uvs; the asset is shared by
    every component and instancer using it: the rule gives a mesh ONE row), saved once when a LOD changed. Runs after
    the run's regen_uvs (run_actions orders lod_uv_copy last), so it copies the NEW LOD0; a mesh whose regen fell back
    to the volumetric lightmap is left alone. metrics: "lods" (default every LOD >= 1), "mesh_res" (the resolutions it
    is baked at: overlap and tiny share are judged there), "overlap_max", "tiny_texels". Outcome in
    metrics["lod_copy"] (per LOD) and the reason. No LOD changed (already following, cards, not a decimation, refused,
    reverted) is not an action error and not a "fail": the bake runs (Lightmass rates those LOD mappings, the web
    trim exports such a LOD unlit), so the row stays "warn" with r["unchanged"] (no fix counted, not carried and not
    listed under "fix in the source": a LOD layout is the audit's to fix, not the DCC's). A mesh the copy could not
    reload after a failed check is NOT saved (info do_not_save) and the action raises: its in-memory state is unknown.
    Only a real failure raises (that, or a failed save)."""
    mesh, m = r["mesh"], r["metrics"]
    key = mesh.get_path_name()
    done = _LOD_COPY_DONE.get(key)
    if done is None:
        info: dict = {}
        try:
            regen = _REGEN_DONE.get(key) or {}
            if regen.get("collapsed"):
                lods = [{"lod": int(x), "outcome": "skipped", "why": "its regen fell back to the volumetric lightmap",
                         "before": None, "after": None} for x in (m.get("lods") or [])]
                done = {"lods": lods, "changed": False, "info": info}
            else:
                res = [int(x) for x in (m.get("mesh_res") or [m.get("res")]) if x]
                lods = copy_lod_lightmap_uvs(mesh, m.get("lods") or None, res, m.get("tiny_texels", 2),
                                             m.get("overlap_max", OVERLAP_MAX_DEFAULT), info)
                changed = [e for e in lods if e["outcome"] in ("copied", "settings")]
                if info.get("do_not_save"):
                    raise RuntimeError(f"{key}: a LOD failed its check after the write and the reload from disk "
                                       "failed; NOT saved, reload it without saving")
                if changed and not unreal.EditorAssetLibrary.save_loaded_asset(info.get("mesh") or mesh, False):
                    raise RuntimeError(f"cannot save {key} (read-only or outside /Game); reload it without saving")
                done = {"lods": lods, "changed": bool(changed), "info": info}
        except Exception as e:  # noqa: BLE001 - the mesh's other rows read it
            done = {"error": f"{type(e).__name__}: {e}"}
        _LOD_COPY_DONE[key] = done
    if "error" in done:
        raise RuntimeError(f"lod_uv_copy on {mesh.get_name()}: {done['error']}")
    m["lod_copy"] = [{k: v for k, v in e.items() if k in ("lod", "outcome", "why", "seconds")} |
                     {"off_before": (e.get("before") or {}).get("off_share"),
                      "off_after": (e.get("after") or {}).get("off_share")} for e in done["lods"]]
    r["reason"] += "; " + ", ".join(_lod_text(e) for e in done["lods"])
    if not done["changed"]:
        r["unchanged"] = True


def _stub(action: str, step: str):
    def fn(r: dict) -> None:
        raise NotImplementedError(f"bake action '{action}' arrives in step {step} of the bake audit plan")
    fn.stub = step
    fn.__doc__ = (f"Not implemented: reported only. The '{action}' action is a stub (planned for step {step}); "
                  "implemented() is False for it, apply_safe never runs it, and its rows stay in the report as information.")
    fn.__name__ = f"act_{action}"
    return fn


ACTIONS = {
    "movable": act_movable, "volumetric": act_volumetric, "lower_res": act_set_res, "raise_res": act_set_res,
    "regen_uvs": act_regen_uvs, "set_min_lightmap_res": act_set_min_lightmap_res,
    "two_sided_lighting": _stub("two_sided_lighting", "5a"),
    "lod_uv_copy": act_lod_uv_copy, "fix_mirrored": _stub("fix_mirrored", "5a"),
    "hide_duplicate": _stub("hide_duplicate", "5a"),
}


def implemented(action: str | None, actions: dict | None = None) -> bool:
    fn = (actions or ACTIONS).get(action) if action else None
    return fn is not None and not hasattr(fn, "stub")


def _row_key(r: dict, action: str) -> tuple:
    return id(r["component"]) if r["component"] is not None else r.get("index"), action


def run_actions(rows: list, actions: dict | None = None) -> tuple:
    """Run each row's action once per component (and action); a failing row doesn't stop the next ones. Skips rows
    without an implemented action and "fail" rows (fixed in the source, see gate()). An action may hand its row a
    fallback instead of failing (act_regen_uvs on a collapsed mesh: r["fallback"]): its fallback_rows() run their own
    action right away (volumetric, deduped like any row; fallback_applied True on those that ran), are APPENDED to
    `rows` (the report shows them: carried_rows) and are no failure. An action may also turn its row "fail" without
    raising (act_regen_uvs could not fix the mesh: r["not_fixed"], a source-side problem): no change, no failure;
    or mark it r["unchanged"] (act_lod_uv_copy kept every LOD): no change, no failure, nothing for the source to do.
    lod_uv_copy rows run last (stable order otherwise): they copy LOD0's lightmap UVs, which regen_uvs may rewrite.
    Returns (n changed, fallbacks included; [(label, rule, error)]). No Unreal here: tests pass recording callables
    as `actions`."""
    actions = actions or ACTIONS
    _REGEN_DONE.clear()
    _LOD_COPY_DONE.clear()
    done, ok, credited, n, failures, extra = set(), set(), set(), 0, [], []
    # lod_uv_copy after everything else: it copies LOD0's lightmap UVs, which this run's regen_uvs may rewrite
    for r in sorted(rows, key=lambda r: r.get("action") == "lod_uv_copy"):
        if r["severity"] == "fail" or not implemented(r["action"], actions):
            continue
        key = _row_key(r, r["action"])
        if key in done:
            continue
        done.add(key)
        try:
            actions[r["action"]](r)
        except Exception as e:  # noqa: BLE001 - collected, reported once at the end
            failures.append((r["label"], r["rule"], f"{type(e).__name__}: {e}"))
            continue
        if r.get("not_fixed") or r.get("unchanged"):   # nothing changed (not_fixed: the gate lists it, Fix in the
            continue                                   # source; unchanged: kept, nothing for the source to do)
        if not r.get("fallback"):
            ok.add(key)
            r["applied"] = True         # uv_handled() / the bake report's oracle line read it
            n += 1
            continue
        for fr in fallback_rows(r):     # nothing was written by the action itself: only the fallbacks count
            if fr is not r:
                extra.append(fr)
            if not implemented(fr["action"], actions):
                continue
            fkey = _row_key(fr, fr["action"])
            if fkey in done:
                # already made volumetric this run (e.g. rule_detailed's row): the component IS lit by the volumetric
                # lightmap, so it counts as a fallback (moved out of the fixes, n unchanged), once per component
                if fkey in ok and fkey not in credited:
                    fr["fallback_applied"] = True
                    credited.add(fkey)
                continue
            done.add(fkey)
            try:
                actions[fr["action"]](fr)
                fr["fallback_applied"] = True
                ok.add(fkey)
                credited.add(fkey)
                n += 1
            except Exception as e:  # noqa: BLE001 - a fallback that didn't take is a real failure
                failures.append((fr["label"], fr["rule"], f"{type(e).__name__}: {e}"))
    rows.extend(extra)
    return n, failures


# actions that change what Lightmass does with a mesh's lightmap UVs: a mesh one of them ran on was "handled" by the
# audit (bake_log.oracle_left lists the engine's overlap warnings on meshes that were not)
UV_HANDLING_ACTIONS = ("regen_uvs", "volumetric", "movable", "raise_res", "lower_res", "set_min_lightmap_res",
                       "lod_uv_copy")


def uv_handled(rows: list) -> list:
    """Sorted mesh names (asset names, as the bake log prints them) the audit turned into a fix or a fallback: rows
    whose action in UV_HANDLING_ACTIONS ran (run_actions marks "applied"; fallback rows "fallback_applied"), the
    padding row's meshes included. tm_audit records it in intake steps.audit.uv_handled for the bake report."""
    out = set()
    for r in rows:
        if r.get("action") not in UV_HANDLING_ACTIONS or not (r.get("applied") or r.get("fallback_applied")):
            continue
        if r["action"] == "set_min_lightmap_res":
            out.update(m.get("name") for m in (r.get("metrics") or {}).get("meshes") or [] if m.get("name"))
        elif r.get("mesh_name"):
            out.add(r["mesh_name"])
    return sorted(out)


def describe_failures(failures: list, limit: int = 10) -> str:
    out = "; ".join(f"{label} ({rule}): {err}" for label, rule, err in failures[:limit])
    return out + (f"; ... and {len(failures) - limit} more" if len(failures) > limit else "")


class ApplyError(RuntimeError):
    """dispatch()'s one error for the rows that could not be changed; .applied = the changes that WERE made (fallbacks
    included), which tm_audit reports (it used to say "0 fixes applied" whatever ran)."""

    def __init__(self, msg: str, applied: int = 0):
        super().__init__(msg)
        self.applied = applied


def dispatch(rows: list, actions: dict | None = None) -> int:
    """run_actions(), then ONE ApplyError (a RuntimeError, .applied = n) listing every row that couldn't be changed
    (after the others were)."""
    n, failures = run_actions(rows, actions)
    if failures:
        raise ApplyError(f"{len(failures)} of {n + len(failures)} bake changes failed ({n} applied): "
                         + describe_failures(failures), n)
    return n


def apply_safe(world, rows: list, transaction_name: str | None = "WebShip: apply bake audit") -> int:
    """dispatch() in one undo step (transaction_name None: inside the caller's transaction). Raises ApplyError on
    failures, its .applied the count of changes that were made (the menu's Apply shows it, tm_audit reports it)."""
    if transaction_name is None:
        return dispatch(rows)
    with unreal.ScopedEditorTransaction(transaction_name):
        return dispatch(rows)


def apply_safe_for_setup(world) -> tuple:
    """lighting.setup's vegetation pass (it replaced _vegetation_volumetric): rule_vegetation in "setup" mode over
    the instanced components outside prep's instancers, applied inside setup's transaction. Same components as
    before (ISMs not in BP_WebShipInstances that are not both Force volumetric and Movable), same change, plus the
    re-read. cfg {}: the rule reads no threshold, so setup never loads a profile here. Never raises for a component:
    returns (n changed, failures) and setup reports them."""
    ctx = collect(world, {}, deep=False, purpose="setup")
    return run_actions(rule_vegetation(ctx))


# Actions that take a component's lightmap away or replace its lightmap UVs. On a scene whose web lightmaps come from
# Cycles (intake lighting.baker "cycles", Docs/PLAN_BLENDER_BAKE.md C3), every Blender mesh already has its Cycles tile
# laid out in wsLightmap: a volumetric / movable component exports with NO lightmap slot (C3b: the audit made 647 of
# 836 Classroom components volumetric, and none of them could take its Cycles tile), and regenerated UVs are no
# longer the layout the tile was baked for. Lightmass-only remedies, so they are reported, not applied.
CYCLES_KEEPS = ("volumetric", "movable", "regen_uvs", "lod_uv_copy")


def for_baker(rows: list, baker: str | None) -> list:
    """The audit rows to apply for a scene's baker: all of them for Lightmass; for "cycles", rows whose action is in
    CYCLES_KEEPS lose their action (copied, with "kept_for": "cycles" and a note in their why). Pure."""
    if baker != "cycles":
        return rows
    out = []
    for r in rows:
        if r.get("action") in CYCLES_KEEPS:
            r = dict(r, action=None, kept_for="cycles",
                     why=f"{r.get('why', '')} (not applied: lighting.baker cycles, the Cycles bake lights it)")
        out.append(r)
    return out


# ----------------------------------------------------------------------------------------------------- audit

def gate(rows: list) -> list:
    """Rows only the source can fix (severity "fail", DCC side): mirrored instances (bake_rules_scene), meshes over
    DEGENERATE_FAIL zero-area triangles, and hard UV rows regen_uvs could not bring under their limit or could not fix
    at all (not_fixed: no lower metric, the same layout back, the write not applied; the original kept)."""
    return [r for r in rows if r["severity"] == "fail"]


def fallback_count(rows: list) -> int:
    """Components a run made volumetric as a fallback (fallback_rows that ran): part of run_actions' n."""
    return sum(1 for r in rows if r.get("fallback_applied"))


def carried_rows(first_rows: list) -> list:
    """Rows of an APPLIED pass a re-audit cannot reproduce, so a post-fix report keeps them: the fallback rows (once
    Force volumetric their components leave the UV rules; an instancer's says why it was left), and the rows
    act_regen_uvs could not fix (not_fixed: the mesh is unchanged, so the re-audit fires on it again as a plain
    "warn" with regen_uvs; the carried "fail" replaces it, so the gate and tm_audit see it). Not the rows
    act_regen_uvs turned "fail" after a SAVED regen (still over at some resolution): the re-audit measures the saved
    mesh at the resolution each component now has (the density rule may have moved it to the one packed for), which
    is the truer answer, and it is the re-audit's gate that decides."""
    return [r for r in first_rows if r.get("fallback") or r.get("not_fixed")]


def _same_target(a: dict, b: dict) -> bool:
    """Same rule on the same component: its index in the Ctx (collect's order is the level's, stable between two audits
    of one map), or the same component object."""
    if a["rule"] != b["rule"]:
        return False
    if a.get("index") is not None and a.get("index") == b.get("index"):
        return True
    return a.get("component") is not None and a.get("component") == b.get("component")


def with_carried(result: dict, first_rows: list) -> dict:
    """result (a re-audit) with carried_rows(first_rows) merged in, sorted in report order; by_severity and fails
    recomputed. A re-audit row on a carried row's (rule, component) is dropped: an instancer that fell back stays
    lightmapped, so the re-audit fires on it again (advice regen_uvs) and the report would list it twice."""
    carried = carried_rows(first_rows)
    rows = [r for r in result["rows"] if not any(_same_target(r, c) for c in carried)] + carried
    order = list(CATEGORY_LABEL)
    rows.sort(key=lambda r: (order.index(r["category"]) if r["category"] in order else len(order), -r["texels"]))
    return dict(result, rows=rows, by_severity={s: sum(1 for r in rows if r["severity"] == s) for s in SEVERITIES},
                fails=gate(rows))


def audit_outcome(applied: int, fallbacks: int, apply_error: str | None, result: dict, report: str) -> tuple:
    """(passed, the WEBSHIP_AUDIT line) of the intake's audit step (Tools/editor/tm_audit.py). The owner's rule
    (Docs/PLAN_BAKE_AUDIT.md): only what the source must fix stops the run, so FAIL on a real action error (one
    dispatch() raised: a fallback is not one) or on "fail" rows (gate); warns and infos PASS, the fallbacks counted
    apart from the fixes (Serre_GRP01 2026-12-11 stopped on three collapsed / re-written meshes that the volumetric
    lightmap or a 0.1 % tolerance handle)."""
    fails = result.get("fails") or []
    sev = result.get("by_severity") or {}
    if apply_error:
        return False, f"WEBSHIP_AUDIT FAIL {applied} fixes applied, then: {apply_error}; report {report}"
    if fails or sev.get("fail"):
        names = ", ".join(str(r["label"] or r["mesh_name"]) for r in fails[:3])
        return False, (f"WEBSHIP_AUDIT FAIL {len(fails) or sev.get('fail')} source-side problems (Fix in the "
                       f"source): {names}; report {report}")
    return True, (f"WEBSHIP_AUDIT PASS {applied - fallbacks} fixes, {fallbacks} fallbacks (volumetric), "
                  f"{sev.get('warn', 0)} warn, {sev.get('info', 0)} info remain; report {report}")


def audit(ctx: Ctx) -> dict:
    t0 = time.time()
    rows = [r for rule in RULES for r in rule(ctx)]
    order = list(CATEGORY_LABEL)
    rows.sort(key=lambda r: (order.index(r["category"]) if r["category"] in order else len(order), -r["texels"]))
    acted = {r["index"]: r for r in rows if r["action"] and r["action"] not in KEEPS_BAKE and r["index"] is not None}
    saved = sum(r["texels"] for r in acted.values())
    total = next((r for r in rows if r["rule"] == "texel-total"), None)
    kept = total["metrics"]["texels_kept"] if total else 0
    by_sev = {s: sum(1 for r in rows if r["severity"] == s) for s in SEVERITIES}
    summary = (f"{len(acted)} components to keep out of the bake ({saved / 1e6:.1f} M lightmap texels); "
               f"{kept / 1e6:.1f} M texels stay baked. {ctx.seconds + time.time() - t0:.0f} s"
               f"{'' if ctx.deep else ' (quick: lightmap UVs not checked)'}.")
    return {"rows": rows, "summary": summary, "by_severity": by_sev, "fails": gate(rows),
            "world_facts": ctx.world_facts, "cfg": ctx.cfg}


def _action_label(r: dict) -> str:
    """ACTION_LABEL, "(fallback)" on act_regen_uvs' fallback rows (fallback_rows): the advice was regen_uvs, the
    mesh could not take it."""
    if r.get("fallback"):
        return ACTION_LABEL[r["action"]] + " (fallback)" if r["action"] else "none possible (instanced)"
    return ACTION_LABEL.get(r["action"], r["action"])


def _cell(s) -> str:
    return str(s).replace("|", "/").replace("\n", " ")


def write_report(world_name: str, result: dict, path: str) -> str:
    rows = result["rows"]
    sev = result.get("by_severity") or {}
    lines = [f"# Bake audit: {world_name}", "", time.strftime("%Y-%m-%d %H:%M"), "", result["summary"], "",
             "Findings: " + ", ".join(f"{sev.get(s, 0)} {s}" for s in SEVERITIES) + ".", ""]
    for cat, label in CATEGORY_LABEL.items():
        sel = [r for r in rows if r["category"] == cat]
        if not sel:
            continue
        advice = ", ".join(dict.fromkeys(_action_label(r) for r in sorted(
            sel, key=lambda r: (r["action"] is None, r["action"] or "", bool(r.get("fallback"))))))
        lines += [f"## {label}: {len(sel)} ({advice})", "",
                  "| Actor | Mesh | Rule | Why | Lightmap texels | Action |", "| --- | --- | --- | --- | --- | --- |"]
        lines += [f"| {_cell(r['label'] or '(level)')} | {_cell(r['mesh_name'])} | {r['rule']} ({r['severity']}) | "
                  f"{_cell(r['reason'])} | {r['texels']:,} | {_action_label(r)} |"
                  for r in sel[:200]]
        if len(sel) > 200:
            lines.append(f"| ... {len(sel) - 200} more | | | | | |")
        lines.append("")
    fails = result.get("fails") or []
    lines += ["## Fix in the source", ""]
    if fails:
        lines += ["Fix these in the source (Twinmotion / SketchUp / the DCC) and re-export: WebShip doesn't change "
                  "them.", ""]
        lines += [f"- {_cell(r['label'])} ({_cell(r['mesh_name'])}): {_cell(r['reason'])}" for r in fails]
    else:
        lines.append("Nothing.")
    wf = result.get("world_facts") or {}
    lines += ["", "## Settings", ""]
    lm = wf.get("lightmass") or {}
    lines.append("- Lightmass: " + (", ".join(f"{k}={v}" for k, v in lm.items()) if lm else "not read"))
    cl = wf.get("compress_lightmaps")
    lines.append(f"- Compress lightmaps: {'not read' if cl is None else ('on' if cl else 'off')}")
    lines.append(f"- Lightmass Importance Volume: {'yes' if wf.get('importance_volume') else 'none'}")
    lights = wf.get("lights") or []
    if lights:
        counts: dict = {}
        for li in lights:
            k = f"{li['type']} {li['mobility']}"
            counts[k] = counts.get(k, 0) + 1
        lines.append("- Lights: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())))
    cfg = result.get("cfg") or {}
    if cfg:
        lines.append("- Thresholds: " + ", ".join(f"{k}={cfg[k]}" for k in ("overlap_max", "tiny_island_texels",
                     "utilisation_min", "stretch_p90_p10_max", "min_lightmap_resolution", "volumetric_below_m",
                     "detail_tris_m2", "detail_below_m", "detail_min_tris", "texel_budget_m") if k in cfg))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


from webship import bake_rules_scene  # noqa: E402,F401 - registers its rules / actions (scene-level, step 5a)
from webship import bake_budget  # noqa: E402,F401 - registers its rules (lightmap density, texel budget: step 5b)
