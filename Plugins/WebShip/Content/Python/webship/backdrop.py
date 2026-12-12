"""The automatic HDRI backdrop, its pure half (no `unreal`: Tests/test_backdrop.py runs on any Python).

When a scene brings no HDRI (no Twinmotion sky extracted, no preset, no custom file, and the owner did not ask for the
engine sky), the lighting step puts a GROUND-PROJECTED backdrop on the map: hdri.apply with a `backdrop` dict, which
builds the dome WS_HDRISky with M_WS_HDRIBackdrop instead of the view-direction M_WS_HDRISky. This module decides:

  which image   match_preset(): a bundled CC0 preset (lighting_presets.PRESETS, Templates/HDRI) matched to the scene's
                sun: night (sun at or below the horizon, or no sun), golden hour (under GOLDEN_BELOW_DEG), overcast
                (the .tm's cloud cover or rain), clear (a known clear sky), else day.
  where         main_building(): the main building's box from the placed meshes' bounds; ground_level(): the floor
                level around its base; viewpoints(): where people stand (the player start, the tour cameras that
                have a floor under them); plan(): the projection centre, its height and the dome's radius.
  overrides     intake "lighting" "backdrop" holds the numbers and the reasoning; a value there that differs from
                what WebShip wrote last ("auto") is the owner's and wins (resolve()).

THE PROJECTION (hdri.build_dome_material with `ground`): the dome is a sphere of `radius` centred at the building on the
ground plane z = ground_z; a view ray that crosses that plane before it reaches the sphere looks at the ground point
G instead, and the cube is sampled at G - P, P = the projection centre (x, y, ground_z + projection_height). Above the
plane it samples at W - P (W the sphere point). At the plane's rim both are the same point: no seam. The image looks
undistorted from P (it is the photograph as taken from its capture height), and correct-in-parallax from anywhere else,
like a real textured ground. Seen from a height h above the ground, the horizon of the sphere (P's eye level at
distance radius) sits (projection_height - h) / radius radians off the viewer's eye level: a few hundredths of a
degree for a 1 km dome, so the horizon stays at eye level from every floor. The projection height sets the SCALE of the
ground: an image taken at 1.7 m and projected from 1.7 m has its ground at true size; projected from 10 m, 6x larger.
So the height is the eye height where people actually stand: a pavilion's 1.7 m, an upper-floor or roof terrace's
eye height when the viewpoints are mostly up there (the weighted median), so the ground they look down on keeps the
photograph's perspective instead of sliding under them.

BEYOND THE AUTOMATIC SKY (decide(), 2026-12-12: "I want a HDRI backdrop"): any chosen HDRI can be ground-projected the
same way, by intake "lighting" "backdrop_mode": "auto" (default) | "on" | "off" (the panel's Backdrop combo). "auto" is
on for an image with a real ground (a photograph taken standing on it: Poly Haven HDRIs not sky-only, a custom file)
and off for a sky-only one (Poly Haven's "pure skies", a file name with "puresky": the bundled presets), whose lower half
is a blurred mirror of the sky, not a ground. A photo ground is projected as it is (photo_ground: no desaturation, no
tint, no blur); a sky-only one, when it is projected anyway (the automatic backdrop, or "on"), gets the synthetic ground
of hdri._ground_tint. The Twinmotion sky stays a plain dome under "auto" (Twinmotion shows it that way unless its own
backdrop mode was used, which no scene has yet: tm_hdri.MODE_KIND); "on" projects it. Same plan(), same overrides.

Units: UE centimetres in, metres in the intake record (center [x, y], radius, ground_z, projection_height).
"""

from __future__ import annotations

import math

# ---- the image
GOLDEN_BELOW_DEG = 15.0           # sun elevation under this: golden hour (the preset's sun is 6 degrees up)
OVERCAST_COVER = 0.75             # .tm mCloudsCoverage (0-1, measured 0.25 on a test .tm) at or above: overcast
CLEAR_COVER = 0.2                 # under this, a known cover: the clear sky preset
DEFAULT_ELEVATION = 40.0          # lighting.DEFAULTS sun_pitch -40: the sun WebShip adds when nothing aims it

