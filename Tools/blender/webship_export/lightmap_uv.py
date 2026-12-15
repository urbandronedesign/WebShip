"""WebShip for Blender: lightmap UVs (Docs/PLAN_BLENDER_BAKE.md, workstream C1).

One lightmap UV layer, `wsLightmap`, per mesh DATA BLOCK, made in Blender so that every baker bakes into the same
layout: Unreal's Lightmass (the USD intake uses it as the lightmap channel instead of generating one), Cycles (C2) and
the web export (the textures swap, the geometry does not).  Shared meshes keep ONE layout (BC4: instances share
geometry; each placement's atlas tile comes later, in C2, as a scale / bias).

How a mesh gets its layout and its resolution:
  1. resolution: the texel density band of its class, the same rules as the Unreal side (bake_budget.band_res,
     mirrored here: the add-on cannot import the plugin; Tests/test_usd_intake.py holds the two equal).  Class from
     the placed size (structure >= 2 m, else prop), side = sqrt(surface x scale_area), the mesh's resolution =
     the smallest power of two reaching the band's low end at its LARGEST placement.  Smaller placements of the same
     mesh are lowered by the lighting step (band_res: over the band's high end -> lowered), so `res_min` is the
     smallest resolution any placement will get, and the margin is planned for it.
  2. layout: Smart UV Project (66 degrees) then Pack Islands (bounding boxes, rotation), margin = MARGIN_TEXELS
     texels at res_min.  Not the exact-shape packer: it searched 1-40 s per small mesh for the same coverage
     (Suzanne, a sphere, a torus: 0-2 % more UV area; a box 15 %), AABB is instant.  Lightmass pads every mapping
     with one texel on each side (bPadMappings), so the UVs 0..1 cover res - 2 texels: the margin and the check use
     that.
  3. check (texel_check): every island rasterised CONSERVATIVELY (every texel a triangle touches, as Lightmass
     does) at res_min; a texel two islands touch is an overlap, a texel next to another island's is "tight"; a
     sample covered twice by one island is a fold (sampled finer, FOLD_GRID: stacked duplicate faces).  Retry with
     a wider margin, then Lightmap Pack; when the margins eat the square (UV area under MIN_FILL: the Classroom's
     54-island baseboard at 32 texels packed to dust), res_min is doubled (up to RAISE_MAX x res) and the mesh is
     lit at that at least (the intake tags the asset; the lighting step keeps the floor).  A mesh no attempt lays out
     cleanly gets NO wsLightmap (the intake then generates one as before) and is reported.

The pure part (resolution, islands, the texel check, Unreal's UV order) runs without Blender
(Tools/blender/tests/test_lightmap_uv.py).  The bpy part (make_lightmap_uvs, check_stage) runs in Blender 4.2+:
exporter.py calls it after the material bake, on the meshes the USD will hold (undone afterwards), and the panel's
"Make lightmap UVs" button on the open file (kept: the artist may save it and edit the layout; the export then keeps
a wsLightmap that still bakes cleanly).
"""
import math

LM_UV = "wsLightmap"         # lower-case first letter: Unreal puts it after `st` (unreal_uv_order)
MARGIN_TEXELS = 2            # padding between islands, in texels at the smallest resolution the mesh will get
UNREAL_PAD = 2               # Lightmass pads each mapping by one texel per side: UV 0..1 spans res - 2 texels
MAX_UV_LAYERS = 8            # Blender's limit (and Unreal's MAX_MESH_TEXTURE_COORDS)
SMART_ANGLE = 66.0           # degrees: the angle limit the exporter's own UV maps use
MARGIN_STEPS = (1.0, 1.5, 2.25)   # retries: the margin grows by these factors before Lightmap Pack is tried
AREA_EPS = 1e-12
FOLD_GRID = 256              # folds / stacked faces are sampled at least this fine (a 30-texel grid misses text glyphs)
MIN_FILL = 0.1               # UV area under this: the margins ate the square (54 islands at 32 texels packed to dust)
RAISE_MAX = 4                # ... then res_min is doubled, up to this factor of the planned resolution

# The interior profile's "bake" values (Plugins/WebShip/Templates/Profiles/interior.json) and lighting.DEFAULTS'
# lightmap_min / max: the defaults when the export is given no profile.
DEFAULT_SETTINGS = {
    "density_texels_per_m": {"structure": [16, 40], "prop": [8, 20], "mid": [2, 6], "far": [1, 2]},
    "lightmap_min": 32,
    "lightmap_max": 1024,
    "lightmap_density": 10.0,
    "structure_min_m": 2.0,
}
BAND_CLASSES = ("structure", "prop", "mid", "far")
# The four scene profiles' density bands (Plugins/WebShip/Templates/Profiles/<name>.json "bake"
# density_texels_per_m), so the panel can size lightmaps without the plugin installed; Tests/test_usd_intake.py holds
# them equal to the profile files.
PROFILE_BANDS = {
    "interior": {"structure": [16, 40], "prop": [8, 20], "mid": [2, 6], "far": [1, 2]},
    "exterior": {"structure": [8, 40], "prop": [4, 16], "mid": [1, 4], "far": [0.5, 1]},
    "large_site": {"structure": [4, 32], "prop": [2, 12], "mid": [0.5, 2], "far": [0.25, 1]},
    "product": {"structure": [32, 80], "prop": [24, 64], "mid": [4, 8], "far": [1, 2]},
}

# Modifiers that cannot make a mesh's UVs overlap after evaluation: deformers, subdivision (it interpolates inside
# the islands), normals, triangulation, edge split.  Any OTHER modifier shown in renders (array, mirror, solidify,
# boolean, geometry nodes, screw, ...) can duplicate faces with their UVs, so its object is frozen before the lightmap
# UVs are made (exporter.py) and the UVs are made on the frozen mesh.
SAFE_MODIFIERS = {
    "SUBSURF", "TRIANGULATE", "WEIGHTED_NORMAL", "NORMAL_EDIT", "EDGE_SPLIT", "SMOOTH", "CORRECTIVE_SMOOTH",
    "LAPLACIANSMOOTH", "DISPLACE", "CAST", "SIMPLE_DEFORM", "WAVE", "WARP", "SHRINKWRAP", "ARMATURE", "HOOK",
    "LATTICE", "MESH_DEFORM", "SURFACE_DEFORM", "CURVE", "LAPLACIANDEFORM", "MESH_CACHE", "MESH_SEQUENCE_CACHE",
    "SUBSURF", "MULTIRES",
}


# =============================================================================================== pure: resolution

