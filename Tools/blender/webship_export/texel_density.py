"""WebShip for Blender: importance-driven lightmap texel density (Docs/PLAN_BLENDER_BAKE.md, "L3 texel density").

The owner: "the texel density should be more intelligent".  Until L3 a placement's tile followed only its size and class
(lightmap_uv.band_res); the Pavilion garden's ground got 1.3 texels / m everywhere, because the garden around the visitor
is 1 % of its 800 m plane and the flat ring out to the horizon took 79 % of its UV square.  L3 spends the SAME atlas
budget where the visitor sees it and where the light changes:

  1. views: the scene's cameras (the reference / start cameras: the tour's stops are the .blend's cameras), each with
     its frustum (weight w_frustum inside, w_camera_omni around it: a visitor turns), and a walk grid at eye height over
     the cameras' footprint padded by walk_pad_m (weight w_walk, every direction), plus the job's extra `views`.
  2. demand D (screen pixels per metre of surface) at a point: max over the views of w sqrt(cos) / (distance theta_px),
     theta_px = the angle one screen pixel spans.  A texel of t metres then spans t D pixels.
  3. candidates: per placement up to `candidates` points on its triangles, drawn by area x (D^2 + eps) on big
     placements (the near part of a ground plane gets its points) and by area on small ones, each with its importance
     weight a (m^2 it stands for), its normal, its triangle's metres per UV unit tau, and its UV chart.
  4. light complexity C (stops per metre): a cheap point pre-bake (Cycles DIFFUSE into a colour attribute of tiny
     invisible triangles, as the vegetation volume does) at clusters of 4 points per sampled candidate: the point, the
     point again (two estimates: the bake's noise), and two neighbouring candidates of the same placement and
     orientation, at least delta / 2 away in two directions (delta = 8 screen pixels at the point, 5 cm - 1 m; an
     offset in the tangent plane left small and curved surfaces and landed inside geometry).  C^2 from the two
     differences with the noise taken out (unbiased: E[dl^2] = h^2 |grad|^2 / 2 + 2 sigma^2), averaged over the 3
     nearest clusters before the root; points reading 0 (inside geometry) dropped; luminance floored at 2 % of the
     scene's median (dark corners' noise is not detail).  Summed over an area this is the total variation: edge length
     x contrast, whatever the pre-bake's resolution.
  5. predicted error of a placement at res r: sum over candidates of a (C + c0) D g(tau D / (r - 2)), g(x) =
     x^2 / (1 + x): x = screen pixels a texel spans; a texel under a pixel costs ~x^2 (nothing visible), a texel of many
     pixels blurs an edge over x pixels (the error grows like x).  Units: edge-pixels x stops.
  6. repack (non-uniform UV scaling by chart): a placement that is the only one of its object, with 2..repack_max_charts
     UV charts, may scale its charts apart: density per chart ~ (K_c / A_c)^(1/3) (the optimum of sum K_c t_c under
     sum A_c / t_c^2 fixed, K_c = sum a (C + c0) D^2 over the chart), clamped to min_scale of the densest, shelf-packed
     into the UV square (scale + offset per chart, no rotation: the web export applies the same map to the glTF's
     lightmap UVs, cycles_lightmaps.mjs).  Kept when the predicted error at the band resolution drops by repack_gain.
     The Pavilion's ground: its garden chart goes from 1 % of the square to most of it.
  7. allocation: every placement between its floor (its mesh's res_min: C1 planned the 2-texel margins there; never
     more than max_drop halvings under the band rule, never above it) and its ceiling (max_raise doublings over the band
     rule, the atlas side); the budget is the band rule's ATLASES (same count and size: their free corner is spent too)
     or, with budget "allocated", its allocated texels.  Two allocations: the greedy from the floors (double the
     placement whose error falls most per texel added, 3 r^2) and the Lagrangian (each placement minimises error + lam
     r^2, lam bisected to the budget, then the greedy fills the rest: it affords one big doubling a crowd of small ones
     would eat).  Each must pack into the band rule's atlases (else its budget shrinks and it runs again); the lowest
     predicted error wins, the band rule itself included, so the result is never predicted worse.

Pure parts (options, g, error tables, the greedy, the shelf packer, chart scales, the repack transform, the report) need
neither Blender nor numpy (Tools/blender/tests/test_light_bake.py).  numpy parts (sampling, demand, complexity) run in
Blender's Python; the bpy parts are scene_views, mesh_tris and prebake.
"""
import heapq
import math

MODES = ("bands", "importance")
BUDGETS = ("auto", "atlas", "allocated")

# ---- the automatic budget (Docs/PLAN_BLENDER_BAKE.md "Vol3 with the owner's render settings", 2b) -------------------
# Per display tier: what a texel can show there (px_per_deg: the display's angular resolution as WebShip renders it;
# Quest 3 ~25 px/deg per eye, rendered at a framebuffer scale + foveation: ~20), how much error is "good enough"
# (flat_texels_per_m: the density at which a flat-lit wall seen from 2 m stops paying, which sets the price lambda_min
# per byte: scene-size free, since every surface's curve is local), and the hard caps (resident GPU MB of the
# lightmaps: both HQ coefficient halves at 8 bpp (UASTC / ASTC) + mips, the sun mask when there is one; the largest
# texture; the atlas count; the download). A small room stops at its knee long before the caps; a big apartment or a
# site spends more, up to them.
TIER_DEFAULTS = {
    "desktop": {"px_per_deg": 24.0, "flat_texels_per_m": 24.0, "resident_mb": 256.0, "max_tex": 4096,
                "max_atlases": 8, "download_mb": 120.0},
    "quest": {"px_per_deg": 20.0, "flat_texels_per_m": 16.0, "resident_mb": 64.0, "max_tex": 2048,
              "max_atlases": 4, "download_mb": 40.0},
}
BYTES_RESIDENT = 2.0 * 4.0 / 3.0  # per lightmap texel: two 8 bpp halves (colour + direction coefficient) x mips
BYTES_SUN = 4.0 * 4.0 / 3.0       # per lightmap texel with a sun mask (2 x 2 mask texels, 8 bit, mips)
BYTES_DOWNLOAD = 1.0              # per lightmap texel in the KTX2 (UASTC + zstd, measured ~0.9-1.1 on the Classroom)
PACK_FILL = 0.85                  # power-of-two tiles fill an atlas to about this before another one is needed
PAD = 1                           # light_bake.PAD: the UVs 0..1 span res - 2 PAD texels