# ---- the building
BACKDROP_CM = 25000.0             # half extent over this (a 500 m mesh): a backdrop, never the building (zones.py)
TERRAIN_SIDE_CM = 4000.0          # a mesh wider than 40 m ...
TERRAIN_FLAT = 0.08               # ... and flatter than 8 % of its width is ground, not building
TERRAIN_WORDS = ("terrain", "landscape", "ground", "road", "sidewalk", "pavement", "grass", "lawn", "water", "ocean",
                 "sea", "mountain", "hill", "sky", "backdrop")
PROP_CM = 100.0                   # a mesh under 1 m (largest side) is a prop: not clustered (it would chain buildings)
GAP_CM = 100.0                    # boxes closer than this (XY) belong to one structure
STOREY_CM = 220.0                 # a structure lower than this is not an enclosed building (a fence, a bench row, a rock)
MIN_SIDE_CM = 200.0               # nor one narrower than this either way (a sign post, a lamp pole)

# ---- the projection
EYE_CM = 165.0                    # the viewer's standing eye (tour.EYE_CM, physics.js EYE)
START_HALF_HEIGHT_CM = 92.0       # PlayerStart capsule (start.CAPSULE_HALF_HEIGHT_CM)
DEFAULT_PROJECTION_M = 1.7        # no viewpoint: a standing person (an HDRI is shot from about 1.5-2 m)
MIN_PROJECTION_M = 1.5
FLOOR_BELOW_M = 6.0               # a camera with no mesh top within this below its eye stands on nothing (tour.FLOOR_M)
START_WEIGHT = 2.0                # the player start counts twice: everyone begins there
GROUND_SNAP_M = 1.5               # a viewpoint floor this close above the building's base IS the ground there

# ---- the size
MIN_RADIUS_M = 1000.0             # hdri.DOME_RADIUS_M: the old dome's radius, the floor
MAX_RADIUS_M = 5000.0
WALK_MARGIN = 3.0                 # the dome's radius is at least 3 x the farthest walkable point from its centre
SCENE_MARGIN = 1.15               # and 15 % past the farthest mesh that is not a flat ground (a mountain outside the
                                  # sphere would be hidden by it; a ground plane cut at the rim continues as the projection)

OVERRIDABLE = ("center", "radius", "ground_z", "projection_height")


# ------------------------------------------------------------------------------------------------------ the image
def _num(v):
    if isinstance(v, dict) and "by_media" in v:           # a value the images disagree on: the most common one
        vals = list(v["by_media"].values())
        v = max(vals, key=lambda x: sum(1 for y in vals if y == x)) if vals else None
    if isinstance(v, bool):
        return float(v)
    return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else None


def scene_sun(cfg: dict, mine: dict | None = None) -> tuple:
    """(elevation in degrees or None for no sun, why) from the resolved sun (sun.resolve's dict: sun_source and, for the
    .tm's date and site, sun_elevation / sun_off) and the intake "lighting" itself (`mine`: a hand-set 0 lux sun = none)."""
    src = cfg.get("sun_source")
    if _num((mine or {}).get("sun_intensity")) == 0.0:
        return None, "the sun is switched off (sun_intensity 0)"
    if src == "twinmotion" and _num(cfg.get("sun_elevation")) is not None:
        el = float(cfg["sun_elevation"])
        return (None if cfg.get("sun_off") else el), f"the .tm's date and site put the sun {el:.1f} deg up"
    if src == "user" and _num(cfg.get("sun_pitch")) is not None:
        return -float(cfg["sun_pitch"]), f"the hand-set sun is {-float(cfg['sun_pitch']):.1f} deg up"
    return DEFAULT_ELEVATION, f"no date and site: WebShip's default sun, {DEFAULT_ELEVATION:g} deg up"