def settings_from(data=None):
    """The lightmap settings from a profile name (PROFILE_BANDS), a profile's "bake" block, a whole profile (its "bake"
    key), or a dict of overrides; missing keys from DEFAULT_SETTINGS.  lightmap_min: the profile's
    min_lightmap_resolution when it has one."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SETTINGS.items()}
    if isinstance(data, str):
        if data not in PROFILE_BANDS:
            raise ValueError("lightmap profile %r: one of %s" % (data, sorted(PROFILE_BANDS)))
        data = {"density_texels_per_m": PROFILE_BANDS[data]}
    if not data:
        return out
    src = data.get("bake") if isinstance(data.get("bake"), dict) else data
    if isinstance(src.get("density_texels_per_m"), dict):
        out["density_texels_per_m"] = {k: v for k, v in src["density_texels_per_m"].items() if k in BAND_CLASSES}
    if src.get("min_lightmap_resolution"):
        out["lightmap_min"] = int(src["min_lightmap_resolution"])
    for k in ("lightmap_min", "lightmap_max", "lightmap_density", "structure_min_m"):
        if src.get(k) is not None:
            out[k] = type(DEFAULT_SETTINGS[k])(src[k])
    return out


def pow2s(lo, hi):
    """The powers of two in [lo, hi] (bake_budget._pow2s)."""
    out, p = [], 1
    while p <= hi:
        if p >= lo:
            out.append(p)
        p *= 2
    return out or [int(lo)]


def _pow2(x):
    """Nearest power of two (bake_budget._pow2)."""
    return 2 ** max(0, round(math.log2(max(x, 1.0))))


def band_res(res, side, band, lo, hi):
    """= webship.bake_budget.band_res: the resolution a band asks of a component of this side (m) now at `res`.
    Inside the band: res.  Under it: the smallest power of two in [lo, hi] reaching the low end (hi if none).  Over it:
    the largest power of two whose density stays under the high end, never under the low end and never under lo."""
    blo, bhi = band
    d = res / side
    pows = pow2s(lo, hi)
    reach = next((p for p in pows if p / side >= blo), pows[-1])
    if d < blo:
        return reach
    if d > bhi:
        fit = max((p for p in pows if p / side <= bhi), default=pows[0])
        return max(fit, reach) if fit / side < blo else fit
    return res


def scale_area(sx, sy, sz):
    """bake_rules.comp_facts' scale_area: the factor a component's scale puts on its mesh's surface."""
    return abs(sx * sy + sy * sz + sx * sz) / 3.0


def class_of(size_m, cfg):
    """structure / prop by the placed size (bake_rules.component_class: zones are unknown in Blender, so play)."""
    return "structure" if size_m >= float(cfg.get("structure_min_m", 2.0)) else "prop"


def plan_resolution(surface_m2, placements, cfg=None):
    """The mesh's lightmap resolution and the smallest one its placements will get.
    surface_m2: the mesh's own surface (local, metres); placements: [{"scale_area", "size_m"}] (at least the mesh at
    scale 1 when empty).  Returns {"res", "res_min", "class", "density", "side_m", "placements"}: res for the largest
    placement (its band's low end, a power of two), res_min the lowest the lighting step's band_res gives any placement
    starting from res; density = res / side of the largest placement (texels per metre)."""
    cfg = cfg or DEFAULT_SETTINGS
    lo, hi = int(cfg["lightmap_min"]), int(cfg["lightmap_max"])
    bands = cfg.get("density_texels_per_m") or {}
    pl = list(placements) or [{"scale_area": 1.0, "size_m": 0.0}]
    sides = [math.sqrt(max(surface_m2, 0.0) * max(p.get("scale_area", 1.0), 0.0)) for p in pl]
    big = max(range(len(pl)), key=lambda i: (sides[i], pl[i].get("size_m", 0.0)))
    cls = class_of(pl[big].get("size_m", 0.0), cfg)
    band = bands.get(cls)
    side = sides[big]
    if not side or side <= 0:
        return {"res": lo, "res_min": lo, "class": cls, "density": None, "side_m": 0.0, "placements": len(pl)}
    if band:
        res = band_res(pow2s(lo, hi)[0], side, (float(band[0]), float(band[1])), lo, hi)
    else:                                         # no band for the class: lighting's legacy density
        res = min(hi, max(lo, _pow2(side * float(cfg.get("lightmap_density", 10.0)))))
    res_min = res
    for p, s in zip(pl, sides):
        b = bands.get(class_of(p.get("size_m", 0.0), cfg))
        if b and s > 0:
            res_min = min(res_min, band_res(res, s, (float(b[0]), float(b[1])), lo, hi))
    return {"res": int(res), "res_min": int(res_min), "class": cls, "density": round(res / side, 3),
            "side_m": round(side, 4), "placements": len(pl)}


def texels_across(res):
    """Texels the UV square spans in Lightmass at `res` (the padded border left out), at least 1."""
    return max(1, int(res) - UNREAL_PAD)


def margin_fraction(res_min, texels=MARGIN_TEXELS):
    """Pack Islands' FRACTION margin for `texels` texels at res_min."""
    return float(texels) / texels_across(res_min)


# =============================================================================================== pure: the check

