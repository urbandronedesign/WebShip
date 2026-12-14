"""WebShip for Blender: the vegetation irradiance volume's pure rules (Docs/PLAN_BLENDER_BAKE.md X2).  No bpy, no numpy:
the grid, the probe directions, the fit and the encoding, shared by veg_volume.py (which does the same arithmetic in bulk
with numpy inside Blender) and the tests (tests/test_veg_place.py, any Python 3.9+).

Frames.  Everything here is in the glTF frame the viewer reads (metres, Y up; (x, y, z)_gltf = (X, Z, -Y)_blender), so a
cascade is exactly the box the viewer samples; `to_blender` turns a point back for the bake.

The volume.  A cascade is a regular grid of probes: probe (i, j, k) sits at origin + (i, j, k) x cell, i along x, j along
y (up), k along z.  Two cascades by default: a fine one over the play zone (where the visitor stands: the plants seen up
close), a coarse one over every plant of the site.  Per probe the bake measures the irradiance E(n) of a diffuse surface
facing each of DIRECTIONS (14: the 6 axes and the 8 diagonals) with every light, minus the sun's direct part, and the
sun's visibility V (0..1, from a second bake of a surface facing the sun).  What the viewer gets per probe:

    E_amb(n) = rgb x (1 + d . n)          sky + bounced light (+ every light but the sun), mono L1: one colour, one
                                          luminance direction (the tiny props' fit, light_bake.fit_tiny)
    E_sun(n) = V x sun x max(0, n . s)    the sun, exact in direction, its shadow at the grid's resolution

Encoding (RGBA8, two slabs per cascade, stacked along the texture's depth): slab 0 = (sqrt(rgb / scale), V), slab 1 =
(d / 2 + 1 / 2, 1).  sqrt keeps 8-bit steps under 2 % of the level down to 15 % of the brightest probe (3.5 % at
5 %); the viewer filters the encoded values (trilinear) and squares after, a bias under 1 % between neighbours of
similar level.
"""
import math

LUMA = (0.2126, 0.7152, 0.0722)
DIR_MAX = 0.95                        # |d|: E_amb >= 5 % of its mean on the darkest side (an L1 can go negative past 1)
RIDGE = 1e-3                          # on the direction terms of the least-squares fit (relative, x the count)

PLACE_DEFAULTS = {
    "cell_m": 1.0,                    # the coarse cascade: every plant of the site
    "fine_cell_m": 0.5,               # the fine cascade: the play zone
    "pad_m": 1.0,                     # around the plants' boxes, each side
    "top_pad_m": 0.5,                 # over the tallest plant
    "fine_height_m": 6.0,             # the fine cascade's top over the plants' lowest point (crowns above it: coarse)
    "max_probes": 600000,             # both cascades; over it the cells grow x 1.25 until it holds
}


def directions():
    """The 14 probe directions (unit, glTF frame): 6 axes then 8 diagonals."""
    out = [(1.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)]
    s = 1.0 / math.sqrt(3.0)
    for x in (1, -1):
        for y in (1, -1):
            for z in (1, -1):
                out.append((x * s, y * s, z * s))
    return out


def to_blender(p):
    """glTF (x, y, z) -> Blender (X, Y, Z) = (x, -z, y)."""
    return (p[0], -p[2], p[1])


def to_gltf(p):
    """Blender (X, Y, Z) -> glTF (x, y, z) = (X, Z, -Y)."""
    return (p[0], p[2], -p[1])


def _dims(lo, hi, cell):
    return [max(1, int(math.ceil((hi[a] - lo[a]) / cell - 1e-9)) + 1) for a in range(3)]


def cascade(lo, hi, cell):
    """A grid covering the glTF box lo..hi: {'origin', 'cell' (3), 'dims' (nx, ny, nz)}; the last probe on each axis is
    at or past hi."""
    c = float(cell)
    return {"origin": [float(v) for v in lo], "cell": [c, c, c], "dims": _dims(lo, hi, c)}


def count(cs):
    return sum(c["dims"][0] * c["dims"][1] * c["dims"][2] for c in cs)