def match_preset(elevation, weather: dict | None = None) -> tuple:
    """(preset key, why) for a sun `elevation` (degrees, None = no sun) and the .tm's weather (inventory "weather":
    mCloudsCoverage 0-1, mWeather > 0 = rain or snow, mPrecipitationToggle)."""
    w = weather or {}
    cover, rain = _num(w.get("mCloudsCoverage")), _num(w.get("mWeather"))
    wet = (rain or 0.0) > 0 or _num(w.get("mPrecipitationToggle")) == 1.0
    if elevation is None or elevation <= 0.0:
        return "night", "the sun is below the horizon: night"
    if wet or (cover is not None and cover >= OVERCAST_COVER):
        return "overcast", ("rain or snow in the .tm" if wet else f"cloud cover {cover:g} in the .tm") + ": overcast"
    if elevation < GOLDEN_BELOW_DEG:
        return "golden_hour", f"the sun is {elevation:.1f} deg up (under {GOLDEN_BELOW_DEG:g}): golden hour"
    if cover is not None and cover < CLEAR_COVER:
        return "clear", f"the sun is {elevation:.1f} deg up, cloud cover {cover:g}: clear sky"
    return "day", f"the sun is {elevation:.1f} deg up: day" + ("" if cover is None else f", cloud cover {cover:g}")


AUTO_KEYS = ("hdri_exposure", "sun_intensity", "sun_temperature", "sky_intensity", "twinmotion_lights")  # a preset's own


def wanted(lighting: dict | None) -> bool:
    """Whether the sky is the automatic backdrop: no sky chosen (no "hdri": no preset, custom file or Twinmotion sky),
    and not the engine sky asked for by name ("sky": "engine", the panel's Engine sky). The precedence: the owner's
    choice > the Twinmotion HDRI (tm_hdri writes "hdri" at intake) > this > the engine sky."""
    lighting = lighting or {}
    return not lighting.get("hdri") and not lighting.get("preset") and lighting.get("sky") != "engine"


def sun_lighting(lighting: dict | None) -> dict:
    """The intake "lighting" as sun.resolve must see it: with the automatic backdrop and "sun": "hdri" (the panel's
    Aligned to the HDRI sun) the sky HAS an image, whose sun the light follows; resolve only asks whether "hdri" is set."""
    lighting = lighting or {}
    if wanted(lighting) and lighting.get("sun") == "hdri":
        return {**lighting, "hdri": "auto"}
    return lighting


def auto_sky(lighting: dict | None, inventory: dict | None, presets: dict, resolved: dict, defaults: dict) -> dict | None:
    """The automatic sky, or None when another sky is wanted: {"preset", "hdri" (its file), "keys" (the preset's own
    values, under the intake's), "why"}. resolved = sun.resolve(sun_lighting(lighting), inventory); defaults =
    lighting.DEFAULTS (the sun WebShip adds when nothing aims it)."""
    lighting = lighting or {}
    if not wanted(lighting):
        return None
    el, swhy = scene_sun({**defaults, **lighting, **resolved}, lighting)
    key, pwhy = match_preset(el, (inventory or {}).get("weather"))
    p = presets[key]
    return {"preset": key, "hdri": p["hdri"], "keys": {k: p[k] for k in AUTO_KEYS if k in p},
            "why": f"no HDRI in the scene: automatic backdrop {p['label']} ({swhy}; {pwhy})"}


MODES = ("auto", "on", "off")
SKY_ONLY_WORDS = ("puresky", "pure_sky", "pure sky")


def mode(lighting: dict | None) -> str:
    """intake "lighting" "backdrop_mode", "auto" when absent or not one of MODES (a typo must not switch it off)."""
    m = str((lighting or {}).get("backdrop_mode") or "auto").strip().lower()
    return m if m in MODES else "auto"


def sky_only_name(path) -> bool:
    """A file name that says sky-only (Poly Haven's "..._puresky_2k.hdr", the bundled presets)."""
    import os
    name = os.path.basename(str(path or "").replace("\\", "/")).lower()
    return any(w in name for w in SKY_ONLY_WORDS)


def sky_only(lighting: dict | None, hdr) -> tuple:
    """(True / False, why): is the sky's image sky-only (no ground in its lower half)? The Poly Haven record the gallery
    wrote (intake "hdri_polyhaven": its categories said it) when it is for this same file, else the file name."""
    rec = (lighting or {}).get("hdri_polyhaven")
    hdr_s = str(hdr or "").replace("\\", "/")
    if isinstance(rec, dict) and rec.get("hdri") and hdr_s.endswith(str(rec["hdri"]).replace("\\", "/")):
        if rec.get("sky_only"):
            return True, f"Poly Haven lists {rec.get('name') or rec.get('id')} as a pure sky"
        return False, f"Poly Haven's {rec.get('name') or rec.get('id')} has a ground (not a pure sky)"
    if sky_only_name(hdr_s):
        return True, f"{hdr_s.rsplit('/', 1)[-1]} is a sky-only image (puresky in its name)"
    return False, f"{hdr_s.rsplit('/', 1)[-1] or 'the image'} is taken as a photograph with its ground"