def islands(tri_vids, tri_uvs, key=6):
    """Island id per triangle: triangles joined through an edge with the same two vertices AND the same UVs at both
    ends (a UV seam splits; two copies of a face never join: they are different vertices).
    tri_vids: [(v0, v1, v2)], tri_uvs: [(u0, v0, u1, v1, u2, v2)]."""
    par = list(range(len(tri_uvs)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    owner = {}
    for t, (vs, q) in enumerate(zip(tri_vids, tri_uvs)):
        ks = [(vs[i], round(q[2 * i], key), round(q[2 * i + 1], key)) for i in range(3)]
        for i in range(3):
            a, b = ks[i], ks[(i + 1) % 3]
            e = (a, b) if a < b else (b, a)
            o = owner.setdefault(e, t)
            if o != t:
                ra, rb = find(o), find(t)
                if ra != rb:
                    par[ra] = rb
    return [find(t) for t in range(len(tri_uvs))]


def uv_area(tri_uvs):
    """Sum of the triangles' UV areas (the intake finds the wsLightmap channel by it)."""
    return sum(abs((q[2] - q[0]) * (q[5] - q[1]) - (q[4] - q[0]) * (q[3] - q[1])) * 0.5 for q in tri_uvs)


def uv_signature(tri_uvs):
    """A layout's signature that survives any vertex / triangle order: {"area", "centroid": [u, v]} (the area-weighted
    centroid of the triangles, Blender's v up).  The web export (Tools/three/cyclesmaps.py) recomputes it on the
    channel Unreal exported and compares, so a placement is only lit by its Cycles tile when Unreal really kept this
    layout: a loop-order hash (light_bake's uv_hash) cannot be compared after USD -> Unreal -> glTF re-indexes the
    mesh, and the area alone misses islands moved without being resized."""
    a = cu = cv = 0.0
    for q in tri_uvs:
        t = abs((q[2] - q[0]) * (q[5] - q[1]) - (q[4] - q[0]) * (q[3] - q[1])) * 0.5
        a += t
        cu += t * (q[0] + q[2] + q[4]) / 3.0
        cv += t * (q[1] + q[3] + q[5]) / 3.0
    return {"area": round(a, 7), "centroid": [round(cu / a, 6), round(cv / a, 6)] if a > AREA_EPS else [0.0, 0.0]}


def _cells(ax, ay, bx, by, cx, cy, g):
    """Texels (ix, iy) of a g x g grid a triangle (in texel units) touches with positive area: its box, then the
    three edge half-planes (separating-axis test of the triangle against each texel square)."""
    x0, x1 = math.floor(min(ax, bx, cx)), math.floor(max(ax, bx, cx))
    y0, y1 = math.floor(min(ay, by, cy)), math.floor(max(ay, by, cy))
    # a corner exactly on a texel line touches the texel below / left only by a line: not that texel
    if x1 == max(ax, bx, cx) and x1 > x0:
        x1 -= 1
    if y1 == max(ay, by, cy) and y1 > y0:
        y1 -= 1
    x0, y0 = max(x0, 0), max(y0, 0)
    x1, y1 = min(x1, g - 1), min(y1, g - 1)
    if x0 > x1 or y0 > y1:
        return
    if x0 == x1 and y0 == y1:
        yield x0, y0
        return
    d = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    s = 1.0 if d >= 0 else -1.0
    edges = []
    for px, py, qx, qy in ((ax, ay, bx, by), (bx, by, cx, cy), (cx, cy, ax, ay)):
        ex, ey = qx - px, qy - py
        edges.append((ex * s, ey * s, px, py))
    for iy in range(y0, y1 + 1):
        for ix in range(x0, x1 + 1):
            inside = True
            for ex, ey, px, py in edges:
                # max over the texel's corners of cross(e, corner - p): the corner furthest to the inner side
                cxm = ix + (0.0 if ey > 0 else 1.0)       # -ey * x is largest at x = ix when ey > 0
                cym = iy + (1.0 if ex > 0 else 0.0)       # ex * y is largest at y = iy + 1 when ex > 0
                if ex * (cym - py) - ey * (cxm - px) <= 1e-9:
                    inside = False
                    break
            if inside:
                yield ix, iy


def _centres(ax, ay, bx, by, cx, cy, g):
    """Sample centres (ix + 0.5, iy + 0.5) inside the triangle, half-open (bake_rules.uv_raster's rule): a sample on
    an edge two triangles share belongs to one of them."""
    edges = [(x0, e0, x1, e1) if (e0, x0) <= (e1, x1) else (x1, e1, x0, e0)
             for x0, e0, x1, e1 in ((ax, ay, bx, by), (bx, by, cx, cy), (cx, cy, ax, ay))]
    ylo = max(0, math.ceil(min(ay, by, cy) - 0.5))
    yhi = min(g - 1, math.ceil(max(ay, by, cy) - 0.5) - 1)
    for gy in range(ylo, yhi + 1):
        py = gy + 0.5
        xs = [x0 + (py - e0) * (x1 - x0) / (e1 - e0) for x0, e0, x1, e1 in edges if e0 <= py < e1]
        if len(xs) < 2:
            continue
        g0 = max(0, math.ceil(min(xs) - 0.5))
        g1 = min(g - 1, math.ceil(max(xs) - 0.5) - 1)
        for gx in range(g0, g1 + 1):
            yield gx, gy


FOLD_SAME_PLACE = 2.0        # a fold whose two surface points lie within this many sample widths of each other in 3D
                             # bakes one light: overlapping fill triangles of a font glyph, stacked coplanar faces


def _bary_point(q, p, u, v):
    """The 3D point at UV (u, v) of a triangle (q: its 6 UVs, p: its 9 coordinates), None when degenerate."""
    ax, ay, bx, by, cx, cy = q
    d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    if abs(d) < 1e-30:
        return None
    w0 = ((by - cy) * (u - cx) + (cx - bx) * (v - cy)) / d
    w1 = ((cy - ay) * (u - cx) + (ax - cx) * (v - cy)) / d
    w2 = 1.0 - w0 - w1
    return tuple(w0 * p[i] + w1 * p[3 + i] + w2 * p[6 + i] for i in range(3))


def _uv_scale(q, p):
    """3D length per UV unit of a triangle: sqrt(3D area / UV area)."""
    ua = abs((q[2] - q[0]) * (q[5] - q[1]) - (q[4] - q[0]) * (q[3] - q[1]))
    ux, uy, uz = p[3] - p[0], p[4] - p[1], p[5] - p[2]
    vx, vy, vz = p[6] - p[0], p[7] - p[1], p[8] - p[2]
    a3 = ((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2) ** 0.5
    return (a3 / ua) ** 0.5 if ua > 0 else 0.0


def texel_check(tri_uvs, tri_island, res, gap_texels=MARGIN_TEXELS, tri_pos=None):
    """Does this lightmap layout bake cleanly at `res`?  Rasterised on the texels Lightmass bakes (res - 2 across):
      overlap      texels touched by two islands (conservative raster: Lightmass' texel ownership)
      tight        texels of one island within gap_texels - 1 texels of another island's (closer than the margin)
      folds        sample centres covered twice by ONE island (a layout folded over itself, stacked duplicate faces),
                   sampled on a grid at least FOLD_GRID across.  With tri_pos (9 coordinates per triangle), a sample
                   whose two surface points are at the same place in 3D (within FOLD_SAME_PLACE sample widths) is
                   not a fold but `same_place`: overlapping coplanar faces (a font's overlapping glyph contours, C3b:
                   the Classroom's alphabet had folds at every angle and resolution) get one light either way
      out_of_range triangles with a UV outside 0..1
      degenerate   triangles with no UV area (they bake nothing)
      covered      texels touched at all; islands; uv_area (over 1 = something is stacked)
    ok = no overlap, no fold, nothing out of range, UV area at most 1."""
    g = texels_across(res)
    gf = max(g, FOLD_GRID)
    area = 0.0
    own = {}
    over = set()
    hits = {}
    folds = out = degen = same = 0
    real = flat = 0                     # Unreal's collapsed rule (usd_intake.uv0_state), on 3D-real triangles
    tol = 1e-6
    for t, (q, isl) in enumerate(zip(tri_uvs, tri_island)):
        if any(x != x or x < -tol or x > 1 + tol for x in q):
            out += 1
            continue
        if tri_pos is not None and t < len(tri_pos) and _tri_area3(tri_pos[t]) > COLLAPSE_TRI_M2:
            real += 1
            flat += abs((q[2] - q[0]) * (q[5] - q[1]) - (q[3] - q[1]) * (q[4] - q[0])) / 2.0 <= COLLAPSE_UV_AREA
        ax, ay, bx, by, cx, cy = (x * g for x in q)
        d2 = abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax))
        if d2 <= AREA_EPS:
            degen += 1
            continue
        area += d2 / (2.0 * g * g)
        for c in _cells(ax, ay, bx, by, cx, cy, g):
            o = own.get(c)
            if o is None:
                own[c] = isl
            elif o != isl:
                over.add(c)
        for c in _centres(*(x * gf for x in q), gf):
            h = hits.get(c)
            if h is None:
                hits[c] = (isl, t)
            elif h[0] == isl:
                if tri_pos is not None:
                    u, v = (c[0] + 0.5) / gf, (c[1] + 0.5) / gf
                    pa, pb = _bary_point(tri_uvs[h[1]], tri_pos[h[1]], u, v), _bary_point(q, tri_pos[t], u, v)
                    w = max(_uv_scale(tri_uvs[h[1]], tri_pos[h[1]]), _uv_scale(q, tri_pos[t])) / gf
                    if pa is not None and pb is not None and \
                            sum((pa[i] - pb[i]) ** 2 for i in range(3)) <= (FOLD_SAME_PLACE * w) ** 2:
                        same += 1
                        continue
                folds += 1
    tight = 0
    r = max(0, int(gap_texels) - 1)
    if r:
        for (ix, iy), isl in own.items():
            hit = False
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    o = own.get((ix + dx, iy + dy))
                    if o is not None and o != isl:
                        hit = True
                        break
                if hit:
                    break
            tight += hit
    return {"res": int(res), "texels": g, "overlap": len(over), "tight": tight, "folds": folds, "same_place": same,
            "out_of_range": out,
            "degenerate": degen, "covered": len(own), "islands": len(set(tri_island)), "uv_area": area,
            "collapsed": bool(real) and flat / real >= COLLAPSE_SHARE,
            "ok": not over and not folds and not out and area <= 1.0 + 1e-3 and not (real and flat / real >= COLLAPSE_SHARE)}


# Unreal's intake reads a lightmap channel whose real triangles are mostly without UV area as collapsed and generates
# its own (usd_intake.uv0_state: UV_AREA_EPS 1e-9, COLLAPSED_SHARE 0.5): the Cycles tile then no longer matches the node
# (Vol3's SM_Candlestick: 55 % slivers from its texture UVs, left on the unlit fill). Such a layout is not "ok" here, so
# another method lays it out
COLLAPSE_UV_AREA = 1e-9
COLLAPSE_SHARE = 0.5
COLLAPSE_TRI_M2 = 1e-10


def _tri_area3(p):
    ux, uy, uz = p[3] - p[0], p[4] - p[1], p[5] - p[2]
    vx, vy, vz = p[6] - p[0], p[7] - p[1], p[8] - p[2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def fan_triangles(counts, indices, uvs_per_corner):
    """USD faces (faceVertexCounts / faceVertexIndices, one UV per face corner) -> (tri_vids, tri_uvs) as a fan per
    face (Blender's USD export writes the polygons as they are)."""
    vids, quv = [], []
    k = 0
    for n in counts:
        n = int(n)
        for i in range(1, n - 1):
            a, b, c = k, k + i, k + i + 1
            vids.append((int(indices[a]), int(indices[b]), int(indices[c])))
            ua, ub, uc = uvs_per_corner[a], uvs_per_corner[b], uvs_per_corner[c]
            quv.append((float(ua[0]), float(ua[1]), float(ub[0]), float(ub[1]), float(uc[0]), float(uc[1])))
        k += n
    return vids, quv


def unreal_uv_order(names):
    """The UV channel order Unreal's USD importer gives a mesh's UV primvars: a mesh imported on its own
    (UsdUtils::GetUVSetPrimvars) sorts them by TfToken, case-SENSITIVE; meshes collapsed into one asset
    (CombinePrimvarsIntoUVSets) by FString, case-INSENSITIVE.  That is why the layer is `wsLightmap` and not the
    spike's `WSLightmap`: upper case sorts before `st` case-sensitively, and the Classroom's lightmap UVs came in as
    channel 0 with the texture UVs on 1 (2026-12-13).  `wsLightmap` comes after `st` both ways.  A prediction only:
    the intake checks the channel by its UV area before using it."""
    return sorted(names)


def finish_row(row, uv_sets, prims=None):
    """A make_lightmap_uvs row completed with what the USD holds: the mesh's UV primvar names, the channel Unreal
    is predicted to give wsLightmap (unreal_uv_order) and the prim paths that show it (check_stage)."""
    out = dict(row)
    if prims is not None:
        out["prims"] = list(prims)
    out["uv_sets"] = list(uv_sets)
    out["channel"] = unreal_uv_order(uv_sets).index(LM_UV) if LM_UV in uv_sets else None
    return out


def section(meshes, failed, cfg, stats=None):
    """The sidecar's `lightmaps` block."""
    return {"uv_set": LM_UV, "margin_texels": MARGIN_TEXELS, "unreal_padding_texels": UNREAL_PAD,
            "settings": {k: cfg[k] for k in ("density_texels_per_m", "lightmap_min", "lightmap_max", "structure_min_m")},
            "meshes": meshes, "failed": failed, "stats": stats or {}}


# =============================================================================================== bpy

try:
    import bpy
except ImportError:          # the pure part is tested without Blender
    bpy = None


def needs_freeze(ob):
    """True when a modifier shown in renders can duplicate faces with their UVs (array, mirror, solidify, ...):
    the object is frozen first, so its lightmap UVs are made on what the USD will hold."""
    return any(m.show_render and m.type not in SAFE_MODIFIERS for m in getattr(ob, "modifiers", ()))


def _loop_tris(me, layer_name):
    """(tri_vids, tri_uvs) of a mesh's loop triangles on one UV layer."""
    me.calc_loop_triangles()
    lt = me.loop_triangles
    n = len(lt)
    loops = [0] * (3 * n)
    verts = [0] * (3 * n)
    lt.foreach_get("loops", loops)
    lt.foreach_get("vertices", verts)
    uv = [0.0] * (2 * len(me.loops))
    me.uv_layers[layer_name].data.foreach_get("uv", uv)
    vids = [(verts[3 * i], verts[3 * i + 1], verts[3 * i + 2]) for i in range(n)]
    quv = []
    for i in range(n):
        a, b, c = loops[3 * i], loops[3 * i + 1], loops[3 * i + 2]
        quv.append((uv[2 * a], uv[2 * a + 1], uv[2 * b], uv[2 * b + 1], uv[2 * c], uv[2 * c + 1]))
    return vids, quv


def _tri_positions(me, vids):
    co = [0.0] * (3 * len(me.vertices))
    me.vertices.foreach_get("co", co)
    return [tuple(co[3 * v + i] for v in tri for i in range(3)) for tri in vids]


def measure(me, res, layer_name=LM_UV):
    """texel_check of a mesh's layer at res (3D positions given: coplanar overlaps are not folds), plus its UV area."""
    vids, quv = _loop_tris(me, layer_name)
    return texel_check(quv, islands(vids, quv), res, tri_pos=_tri_positions(me, vids))


def signature_of(me, layer_name=LM_UV):
    """uv_signature of a mesh's layer (None without it)."""
    if me.uv_layers.get(layer_name) is None:
        return None
    return uv_signature(_loop_tris(me, layer_name)[1])


# ------------------------------------------------------------------------------- the layout cache (export -> bake)
# The export and the light bake each made the lightmap UVs (~108 s each on the Classroom, C2's finding).  The export
# writes what it made next to the USD (CACHE_NAME: an index + one float32 blob, wsLightmap per loop), and the bake
# (light_bake job key `uv_cache`) puts a cached layout back on every mesh whose GEOMETRY is the same (geometry_hash:
# loop -> vertex indices and positions), then checks the layer's uv_hash against the export's.  Deterministic either
# way (the layouts are made the same way); the cache only saves the time, and anything that does not match is made
# again.  Pure Python: no numpy needed to write or read it.
CACHE_NAME = "wsLightmap_cache"
CACHE_SCHEMA = 1


def uv_hash_of(uv):
    """A short hash of a layer's UVs in loop order (1e-5 grid): light_bake's uv_hash.  uv: the flat float list."""
    import hashlib
    import struct
    q = [int(round(float(v) * 1e5)) for v in uv]
    return hashlib.sha1(struct.pack("<%dq" % len(q), *q)).hexdigest()[:16]


def geometry_hash(me):
    """The mesh's topology and shape: loop -> vertex index and vertex positions (1e-5 grid)."""
    import hashlib
    import struct
    lv = [0] * len(me.loops)
    me.loops.foreach_get("vertex_index", lv)
    co = [0.0] * (3 * len(me.vertices))
    me.vertices.foreach_get("co", co)
    h = hashlib.sha1(struct.pack("<2q", len(me.vertices), len(me.loops)))
    h.update(struct.pack("<%di" % len(lv), *lv))
    h.update(struct.pack("<%dq" % len(co), *[int(round(v * 1e5)) for v in co]))
    return h.hexdigest()[:20]


def save_layout_cache(out_dir, rows, meshes):
    """Write <out_dir>/CACHE_NAME.json + .bin: rows = make_lightmap_uvs' rows (mesh name -> row), meshes = the bpy
    meshes by name (those still carrying wsLightmap).  Returns the index path, or None when nothing was cached."""
    import json
    import os
    import struct
    index, blob, off = {}, [], 0
    for name, row in sorted(rows.items()):
        me = meshes.get(name)
        if me is None or me.uv_layers.get(LM_UV) is None:
            continue
        uv = [0.0] * (2 * len(me.loops))
        me.uv_layers[LM_UV].data.foreach_get("uv", uv)
        b = struct.pack("<%df" % len(uv), *uv)
        # the hash of the float32 values as stored (what the bake reads back), not of the float64 ones
        uv32 = list(struct.unpack("<%df" % len(uv), b))
        index[name] = {"geometry": geometry_hash(me), "loops": len(me.loops), "offset": off, "uv_hash": uv_hash_of(uv32),
                       "row": {k: v for k, v in row.items() if not k.startswith("_")}}
        blob.append(b)
        off += len(b)
    if not index:
        return None
    path = os.path.join(out_dir, CACHE_NAME + ".json")
    with open(os.path.join(out_dir, CACHE_NAME + ".bin"), "wb") as f:
        f.write(b"".join(blob))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"schema": CACHE_SCHEMA, "uv_set": LM_UV, "bin": CACHE_NAME + ".bin", "meshes": index}, f, indent=0)
    return path