DEFAULTS = {
    "theta_px": 0.0012,           # radians one screen pixel spans (1280 x 720 at ~50 deg vertical; Quest 3: ~0.00095)
    "near_m": 0.3,                # distances under this count as this (a camera inside a prop)
    "w_frustum": 1.0,             # a camera's weight on what it frames
    "w_camera_omni": 0.35,        # ... and around it (a visitor standing there turns)
    "w_walk": 0.5,                # the walk grid's points (every direction)
    "walk_pad_m": 4.0,            # the walk grid: the cameras' footprint padded by this
    "walk_step_m": 2.0,           # ... at least this apart
    "walk_max": 64,               # ... at most this many points (the step grows)
    "eye_m": None,                # the grid's height (Blender z); None = the cameras' median height
    "c0": 0.1,                    # stops / m added to C everywhere: light detail no pre-bake sees (contact, AO)
    "candidates": 1024,           # candidate points per placement
    "importance_size_m": 8.0,     # placements at least this big draw their candidates by area x D^2
    "clusters_total": 30000,      # pre-baked clusters (4 points each) over the whole scene
    "clusters_min": 6,            # per placement, at least
    "clusters_max": 192,          # ... at most
    "samples": 1024,              # the pre-bake's Cycles samples (Classroom, per point: 128 spp 0.14 stop of noise,
                                  # 384 spp 0.095)
    "c_smooth": 3,                # a candidate's C: the mean over this many nearest clusters (c2, before the root)
    "delta_px": 8.0,              # the clusters' spacing in screen pixels at their demand ...
    "delta_m": [0.05, 1.0],       # ... clamped to this (metres): under ~5 cm the bake's noise over the spacing
                                  # dominates (measured on the Classroom: 1-2 cm read 20-30 stops / m on plain boards)
    "floor_rel": 0.02,            # log2(L + floor_rel x the scene's median L)
    "max_drop": 2,                # a placement is never under its band resolution / 2^max_drop
    "margin_drop": 0,             # ... nor under its layout's res_min / 2^margin_drop (C1's 2-texel margins: one
                                  # halving leaves 1; measured on the Classroom: the chairs' thin chrome tubes went
                                  # 128 -> 64 and their region read 0.04 stop darker, so 0 by default)
    "min_res": 16,                # ... nor under this
    "max_raise": 3,               # ... nor over its band resolution x 2^max_raise
    "repack": True,
    "repack_min_m": 4.0,          # only placements at least this big (a ground, a wall: not a book's covers)
    "repack_max_charts": 64,
    "repack_min_scale": 0.03125,  # a chart is never scaled under this x the densest chart's density (the Pavilion's
                                  # horizon ring at 1/16 left the garden chart width-limited at 6.5 x; 1/32: ~8 x)
    "repack_gain": 0.25,          # a repack is kept when it cuts the predicted error by this share
    "repack_min_texels": 4.0,     # every chart's longest side keeps at least this many texels at the floor res
    "budget": "auto",             # auto (plan_auto): the scene's own budget per tier, the knee of its error curve under
                                  # the tier caps; atlas: the band rule's atlases' texels (the same atlases, their free
                                  # corner used); allocated: the band rule's allocated texels
    "seed": 1,
    "tiers": None,                # budget auto: TIER_DEFAULTS overrides per tier ({"quest": {"resident_mb": 48}})
}


def opts_from(data=None):
    """(options, problems): DEFAULTS overridden by the job's `density_opts`."""
    o = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    probs = []
    if data is None:
        return o, probs
    if not isinstance(data, dict):
        return o, ["density_opts must be an object"]
    unknown = sorted(k for k in data if k not in DEFAULTS)
    if unknown:
        probs.append("density_opts: unknown keys %s" % ", ".join(unknown))
    for k, v in data.items():
        if k not in DEFAULTS:
            continue
        d = DEFAULTS[k]
        try:
            if k == "eye_m":
                o[k] = None if v is None else float(v)
            elif k == "budget":
                if v not in BUDGETS:
                    raise ValueError("one of %s" % ", ".join(BUDGETS))
                o[k] = v
            elif k == "tiers":
                o[k] = tiers_from(v)
            elif k == "repack":
                o[k] = bool(v)
            elif k == "delta_m":
                lo, hi = float(v[0]), float(v[1])
                if not 0 < lo <= hi:
                    raise ValueError("0 < lo <= hi")
                o[k] = [lo, hi]
            elif isinstance(d, bool):
                o[k] = bool(v)
            elif isinstance(d, int):
                o[k] = int(v)
                if o[k] < 0:
                    raise ValueError(">= 0")
            else:
                o[k] = float(v)
                if o[k] < 0:
                    raise ValueError(">= 0")
        except (TypeError, ValueError, IndexError) as e:
            probs.append("density_opts %s %r: %s" % (k, v, e))
    return o, probs


# =============================================================================================== pure: the error model

def g(x):
    """Error of a texel spanning x screen pixels: ~x^2 under a pixel (nothing visible), ~x over many (an edge blurred
    over x pixels)."""
    return x * x / (1.0 + x)


def levels(lo, hi):
    """The powers of two from lo to hi (tile sides)."""
    out, r = [], 4
    while r <= hi:
        if r >= lo:
            out.append(r)
        r *= 2
    return out


def error_at(samples, r, tau_scale=None):
    """Predicted error of a placement at tile side r.  samples: [(w, x1, chart)] with w = a (C + c0) D and x1 = tau D
    (screen pixels one UV unit spans); tau_scale: {chart: factor} (a repack: the chart's UVs x factor)."""
    span = max(r - 2 * PAD, 1)
    e = 0.0
    for w, x1, c in samples:
        f = tau_scale.get(c, 1.0) if tau_scale else 1.0
        e += w * g(x1 / (f * span))
    return e


def error_table(samples, rs, tau_scale=None):
    return {r: error_at(samples, r, tau_scale) for r in rs}


def allocate(tables, floors, ceils, budget):
    """The greedy: every placement at its floor, then double the placement whose error falls most per texel added
    (3 r^2), as long as the total stays within budget; a doubling that does not fit is skipped (a smaller one may).
    tables[i] = {res: error}.  Returns (res list, texels used, doublings)."""
    res = [int(f) for f in floors]
    used = sum(r * r for r in res)
    heap = []

    def push(i):
        r = res[i]
        if 2 * r > ceils[i] or 2 * r not in tables[i] or r not in tables[i]:
            return
        gain = tables[i][r] - tables[i][2 * r]
        if gain > 0:
            heapq.heappush(heap, (-gain / (3.0 * r * r), i, r))
    for i in range(len(res)):
        push(i)
    n = 0
    while heap:
        _, i, r = heapq.heappop(heap)
        if res[i] != r:
            continue
        cost = 3 * r * r
        if used + cost > budget:
            continue
        res[i] = 2 * r
        used += cost
        n += 1
        push(i)
    return res, used, n


def allocate_lagrange(tables, floors, ceils, budget, iters=60):
    """The Lagrangian allocation: for a price lam per texel every placement takes the r of [floor, ceiling] minimising
    error(r) + lam r^2 on its own; lam is the smallest (bisection in log) whose total fits the budget; the greedy then
    fills what is left.  Unlike the greedy alone it can afford one big doubling (a ground plane's 1024 -> 2048) that a
    crowd of cheap ones would have eaten.  Returns (res list, texels used, doublings of the fill)."""
    opts = [[r for r in sorted(t) if f <= r <= c] or [f] for t, f, c in zip(tables, floors, ceils)]

    def pick(lam):
        out = [min(rs, key=lambda r: (t.get(r, 0.0) + lam * r * r, r)) for t, rs in zip(tables, opts)]
        return out, sum(r * r for r in out)
    res, used = pick(0.0)
    if used > budget:
        lo, hi = -40.0, 10.0
        res, used = pick(2.0 ** hi)
        if used <= budget:
            for _ in range(iters):
                mid = (lo + hi) / 2.0
                r2, u2 = pick(2.0 ** mid)
                if u2 <= budget:
                    hi, res, used = mid, r2, u2
                else:
                    lo = mid
        else:
            res = [int(f) for f in floors]
    return allocate(tables, [max(r, f) for r, f in zip(res, floors)], ceils, budget)