def decide(lighting: dict | None, hdr, automatic: bool = False) -> dict:
    """Whether the dome is ground-projected: {"on", "photo_ground", "mode", "why"}. lighting = intake "lighting" (the
    owner's keys), hdr = the sky's file (intake "hdri" or the automatic preset's), automatic = the automatic backdrop is
    the sky (lighting.settings' hdri_source "auto"). No HDRI at all ("sky": "engine") is never projected."""
    lighting = lighting or {}
    m = mode(lighting)
    if not hdr or lighting.get("sky") == "engine":
        return {"on": False, "photo_ground": False, "mode": m, "why": "no HDRI: the engine sky"}
    only, swhy = sky_only(lighting, hdr)
    photo = not only
    if m == "off":
        return {"on": False, "photo_ground": photo, "mode": m, "why": "plain dome: backdrop_mode off"}
    if m == "on":
        return {"on": True, "photo_ground": photo, "mode": m,
                "why": f"ground-projected: backdrop_mode on ({swhy}: " + ("its own ground" if photo else
                                                                         "a synthetic ground") + ")"}
    if automatic:
        return {"on": True, "photo_ground": photo, "mode": m, "why": f"ground-projected: the automatic backdrop ({swhy})"}
    if lighting.get("hdri_source") == "twinmotion":
        return {"on": False, "photo_ground": photo, "mode": m,
                "why": "plain dome: the Twinmotion sky shows as Twinmotion shows it (backdrop_mode on projects it)"}
    if only:
        return {"on": False, "photo_ground": False, "mode": m, "why": f"plain dome: {swhy}"}
    return {"on": True, "photo_ground": True, "mode": m, "why": f"ground-projected: {swhy}"}


def viewer_backdrop(center_cm, ground_z_cm: float, radius_m: float, photo_ground: bool) -> dict:
    """lights.json "sky" "backdrop" (lights_export, the viewer's GroundedSkybox) from what the dome holds: the projection
    centre P (cm, UE), the ground's z (cm), the dome's radius (m). The viewer's frame is lights.json's "frame": glTF metres,
    (x, y, z) = (X, Z, Y)_ue / 100 (collision_export.to_gltf, the same conversion as every light position)."""
    px, py, pz = (float(c) for c in center_cm)
    return {"projection_center": [round(px / 100.0, 3), round(pz / 100.0, 3), round(py / 100.0, 3)],
            "ground_y": round(float(ground_z_cm) / 100.0, 3), "height": round((pz - float(ground_z_cm)) / 100.0, 3),
            "radius": round(float(radius_m), 1), "photo_ground": bool(photo_ground)}


# ------------------------------------------------------------------------------------------------------ the building
def _flat(e) -> bool:
    """Wider than TERRAIN_SIDE_CM and flatter than TERRAIN_FLAT of its width: a ground plane (Twinmotion's 4 km
    Starting_Ground, a terrain tile), at any size."""
    side = 2 * max(e[0], e[1])
    return side > TERRAIN_SIDE_CM and 2 * e[2] < TERRAIN_FLAT * side


def _is_terrain(label: str, e) -> bool:
    side = 2 * max(e[0], e[1])
    if _flat(e):
        return True
    low = (label or "").lower()
    return side > 1000.0 and any(w in low for w in TERRAIN_WORDS)        # a named ground wider than 10 m


def classify(boxes: list) -> dict:
    """boxes: [(label, (ox, oy, oz), (ex, ey, ez))] in cm (centre, half extent). -> {"structure", "terrain", "backdrop",
    "prop"}: lists of the same tuples."""
    out = {"structure": [], "terrain": [], "backdrop": [], "prop": []}
    for b in boxes:
        _l, _o, e = b
        if max(e) > BACKDROP_CM:
            out["backdrop"].append(b)
        elif _is_terrain(b[0], e):
            out["terrain"].append(b)
        elif 2 * max(e) < PROP_CM:
            out["prop"].append(b)
        else:
            out["structure"].append(b)
    return out