def load_layout_cache(path):
    """{"meshes": {name: entry}, "bin": bytes} from save_layout_cache's index path (or its folder); None when absent
    or unreadable (the bake then makes every layout)."""
    import json
    import os
    if path and os.path.isdir(path):
        path = os.path.join(path, CACHE_NAME + ".json")
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("schema") != CACHE_SCHEMA or d.get("uv_set") != LM_UV:
            return None
        with open(os.path.join(os.path.dirname(path), d.get("bin") or CACHE_NAME + ".bin"), "rb") as f:
            d["bin_data"] = f.read()
        return d
    except (OSError, ValueError):
        return None


def _apply_cached(me, entry, data):
    """Put a cached layout on `me` when its geometry is the one the export laid out; True when applied and its hash
    checks out (else the layer is left as it was)."""
    import struct
    if entry.get("loops") != len(me.loops) or entry.get("geometry") != geometry_hash(me):
        return False
    n = 2 * len(me.loops)
    off = int(entry["offset"])
    if off + 4 * n > len(data):
        return False
    uv = list(struct.unpack_from("<%df" % n, data, off))
    if uv_hash_of(uv) != entry.get("uv_hash"):
        return False
    lay = me.uv_layers.get(LM_UV)
    if lay is None:
        if len(me.uv_layers) >= MAX_UV_LAYERS:
            return False
        render0 = next((l.name for l in me.uv_layers if l.active_render), None)
        active0 = me.uv_layers.active.name if me.uv_layers.active else None
        lay = me.uv_layers.new(name=LM_UV, do_init=False)
        _restore_maps(me, render0, active0)
    lay.data.foreach_set("uv", uv)
    return True