def bounds(band_res, res_min, opts, atlas_max):
    """(floor, ceiling) of one placement's tile around its band rule's resolution band_res (after the budget scale):
    the floor never over band_res, never under band_res / 2^max_drop, never under the layout's res_min / 2^margin_drop
    (C1 planned 2-texel margins at res_min: one halving leaves 1), never under min_res; the ceiling band_res x
    2^max_raise, at most the atlas."""
    b = int(band_res)
    fl = max(b >> int(opts["max_drop"]), min(int(res_min), b) >> int(opts["margin_drop"]), int(opts["min_res"]), 4)
    ce = min(int(atlas_max), b << int(opts["max_raise"]))
    return min(fl, b), max(ce, b)


def fits(shapes, base_shapes):
    """The packed atlases fit the band rule's: no more atlases, no more atlas texels."""
    return len(shapes) <= len(base_shapes) and \
        sum(w * h for w, h in shapes) <= sum(w * h for w, h in base_shapes)


def tiers_from(data=None):
    """TIER_DEFAULTS overridden per tier by `data` ({tier: {key: value}}: the profile / intake.json's lighting.cycles
    density_opts.tiers).  Raises ValueError on an unknown tier or key."""
    out = {t: dict(v) for t, v in TIER_DEFAULTS.items()}
    for t, kv in (data or {}).items():
        if t not in out or not isinstance(kv, dict):
            raise ValueError("tiers: %r is not one of %s" % (t, ", ".join(out)))
        for k, v in kv.items():
            if k not in out[t]:
                raise ValueError("tiers.%s: unknown key %s" % (t, k))
            out[t][k] = type(out[t][k])(v)
            if out[t][k] <= 0:
                raise ValueError("tiers.%s.%s must be > 0" % (t, k))
    return out


def theta_of(tier):
    """Radians one display pixel spans at this tier."""
    return math.radians(1.0 / float(tier["px_per_deg"]))


def bytes_per_texel(sun=False):
    return BYTES_RESIDENT + (BYTES_SUN if sun else 0.0)


def lambda_min(tier, sun=False):
    """The tier's price of a byte, in predicted error: a doubling whose gain per byte added is under it is not worth
    making.  Set by the tier's "good enough" density: a flat-lit wall (C = c0 = 0.1 stop / m) seen face-on from 2 m
    stops paying at flat_texels_per_m (the step from t to 2 t gains (E(t) - E(2t)) per m2 for 3 t^2 more texels)."""
    D = 1.0 / (2.0 * theta_of(tier))
    t = float(tier["flat_texels_per_m"])
    e = lambda tt: 0.1 * D * g(D / tt)  # noqa: E731
    return (e(t) - e(2.0 * t)) / (3.0 * t * t * bytes_per_texel(sun))


def useful_ceiling(x1, w, cover=0.9, lo=4, hi=4096):
    """The largest tile side worth having at a tier: the smallest power of two whose texels are at most one display
    pixel for `cover` of the placement's weighted demand (x1 = display pixels one UV unit spans, per candidate, w its
    weight). Past it a texel is finer than any pixel that shows it."""
    pairs = sorted(zip(x1, w))
    tot = sum(max(v, 0.0) for _, v in pairs)
    if tot <= 0:
        return lo
    acc, need = 0.0, pairs[-1][0]
    for x, v in pairs:
        acc += max(v, 0.0)
        if acc >= cover * tot:
            need = x
            break
    r = lo
    while r < hi and (r - 2 * PAD) < need:
        r *= 2
    return r


def allocate_auto(tables, floors, ceils, bpt, lam, cap_bytes, cap_texels):
    """The knee: every placement at its floor, then the doubling with the largest predicted error cut per BYTE added,
    until the best one is worth under `lam` (the tier's lambda_min: "knee") or the next doubling would pass a cap
    (resident bytes / texels the atlases can hold: "cap ..."), whichever first. -> (res, info)."""
    res = [int(f) for f in floors]
    tex = sum(r * r for r in res)
    heap = []

    def push(i):
        r = res[i]
        if 2 * r > ceils[i] or 2 * r not in tables[i] or r not in tables[i]:
            return
        gain = tables[i][r] - tables[i][2 * r]
        if gain > 0:
            heapq.heappush(heap, (-gain / (3.0 * r * r * bpt), i, r))
    for i in range(len(res)):
        push(i)
    stop, n, last, capped = "ceilings (every placement at its useful ceiling)", 0, None, None
    while heap:
        neg, i, r = heapq.heappop(heap)
        if res[i] != r:
            continue
        if -neg < lam:
            stop = "knee"
            break
        add = 3 * r * r
        if (tex + add) * bpt > cap_bytes:
            capped = capped or "cap: resident MB"     # a doubling worth more than the price did not fit
            continue
        if tex + add > cap_texels:
            capped = capped or "cap: atlas count x size"
            continue
        res[i] = 2 * r
        tex += add
        n += 1
        last = -neg
        push(i)
    stop = capped or stop
    return res, {"stop": stop, "doublings": n, "texels": tex, "resident_mb": round(tex * bpt / 2 ** 20, 2),
                 "last_gain_per_byte": last, "lambda_min": lam}