def _clusters(boxes: list) -> list:
    """Boxes whose XY rectangles come within GAP_CM of each other, joined (sweep along x: no all-pairs)."""
    n = len(boxes)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    order = sorted(range(n), key=lambda i: boxes[i][1][0] - boxes[i][2][0])
    active = []
    for i in order:
        o, e = boxes[i][1], boxes[i][2]
        x0 = o[0] - e[0] - GAP_CM
        active = [j for j in active if boxes[j][1][0] + boxes[j][2][0] >= x0]
        for j in active:
            oj, ej = boxes[j][1], boxes[j][2]
            if abs(o[1] - oj[1]) <= e[1] + ej[1] + GAP_CM:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
        active.append(i)
    groups: dict = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(boxes[i])
    return list(groups.values())


def _bbox(boxes: list) -> tuple:
    lo = [min(o[k] - e[k] for _l, o, e in boxes) for k in range(3)]
    hi = [max(o[k] + e[k] for _l, o, e in boxes) for k in range(3)]
    return lo, hi


def _inside_xy(p, lo, hi, pad: float = 0.0) -> bool:
    return lo[0] - pad <= p[0] <= hi[0] + pad and lo[1] - pad <= p[1] <= hi[1] + pad


def _overlaps_play(lo, hi, play) -> bool:
    return bool(play) and lo[0] <= play["max"][0] and hi[0] >= play["min"][0] and lo[1] <= play["max"][1] \
        and hi[1] >= play["min"][1]


def main_building(boxes: list, play: dict | None = None, points: list = ()) -> dict | None:
    """The main building: among the ENCLOSED structure clusters (classify, _clusters: at least STOREY_CM high and
    MIN_SIDE_CM wide both ways: not a rock, a car, a sign post), the one with the largest filled volume (bounding box
    volume x fill, fill = the members' footprints over the box's, capped at 1: a fence chained along a site is a big
    box with little in it), preferring the clusters a viewpoint stands in, then those overlapping the play zone.
    None when nothing is enclosed (a landscape: the Desert sample is rocks, cacti and a car): plan() then centres on
    the viewpoints. -> {"lo", "hi" (cm), "count", "score", "why"}."""
    kinds = classify(boxes)
    scored, low = [], 0
    for c in _clusters(kinds["structure"]):
        lo, hi = _bbox(c)
        # its height from the base most of its meshes stand on (the 10th percentile of their bottoms), not the lowest
        # mesh: Serre's greenhouse stands on an 80 m rock block, one mesh, which reaches down to 0
        base = _percentile([o[2] - e[2] for _l, o, e in c], 0.10)
        height = hi[2] - base
        if height < STOREY_CM or min(hi[0] - lo[0], hi[1] - lo[1]) < MIN_SIDE_CM:
            low += 1
            continue
        foot = max(1.0, (hi[0] - lo[0]) * (hi[1] - lo[1]))
        fill = min(1.0, sum(4 * e[0] * e[1] for _l, _o, e in c) / foot)
        score = foot * height * fill
        has_view = any(_inside_xy(p, lo, hi, 200.0) for p in points)
        scored.append((has_view, _overlaps_play(lo, hi, play), score, lo, hi, c, fill, height))
    if not scored:
        return None
    pool = [s for s in scored if s[0]] or [s for s in scored if s[1]] or scored
    has_view, in_play, score, lo, hi, c, fill, height = max(pool, key=lambda s: s[2])
    how = ("a viewpoint stands in it" if has_view else "it overlaps the play zone" if in_play else
           "the largest structure (no viewpoint or play zone touches one)")
    why = (f"main building: {len(c)} meshes, {(hi[0] - lo[0]) / 100:.1f} x {(hi[1] - lo[1]) / 100:.1f} m, "
           f"{height / 100:.1f} m high (fill {fill:.2f}), of {len(scored)} enclosed structures; {how}; left "
           f"out {low} low or narrow structures, {len(kinds['terrain'])} ground meshes, {len(kinds['backdrop'])} "
           f"backdrops, {len(kinds['prop'])} props")
    return {"lo": lo, "hi": hi, "count": len(c), "score": score, "why": why}