def _mesh_surface_m2(me, unit):
    return sum(p.area for p in me.polygons) * unit * unit


def placements_of(scene, vl, unit=1.0):
    """{mesh pointer: (mesh, [{"scale_area", "size_m"}])} for every render-visible placement of a mesh object in the
    evaluated scene, collection instances (nested) included."""
    import mathutils
    with bpy.context.temp_override(scene=scene, view_layer=vl):
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
    boxes = {}
    out = {}
    for inst in dg.object_instances:
        ob = inst.object
        if ob is None or ob.type != "MESH":
            continue
        orig = ob.original
        if orig.type != "MESH":                   # a curve / text evaluates to a mesh: the exporter freezes those
            continue
        if orig.hide_render or (inst.is_instance and inst.parent is not None and inst.parent.original.hide_render):
            continue
        me = orig.data
        if me is None or not len(me.polygons):
            continue
        key = me.as_pointer()
        if key not in boxes:
            co = [0.0] * (3 * len(me.vertices))
            me.vertices.foreach_get("co", co)
            xs, ys, zs = co[0::3], co[1::3], co[2::3]
            boxes[key] = [(x, y, z) for x in (min(xs), max(xs)) for y in (min(ys), max(ys)) for z in (min(zs), max(zs))]
        M = inst.matrix_world
        sx, sy, sz = M.to_scale()
        pts = [M @ mathutils.Vector(c) for c in boxes[key]]
        size = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)) * unit
        out.setdefault(key, (me, []))[1].append({"scale_area": scale_area(sx, sy, sz), "size_m": size})
    return out


def _uv_ops(scene, vl, me, method, margin, ops_props, src=None):
    """Run the UV operators on `me`'s active UV layer through a temporary object (its own objects may be hidden or
    in excluded collections).  method "texture_uv": the layer starts as a copy of the UV layer `src` (the artist's
    texture UVs), its islands are scaled to their 3D area (Average Islands Scale) and packed: Unreal's own lightmap UV
    generation does the same from UV0."""
    if method == "texture_uv":
        buf = [0.0] * (2 * len(me.loops))
        me.uv_layers[src].data.foreach_get("uv", buf)
        me.uv_layers[LM_UV].data.foreach_set("uv", buf)
    tmp = bpy.data.objects.new("_ws_lm_tmp", me)
    scene.collection.objects.link(tmp)
    prev = vl.objects.active
    try:
        with bpy.context.temp_override(scene=scene, view_layer=vl, active_object=tmp, object=tmp,
                                       selected_objects=[tmp], selected_editable_objects=[tmp]):
            vl.objects.active = tmp
            for x in vl.objects:
                if x.select_get() != (x == tmp):
                    x.select_set(x == tmp)
            bpy.ops.object.mode_set(mode="EDIT")
            try:
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action="SELECT")
                if method == "smart_project":
                    kw = {"angle_limit": math.radians(SMART_ANGLE), "island_margin": margin, "area_weight": 0.0,
                          "correct_aspect": True, "scale_to_bounds": False}
                    if "margin_method" in ops_props["smart"]:
                        kw["margin_method"] = "FRACTION"
                    bpy.ops.uv.smart_project(**kw)
                elif method == "lightmap_pack":
                    # every face its own island: no stretch, many seams, the last resort
                    bpy.ops.uv.lightmap_pack(PREF_CONTEXT="ALL_FACES", PREF_PACK_IN_ONE=True, PREF_NEW_UVLAYER=False,
                                             PREF_BOX_DIV=12, PREF_MARGIN_DIV=max(0.001, margin * 100.0))
                elif method == "texture_uv":
                    bpy.ops.uv.select_all(action="SELECT")
                    bpy.ops.uv.average_islands_scale()
                bpy.ops.uv.select_all(action="SELECT")
                kw = {"margin": margin, "rotate": True, "scale": True}
                for k, v in (("margin_method", "FRACTION"), ("shape_method", "AABB"), ("merge_overlap", False),
                             ("udim_source", "CLOSEST_UDIM")):
                    if k in ops_props["pack"]:
                        kw[k] = v
                bpy.ops.uv.pack_islands(**kw)
            finally:
                bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        scene.collection.objects.unlink(tmp)
        bpy.data.objects.remove(tmp)
        try:
            vl.objects.active = prev
        except Exception:
            pass