def derive_tier(tables, res_from, floors, ceils, bpt, lam, cap_bytes, cap_texels):
    """A lower tier from a higher one's allocation (the bake is made once, at the higher): every placement clamped to
    this tier's ceiling, then the halving that costs least predicted error per byte saved, while over a cap, and then
    while it costs under this tier's lambda_min. Charts are lowered where it matters least, not halved everywhere.
    -> (res, info)."""
    res = [max(min(int(r), int(c)), int(f)) for r, c, f in zip(res_from, ceils, floors)]
    tex = sum(r * r for r in res)

    def cost(i):
        r = res[i]
        if r // 2 < floors[i] or r not in tables[i] or r // 2 not in tables[i]:
            return None
        return (tables[i][r // 2] - tables[i][r]) / (0.75 * r * r * bpt)
    heap = [(c, i, res[i]) for i in range(len(res)) for c in [cost(i)] if c is not None]
    heapq.heapify(heap)
    stop, n = "nothing to lower", 0
    while heap:
        c, i, r = heapq.heappop(heap)
        if res[i] != r:
            continue
        over = tex * bpt > cap_bytes or tex > cap_texels
        if not over and c >= lam:
            stop = "knee"
            break
        res[i] = r // 2
        tex -= 3 * (r // 2) ** 2
        n += 1
        c2 = cost(i)
        if c2 is not None:
            heapq.heappush(heap, (c2, i, res[i]))
    if tex * bpt > cap_bytes or tex > cap_texels:
        stop = "floors (still over a cap)"
    elif stop == "knee" and n == 0:
        stop = "the higher tier's allocation already fits"
    return res, {"stop": stop, "halvings": n, "texels": tex, "resident_mb": round(tex * bpt / 2 ** 20, 2),
                 "lambda_min": lam}


def tier_report(name, tier, res, shapes, bpt, info, err):
    tex = sum(int(r) ** 2 for r in res)
    atex = sum(w * h for w, h in shapes)
    return {"tier": name, "stop": info["stop"], "texels": tex, "atlases": [list(x) for x in shapes],
            "atlas_texels": atex, "waste": round(1.0 - tex / atex, 3) if atex else None,
            "resident_mb": round(atex * bpt / 2 ** 20, 2), "download_mb": round(atex * BYTES_DOWNLOAD / 2 ** 20, 2),
            "lambda_min": info["lambda_min"], "predicted_error": err,
            "caps": {k: tier[k] for k in ("resident_mb", "max_tex", "max_atlases", "download_mb")}}


# =============================================================================================== pure: the repack

def shelf_fits(rects, k, margin):
    """Rectangles (w, h) x k on shelves (tallest first) in the unit square, margin apart and margin / 2 from the edges:
    the lower-left corners (in input order), or None when they do not fit."""
    order = sorted(range(len(rects)), key=lambda i: (-rects[i][1], -rects[i][0], i))
    x = y = m2 = margin / 2.0
    shelf_h = 0.0
    out = [None] * len(rects)
    for i in order:
        w, h = rects[i][0] * k, rects[i][1] * k
        if w + 2 * m2 > 1.0 + 1e-12 or h + 2 * m2 > 1.0 + 1e-12:
            return None
        if x + w > 1.0 - m2 + 1e-12:
            y += shelf_h + margin
            x, shelf_h = m2, 0.0
        if y + h > 1.0 - m2 + 1e-12:
            return None
        out[i] = (x, y)
        x += w + margin
        shelf_h = max(shelf_h, h)
    return out


def shelf_pack(rects, margin, iters=40):
    """The largest k (and the corners) for which shelf_fits holds: binary search."""
    if not rects:
        return 0.0, []
    hi = 1.0 / max(max(w, h) for w, h in rects)
    lo = 0.0
    best = None
    for _ in range(iters):
        mid = (lo + hi) / 2.0
        r = shelf_fits(rects, mid, margin)
        if r is None:
            hi = mid
        else:
            lo, best = mid, r
    if best is None:
        return 0.0, []
    return lo, best


def chart_scales(K, A, Auv, min_scale):
    """Per chart, its UVs' relative scale factor: the optimal linear density (K_c / A_c)^(1/3) over the layout's own
    sqrt(Auv_c / A_c), the densest = 1, none under min_scale.  A chart with no candidate (K 0, small) takes the median
    density of the others."""
    rho = [((k / a) ** (1.0 / 3.0)) if (k > 0 and a > 0) else None for k, a in zip(K, A)]
    have = sorted(r for r in rho if r is not None)
    med = have[(len(have) - 1) // 2] if have else 1.0       # the lower median: a chart nobody sampled is not raised
    rho = [r if r is not None else med for r in rho]
    rho0 = [math.sqrt(u / a) if (a > 0 and u > 0) else 0.0 for u, a in zip(Auv, A)]
    s = [r / r0 if r0 > 0 else 1.0 for r, r0 in zip(rho, rho0)]
    top = max(s) if s else 1.0
    return [max(x / top, min_scale) for x in s]


def repack_charts(boxes, scales, margin):
    """Charts (Blender UV boxes [u0, v0, u1, v1], v up) scaled by `scales` and shelf-packed: per chart [s, ou, ov] for
    uv' = s uv + o (Blender convention), and the global k (None when nothing fits)."""
    rects = [((b[2] - b[0]) * s, (b[3] - b[1]) * s) for b, s in zip(boxes, scales)]
    k, corners = shelf_pack(rects, margin)
    if not corners:
        return None, 0.0
    out = []
    for b, s, (x, y) in zip(boxes, scales, corners):
        f = k * s
        out.append([f, x - f * b[0], y - f * b[1]])
    return out, k


def repack_gltf(boxes, xf):
    """The repack in the glTF convention (v down: v_g = 1 - v_b): per chart {"box": [u0, v0, u1, v1] glTF, "s", "o":
    [ou, ov]} with uv_g' = s uv_g + o (what cycles_lightmaps.mjs applies to the node's lightmap UVs)."""
    out = []
    for b, (s, ou, ov) in zip(boxes, xf):
        out.append({"box": [round(b[0], 6), round(1.0 - b[3], 6), round(b[2], 6), round(1.0 - b[1], 6)],
                    "s": round(s, 7), "o": [round(ou, 7), round(1.0 - s - ov, 7)]})
    return out


def apply_xf(u, v, xf):
    return xf[0] * u + xf[1], xf[0] * v + xf[2]


# =============================================================================================== numpy: sampling

def _np():
    import numpy
    return numpy


def tangent_frame(N):
    """(T, B) per normal (as light_bake.tangent_frame: ref Z unless |n.z| >= 0.9, then X)."""
    np = _np()
    ref = np.where(np.abs(N[:, 2:3]) < 0.9, np.array([[0.0, 0.0, 1.0]]), np.array([[1.0, 0.0, 0.0]]))
    T = np.cross(ref, N)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-12)
    return T, np.cross(N, T)


def demand(P, N, views, opts):
    """D per point (screen pixels per metre): the best view's w sqrt(max(cos, 0)) / (max(dist, near) theta_px)."""
    np = _np()
    D = np.zeros(len(P))
    th, near = float(opts["theta_px"]), float(opts["near_m"])
    for v in views:
        d = np.asarray(v["pos"]) - P
        dist = np.linalg.norm(d, axis=1)
        cos = (N * d).sum(axis=1) / np.maximum(dist, 1e-9)
        w = np.full(len(P), float(v["w_out"]))
        if v.get("fwd") is not None:
            q = -d
            z = q @ np.asarray(v["fwd"])
            x = q @ np.asarray(v["right"])
            y = q @ np.asarray(v["up"])
            inside = (z > 0) & (np.abs(x) <= z * v["tan_h"]) & (np.abs(y) <= z * v["tan_v"])
            w = np.where(inside, float(v["w_in"]), w)
        Dv = w * np.sqrt(np.clip(cos, 0.0, 1.0)) / (np.maximum(dist, near) * th)
        D = np.maximum(D, Dv)
    return D


def triangle_facts(Pw, UV):
    """Per triangle (world positions (n, 3, 3) in metres, lightmap UVs (n, 3, 2)): area m^2, UV area, unit normal (by
    the winding), tau = metres per UV unit."""
    np = _np()
    c = np.cross(Pw[:, 1] - Pw[:, 0], Pw[:, 2] - Pw[:, 0])
    a3 = 0.5 * np.linalg.norm(c, axis=1)
    N = c / np.maximum(2.0 * a3, 1e-20)[:, None]
    e1, e2 = UV[:, 1] - UV[:, 0], UV[:, 2] - UV[:, 0]
    auv = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    tau = np.where(auv > 1e-14, np.sqrt(a3 / np.maximum(auv, 1e-14)), 0.0)
    return a3, auv, N, tau


def sample_candidates(Pw, UV, N, a3, tau, views, opts, n, rng, importance):
    """Candidate points of one placement: (P, N, uv, tri, a) with a = the m^2 each stands for (an unbiased estimate of
    the area: area x D^2-weighted draws are weighted back)."""
    np = _np()
    ok = (a3 > 0) & (tau > 0)
    if not ok.any():
        return None
    wt = a3 * ok
    if importance:
        C = Pw.mean(axis=1)
        Dt = demand(C, N, views, opts)
        m = float((wt * Dt * Dt).sum() / max(wt.sum(), 1e-20))
        wt = wt * (Dt * Dt + 0.05 * m + 1e-12)
    p = wt / wt.sum()
    t = rng.choice(len(p), size=int(n), p=p)
    r1, r2 = rng.random(len(t)), rng.random(len(t))
    s = np.sqrt(r1)
    b0, b1, b2 = 1.0 - s, s * (1.0 - r2), s * r2
    P = Pw[t, 0] * b0[:, None] + Pw[t, 1] * b1[:, None] + Pw[t, 2] * b2[:, None]
    uv = UV[t, 0] * b0[:, None] + UV[t, 1] * b1[:, None] + UV[t, 2] * b2[:, None]
    a = a3[t] / (len(t) * p[t])
    return P, N[t], uv, t, a


def tri_charts(UV, key=1e-5):
    """UV charts of a triangle list (n, 3, 2): triangles sharing a corner of equal UV (to `key`) are one chart
    (union-find).  -> (labels (n,), count)."""
    np = _np()
    n = len(UV)
    q = np.round(UV.reshape(-1, 2) / key).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.reshape(n, 3)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    first = {}
    for t in range(n):
        for k in inv[t]:
            k = int(k)
            if k in first:
                a, b = find(t), find(first[k])
                if a != b:
                    parent[a] = b
            else:
                first[k] = t
    roots = np.array([find(t) for t in range(n)])
    _, lab = np.unique(roots, return_inverse=True)
    return lab.astype(np.int64), int(lab.max()) + 1 if n else 0


def chart_boxes(UV, lab, n):
    np = _np()
    lo = np.full((n, 2), np.inf)
    hi = np.full((n, 2), -np.inf)
    flat = UV.reshape(-1, 2)
    l3 = np.repeat(lab, 3)
    np.minimum.at(lo, l3, flat)
    np.maximum.at(hi, l3, flat)
    return np.concatenate([lo, hi], axis=1)


def cluster_neighbours(P, N, D, centres, opts):
    """Each cluster centre's two neighbours among the placement's OWN candidates (on the surface by construction: an
    offset in the tangent plane leaves a curved or small surface and lands inside geometry, measured: 26 % of the
    Classroom walls' offset points read 0): the same orientation (normals within ~18 deg), at least half the cluster's
    spacing delta away (delta = delta_px screen pixels at the centre's demand, clamped to delta_m), the nearest such,
    the second one in a direction at least 45 deg from the first.  -> (nb (k, 2) candidate indices, -1 none; h (k, 2)
    distances)."""
    np = _np()
    lo, hi = opts["delta_m"]
    k = len(centres)
    nb = np.full((k, 2), -1, np.int64)
    h = np.zeros((k, 2))
    for j, c in enumerate(centres):
        d = np.clip(float(opts["delta_px"]) / max(float(D[c]), 1e-9), lo, hi)
        v = P - P[c]
        dist = np.linalg.norm(v, axis=1)
        ok = ((N @ N[c]) > 0.95) & (dist >= 0.5 * d)
        if not ok.any():
            ok = ((N @ N[c]) > 0.95) & (dist > 1e-3)
        idx = np.flatnonzero(ok)
        if not len(idx):
            continue
        idx = idx[np.argsort(dist[idx])]
        a = idx[0]
        nb[j, 0], h[j, 0] = a, dist[a]
        ua = v[a] / max(dist[a], 1e-12)
        for b in idx[1:]:
            ub = v[b] / max(dist[b], 1e-12)
            if abs(float(ua @ ub)) < 0.7071:
                nb[j, 1], h[j, 1] = b, dist[b]
                break
    return nb, h


def complexity(L, h, floor):
    """Per cluster the noise-corrected squared log-gradient (stops^2 / m^2, may be negative: average before the root)
    from its 4 luminances (k, 4) = (centre, centre again, neighbour 1, neighbour 2) and the neighbours' distances h
    (k, 2; 0 = none).  A point reading 0 sits inside geometry (a buried texel: nothing to resolve), it is dropped (the
    whole cluster when it is the centre).  The bake's noise from the two centre estimates: sigma^2 = mean((l0 -
    l0')^2) / 2.  A difference over h in a random direction has E[dl^2] = h^2 |grad|^2 / 2 + 2 sigma^2, so
    |grad|^2 ~ mean over the neighbours of 2 (dl^2 - 2 sigma^2) / h^2.  -> (c2 (k,), valid (k,), sigma)."""
    np = _np()
    L = np.maximum(np.nan_to_num(L), 0.0)
    live = L > 1e-7
    l = np.log2(L + floor)
    ok0 = live[:, 0] & live[:, 1]
    s2 = float(np.mean((l[ok0, 0] - l[ok0, 1]) ** 2) / 2.0) if ok0.any() else 0.0
    c2 = np.zeros(len(L))
    cnt = np.zeros(len(L))
    for j in (2, 3):
        hj = h[:, j - 2]
        m = ok0 & live[:, j] & (hj > 0)
        d = l[:, j] - l[:, 0]
        c2 = np.where(m, c2 + 2.0 * (d * d - 2.0 * s2) / np.maximum(hj, 1e-6) ** 2, c2)
        cnt += m
    valid = cnt > 0
    return np.where(valid, c2 / np.maximum(cnt, 1), 0.0), valid, math.sqrt(max(s2, 0.0))


def nearest_k(A, B, k):
    """Indices (len(A), k) of the k nearest rows of B for every row of A (brute force, chunked)."""
    np = _np()
    k = max(1, min(int(k), len(B)))
    out = np.empty((len(A), k), np.int64)
    for i in range(0, len(A), 1024):
        d = ((A[i:i + 1024, None, :] - B[None, :, :]) ** 2).sum(axis=2)
        out[i:i + 1024] = np.argsort(d, axis=1)[:, :k] if k > 1 else d.argmin(axis=1)[:, None]
    return out


def nearest(A, B):
    """Index of the nearest row of B for every row of A (brute force, chunked)."""
    np = _np()
    out = np.empty(len(A), np.int64)
    for i in range(0, len(A), 2048):
        d = ((A[i:i + 2048, None, :] - B[None, :, :]) ** 2).sum(axis=2)
        out[i:i + 2048] = d.argmin(axis=1)
    return out


# =============================================================================================== bpy

def scene_views(scene, opts, extra=None):
    """The views (Blender world, metres = Blender units x unit scale is left to the caller: positions in Blender units):
    every camera of the scene (frustum + around it), the walk grid, and the job's extra views
    ([{"pos": [x, y, z], "weight": w}], Blender world).  -> (views, info)."""
    import mathutils
    views, info = [], {"cameras": [], "walk": 0, "extra": 0}
    rx = scene.render.resolution_x * scene.render.pixel_aspect_x
    ry = scene.render.resolution_y * scene.render.pixel_aspect_y
    aspect = rx / max(ry, 1e-9)
    cams = [o for o in scene.objects if o.type == "CAMERA"]
    for o in cams:
        M = o.matrix_world
        R = M.to_3x3().normalized()
        pos = M.translation
        fwd = -(R @ mathutils.Vector((0.0, 0.0, 1.0)))
        right = R @ mathutils.Vector((1.0, 0.0, 0.0))
        up = R @ mathutils.Vector((0.0, 1.0, 0.0))
        cam = o.data
        v = {"name": o.name, "pos": tuple(pos), "w_in": float(opts["w_frustum"]), "w_out": float(opts["w_camera_omni"]),
             "fwd": None}
        if cam.type == "PERSP":
            t = math.tan(cam.angle / 2.0)
            fit = cam.sensor_fit
            horiz = (fit == "HORIZONTAL") or (fit == "AUTO" and aspect >= 1.0)
            th, tv = (t, t / aspect) if horiz else (t * aspect, t)
            v.update(fwd=tuple(fwd), right=tuple(right), up=tuple(up), tan_h=th * 1.05, tan_v=tv * 1.05)
        views.append(v)
        info["cameras"].append(o.name)
    if cams:
        xs = [o.matrix_world.translation.x for o in cams]
        ys = [o.matrix_world.translation.y for o in cams]
        zs = sorted(o.matrix_world.translation.z for o in cams)
        eye = opts["eye_m"] if opts["eye_m"] is not None else zs[len(zs) // 2]
        pad = float(opts["walk_pad_m"])
        x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
        step = max(float(opts["walk_step_m"]), math.sqrt((x1 - x0) * (y1 - y0) / max(int(opts["walk_max"]), 1)))
        nx, ny = max(1, int(round((x1 - x0) / step))), max(1, int(round((y1 - y0) / step)))
        for i in range(nx):
            for j in range(ny):
                views.append({"name": "walk", "pos": (x0 + (i + 0.5) * (x1 - x0) / nx, y0 + (j + 0.5) * (y1 - y0) / ny,
                                                      eye), "w_in": float(opts["w_walk"]),
                              "w_out": float(opts["w_walk"]), "fwd": None})
                info["walk"] += 1
    for e in extra or []:
        views.append({"name": e.get("name", "extra"), "pos": tuple(float(x) for x in e["pos"]), "fwd": None,
                      "w_in": float(e.get("weight", 1.0)), "w_out": float(e.get("weight", 1.0))})
        info["extra"] += 1
    return views, info


def mesh_tris(me, layer):
    """A mesh's loop triangles: positions (n, 3, 3) local, the `layer` UVs (n, 3, 2), the loop indices (n, 3)."""
    np = _np()
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    vi = np.empty(3 * nt, np.int64)
    li = np.empty(3 * nt, np.int64)
    me.loop_triangles.foreach_get("vertices", vi)
    me.loop_triangles.foreach_get("loops", li)
    co = np.empty(3 * len(me.vertices), np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    uv = np.empty(2 * len(me.loops), np.float64)
    me.uv_layers[layer].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    return co[vi].reshape(nt, 3, 3), uv[li].reshape(nt, 3, 2), li.reshape(nt, 3)


def apply_repack(me, layer, lab_loops, xf):
    """uv' = s uv + o per loop, s / o of the loop's chart (Blender convention).  lab_loops: chart per loop (-1: a loop
    in no triangle, left as it is)."""
    np = _np()
    uv = np.empty(2 * len(me.loops), np.float64)
    me.uv_layers[layer].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    X = np.asarray(xf, np.float64)
    m = lab_loops >= 0
    L = lab_loops[m]
    uv[m, 0] = X[L, 0] * uv[m, 0] + X[L, 1]
    uv[m, 1] = X[L, 0] * uv[m, 1] + X[L, 2]
    me.uv_layers[layer].data.foreach_set("uv", uv.ravel().astype(np.float32))


def _probe_mesh(name, P, N, size=0.002, offset=0.005):
    """One tiny triangle per point, facing its normal, offset along it, invisible to every ray (the vegetation volume's
    probe mesh with a normal per point).  -> object (not linked) with a FLOAT_COLOR corner attribute 'E'."""
    import bpy
    np = _np()
    T, B = tangent_frame(N)
    ang = np.array([0.0, 2.0 * math.pi / 3.0, 4.0 * math.pi / 3.0])
    corners = (np.cos(ang)[None, :, None] * T[:, None, :] + np.sin(ang)[None, :, None] * B[:, None, :]) * size
    V = (P[:, None, :] + N[:, None, :] * offset + corners).reshape(-1, 3).astype(np.float32)
    me = bpy.data.meshes.new(name)
    nv = len(V)
    me.vertices.add(nv)
    me.vertices.foreach_set("co", V.ravel())
    me.loops.add(nv)
    me.loops.foreach_set("vertex_index", np.arange(nv, dtype=np.int32))
    me.polygons.add(nv // 3)
    me.polygons.foreach_set("loop_start", np.arange(0, nv, 3, dtype=np.int32))
    me.update(calc_edges=True)
    attr = me.color_attributes.new("E", "FLOAT_COLOR", "CORNER")
    me.color_attributes.active_color = attr
    ob = bpy.data.objects.new(name, me)
    for a in ("visible_camera", "visible_shadow", "visible_diffuse", "visible_glossy", "visible_transmission",
              "visible_volume_scatter"):
        if hasattr(ob, a):
            setattr(ob, a, False)
    mat = bpy.data.materials.new(name + "_mat")
    mat.use_nodes = True
    me.materials.append(mat)
    return ob


def prebake(scene, vl, P, N, samples):
    """Irradiance (rgb, the light bake's units) at points P with normals N (Blender world, Blender units): Cycles
    DIFFUSE direct + indirect into the probe mesh's colour attribute.  The caller has set the device."""
    import bpy
    np = _np()
    ob = _probe_mesh("_ws_l3_points", P, N)
    cy = scene.cycles
    old = cy.samples
    cy.samples = int(samples)
    if hasattr(cy, "use_adaptive_sampling"):
        cy.use_adaptive_sampling = False
    scene.collection.objects.link(ob)
    vl.update()
    for o in vl.objects:
        if o.select_get():
            o.select_set(False)
    ob.select_set(True)
    vl.objects.active = ob
    bk = scene.render.bake
    bk.use_pass_direct, bk.use_pass_indirect, bk.use_pass_color = True, True, False
    try:
        with bpy.context.temp_override(scene=scene, view_layer=vl, active_object=ob, object=ob, selected_objects=[ob],
                                       selected_editable_objects=[ob]):
            r = bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, target="VERTEX_COLORS",
                                    use_clear=True)
        if "FINISHED" not in r:
            raise RuntimeError("pre-bake did not finish (%s)" % (r,))
        me = ob.data
        v = np.empty(len(me.loops) * 4, np.float32)
        me.color_attributes["E"].data.foreach_get("color", v)
        return v.reshape(-1, 3, 4)[:, :, :3].mean(axis=1).astype(np.float64)
    finally:
        cy.samples = old
        scene.collection.objects.unlink(ob)
        me = ob.data
        mat = me.materials[0] if len(me.materials) else None
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        if mat is not None:
            bpy.data.materials.remove(mat)


# =============================================================================================== the analysis

LUMA = (0.2126, 0.7152, 0.0722)


def analyse(scene, vl, items, views, opts, unit, log=print, device_ready=None):
    """The whole L3 analysis over the main placements.  items: [{"key", "src", "tris": (P local, UV, loops), "matrix":
    4x4 nested list / Matrix (Blender), "size_m", "single": bool (the only placement of its object)}].  Returns per item
    {"w", "x1", "chart" (numpy, per candidate: a (C + c0) D, tau D, its UV chart), "charts": (labels per triangle, n,
    boxes) or None (+ chart_A / chart_Auv / chart_K), "D_mean", "C_mean", "sigma", "n_cand", "n_clusters"} and
    timings.  The pre-bake runs once for every cluster."""
    import time
    np = _np()
    rng = np.random.default_rng(int(opts["seed"]))
    out = []
    t0 = time.time()
    cl_P, cl_N = [], []
    wsum = []
    vm = views_m(views, unit)
    for it in items:
        Ploc, UV, _ = it["tris"]
        M = np.array([list(r) for r in it["matrix"]], np.float64)
        Pw = (Ploc @ M[:3, :3].T + M[:3, 3]) * unit
        a3, auv, N, tau = triangle_facts(Pw, UV)
        if np.linalg.det(M[:3, :3]) < 0:
            N = -N
        big = float(it["size_m"]) >= float(opts["importance_size_m"])
        cand = sample_candidates(Pw, UV, N, a3, tau, vm, opts, int(opts["candidates"]), rng, big)
        row = {"w": np.zeros(0), "x1": np.zeros(0), "chart": np.zeros(0, np.int64), "charts": None, "D_mean": 0.0,
               "C_mean": 0.0, "sigma": 0.0, "n_cand": 0, "n_clusters": 0}
        out.append(row)
        if cand is None:
            wsum.append(0.0)
            continue
        P, Nc, uv, tri, a = cand
        D = demand(P, Nc, vm, opts)
        row.update(_P=P, _N=Nc, _D=D, _a=a, _tau=tau[tri], _tri=tri, n_cand=len(P))
        wsum.append(float(np.sqrt(max((a * D * D).sum(), 0.0))))
    total_w = sum(wsum) or 1.0
    for it, row, w in zip(items, out, wsum):
        if not row["n_cand"]:
            continue
        k = int(round(float(opts["clusters_total"]) * w / total_w))
        k = max(int(opts["clusters_min"]), min(int(opts["clusters_max"]), k, row["n_cand"]))
        pick = rng.choice(row["n_cand"], size=k, replace=False)
        nb, h = cluster_neighbours(row["_P"], row["_N"], row["_D"], pick, opts)
        idx = np.stack([pick, pick, np.where(nb[:, 0] >= 0, nb[:, 0], pick), np.where(nb[:, 1] >= 0, nb[:, 1], pick)],
                       axis=1).ravel()
        row["_pick"], row["_h"] = pick, h
        cl_P.append(row["_P"][idx])
        cl_N.append(row["_N"][idx])
        row["n_clusters"] = k
    t_sample = time.time() - t0
    t0 = time.time()
    L_all = None
    if cl_P:
        PP = np.concatenate(cl_P) / unit                  # back to Blender units for the bake
        NN = np.concatenate(cl_N)
        if device_ready is not None:
            device_ready()
        E = prebake(scene, vl, PP, NN, opts["samples"])
        L_all = E @ np.array(LUMA)
    t_bake = time.time() - t0
    t0 = time.time()
    floor = 0.0
    if L_all is not None and len(L_all):
        floor = float(opts["floor_rel"]) * float(np.median(L_all[0::4]))
    off = 0
    for it, row in zip(items, out):
        if not row["n_clusters"]:
            continue
        k = row["n_clusters"]
        L = L_all[off:off + 4 * k].reshape(k, 4)
        off += 4 * k
        c2, valid, sig = complexity(L, row["_h"], max(floor, 1e-9))
        if valid.any():
            # each candidate: the mean of its nearest valid clusters' c2 (noise-corrected, so averaged before the
            # root), then clamped at 0
            Pc = row["_P"][row["_pick"][valid]]
            near = nearest_k(row["_P"], Pc, min(int(opts["c_smooth"]), int(valid.sum())))
            Cc = np.sqrt(np.maximum(c2[valid][near].mean(axis=1), 0.0))
        else:
            Cc = np.zeros(row["n_cand"])
        D, a = row["_D"], row["_a"]
        w = a * (Cc + float(opts["c0"])) * D
        x1 = row["_tau"] * D
        Ploc, UV, _ = it["tris"]
        lab = None
        if it.get("single") and opts["repack"] and float(it["size_m"]) >= float(opts["repack_min_m"]):
            lab, n = tri_charts(UV)
            if 2 <= n <= int(opts["repack_max_charts"]):
                row["charts"] = (lab, n, chart_boxes(UV, lab, n))
                M = np.array([list(r) for r in it["matrix"]], np.float64)
                Pw = (Ploc @ M[:3, :3].T + M[:3, 3]) * unit
                a3, auv, _, _ = triangle_facts(Pw, UV)
                A = np.bincount(lab, weights=a3, minlength=n)
                Auv = np.bincount(lab, weights=auv, minlength=n)
                cl = lab[row["_tri"]]
                K = np.bincount(cl, weights=a * (Cc + float(opts["c0"])) * D * D, minlength=n)
                row["chart_A"], row["chart_Auv"], row["chart_K"] = A.tolist(), Auv.tolist(), K.tolist()
                row["_chart_of"] = cl
        cl_of = row.get("_chart_of")
        row["w"], row["x1"] = w, x1
        row["chart"] = cl_of if cl_of is not None else np.zeros(len(w), np.int64)
        sw = float(a.sum()) or 1.0
        row["D_mean"] = float((a * D).sum() / sw)
        row["C_mean"] = float((a * Cc).sum() / sw)
        row["sigma"] = sig
    for row in out:
        for k in [k for k in row if k.startswith("_")]:
            del row[k]
    return out, {"sample": round(t_sample, 2), "prebake": round(t_bake, 2), "model": round(time.time() - t0, 2),
                 "points": int(sum(len(p) for p in cl_P)), "floor": floor}


def views_m(views, unit):
    """The views with positions in metres."""
    if unit == 1.0:
        return views
    return [dict(v, pos=tuple(x * unit for x in v["pos"])) for v in views]


def error_np(row, rs, f=None):
    """error_table on a row's numpy samples (w, x1, chart); f: per chart UV factor (a repack) or None."""
    np = _np()
    w, x1, ch = row["w"], row["x1"], row["chart"]
    if not len(w):
        return {r: 0.0 for r in rs}
    xx = x1 if f is None else x1 / np.asarray(f, np.float64)[ch]
    out = {}
    for r in rs:
        x = xx / max(r - 2 * PAD, 1)
        out[r] = float((w * (x * x / (1.0 + x))).sum())
    return out


def plan(rows, band, res_min, atlas_max, opts, pack, base_shapes, margin_texels, sun=False):
    """Repack decisions, then the allocation.  rows: analyse()'s per main placement; band: the band rule's res (after
    the budget scale); res_min: the layouts' floors; pack(res list) -> (places, shapes); base_shapes: the band rule's
    atlases.  -> (res list, repacks [None | {"xf", "k", "scales", "err_band", "err_repack"}], info)."""
    rs = levels(4, atlas_max)
    fc = [bounds(b, m, opts, atlas_max) for b, m in zip(band, res_min)]
    floors, ceils = [f for f, _ in fc], [c for _, c in fc]
    tables, repacks = [], []
    for i, row in enumerate(rows):
        t = error_np(row, rs)
        rp = None
        if row.get("charts") is not None and opts["repack"]:
            lab, n, boxes = row["charts"]
            boxes = [list(map(float, b)) for b in boxes]
            scales = chart_scales(row["chart_K"], row["chart_A"], row["chart_Auv"], float(opts["repack_min_scale"]))
            span = max(floors[i] - 2 * PAD, 1)
            margin = float(margin_texels) / span
            xf, k = repack_charts(boxes, scales, margin)
            if xf:
                # every chart keeps repack_min_texels across its longest side at the floor resolution
                need = [float(opts["repack_min_texels"]) / max(k * max(b[2] - b[0], b[3] - b[1]) * span, 1e-12)
                        for b in boxes]
                if any(s < q for s, q in zip(scales, need)):
                    scales = [min(1.0, max(s, q)) for s, q in zip(scales, need)]
                    xf, k = repack_charts(boxes, scales, margin)
            if xf:
                f = [x[0] for x in xf]
                e_old = t[band[i]] if band[i] in t else error_np(row, [band[i]])[band[i]]
                e_new = error_np(row, [band[i]], f)[band[i]]
                if e_new <= (1.0 - float(opts["repack_gain"])) * e_old:
                    rp = {"xf": xf, "k": k, "scales": scales, "boxes": boxes, "err_band": e_old, "err_repack": e_new,
                          "charts": n}
                    t = error_np(row, rs, f)
        repacks.append(rp)
        tables.append(t)
    if opts["budget"] == "auto":
        return plan_auto(rows, tables, repacks, band, floors, atlas_max, opts, pack, base_shapes, sun)
    if opts["budget"] == "atlas":
        budget = sum(w * h for w, h in base_shapes)
    else:
        budget = sum(int(b) * int(b) for b in band)
    target = budget
    err_band = sum(t[b] for t, b in zip(tables, band) if b in t)

    def total(rs):
        return sum(t[r] for t, r in zip(tables, rs) if r in t)
    # the greedy from the floors and the Lagrangian; each must pack into the band rule's atlases (else its budget
    # shrinks and it runs again); the band rule itself is the fallback: the result is never predicted worse
    best, best_err, best_shapes, how, tries = list(band), err_band, base_shapes, "band rule", 0
    for name, fn in (("greedy", allocate), ("lagrangian", allocate_lagrange)):
        b = budget
        for k in range(1, 16):
            tries += 1
            rs = fn(tables, floors, ceils, b)[0]
            _, sh = pack(rs)
            if fits(sh, base_shapes):
                e = total(rs)
                if e < best_err - 1e-12:
                    best, best_err, best_shapes, how = rs, e, sh, name
                break
            b = int(b * 0.96)
    res, shapes, err = best, best_shapes, best_err
    info = {"budget": target, "budget_used": sum(int(r) ** 2 for r in res), "tries": tries, "method": how,
            "texels_band": sum(int(b) ** 2 for b in band),
            "texels": sum(int(r) ** 2 for r in res), "shapes": [list(s) for s in shapes],
            "base_shapes": [list(s) for s in base_shapes], "error_band": err_band, "error": err,
            "floors": floors, "ceils": ceils}
    return res, repacks, info


def plan_auto(rows, tables_an, repacks, band, floors, atlas_max, opts, pack, base_shapes, sun=False):
    """budget "auto": per tier, the error tables at that tier's display (x1 scaled by the analysis' theta over the
    tier's), the useful ceilings, the desktop allocation by allocate_auto (the knee or a cap) and the Quest tier derived
    from it (derive_tier). The bake is made at the desktop allocation (packed at atlas_max: what ships today); the Quest
    allocation is recorded per placement (bake.json placements' res_quest) for the per-tier encode."""
    np = _np()
    tiers = tiers_from(opts.get("tiers"))
    theta_an = float(opts["theta_px"])
    rs_all = levels(4, max(int(atlas_max), max(int(t["max_tex"]) for t in tiers.values())))
    bpt = bytes_per_texel(sun)
    out_res, reports, per_tier = None, {}, {}
    err_band = sum(t[b] for t, b in zip(tables_an, band) if b in t)
    prev = None
    for name in ("desktop", "quest"):
        tier = tiers[name]
        k = theta_an / theta_of(tier)
        side = min(int(tier["max_tex"]), int(atlas_max))
        tables, ceils = [], []
        for row, rp, f0 in zip(rows, repacks, floors):
            f = [x[0] for x in rp["xf"]] if rp else None
            sr = {"w": row["w"], "x1": np.asarray(row["x1"], np.float64) * k, "chart": row["chart"]}
            t = error_np(sr, rs_all, f)
            tables.append(t)
            if len(row["w"]):
                xx = sr["x1"] if f is None else sr["x1"] / np.asarray(f, np.float64)[row["chart"]]
                c = useful_ceiling(xx.tolist(), np.asarray(row["w"], np.float64).tolist(), hi=side)
            else:
                c = int(f0)
            ceils.append(max(min(c, side), int(f0)))
        lam = lambda_min(tier, sun)

        def fit(fl):
            cap_b = float(tier["resident_mb"]) * 2 ** 20
            cap_t = int(int(tier["max_atlases"]) * side * side * PACK_FILL)
            ce = [max(c, f) for c, f in zip(ceils, fl)]
            for _ in range(40):
                if prev is None:
                    res, info = allocate_auto(tables, fl, ce, bpt, lam, cap_b, cap_t)
                else:
                    res, info = derive_tier(tables, prev, fl, ce, bpt,
                                            lam, cap_b, cap_t)
                _, shapes = pack(res, side)
                if len(shapes) <= int(tier["max_atlases"]) and sum(w * h for w, h in shapes) * bpt <= cap_b * 1.0001:
                    break
                cap_t = int(cap_t * 0.95)
                # the atlases are powers of two: the allocation aims lower until the packed atlases fit
                cap_b = min(cap_b, sum(w * h for w, h in shapes) * bpt) * 0.95
                info["stop"] = "cap: packing"
            over = sum(w * h for w, h in shapes) * bpt > float(tier["resident_mb"]) * 2 ** 20 * 1.0001 or \
                len(shapes) > int(tier["max_atlases"])
            return res, info, shapes, over
        res, info, shapes, over = fit(floors)
        drop = 0
        # a LOWER tier still over its cap at the floors (each layout's res_min, the band rule's lowest: the Pavilion's
        # Quest tier, 72 MB for 64 with 10 k placements + the sun mask): its floors are halved, for this tier only (the
        # desktop allocation and the bake untouched), until it fits; the margins planned at res_min then shrink with them
        while over and prev is not None and drop < 4:
            drop += 1
            res, info, shapes, over = fit([max(int(opts.get("min_res", 16)) // 2, 4, int(f) >> drop) for f in floors])
        if drop:
            info["floors_halved"] = drop
            if not over:
                info["stop"] = "%s, its floors halved %d x to fit" % (info["stop"], drop)
        err = sum(t[r] for t, r in zip(tables, res) if r in t)
        if over:
            # still over at the lowest floors: said, never hidden
            info["stop"] = "OVER THE CAP at the floors"
        reports[name] = tier_report(name, tier, res, shapes, bpt, info, err)
        reports[name]["over_cap"] = over
        reports[name]["floors_halved"] = info.get("floors_halved", 0)
        reports[name]["ceilings_texels"] = sum(int(c) ** 2 for c in ceils)
        per_tier[name] = res
        if prev is None:
            out_res, out_shapes = res, shapes
        prev = res
    info = {"budget": "auto", "method": "knee per tier (allocate_auto; Quest derived)", "tiers": reports,
            "texels_band": sum(int(b) ** 2 for b in band), "texels": sum(int(r) ** 2 for r in out_res),
            "shapes": [list(x) for x in out_shapes], "base_shapes": [list(x) for x in base_shapes],
            "error_band": err_band, "error": reports["desktop"]["predicted_error"], "floors": floors,
            "res_quest": per_tier["quest"], "budget_used": sum(int(r) ** 2 for r in out_res), "tries": 1}
    return out_res, repacks, info


def movers(keys, band, res, rows, n=10):
    """The n placements whose tile changed most (log2 of the texel ratio), with why: demand, light complexity."""
    out = []
    for k, b, r, row in zip(keys, band, res, rows):
        if b == r:
            continue
        out.append({"key": k, "band_res": int(b), "res": int(r), "log2": round(2.0 * math.log2(r / b), 2),
                    "D_px_per_m": round(row.get("D_mean", 0.0), 1), "C_stops_per_m": round(row.get("C_mean", 0.0), 3)})
    out.sort(key=lambda m: (-abs(m["log2"]), m["key"]))
    return out[:n]