# ------------------------------------------------------------------------------------------------------ the heights
def _percentile(values: list, q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def floor_under(p, boxes: list) -> float | None:
    """The floor under a point (cm): the highest mesh top within FLOOR_BELOW_M below it whose footprint covers it
    (tour.scene_verdict's floor test, which also says a camera with none stands on nothing). Bounding boxes: on a
    sloped terrain tile this is the tile's top, not the ground under the point."""
    best = None
    for _l, o, e in boxes:
        top = o[2] + e[2]
        if max(e) <= BACKDROP_CM and top <= p[2] and p[2] - top <= FLOOR_BELOW_M * 100 \
                and abs(p[0] - o[0]) <= e[0] and abs(p[1] - o[1]) <= e[1]:
            best = top if best is None else max(best, top)
    return best


def viewpoints(start: tuple | None, cameras: list, boxes: list, building: dict | None = None,
               play: dict | None = None) -> tuple:
    """([{"label", "x", "y", "floor_z", "eye_z", "weight"}] in cm, skipped labels): where people STAND. start = the
    PlayerStart's location (its floor is the capsule centre - 92 cm); cameras = [(label, (x, y, z))] (the tour stops).
    A camera's own height is the photographer's (a 47 cm low shot, a 6 m crane in the Desert sample), so a stop counts
    as a visitor standing on the floor under it (floor_under) with a standing eye (EYE_CM), as the viewer puts the feet
    on the floor under a stop. A camera with no floor under it is left out, and so is one outside the play zone and
    more than 3 building-widths from the building (Twinmotion cameras parked 190 m away looking at nothing: Serre,
    2026-12-08); a label starting with "_" is a working view (tour.py)."""
    out, skipped = [], []
    if start is not None:
        f = start[2] - START_HALF_HEIGHT_CM
        out.append({"label": "player start", "x": start[0], "y": start[1], "floor_z": f, "eye_z": f + EYE_CM,
                    "weight": START_WEIGHT})
    reach = None
    if building:
        lo, hi = building["lo"], building["hi"]
        reach = (lo, hi, 3 * max(hi[0] - lo[0], hi[1] - lo[1], 1000.0))
    for label, p in cameras:
        if str(label).startswith("_"):
            continue
        near = (not play and reach is None) or (bool(play) and _inside_xy(p, play["min"], play["max"])) or (
            reach is not None and _inside_xy(p, reach[0], reach[1], reach[2]))
        f = floor_under(p, boxes) if near else None
        if f is not None:
            out.append({"label": str(label), "x": p[0], "y": p[1], "floor_z": f, "eye_z": f + EYE_CM, "weight": 1.0})
        else:
            skipped.append(f"{label} ({'no floor under it' if near else 'away from the scene'})")
    return out, skipped


def _weighted_median(pairs: list) -> float:
    """pairs [(value, weight)] -> the value where the weight reaches half."""
    pairs = sorted(pairs)
    total, acc = sum(w for _v, w in pairs), 0.0
    for v, w in pairs:
        acc += w
        if acc >= total / 2:
            return v
    return pairs[-1][0]


def ground_level(building: dict | None, boxes: list, views: list) -> tuple:
    """(ground z in cm, why). With a building: its base = the 10th percentile of the bottoms of the structure meshes
    inside its box (a basement is a few meshes; the ground floor's walls and slab are many); then a viewpoint floor
    within GROUND_SNAP_M above that base (the start on the terrace or the lawn beside it) is the ground the visitor sees:
    the lowest such floor. Without one: the floor people stand on (the weighted median of the viewpoints' floors), else
    the lowest structure bottom, else 0."""
    floors = [v["floor_z"] for v in views]
    if building:
        lo, hi = building["lo"], building["hi"]
        bottoms = [o[2] - e[2] for _l, o, e in classify(boxes)["structure"] if _inside_xy(o, lo, hi)]
        base = _percentile(bottoms, 0.10) if bottoms else lo[2]
        near = [f for f in floors if base - 50.0 <= f <= base + GROUND_SNAP_M * 100]
        if near:
            g = min(near)
            return g, (f"ground {g / 100:.2f} m: a viewpoint's floor beside the building's base ({base / 100:.2f} m, the "
                       f"10th percentile of {len(bottoms)} mesh bottoms)")
        return base, f"ground {base / 100:.2f} m: the building's base (10th percentile of {len(bottoms)} mesh bottoms)"
    if views:
        g = _weighted_median([(v["floor_z"], v["weight"]) for v in views])
        return g, f"ground {g / 100:.2f} m: the floor the {len(views)} viewpoint(s) stand on (weighted median)"
    st = classify(boxes)["structure"]
    if st:
        g = min(o[2] - e[2] for _l, o, e in st)
        return g, f"ground {g / 100:.2f} m: the lowest structure's bottom (no building, no viewpoint)"
    return 0.0, "ground 0 m: nothing to stand on"


def projection_height(views: list, ground_z: float, building: dict | None = None) -> tuple:
    """(metres above the ground, why): the weighted median of the viewpoints' standing eye heights above the ground (the
    start counts START_WEIGHT), at least MIN_PROJECTION_M and at most the building's top + a standing eye; no
    viewpoint: DEFAULT_PROJECTION_M."""
    if not views:
        return DEFAULT_PROJECTION_M, f"no viewpoint: a standing eye, {DEFAULT_PROJECTION_M:g} m"
    hs = sorted(((v["eye_z"] - ground_z) / 100.0, v["weight"], v["label"]) for v in views)
    med = _weighted_median([(h, w) for h, w, _l in hs])
    top = None if not building else (building["hi"][2] - ground_z) / 100.0 + EYE_CM / 100.0
    h = max(MIN_PROJECTION_M, med if top is None else min(med, top))
    listed = ", ".join(f"{l} {hh:.2f} m" + (" x2" if w == START_WEIGHT else "") for hh, w, l in hs[:8])
    more = f" (+{len(hs) - 8} more)" if len(hs) > 8 else ""
    storeys = "1 storey" if med <= 3.5 else f"about {max(1, round((med - 1.65) / 3.0)) + 1} storeys up"
    clamp = "" if abs(h - med) < 1e-6 else f", clamped to {h:.2f} m"
    return round(h, 3), (f"projection height {h:.2f} m: the weighted median standing eye height of {len(hs)} "
                         f"viewpoint(s) ({storeys}{clamp}): {listed}{more}")


# ------------------------------------------------------------------------------------------------------ the plan
def plan(boxes: list, start: tuple | None = None, cameras: list = (), play: dict | None = None) -> dict:
    """The backdrop from the scene: {"center": [x, y] m, "radius": m, "ground_z": m, "projection_height": m, "why": [..]}.
    boxes as classify() takes them (every placed mesh, plants left out by the caller), start / cameras as viewpoints().
    Centre: the main building's; without one, where people stand (the viewpoints' weighted centre), else the play
    zone's middle, else the scene's bounds."""
    why = []
    pts = ([start] if start else []) + [p for _l, p in cameras]
    building = main_building(boxes, play, pts)
    views, skipped = viewpoints(start, list(cameras), boxes, building, play)
    if building is not None:
        why.append(building["why"])
        lo, hi = building["lo"], building["hi"]
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        walk = [(lo[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1]), (hi[0], lo[1])]
    elif views:
        wsum = sum(v["weight"] for v in views)
        cx, cy = sum(v["x"] * v["weight"] for v in views) / wsum, sum(v["y"] * v["weight"] for v in views) / wsum
        why.append(f"no enclosed building: centred where people stand (the weighted centre of {len(views)} viewpoints)")
        walk = []
    elif play:
        cx, cy = (play["min"][0] + play["max"][0]) / 2, (play["min"][1] + play["max"][1]) / 2
        why.append("no enclosed building and no viewpoint: the play zone's middle")
        walk = []
    else:
        real = [b for b in boxes if max(b[2]) <= BACKDROP_CM] or boxes
        lo, hi = _bbox(real) if real else ([0.0] * 3, [0.0] * 3)
        cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
        why.append("no building, viewpoint or play zone: the scene's bounds" if real else "no mesh: the world origin")
        walk = []
    if skipped:
        why.append(f"viewpoints left out: {', '.join(skipped[:6])}" + (" ..." if len(skipped) > 6 else ""))
    g, gwhy = ground_level(building, boxes, views)
    why.append(gwhy)
    h, hwhy = projection_height(views, g, building)
    why.append(hwhy)
    # the walkable area: the building, the play zone, every viewpoint; the scene: every mesh but flat grounds
    walk = walk + [(v["x"], v["y"]) for v in views] + [(cx, cy)]
    if play:
        walk += [(play["min"][0], play["min"][1]), (play["max"][0], play["max"][1]),
                 (play["min"][0], play["max"][1]), (play["max"][0], play["min"][1])]
    far_walk = max(math.hypot(x - cx, y - cy) for x, y in walk) / 100.0
    far_scene = 0.0
    for _l, o, e in boxes:
        if _flat(e):              # a ground plane may run under the dome's rim: the projected ground takes over there
            continue
        dx, dy = abs(o[0] - cx) + e[0], abs(o[1] - cy) + e[1]
        far_scene = max(far_scene, math.hypot(dx, dy) / 100.0)
    want = max(MIN_RADIUS_M, WALK_MARGIN * far_walk, SCENE_MARGIN * far_scene)
    r = min(MAX_RADIUS_M, want)
    note = "" if want <= MAX_RADIUS_M else f"; capped at {MAX_RADIUS_M:g} m (meshes beyond it are hidden by the dome)"
    why.append(f"radius {r:.0f} m: at least {MIN_RADIUS_M:g} m, {WALK_MARGIN:g} x the farthest walkable point "
               f"({far_walk:.0f} m: building, play zone, viewpoints) and {SCENE_MARGIN:g} x the farthest mesh that is not "
               f"a flat ground ({far_scene:.0f} m){note}")
    return {"center": [round(cx / 100.0, 2), round(cy / 100.0, 2)], "radius": round(r, 1),
            "ground_z": round(g / 100.0, 3), "projection_height": h, "why": why}


def resolve(auto: dict, saved: dict | None) -> tuple:
    """(the values to use, the keys the owner overrides). saved = intake "lighting" "backdrop" as the last run left it
    (and the owner may have edited): a value differing from saved["auto"][key] (what WebShip wrote then) is the owner's,
    as tm_hdri's "twinmotion_auto". A record without "auto" (typed in by hand) overrides every value it has."""
    saved = saved if isinstance(saved, dict) else {}
    before = saved.get("auto") if isinstance(saved.get("auto"), dict) else None
    out, mine = {k: auto[k] for k in OVERRIDABLE}, []
    for k in OVERRIDABLE:
        if k not in saved or saved[k] is None:
            continue
        if before is not None and k in before and saved[k] == before[k]:
            continue
        v = saved[k]
        ok = (isinstance(v, (list, tuple)) and len(v) >= 2 and all(isinstance(c, (int, float)) for c in v[:2])) \
            if k == "center" else (isinstance(v, (int, float)) and math.isfinite(v)
                                   and (k == "ground_z" or v > 0))
        if ok:
            out[k] = [float(v[0]), float(v[1])] if k == "center" else float(v)
            mine.append(k)
    return out, mine


def record(auto: dict, used: dict, mine: list, extra_why: list = ()) -> dict:
    """The intake "lighting" "backdrop" record: the values used, the reasoning, and "auto" (what WebShip computed: the
    next run tells the owner's edits from its own by it)."""
    why = list(extra_why) + list(auto["why"])
    if mine:
        why.append("set by hand in intake (kept): " + ", ".join(f"{k} {used[k]}" for k in mine))
    return {**{k: used[k] for k in OVERRIDABLE}, "why": why, "auto": {k: auto[k] for k in OVERRIDABLE}}


def projection_center_cm(used: dict) -> tuple:
    """(x, y, z) cm of the projection centre: the centre, projection_height above the ground."""
    return (used["center"][0] * 100.0, used["center"][1] * 100.0,
            (used["ground_z"] + used["projection_height"]) * 100.0)