def _ops_props():
    return {"smart": set(bpy.ops.uv.smart_project.get_rna_type().properties.keys()),
            "pack": set(bpy.ops.uv.pack_islands.get_rna_type().properties.keys())}


def _save_uv(me, name):
    lay = me.uv_layers.get(name)
    if lay is None:
        return None
    buf = [0.0] * (2 * len(me.loops))
    lay.data.foreach_get("uv", buf)
    return buf


def _restore_maps(me, render0, active0):
    """The render UV map and the active one as they were (wsLightmap must never be the render UV: it would become
    `st`, the texture UV, in the USD)."""
    if render0 and me.uv_layers.get(render0) is not None:
        me.uv_layers[render0].active_render = True
    keep = active0 if active0 and active0 != LM_UV and me.uv_layers.get(active0) is not None else render0
    if keep and me.uv_layers.get(keep) is not None:
        me.uv_layers.active = me.uv_layers[keep]


def raise_levels(plan, cfg):
    """The res_min values the ladder tries: the plan's, then doubled while the margins eat the square (MIN_FILL), up
    to RAISE_MAX x the planned resolution and lightmap_max.  A raised mesh is lit at that resolution at least (the
    intake writes it as the mesh's min_lightmap_resolution, which the lighting step keeps as a floor)."""
    cap = min(int(cfg.get("lightmap_max", 1024)), int(plan["res"]) * RAISE_MAX)
    out, r = [], int(plan["res_min"])
    while True:
        out.append(r)
        r *= 2
        if r > cap:
            return out


MATERIAL_BAKE_UV = "WSBake"  # material_bake.UV_ATLAS: the export's own atlas UVs, never a texture_uv source


def texture_uv_source(me, render0=None):
    """The UV layer the texture_uv method starts from: the render UV map (the artist's texture UVs), else the first
    other than wsLightmap; None when the mesh has none.  The export's material-bake atlas UV (MATERIAL_BAKE_UV, the
    render UV after a material bake) is skipped: the light bake has no material bake, so starting from it would give
    the bake another layout than the USD's (C3b: 20 meshes, the chairs' Box280.002 among them)."""
    names = [l.name for l in me.uv_layers if l.name not in (LM_UV, MATERIAL_BAKE_UV)]
    if render0 in names:
        return render0
    return names[0] if names else None


def better_layout(a, b):
    """Is check `a` a better lightmap layout than `b` (None = no layout yet)?  Clean (no overlap, fold or texel out of
    range) first, then no tight texel, then a UV area of at least MIN_FILL (a layout packed to dust bakes nothing: the
    alphabet's 0.0002 has no same-place overlap only because its charts are too small to sample), then no same-place
    overlap (Lightmass still counts stacked coplanar faces as overlapping: C3b's boiteLarge, 27 %), then the larger
    UV area (texels the mesh really gets)."""
    if b is None:
        return True
    ka = (bool(a["ok"]), a.get("tight", 1) == 0, a.get("uv_area", 0.0) >= MIN_FILL, a.get("same_place", 0) == 0,
          a.get("uv_area", 0.0))
    kb = (bool(b["ok"]), b.get("tight", 1) == 0, b.get("uv_area", 0.0) >= MIN_FILL, b.get("same_place", 0) == 0,
          b.get("uv_area", 0.0))
    return ka > kb


ISLAND_TEXELS = 12           # texels across per island row the margins may take: sqrt(islands) x this <= res - 2


def island_levels(last, islands, cfg):
    """More res_min levels past raise_levels' cap for a mesh whose ISLAND COUNT, not its size, needs texels: every
    island pays MARGIN_TEXELS on each side whatever its size, so a layout of n islands needs about sqrt(n) x
    ISLAND_TEXELS texels across before the margins stop eating the square (the Classroom's alphabet: 889 islands,
    planned 32, dust up to 128).  Doubles from `last` up to that, never over lightmap_max; [] when `last` is enough."""
    need = island_need(islands)
    cap = int(cfg.get("lightmap_max", 1024))
    out, r = [], int(last)
    while r < need and r * 2 <= cap:
        r *= 2
        out.append(r)
    return out


ISLAND_GIVE_UP = 2.0         # a mesh whose islands need more than this x lightmap_max texels across (island_need) is
                             # given up after the first level: no layout of it can be clean at any allowed resolution.
                             # Pavilion garden (exterior baseline): a 1.85 M triangle jacaranda, 509 k leaf islands,
                             # ~8.6 k texels needed against 1024: the ladder ran ~30 attempts of 8 s + 15 s each for
                             # nothing, and the light bake ran them again (a failed mesh is not in the layout cache)


def island_need(islands):
    """Texels across a layout of `islands` islands needs before its margins stop eating the square (island_levels)."""
    return math.sqrt(max(0, int(islands))) * ISLAND_TEXELS + UNREAL_PAD


def too_many_islands(islands, cfg):
    """True when even lightmap_max cannot hold `islands` islands with their margins (ISLAND_GIVE_UP)."""
    return island_need(islands) > ISLAND_GIVE_UP * int((cfg or DEFAULT_SETTINGS).get("lightmap_max", 1024))