def plan_cascades(veg_lo, veg_hi, fine_box=None, opts=None):
    """The cascades for plants in the glTF box veg_lo..veg_hi.  fine_box: None or {minX, maxX, minZ, maxZ} (the play
    zone, glTF x / z).  -> (cascades: fine first when there is one, info)."""
    o = dict(PLACE_DEFAULTS)
    o.update({k: v for k, v in (opts or {}).items() if v is not None})
    pad, top = float(o["pad_m"]), float(o["top_pad_m"])
    lo = [veg_lo[0] - pad, veg_lo[1] - pad, veg_lo[2] - pad]
    hi = [veg_hi[0] + pad, veg_hi[1] + top, veg_hi[2] + pad]
    flo = fhi = None
    if fine_box:
        flo = [max(lo[0], fine_box["minX"]), lo[1], max(lo[2], fine_box["minZ"])]
        fhi = [min(hi[0], fine_box["maxX"]), min(hi[1], veg_lo[1] + float(o["fine_height_m"])), min(hi[2], fine_box["maxZ"])]
        if any(fhi[a] - flo[a] <= 0.0 for a in range(3)):
            flo = fhi = None
    cell, fcell, grown = float(o["cell_m"]), float(o["fine_cell_m"]), 0
    while True:
        cs = ([cascade(flo, fhi, fcell)] if flo else []) + [cascade(lo, hi, cell)]
        if count(cs) <= int(o["max_probes"]) or grown > 40:
            break
        cell *= 1.25
        fcell *= 1.25
        grown += 1
    info = {"probes": count(cs), "cell_m": round(cell, 4), "fine_cell_m": round(fcell, 4) if flo else None,
            "grown": grown, "fine": bool(flo)}
    return cs, info


def positions(c):
    """Every probe point of a cascade, in texture order: i fastest, then k, then j (the slab's slices are j)."""
    ox, oy, oz = c["origin"]
    cx, cy, cz = c["cell"]
    nx, ny, nz = c["dims"]
    return [(ox + i * cx, oy + j * cy, oz + k * cz) for j in range(ny) for k in range(nz) for i in range(nx)]


def layout(cs):
    """Texture size and each cascade's first slice: two slabs (2 x ny slices) per cascade along the depth.
    -> (width, height, depth, [slice offsets])."""
    w = max(c["dims"][0] for c in cs)
    h = max(c["dims"][2] for c in cs)
    offs, d = [], 0
    for c in cs:
        offs.append(d)
        d += 2 * c["dims"][1]
    return w, h, d, offs


def _solve4(M, b):
    """4 x 4 linear solve (Gauss-Jordan with partial pivoting)."""
    A = [list(M[r]) + [b[r]] for r in range(4)]
    for col in range(4):
        piv = max(range(col, 4), key=lambda r: abs(A[r][col]))
        A[col], A[piv] = A[piv], A[col]
        p = A[col][col]
        if abs(p) < 1e-15:
            raise ValueError("singular")
        A[col] = [v / p for v in A[col]]
        for r in range(4):
            if r != col and A[r][col]:
                f = A[r][col]
                A[r] = [a - f * c for a, c in zip(A[r], A[col])]
    return [A[r][4] for r in range(4)]


def fit_matrix(dirs, ridge=RIDGE):
    """P (4 x K): x = P . L fits L(n) = a + b . n over the K directions by least squares, ridge on b (x K)."""
    K = len(dirs)
    rows = [[1.0, d[0], d[1], d[2]] for d in dirs]
    AtA = [[sum(r[i] * r[j] for r in rows) for j in range(4)] for i in range(4)]
    for i in (1, 2, 3):
        AtA[i][i] += ridge * K
    P = [[0.0] * K for _ in range(4)]
    for k in range(K):
        col = _solve4(AtA, rows[k])         # (AtA)^-1 . row_k: the k-th column of (AtA)^-1 At
        for i in range(4):
            P[i][k] = col[i]
    return P


def sun_part(dirs, to_sun, sun_rgb, v):
    """The sun's direct share of each direction's bake, V x sun x max(0, n . s): (K, 3)."""
    out = []
    for d in dirs:
        c = max(0.0, d[0] * to_sun[0] + d[1] * to_sun[1] + d[2] * to_sun[2]) * v
        out.append([sun_rgb[0] * c, sun_rgb[1] * c, sun_rgb[2] * c])
    return out