def layout_mesh(scene, vl, me, plan, ops_props=None, log=None, cfg=None):
    """Make wsLightmap on `me` for its plan: the retry ladder.  At each res_min of raise_levels, every method is
    tried: Smart UV Project with the margin grown by MARGIN_STEPS, the artist's texture UVs repacked (texture_uv:
    Unreal's own way; a crumpled paper's one clean chart fills 0.9 of the square where Smart UV Project cuts 220
    folded islands that the margins pack to dust), then Lightmap Pack; past the last level, island_levels adds
    resolutions for a many-island mesh.  The best clean layout of the level
    (better_layout: no overlap / fold, no tight texel, the largest UV area) wins when its UV area reaches MIN_FILL;
    else the next level; at the end, the best clean layout seen at any level (never the FIRST clean one: the
    Classroom's alphabet was kept at a UV area of 0.0002, which Unreal's half-float UVs flattened to nothing) is laid
    out again and kept.  Returns (check, method, margin, res_min); method None when no layout baked cleanly (the
    caller removes or restores the layer).  A mesh with no UV map at all gets `UVMap` as a copy of the layout (its
    texture UV, kept apart from wsLightmap).  Render / active UV maps are put back."""
    ops_props = ops_props or _ops_props()
    cfg = cfg or DEFAULT_SETTINGS
    render0 = next((l.name for l in me.uv_layers if l.active_render), None)
    active0 = me.uv_layers.active.name if me.uv_layers.active else None
    no_uv = not len(me.uv_layers)
    src = texture_uv_source(me, render0)
    if me.uv_layers.get(LM_UV) is None:
        if len(me.uv_layers) >= MAX_UV_LAYERS:
            return {"ok": False, "why": "already %d UV maps" % len(me.uv_layers)}, None, 0.0, plan["res_min"]
        me.uv_layers.new(name=LM_UV, do_init=True)
    me.uv_layers.active = me.uv_layers[LM_UV]
    chosen = best = None                 # best: (check, method, margin, res_min) over every level
    chk = {"ok": False}
    last = (None, 0.0, plan["res_min"])
    levels = raise_levels(plan, cfg)
    most = 0                             # the most islands a layout had: island_levels may extend the ladder
    i = 0
    while i < len(levels):
        rm = levels[i]
        i += 1
        base = margin_fraction(rm)
        tries = [("smart_project", base * f) for f in MARGIN_STEPS]
        if src:
            tries.append(("texture_uv", base * MARGIN_STEPS[0]))
        tries.append(("lightmap_pack", base * MARGIN_STEPS[-1]))
        tries = [t for t in tries if t[1] < 0.25] or [("smart_project", 0.2)]   # a margin eating the square
        level = None
        for method, margin in tries:
            if method != "texture_uv" and most and too_many_islands(most, cfg):
                continue        # more margin or Lightmap Pack (one island per face pair) cannot hold fewer islands
            if method == "lightmap_pack" and too_many_islands(len(me.polygons) // 2, cfg):
                continue        # Lightmap Pack makes ~one island per face pair: it cannot fit, and on a 142 k-face
                                # sapling the operator alone ran minutes at every level (Pavilion garden)
            _uv_ops(scene, vl, me, method, margin, ops_props, src)
            chk = measure(me, rm)
            last = (method, margin, rm)
            if log:
                log("  %s %s margin %.4f at %d: overlap %d tight %d folds %d out %d area %.3f islands %d"
                    % (me.name, method, margin, rm, chk["overlap"], chk["tight"], chk["folds"], chk["out_of_range"],
                       chk["uv_area"], chk["islands"]))
            if method == "smart_project":
                most = max(most, chk["islands"])
            if chk["ok"] and better_layout(chk, level and level[0]):
                level = (chk, method, margin, rm)
        if level is not None and better_layout(level[0], best and best[0]):
            best = level
        if level is not None and level[0]["tight"] == 0 and not level[0].get("same_place") and \
                level[0]["uv_area"] >= MIN_FILL:
            chosen = level
            break
        if best is None and too_many_islands(most, cfg):
            # foliage-like (hundreds of thousands of leaf cards): no level can hold it; stop now (X2: probes / vertex
            # sky occlusion light such meshes, not a lightmap)
            chk = dict(chk, why="%d islands need ~%d texels across, over %g x lightmap_max %d: no clean lightmap "
                       "layout possible" % (most, island_need(most), ISLAND_GIVE_UP, int(cfg.get("lightmap_max", 1024))))
            break
        if i == len(levels):
            levels += island_levels(levels[-1], most, cfg)
    pick = chosen or best
    if pick is not None:
        if pick[1:] != last:                                 # deterministic: the same layout again
            _uv_ops(scene, vl, me, pick[1], pick[2], ops_props, src)
        chk = measure(me, pick[3])
        chosen = (chk,) + pick[1:] if chk["ok"] else None
    if chosen is not None and no_uv:
        lay = me.uv_layers.new(name="UVMap", do_init=False)
        buf = [0.0] * (2 * len(me.loops))
        me.uv_layers[LM_UV].data.foreach_get("uv", buf)
        lay.data.foreach_set("uv", buf)
        render0 = active0 = "UVMap"
    _restore_maps(me, render0, active0)
    if chosen is None:
        return chk, None, last[1], last[2]
    return chosen


def make_lightmap_uvs(scene=None, cfg=None, mode="auto", undo=None, report=None, log=None, meshes=None, cache=None):
    """wsLightmap on every mesh data block the scene renders (instances included).  mode "auto": a mesh whose
    wsLightmap already bakes cleanly at its res_min is kept (an artist's hand-made layout survives); "refresh": every
    one is made again.  undo: a list to append restore callables to (the export's), None = the change stays (the
    panel's button).  Returns {"meshes": {mesh name: row}, "failed": {mesh name: why}, "stats": {...}}; a row's keys
    are those of entry() minus the USD names (exporter.py adds them).  cache: load_layout_cache's dict (the light
    bake): a mesh with the same geometry as the export's gets the export's layout and row back (method "cached",
    counts["cached"]) instead of being laid out again; the export checked it, texel by texel and again on the USD."""
    import time
    scene = scene or bpy.context.scene
    vl = scene.view_layers[0]
    vl.update()
    cfg = cfg or settings_from(None)
    unit = scene.unit_settings.scale_length or 1.0
    t0 = time.time()
    users = placements_of(scene, vl, unit)
    ops_props = _ops_props()
    rows, failed = {}, {}
    slow = []
    counts = {"made": 0, "kept": 0, "failed": 0, "linked": 0, "texels": 0, "cached": 0}
    cmeshes = (cache or {}).get("meshes") or {}
    cdata = (cache or {}).get("bin_data") or b""
    want = None if meshes is None else {m.as_pointer() for m in meshes}
    for key, (me, pl) in sorted(users.items(), key=lambda kv: kv[1][0].name):
        if want is not None and key not in want:
            continue
        if me.library is not None or me.override_library is not None:
            failed[me.name] = "linked mesh (read-only): instance it from a local copy"
            counts["linked"] += 1
            continue
        plan = plan_resolution(_mesh_surface_m2(me, unit), pl, cfg)
        ce = cmeshes.get(me.name)
        if ce is not None and mode == "auto" and _apply_cached(me, ce, cdata):
            rows[me.name] = dict(ce["row"], method="cached", made_as=ce["row"].get("method"))
            counts["cached"] += 1
            counts["texels"] += int(rows[me.name].get("res") or plan["res"]) ** 2
            continue
        had = me.uv_layers.get(LM_UV) is not None
        if had and mode == "auto":
            chk = measure(me, plan["res_min"])
            if chk["ok"]:
                rows[me.name] = dict(plan, method="kept", margin=None, uv_area=round(chk["uv_area"], 6),
                                     islands=chk["islands"], tight=chk["tight"])
                counts["kept"] += 1
                counts["texels"] += plan["res"] ** 2
                continue
        saved = _save_uv(me, LM_UV)
        added_uvmap = not len(me.uv_layers)
        t_mesh = time.time()
        chk, method, margin, rm = layout_mesh(scene, vl, me, plan, ops_props, log, cfg)
        # the slowest layouts, for the report (a scene's few dense meshes dominate: Docs/PLAN_BLENDER_BAKE.md exterior)
        slow.append((round(time.time() - t_mesh, 1), me.name, len(me.polygons), chk.get("islands"), method))
        if undo is not None:
            def _back(me=me, saved=saved, added_uvmap=added_uvmap):
                lay = me.uv_layers.get(LM_UV)
                if saved is None:
                    if lay is not None:
                        me.uv_layers.remove(lay)
                elif lay is not None:
                    lay.data.foreach_set("uv", saved)
                if added_uvmap and me.uv_layers.get("UVMap") is not None:
                    me.uv_layers.remove(me.uv_layers["UVMap"])
            undo.append(_back)
        if method is None:
            lay = me.uv_layers.get(LM_UV)
            if lay is not None and saved is None:
                me.uv_layers.remove(lay)
            elif lay is not None:
                lay.data.foreach_set("uv", saved)
            failed[me.name] = chk.get("why") or ("no clean layout up to %d (overlap %s, folds %s, out of range %s, "
                                                 "UV area %.3f)" % (rm, chk.get("overlap"), chk.get("folds"),
                                                                    chk.get("out_of_range"), chk.get("uv_area", 0)))
            counts["failed"] += 1
            continue
        if rm > plan["res_min"]:                  # the margins needed more texels: lit at rm at least
            plan = dict(plan, raised_from=plan["res_min"], res_min=rm, res=max(plan["res"], rm))
            if plan.get("side_m"):
                plan["density"] = round(plan["res"] / plan["side_m"], 3)
            counts["raised"] = counts.get("raised", 0) + 1
        rows[me.name] = dict(plan, method=method, margin=round(margin, 6), uv_area=round(chk["uv_area"], 6),
                             islands=chk["islands"], tight=chk["tight"])
        counts["made"] += 1
        counts["texels"] += plan["res"] ** 2
    counts["seconds"] = round(time.time() - t0, 1)
    counts["meshes"] = len(rows)
    counts["slowest"] = [{"seconds": t, "mesh": n, "faces": f, "islands": i, "method": m}
                         for t, n, f, i, m in sorted(slow, key=lambda r: -r[0])[:10]]
    if report is not None:
        report["lightmap_uvs"] = {"counts": counts, "failed": failed}
    return {"meshes": rows, "failed": failed, "stats": counts}


# ------------------------------------------------------------------------------- the written stage (check the effect)

STAGE_AREA_SAME = 1e-5       # two prims of one mesh name whose wsLightmap areas differ by less (relative): one geometry


def stage_area_row(row, areas):
    """A sidecar row given the wsLightmap UV areas the WRITTEN STAGE holds for its mesh (check_stage "areas"): what
    Unreal imports, not the Blender data block the layout was made on.  A modifier the USD writer evaluates (a
    subdivision surface: export_subdivision TESSELLATE) moves the area a few percent (the Classroom's coat rack:
    0.1254 laid out, 0.1224 in the stage), and objects sharing one mesh with different modifiers (a subdivided
    thumbtack and a plain one) put two geometries under one prim name.  uv_area = the stage's first area,
    uv_areas = every distinct one (the intake accepts a channel matching any), layout_area = the data block's."""
    out = dict(row)
    if areas:
        out["layout_area"] = row.get("uv_area")
        out["uv_area"] = round(float(areas[0]), 6)
        out["uv_areas"] = [round(float(a), 6) for a in areas]
    return out


def check_stage(usd_path, rows, log=None):
    """Read wsLightmap back from the written USD (pxr, Blender's own) and run the texel check on every mesh prim at
    its row's res_min: what Unreal will import, modifiers evaluated and instancing applied.  rows: {mesh prim name:
    row}.  Also records, per mesh, every prim path that shows it (the mesh prim and its parent Xform, instance proxies
    included): Unreal's importer names an asset after the Xform it collapses the mesh into and records THOSE paths in
    the asset's user data, so the intake finds the row through them.  Returns {"checked", "missing": [names], "bad":
    {name: why}, "uv_sets": {name: [primvar names]}, "prims": {name: [paths]}, "areas": {name: [distinct wsLightmap
    UV areas in the stage]}}; None when pxr is not importable.  Every prim is read (not only the first of a name):
    objects sharing a mesh can be written with different modifiers, and each distinct geometry is checked."""
    try:
        from pxr import Usd, UsdGeom
    except Exception:
        return None
    st = Usd.Stage.Open(usd_path)
    seen, bad, sets, prims, areas = set(), {}, {}, {}, {}
    for p in Usd.PrimRange(st.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if not p.IsA(UsdGeom.Mesh) or p.GetName() not in rows:
            continue
        name = p.GetName()
        ps = prims.setdefault(name, set())
        ps.add(str(p.GetPath()))
        ps.add(str(p.GetParent().GetPath()))
    roots = [st.GetPseudoRoot()] + list(st.GetPrototypes() if hasattr(st, "GetPrototypes") else st.GetMasters())
    for root in roots:
        for p in Usd.PrimRange(root):
            if not p.IsA(UsdGeom.Mesh) or p.IsInstanceProxy():
                continue
            name = p.GetName()
            if name not in rows or name in bad:
                continue
            first = name not in seen
            seen.add(name)
            api = UsdGeom.PrimvarsAPI(p)
            if first:
                sets[name] = sorted(str(pv.GetPrimvarName()) for pv in api.GetPrimvars()
                                    if pv.HasValue() and str(pv.GetTypeName()) in ("texCoord2f[]", "float2[]"))
            pv = api.GetPrimvar(LM_UV)
            if not pv or not pv.HasValue():
                bad[name] = "no %s primvar in the stage" % LM_UV
                continue
            mesh = UsdGeom.Mesh(p)
            counts = mesh.GetFaceVertexCountsAttr().Get() or []
            idx = mesh.GetFaceVertexIndicesAttr().Get() or []
            vals = pv.ComputeFlattened()
            interp = pv.GetInterpolation()
            if interp == UsdGeom.Tokens.vertex:
                vals = [vals[i] for i in idx]
            elif interp != UsdGeom.Tokens.faceVarying:
                bad[name] = "%s interpolation %s" % (LM_UV, interp)
                continue
            if len(vals) != len(idx):
                bad[name] = "%d UVs for %d face corners" % (len(vals), len(idx))
                continue
            vids, quv = fan_triangles(counts, idx, vals)
            pts = mesh.GetPointsAttr().Get() or []
            tpos = [tuple(float(pts[v][i]) for v in tri for i in range(3)) for tri in vids] if pts else None
            a = uv_area(quv)
            got = areas.setdefault(name, [])
            if any(abs(a - x) <= STAGE_AREA_SAME * max(a, x) for x in got):
                continue                      # this geometry was checked already (the same mesh on another prim)
            got.append(a)
            chk = texel_check(quv, islands(vids, quv), rows[name]["res_min"], tri_pos=tpos)
            if not chk["ok"]:
                bad[name] = "in the stage: overlap %d texels, folds %d, out of range %d at %d" % (
                    chk["overlap"], chk["folds"], chk["out_of_range"], rows[name]["res_min"])
                if log:
                    log("  stage check %s: %s" % (name, bad[name]))
    return {"checked": len(seen), "missing": sorted(n for n in rows if n not in seen), "bad": bad, "uv_sets": sets,
            "prims": {k: sorted(v) for k, v in prims.items()},
            "areas": {k: sorted(round(x, 7) for x in v) for k, v in areas.items() if k not in bad}}