def fit_probe(E, dirs, P=None, to_sun=None, sun_rgb=None, v=0.0):
    """One probe: E (K, 3) the bakes along dirs (every light), the sun's direct part taken out first when to_sun is
    given.  -> (rgb, d): the ambient's colour at its mean and its luminance direction, |d| <= DIR_MAX."""
    P = P or fit_matrix(dirs)
    if to_sun is not None:
        S = sun_part(dirs, to_sun, sun_rgb, v)
        E = [[max(0.0, e[c] - s[c]) for c in range(3)] for e, s in zip(E, S)]
    L = [e[0] * LUMA[0] + e[1] * LUMA[1] + e[2] * LUMA[2] for e in E]
    x = [sum(P[i][k] * L[k] for k in range(len(L))) for i in range(4)]
    a, b = x[0], x[1:]
    Lsum = sum(L)
    if a <= 1e-9:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    d = [bb / a for bb in b]
    n = math.sqrt(sum(v * v for v in d))
    if n > DIR_MAX:
        d = [v * DIR_MAX / n for v in d]
    chroma = [sum(e[c] for e in E) / Lsum for c in range(3)] if Lsum > 1e-12 else [1.0, 1.0, 1.0]
    return [chroma[c] * a for c in range(3)], d


def encode_probe(rgb, d, v, scale):
    """-> (slab 0 RGBA8, slab 1 RGBA8) of one probe."""
    q = lambda x: max(0, min(255, int(round(x * 255.0))))
    s0 = [q(math.sqrt(max(0.0, c) / scale)) for c in rgb] + [q(v)]
    s1 = [q(0.5 + 0.5 * c) for c in d] + [255]
    return s0, s1


def decode_probe(s0, s1, scale):
    """The viewer's decode (vegetation.js): -> (rgb, d, v)."""
    rgb = [(c / 255.0) ** 2 * scale for c in s0[:3]]
    d = [c / 255.0 * 2.0 - 1.0 for c in s1[:3]]
    return rgb, d, s0[3] / 255.0


def eval_probe(rgb, d, v, n, to_sun, sun_rgb):
    """E(n) as the viewer evaluates it (both terms)."""
    amb = max(0.0, 1.0 + d[0] * n[0] + d[1] * n[1] + d[2] * n[2])
    sd = max(0.0, n[0] * to_sun[0] + n[1] * to_sun[1] + n[2] * to_sun[2]) * v
    return [rgb[c] * amb + sun_rgb[c] * sd for c in range(3)]


def fill_invalid(valid, dims, values):
    """Probes inside geometry (valid False) take the mean of their valid 6-neighbours, ring after ring, so the
    trilinear lookup next to a wall or the ground reads the outside.  values: list of per-probe lists (texture order),
    changed in place; returns how many were filled (the rest stay as they are: no valid probe at all)."""
    nx, ny, nz = dims
    idx = lambda i, j, k: (j * nz + k) * nx + i
    ok = list(valid)
    filled = 0
    todo = [p for p in range(len(ok)) if not ok[p]]
    while todo:
        newly = []
        for p in todo:
            i, k, j = p % nx, (p // nx) % nz, p // (nx * nz)
            nb = []
            for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                a, b, c = i + di, j + dj, k + dk
                if 0 <= a < nx and 0 <= b < ny and 0 <= c < nz and ok[idx(a, b, c)]:
                    nb.append(idx(a, b, c))
            if nb:
                values[p] = [sum(values[q][t] for q in nb) / len(nb) for t in range(len(values[p]))]
                newly.append(p)
        if not newly:
            break
        for p in newly:
            ok[p] = True
        filled += len(newly)
        todo = [p for p in todo if not ok[p]]
    return filled


def material_stem(name):
    """The key a material is known by on both sides: Blender's name with every character outside [A-Za-z0-9_] as `_`
    (the export's prim naming); the viewer reads it back from Unreal's instance name MI_<stem>[__<mesh>]_<n>[_TwoSided]."""
    out = "".join(ch if (ch.isalnum() and ch.isascii()) or ch == "_" else "_" for ch in (name or ""))
    return out


def stem_of_gltf_material(name):
    """The viewer's rule (vegetation.js materialStem), here for the tests: MI_ prefix, the _<n>[_TwoSided] suffix and
    a mesh-mode atlas' __<mesh> part dropped."""
    import re
    s = re.sub(r"^MI_", "", name or "")
    s = re.sub(r"_\d+(_TwoSided)?$", "", s)
    return s.split("__")[0]


def stem_match(name, stems):
    """The stem (one of stems) a glTF material name belongs to (vegetation.js stemRow): its stem, else its stem without the
    material bake's variant suffix (_i<pass index>, _v<variant>), else None."""
    import re
    s = stem_of_gltf_material(name)
    if s in stems:
        return s
    b = re.sub(r"(_i\d+)?(_v\d+)?$", "", s)
    return b if b in stems else None
