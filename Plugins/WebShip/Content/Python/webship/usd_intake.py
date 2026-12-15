"""USD intake (Docs/PLAN_BLENDER.md, workstream B1, step 1): a USD stage exported from Blender into a new map of the
project, in the shape the rest of WebShip expects of a Datasmith import.

    import_usd(usd_path, map_path, content_path)  the stage into a NEW level (actors, geometry, materials; no skeletal
                                                  animation, no level sequence; identical material slots merged)
    flatten(world, imported)                      every mesh component of the imported actors -> its own Static
                                                  StaticMeshActor (one per instance for an instanced component); the
                                                  USD hierarchy becomes World Outliner folders; lights, cameras and
                                                  skeletal meshes stay their own actors (the rig is listed, not baked)
    lightmap_uvs(meshes, blender_rows)            a lightmap UV channel on every static mesh: the add-on's wsLightmap
                                                  when the sidecar has it (Docs/PLAN_BLENDER_BAKE.md C1), else as the
                                                  Datasmith import makes it (Unreal's USD importer makes none)
    save(map_path)                                the level AND the importer's packages written to disk
    prove(map_path, expected)                     the map loaded from disk in a FRESH editor process and counted

Why each piece exists (spike SB1, Blender's Classroom, 2026-12-13):
- the importer spawns generic Actors holding mesh components; prep, zones and the collision export look for
  StaticMeshActor ("no mesh to build collision from");
- it creates no lightmap UV channel: 30 of 208 meshes got a lightmap, the lightmap audit's black share was 0.158;
- save_current_level() alone wrote an EMPTY map (6 KB); only save_dirty_packages after the flatten wrote the actors.
  So the proof is a reload from disk in another process (a reload in the same process can be served from memory, and
  load_level from Python leaked the old world in an earlier session: Tools/editor/tm_bake_gpu_verify.py).

The pure helpers (names, folders, roles, UV0 state, resolution, proof comparison) run without Unreal:
Tests/test_usd_intake.py. Headless: Tools/editor/usd_import.py, driven by Tools/blender_intake.py.
"""

from __future__ import annotations

import math
import os
import re
import time

try:
    import unreal
except ImportError:              # the pure helpers are tested without Unreal
    unreal = None

CONTENT_ROOT = "/Game/Blender"   # imported assets: /Game/Blender/<name>/...
MAP_ROOT = "/Game/Maps"
FOLDER_ROOT = "Blender"          # World Outliner: Blender/<prim>/<prim>/...

# Lightmap UVs, the values the Datasmith import uses (webship.intake.import_datasmith: min LIGHTMAP_64, max 1024)
LM_MIN_RES = 64                  # build settings min_lightmap_resolution: the packing padding is planned for it
LM_MAX_RES = 1024
LM_DENSITY = 16.0                # texels per metre of sqrt(surface): the asset's own light_map_resolution, a starting
                                 # point only (the lighting step sizes each component from its area and the profile)

# UV0 that cannot carry a lightmap: a Blender mesh exported without a UV map comes in with UV0 all at (0, 0)
UV_AREA_EPS = 1e-9               # total UV area under this: collapsed
COLLAPSED_SHARE = 0.5            # or this share of the real (non-degenerate) triangles with no UV area
TRI_M2_EPS = 1e-10               # a triangle under this in 3D is degenerate (bake_rules' degenerate_share)

KEEP_CLASSES = ("LightComponentBase", "CameraComponent", "SkeletalMeshComponent")


# ---------------------------------------------------------------- pure helpers (no Unreal)

def name_for(usd_path: str) -> str:
    """Map / content name from the file: classroom.usdc -> Classroom (letters, digits, _ only)."""
    stem = os.path.splitext(os.path.basename(usd_path))[0]
    stem = re.sub(r"[^0-9A-Za-z_]+", "_", stem).strip("_") or "Scene"
    return stem[:1].upper() + stem[1:]


def default_paths(name: str) -> tuple[str, str]:
    """(map, content folder) for a scene name."""
    return f"{MAP_ROOT}/{name}", f"{CONTENT_ROOT}/{name}"


def replace_files(project_dir: str, map_path: str, content_path: str) -> list:
    """The files and folder a re-import replaces, on disk (the editor CLOSED): the map, its built data, the content
    folder. Only /Game paths; the content folder must be under CONTENT_ROOT (never /Game itself or another tree)."""
    if not map_path.startswith("/Game/") or not content_path.startswith(CONTENT_ROOT + "/"):
        raise ValueError(f"replace only under /Game/... and {CONTENT_ROOT}/...: {map_path}, {content_path}")
    content = os.path.join(project_dir, "Content")
    rel_map = map_path[len("/Game/"):].replace("/", os.sep)
    rel_dir = content_path[len("/Game/"):].strip("/").replace("/", os.sep)
    return [os.path.join(content, rel_map + ".umap"), os.path.join(content, rel_map + "_BuiltData.uasset"),
            os.path.join(content, rel_dir)]


def clean_part(s: str) -> str:
    """One World Outliner folder level: no slash (it would make a sub-folder), no empty name."""
    s = re.sub(r"[/\\]+", "_", str(s)).strip()
    return s or "_"


def folder_for(chain: list, root: str = FOLDER_ROOT) -> str:
    """World Outliner folder of a flattened mesh from its ancestors' names (top first)."""
    return "/".join([root] + [clean_part(c) for c in chain])


def unique_labels(labels: list) -> list:
    """Labels made unique in order: the second 'chair' becomes 'chair_2' (the glTF export and the reports name actors
    by label; two equal labels are two equal node names)."""
    seen: dict = {}
    taken = set(labels)
    out = []
    for lab in labels:
        n = seen.get(lab, 0) + 1
        seen[lab] = n
        if n == 1:
            out.append(lab)
            continue
        k = n
        while f"{lab}_{k}" in taken:
            k += 1
        new = f"{lab}_{k}"
        taken.add(new)
        out.append(new)
    return out


def actor_role(component_classes: list) -> str:
    """What happens to an imported actor, from its components' class names (and their bases):
    "keep" (a light, a camera or a skeletal mesh: stays its own actor), "flatten" (static mesh components only: they
    become StaticMeshActors and it goes), "drop" (nothing to keep: a USD Xform that only held others)."""
    names = set(component_classes)
    if any(k in names for k in KEEP_CLASSES):
        return "keep"
    if "StaticMeshComponent" in names:
        return "flatten"
    return "drop"


def _uv_tri_area(q) -> float:
    return abs((q[2] - q[0]) * (q[5] - q[1]) - (q[4] - q[0]) * (q[3] - q[1])) / 2


def _tri_m2(p) -> float:
    ux, uy, uz = p[3] - p[0], p[4] - p[1], p[5] - p[2]
    vx, vy, vz = p[6] - p[0], p[7] - p[1], p[8] - p[2]
    return 0.5 * ((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2) ** 0.5 / 1e4


def uv0_state(uvs: list, pos: list | None = None) -> str:
    """'ok', 'collapsed' (UV0 exists but has no area: no layout to build lightmap UVs from) or 'none' (no triangle
    read). uvs: per triangle (u0, v0, u1, v1, u2, v2); pos: per triangle 9 floats in cm (optional): degenerate 3D
    triangles do not count either way. NaN / infinite UVs are collapsed."""
    if not uvs:
        return "none"
    total = 0.0
    real = flat = 0
    for i, q in enumerate(uvs):
        if any(x != x or x in (float("inf"), float("-inf")) for x in q):
            return "collapsed"
        a = _uv_tri_area(q)
        total += a
        if pos is not None and i < len(pos) and _tri_m2(pos[i]) <= TRI_M2_EPS:
            continue
        real += 1
        if a <= UV_AREA_EPS:
            flat += 1
    if total <= UV_AREA_EPS:
        return "collapsed"
    if real and flat / real >= COLLAPSED_SHARE:
        return "collapsed"
    return "ok"


def surface_m2(pos: list) -> float:
    return sum(_tri_m2(p) for p in pos)


def lightmap_res(area_m2: float, density: float = LM_DENSITY, lo: int = LM_MIN_RES, hi: int = LM_MAX_RES) -> int:
    """The asset's light_map_resolution: density x sqrt(surface), the nearest power of 2, within [lo, hi]."""
    want = density * math.sqrt(max(0.0, area_m2))
    res = lo
    while res < hi and res * math.sqrt(2) < want:
        res *= 2
    return max(lo, min(hi, res))


def lightmap_channel(n_source_uv_sets: int) -> int:
    """The channel the lightmap UVs go to: after the source's own UV sets (never over a texture UV set), at least 1."""
    return max(1, int(n_source_uv_sets or 0))


def share(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


# Lightmap UVs made in Blender (Docs/PLAN_BLENDER_BAKE.md C1): the add-on's wsLightmap UV set, recorded per mesh prim
# name in the sidecar's "lightmaps" block (Tools/blender/webship_export/lightmap_uv.py). The intake then USES that
# channel (no generation), with the add-on's resolution, so Lightmass, Cycles and the web export bake one layout.
LM_UV_SET = "wsLightmap"
LM_AREA_TOL = 0.02               # the channel's UV area against the sidecar's (relative), plus LM_AREA_ABS
LM_AREA_ABS = 1e-4
LM_RANGE_TOL = 1e-3
LM_FLOOR_TAG = "WebShip.LightmapMin"   # asset metadata: the smallest resolution the layout was packed for (its margins);
                                       # lighting._lightmap_density never lights the mesh under it


def blender_lightmap_rows(sidecar: dict | None, enabled: bool = True) -> dict:
    """The sidecar's lightmap rows {mesh prim name: row} (empty without the block, or when intake lighting
    blender_lightmap_uvs is false: then every mesh is generated as before C1)."""
    lm = (sidecar or {}).get("lightmaps") if enabled else None
    if not isinstance(lm, dict) or lm.get("uv_set", LM_UV_SET) != LM_UV_SET:
        return {}
    return {k: v for k, v in (lm.get("meshes") or {}).items() if isinstance(v, dict) and v.get("res")}


def lightmap_path_index(rows: dict) -> dict:
    """{prim path: row key} from the rows' "prims" (every path that shows the mesh: the mesh prim, its Xform, instance
    proxies included; Tools/blender/webship_export/lightmap_uv.check_stage)."""
    out: dict = {}
    for k, r in rows.items():
        for p in r.get("prims") or ():
            out[p] = k
    return out


def lightmap_row_for(prim_paths: list, asset_name: str, rows: dict, index: dict | None = None) -> tuple:
    """(row key, row, why) of the sidecar row of an imported mesh, else (None, None, why). By the prim paths the
    importer records in the asset's UsdMeshAssetUserData (the Xform it collapsed the mesh into, or the mesh prim)
    through the rows' path index; then by the paths' last part (a mesh prim's name is the Blender mesh's, sanitised),
    then by the asset name (the importer's "SM_<prim name>"). Paths that lead to TWO rows: the importer merged two
    Blender meshes into one asset, whose wsLightmap layouts overlap: no row (generated as before)."""
    index = lightmap_path_index(rows) if index is None else index
    keys = {index[p] for p in prim_paths or () if p in index}
    if len(keys) > 1:
        # the importer reuses ONE asset for identical mesh prims (its hash covers the UVs too): eight frozen copies of
        # a blind with the same layout are fine (one row for all: the largest res, the smallest res_min); different
        # layouts would mean merged meshes, whose layouts overlap
        rs = [rows[k] for k in sorted(keys)]
        a0 = float(rs[0].get("uv_area") or 0)
        if a0 > 0 and all(abs(float(r.get("uv_area") or 0) - a0) <= max(LM_AREA_TOL * a0, LM_AREA_ABS) for r in rs):
            k = sorted(keys)[0]
            return k, dict(rs[0], res=max(int(r["res"]) for r in rs),
                           res_min=min(int(r.get("res_min") or r["res"]) for r in rs)), None
        return None, None, f"one asset from {len(keys)} Blender meshes ({sorted(keys)[:4]}): their layouts overlap"
    if keys:
        k = keys.pop()
        return k, rows[k], None
    for p in prim_paths or ():
        name = str(p).rsplit("/", 1)[-1]
        if name in rows:
            return name, rows[name], None
    n = asset_name or ""
    for cand in (n, n[3:] if n.startswith("SM_") else None):
        if cand and cand in rows:
            return cand, rows[cand], None
    return None, None, None


def uv_stats(uvs: list) -> dict:
    """{"area", "lo", "hi"} of a UV channel's triangles ((u0, v0, u1, v1, u2, v2) each): the total UV area and the
    bounds. Unreal flips V on import (v -> 1 - v): neither changes."""
    area, lo, hi = 0.0, [math.inf, math.inf], [-math.inf, -math.inf]
    for q in uvs:
        area += _uv_tri_area(q)
        for k in (0, 2, 4):
            lo = [min(lo[0], q[k]), min(lo[1], q[k + 1])]
            hi = [max(hi[0], q[k]), max(hi[1], q[k + 1])]
    if not uvs:
        lo, hi = [0.0, 0.0], [0.0, 0.0]
    return {"area": area, "lo": lo, "hi": hi}


def row_areas(row: dict) -> list:
    """The wsLightmap UV areas a row accepts: every distinct one the written stage holds ("uv_areas": a mesh shared by
    objects written with different modifiers, lightmap_uv.stage_area_row), else its "uv_area"."""
    out = [float(a) for a in (row.get("uv_areas") or []) if a]
    return out or ([float(row["uv_area"])] if row.get("uv_area") else [])


def area_gap(a: float, row: dict) -> float:
    """Distance from a channel's UV area to the nearest area the row accepts (inf without one)."""
    return min((abs(a - w) for w in row_areas(row)), default=math.inf)


def uv_matches(st: dict, row: dict) -> bool:
    """Is this channel the add-on's lightmap layout? Inside 0..1 and a UV area the written stage holds."""
    a = st.get("area", 0.0)
    in_range = min(st["lo"]) >= -LM_RANGE_TOL and max(st["hi"]) <= 1 + LM_RANGE_TOL
    return in_range and any(w > 0 and abs(a - w) <= max(LM_AREA_TOL * w, LM_AREA_ABS) for w in row_areas(row))


def pick_lightmap_channel(stats: list, row: dict) -> tuple:
    """(channel, why) of the wsLightmap layout among a mesh's source UV channels (stats: uv_stats per channel). The
    add-on predicts the channel (row "channel": Unreal's importer sorts the UV primvars by name, so `st` is 0 and
    wsLightmap after it); the prediction is used only when that channel's area and range match, else
    the matching channel closest in area; never channel 0 (the texture UVs). (None, why) when none matches: the mesh is
    then generated as before."""
    cands = [i for i, st in enumerate(stats) if i >= 1 and uv_matches(st, row)]
    if not cands:
        seen = ", ".join(f"{i}: {st['area']:.4f}" for i, st in enumerate(stats))
        return None, f"no UV channel with the {LM_UV_SET} area {row.get('uv_area')} inside 0..1 (channels {seen})"
    want = row.get("channel")
    if want in cands:
        return want, None
    best = min(cands, key=lambda i: area_gap(stats[i]["area"], row))
    return best, f"channel {best}, not the predicted {want}"


def proof_problems(expected: dict, got: dict) -> list:
    """Why the level read back from disk is not the one saved ([] = proven). expected: the import session's counts
    (static_mesh_actors, lightmap_ready); got: the same keys counted after the reload, plus mesh_components_left
    (mesh components on actors that are not StaticMeshActors: the flatten did not stick)."""
    out = []
    sma_want, sma_got = int(expected.get("static_mesh_actors", 0)), int(got.get("static_mesh_actors", 0))
    if sma_got == 0:
        out.append("no StaticMeshActor in the saved map (the importer's actors were not written)")
    elif sma_got != sma_want:
        out.append(f"{sma_got} StaticMeshActors on disk, {sma_want} saved")
    if got.get("mesh_components_left"):
        out.append(f"{got['mesh_components_left']} mesh components still on non-StaticMeshActor actors")
    lm_want, lm_got = int(expected.get("lightmap_ready", 0)), int(got.get("lightmap_ready", 0))
    if lm_got < lm_want:
        out.append(f"{lm_got} meshes with a lightmap UV channel on disk, {lm_want} in the import session")
    return out


# ---------------------------------------------------------------- the sidecar: lights, roles, sounds (pure)
#
# webship_blender.json (schema 1, Tools/blender/webship_export/sidecar.py) travels beside the .usdc. The USD carries
# Blender's lamp numbers literally (a 60 W point is "19.1 nits", the sun "0.25 lux"), so the lights are converted
# from the sidecar's Blender units, one table (LIGHT TABLE below).

SIDECAR_NAME = "webship_blender.json"
SIDECAR_SCHEMA = 1
ROLE_TAG_PREFIX = "webship-role-"          # actor tags, as "webship-audio" / "webship-fx" (effects.py)
ROLES = ("hide", "glass", "vegetation", "people", "grabbable", "backdrop")

# LIGHT TABLE (BD2, Docs/PLAN_BLENDER.md). Blender's lamp numbers are RADIOMETRIC: watts for point / spot / area
# (the whole sphere's worth for a point AND for a spot, whose cone is only a mask) and W/m2 for the sun. Sources:
#   Blender's own glTF exporter (io_scene_gltf2, blender/com/conversion.py: PBR_WATTS_TO_LUMENS = 683, "industry
#   convention, biological peak at 555nm, scientific standard as part of SI candela definition"; blender/exp/lights.py):
#     sun   lux = W/m2 x 683           (lights.py: "W/m^2 in Blender to lm/m^2 for GLTF/KHR_lights_punctual", x683 in SPEC)
#     point candela = W / (4 pi) x 683  = lumens / (4 pi), so lumens = W x 683
#     spot  the same as a point ("In Blender, points are omnidirectional W, and spots are specified as if they're
#           points"): candela = W / (4 pi) x 683, whatever the cone
#   and its COMPAT mode, which leaves the 683 out (candela = W / (4 pi), i.e. lumens = W, lux = W/m2).
# Three conventions, picked by intake "lighting" "blender_light_units" (lumens per Blender watt, and lux per W/m2):
#   "sun_matched" (DEFAULT) = ratio-preserving: every lamp keeps its PHYSICAL relation to Blender's own sun (SPEC's x683
#       is a common factor), rescaled so that Blender's sun lands on WebShip's sun. k = webship_sun_lux /
#       (blender_sun_W_m2 x 683); lamp lumens = W x 683 x k = W x webship_sun_lux / blender_sun_W_m2. WebShip's sun is
#       3.14 lux (a white diffuse reads 1.0 under manual exposure), a real day sun is ~100 000 lux, so the whole scene
#       is dimmed by one factor the way WebShip already dims its sky; a lamp stays as bright against the sun as the
#       artist made it. webship_sun_lux = intake "lighting" "sun_intensity" (what the lighting preset last set; the day
#       and the dusk presets), else DEFAULTS 3.14; a preset with no sun (night, 0) uses 3.14 too (a zero sun would zero the
#       lamps). It is read AT IMPORT: the preset is applied later by tm-step lighting, so changing the preset's sun
#       afterwards needs a re-import (the rule is stored in intake.json "blender_lights"). No sun in the .blend: Blender's
#       sun is taken as REFERENCE_SUN_W_M2 = 3 W/m2 (a typical Blender daylight), reported as a fallback.
#   "spec" = SPEC: x683 (photometric reading): a 60 W point is 41 000 lm, 3 000 cd, 450 times WebShip's 3.14 lux sun, so
#       it white-clips every interior; for a scene whose sun is also set physically (keep_blender_sun) and an exposure
#       set by hand.
#   "scene" = COMPAT: x1 (lumens = W, lux = W/m2): Blender's watts as the scene-referred unit, no relation to the
#       sun.
# UNREAL units (set explicitly, never inherited from the importer's "nits"): LUMENS for point / spot / rect, lux for
# the directional light. Unreal's own lumen -> candela rules are not Blender's:
#   point  UE: candela = lumens / (4 pi)                                   same as Blender's
#   spot   UE: candela = lumens / (2 pi (1 - cos(outer cone half angle))): the flux is spread over the cone, so the
#          lumens that keep Blender's candela (W/(4 pi) x k) are  W x k x (1 - cos(outer half angle)) / 2
#   rect   UE: luminance = lumens / (pi x area), a Lambertian emitter; Cycles' area light is Lambertian too, its W is
#          taken as the total flux (an assumption, within half a stop of Cycles' own factor)
WATTS_TO_LUMENS = {"scene": 1.0, "spec": 683.0}      # "sun_matched" computes its own (light_scale)
LIGHT_UNITS = ("sun_matched", "spec", "scene")
LIGHT_UNITS_DEFAULT = "sun_matched"
REFERENCE_SUN_W_M2 = 3.0          # Blender's sun when the .blend has none
WEBSHIP_SUN_LUX = 3.14            # lighting.DEFAULTS sun_intensity (the day preset)
ATTEN_LUX = 0.01                  # attenuation radius: where the peak candela falls to this many lux (invisible)
ATTEN_MIN_CM, ATTEN_MAX_CM = 100.0, 10000.0
SPOT_MAX_HALF_DEG = 80.0          # Unreal's outer cone limit
LIGHT_KINDS = {"POINT": "point", "SPOT": "spot", "AREA": "rect", "SUN": "sun"}

DEFAULT_RADIUS_M = 15.0           # a speaker whose distance_max is Blender's "no limit" (3.4e38)
MAX_RADIUS_M = 1000.0


def srgb8(c: float) -> int:
    """Linear 0..1 -> the sRGB byte Unreal's FColor light colour holds (it decodes it with the sRGB curve)."""
    c = max(0.0, min(1.0, float(c)))
    v = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return int(round(max(0.0, min(1.0, v)) * 255))


def light_scale(units: str, rows: dict, webship_sun_lux: float | None = None) -> dict:
    """Lumens per Blender watt (and lux per W/m2) for a convention: {"units", "per_watt", "blender_sun_w_m2",
    "webship_sun_lux", "fallback": None | "no_sun" | "no_webship_sun"}. rows: the sidecar `lights`. The strongest SUN row
    is Blender's sun (a scene with several suns is lit by the strongest as the reference)."""
    if units not in LIGHT_UNITS:
        raise ValueError(f"light units {units!r}: one of {list(LIGHT_UNITS)}")
    out = {"units": units, "blender_sun_w_m2": None, "webship_sun_lux": None, "fallback": None}
    if units != "sun_matched":
        out["per_watt"] = WATTS_TO_LUMENS[units]
        return out
    sun = max([float(r.get("power_w") or 0.0) for r in (rows or {}).values() if r.get("type") == "SUN"] or [0.0])
    if sun <= 0:
        sun, out["fallback"] = REFERENCE_SUN_W_M2, "no_sun"
    ws = float(webship_sun_lux or 0.0)
    if ws <= 0:
        ws, out["fallback"] = WEBSHIP_SUN_LUX, out["fallback"] or "no_webship_sun"
    out.update(blender_sun_w_m2=sun, webship_sun_lux=ws, per_watt=ws / sun)
    return out


# ---------------------------------------------------------------- Blender's sky (keep_blender_sun: the same lights)
#
# Docs/PLAN_BLENDER_BAKE.md 6c. With intake "lighting" "keep_blender_sun", the Lightmass bake must see the lights Cycles
# sees: Blender's sun as the artist aimed it (hdri.apply aims only WebShip's WS_* suns, suns_to_aim) and the sky from
# Blender's WORLD, not WebShip's preset HDRI. The world comes from the sidecar's "world" row (the add-on's
# sidecar.world_entry: colour x strength, or an equirectangular image x strength), stored at import in intake.json
# "blender_lights" "world"; intake "lighting" "blender_sky" (same keys) overrides it by hand. It becomes a Static
# SkyLight whose cubemap holds Blender's radiance and whose intensity is strength x per_watt: the SAME factor
# sun_matched gives every lamp (light_scale), so the sky keeps its relation to the sun and the lamps. Why one factor
# fits both: a Cycles sun of E W/m2 lights a white Lambertian surface to E / pi (measured: 0.3183 for E = 1) and a world
# of radiance L to L; Unreal's sun of E x k lux gives E x k / pi nits and a sky light of intensity k over a cubemap of L
# gives L x k nits. Every Unreal pixel is then k times the Cycles one (k = per_watt; 3.14 for the Classroom).
# A black world (strength or colour 0) is "none": no sky light at all, as in Cycles.
# Cycles' window-portal trick (a camera-invisible emissive plane in each window hole, Blender's Classroom
# "dayLight_portal") has no Lightmass equivalent; the approximation is a "blender_sky" whose image is the radiance the
# portal emits (Tools/compare_bakes/portal_sky.py renders it) with Lightmass portals on the window openings ("portals":
# true; "portal_boxes_m", the portal planes' boxes portal_sky.py prints, puts them exactly where Blender's portals are,
# else hdri.wall_openings looks for holes in the outer walls: it finds none behind the Classroom's venetian blinds):
# the sky light then enters through the openings, as the portal's emission does. What differs: the sky light
# reaches every opening of the building (not only the planes the artist placed), and its lower half lights from below
# the horizon too (lower_hemisphere_is_black off, like the portal's below-horizon emission).
SKY_KINDS = ("none", "color", "hdri")
# Blender's equirect lookup and Unreal's dome start their azimuth a quarter turn apart (Docs/PLAN_BLENDER_BAKE.md, X3).
# Cycles samples an Environment Texture at u = 0.5 - atan2(y, x) / 2pi of the direction after the Mapping node (a POINT
# Z rotation adds to the azimuth); hdri.py's dome samples u = 0.5 + atan2(X, -Y) / 2pi of the view direction turned by
# -Rotation, Unreal's axes being Blender's (x, -y, z). Equal for every direction when Rotation = Blender's turn + 90.
# Passed unchanged (before 2026-12-14) the Pavilion garden's sky stood 90 deg off in Unreal's dome and the viewer
# (measured on the four reference renders: the clouds of the viewer's sky matched the render's at a 90 deg turn).
BLENDER_TO_DOME_DEG = 90.0


def dome_rotation(blender_turn_deg: float) -> float:
    """hdri.apply's Rotation (Unreal's dome, lights.json sky.rotation_deg) for a Blender world turned blender_turn_deg
    about Z (its Mapping node's Z rotation, POINT type: sidecar.world_entry's rotation_deg). Wrapped to (-180, 180]. Pure."""
    d = (float(blender_turn_deg) + BLENDER_TO_DOME_DEG) % 360.0
    return round(d - 360.0 if d > 180.0 else d, 6)


def blender_sky(lighting: dict | None, blender_lights: dict | None) -> dict | None:
    """The sky the lighting step gives a keep_blender_sun scene, or None (no world known: WebShip's sky stays, as
    before). Source: intake "lighting" "blender_sky" (by hand) over intake "blender_lights" "world" (the sidecar's, at
    import). Returns {"kind": none|color|hdri, "color", "hdri", "strength", "per_watt", "intensity" (the SkyLight's),
    "rotation_deg" (as given), "dome_rotation_deg" (Unreal's dome Rotation: the world's turn + 90, dome_rotation; a
    hand-set blender_sky's number unchanged), "portals" (None = the intake's "portals" key decides), "origin", "why"}. Pure."""
    lighting, blender_lights = lighting or {}, blender_lights or {}
    if not lighting.get("keep_blender_sun"):
        return None
    own = lighting.get("blender_sky")
    src, origin = (own, 'intake "lighting" "blender_sky"') if own else (blender_lights.get("world"), "Blender's world (sidecar)")
    if not src:
        return None
    if src.get("kind") == "complex" and not src.get("hdri"):
        return None                                 # a node tree the add-on could not read: nothing to reproduce
    per_watt = float(blender_lights.get("per_watt") or 1.0)
    strength = max(0.0, float(src.get("strength", 1.0)))
    color = [max(0.0, float(c)) for c in (src.get("color") or [1.0, 1.0, 1.0])[:3]]
    hdri = src.get("hdri") or None
    if strength <= 0 or (not hdri and max(color) <= 0):
        kind = "none"
    else:
        kind = "hdri" if hdri else "color"
    out = {"kind": kind, "color": color, "hdri": hdri, "strength": strength, "per_watt": per_watt,
           "intensity": round(strength * per_watt, 6) if kind != "none" else 0.0,
           "rotation_deg": float(src.get("rotation_deg") or 0.0),
           # the world's Mapping turn is in Blender's frame; a hand-set "blender_sky" (portal_sky.py's render, whose
           # camera looks along Blender +Y = Unreal's -Y, the dome's u = 0.5) keeps its number as the dome's Rotation
           "dome_rotation_deg": float(src.get("rotation_deg") or 0.0) if own else dome_rotation(src.get("rotation_deg") or 0.0),
           "portals": src.get("portals"),
           "portal_boxes_m": src.get("portal_boxes_m") or [], "origin": origin}
    out["why"] = (f"{origin}: " + ("black (strength or colour 0): no sky light, as in Cycles" if kind == "none" else
                                   f"{'image ' + str(hdri) if hdri else 'colour ' + str([round(c, 4) for c in color])} x "
                                   f"strength {strength:g}; SkyLight intensity {out['intensity']:g} = strength x "
                                   f"{per_watt:g} (the lamps' per_watt)"))
    return out


def portal_boxes_cm(boxes_m: list) -> list:
    """Blender portal emitters' world boxes ({"lo", "hi"} in Blender metres, Z up: portal_sky.py prints them; intake
    "blender_sky" "portal_boxes_m") -> hdri.place_portals boxes in Unreal cm: [(lo, hi, area m2)]. The frame is the USD
    import's: (x, -y, z) x 100. The area is the box's two largest sides (a portal plane is flat). Pure."""
    out = []
    for b in boxes_m or []:
        lo = [float(b["lo"][0]) * 100.0, -float(b["hi"][1]) * 100.0, float(b["lo"][2]) * 100.0]
        hi = [float(b["hi"][0]) * 100.0, -float(b["lo"][1]) * 100.0, float(b["hi"][2]) * 100.0]
        sides = sorted(hi[i] - lo[i] for i in range(3))
        out.append((lo, hi, round(sides[1] * sides[2] / 1e4, 3)))
    return out


def suns_to_aim(labels: list, keep_suns: bool) -> list:
    """Which directional lights hdri.apply aims at the HDRI's sun, by label: all of them, or with keep_suns (intake
    keep_blender_sun) only WebShip's own (WS_*): Blender's sun keeps the artist's aim. Pure."""
    return [l for l in labels if not keep_suns or str(l).startswith("WS_")]


def constant_hdr(color, width: int = 64, height: int = 32) -> bytes:
    """A Radiance .hdr (RGBE, uncompressed scanlines) of one linear colour: the cubemap of a plain-colour Blender world
    (the SkyLight needs an image; its intensity carries the strength). Pure."""
    import math as _m
    r, g, b = (max(0.0, float(c)) for c in list(color)[:3])
    v = max(r, g, b)
    if v < 1e-32:
        px = bytes(4)
    else:
        m, e = _m.frexp(v)                           # v = m * 2**e, 0.5 <= m < 1
        f = m * 256.0 / v
        px = bytes((min(255, int(r * f)), min(255, int(g * f)), min(255, int(b * f)), e + 128))
    head = f"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y {int(height)} +X {int(width)}\n".encode("ascii")
    return head + px * (int(width) * int(height))


def convert_light(row: dict, units: str = "scene", per_watt: float | None = None) -> dict:
    """One sidecar `lights` row (Blender units) -> what to set on the Unreal light, per the LIGHT TABLE above
    (per_watt: lumens per W, from light_scale; or the plain table value of `units`).

    Returns {"kind": point|spot|rect|sun, "units": "lumens"|"lux", "intensity", "color": [r, g, b] sRGB bytes,
    "peak_cd" (peak candela, for the radius), "attenuation_cm" and per kind: "source_radius_cm" (point, spot),
    "outer_cone_deg" / "inner_cone_deg" (spot; Unreal's are HALF angles), "width_cm" / "height_cm" (rect),
    "source_angle_deg" (sun)}. A colour component above 1 (Blender allows it) is folded into the intensity."""
    if per_watt is None:
        if units not in WATTS_TO_LUMENS:
            raise ValueError(f"light units {units!r}: one of {sorted(WATTS_TO_LUMENS)} (sun_matched needs per_watt: light_scale)")
        per_watt = WATTS_TO_LUMENS[units]
    kind = LIGHT_KINDS.get(row.get("type"))
    if kind is None:
        raise ValueError(f"light type {row.get('type')!r}")
    k = float(per_watt)
    col = [max(0.0, float(c)) for c in (row.get("color") or [1, 1, 1])[:3]]
    boost = max(1.0, max(col))
    col = [c / boost for c in col]
    flux = max(0.0, float(row.get("power_w") or 0.0)) * k * boost       # lumens (point, area) or lux (sun)
    out = {"kind": kind, "color": [srgb8(c) for c in col]}
    size = row.get("size")
    if kind == "sun":
        out.update(units="lux", intensity=flux, source_angle_deg=float(size or 0.0))
        return out
    out["units"] = "lumens"
    if kind == "point":
        out.update(intensity=flux, peak_cd=flux / (4 * math.pi), source_radius_cm=100.0 * float(size or 0.0))
    elif kind == "spot":
        half = min(SPOT_MAX_HALF_DEG, max(1.0, float(row.get("spread_deg") or 90.0) / 2))
        c = math.cos(math.radians(half))
        blend = min(1.0, max(0.0, float(row.get("spot_blend") or 0.0)))
        # Blender's smooth edge runs from cos(half) up to cos(half) + (1 - cos(half)) x blend in the cosine of the angle
        inner = math.degrees(math.acos(min(1.0, c + (1 - c) * blend)))
        out.update(intensity=flux * (1 - c) / 2, peak_cd=flux / (4 * math.pi), source_radius_cm=100.0 * float(size or 0.0),
                   outer_cone_deg=half, inner_cone_deg=min(inner, half))
    else:
        w, h = (size if isinstance(size, (list, tuple)) else (size, size)) if size is not None else (0.1, 0.1)
        out.update(intensity=flux, peak_cd=flux / math.pi, width_cm=100.0 * float(w), height_cm=100.0 * float(h))
    out["attenuation_cm"] = round(max(ATTEN_MIN_CM, min(ATTEN_MAX_CM, 100.0 * math.sqrt(out["peak_cd"] / ATTEN_LUX))), 1)
    return out


def strip_suffix(name: str) -> str:
    """'blackBoard_light_0' -> 'blackBoard_light': the importer's unique-name counter on a component name."""
    return re.sub(r"_\d+$", "", name)


def prim_candidates(parts: list, label: str | None = None) -> list:
    """The USD prim paths an imported actor can be: its folder / ancestor names (top first: the Blender/<stage> levels
    included; a suffix of the list is the prim path) plus its own label. The importer names a component after its
    prim, adding '_0' where two collide ('blackBoard_light_0' for the prim 'blackBoard_light'), so each suffix is
    also offered with the counter taken off the last ancestor, off all ancestors, off the label (a flattened mesh
    component is named 'door_window_0' for the prim 'door_window'), and off every part. As-named candidates first."""
    parts = [clean_part(p) for p in parts] + ([clean_part(label)] if label else [])
    fixes = (lambda p: p,                                                       # as named
             lambda p: p[:-2] + [strip_suffix(p[-2])] + p[-1:] if len(p) > 1 else p,   # the last ancestor's counter off
             lambda p: [strip_suffix(x) for x in p[:-1]] + p[-1:],               # every ancestor's
             lambda p: p[:-1] + [strip_suffix(p[-1])],                           # the label's (a mesh named 'door_window_0')
             lambda p: [strip_suffix(x) for x in p])                             # all of them
    out = []
    for fix in fixes:
        for k in range(len(parts)):
            cand = "/" + "/".join(fix(parts[k:]))
            if cand not in out:
                out.append(cand)
    return out


def match_prim(parts: list, label: str | None, known) -> str | None:
    """The first of prim_candidates(parts, label) that is in `known` (a set / dict of sidecar prim paths), else None.
    Candidates are tried with the longest suffix FIRST within each rule, so '/root/ceilingLamp_005/Point_001_9/Point'
    wins over a shorter tail."""
    for cand in prim_candidates(parts, label):
        if cand in known:
            return cand
    return None


def match_lights(actors: list, rows: dict) -> dict:
    """actors: [(key, folder parts, label)] of the imported light actors; rows: the sidecar `lights`. Each row has a
    data prim ('prim') and its Xform ('xform'); an actor matches by either. A row goes to ONE actor.
    Returns {"pairs": {key: row name}, "actors_without_row": [key], "rows_without_actor": [row name]}."""
    known: dict = {}
    for name, r in rows.items():
        for pp in (r.get("prim"), r.get("xform")):
            if pp:
                known.setdefault(pp, name)
    pairs, taken, without = {}, set(), []
    for key, parts, label in actors:
        hit = None
        for cand in prim_candidates(parts, label):
            n = known.get(cand)
            if n is not None and n not in taken:
                hit = n
                break
        if hit is None:
            without.append(key)
        else:
            pairs[key] = hit
            taken.add(hit)
    return {"pairs": pairs, "actors_without_row": without,
            "rows_without_actor": [n for n in rows if n not in taken]}


def role_for_parts(parts: list, objects: dict) -> tuple:
    """(role, sidecar prim path) of a flattened mesh from its ancestor names + label (top first), else (None, None).
    The sidecar lists the OBJECT'S Xform ('/root/desk'); the flattened mesh sits at or below it ('/root/desk/Cube'),
    and an instance object's role covers everything its instance brings, so the nearest ancestor-or-self in
    `objects` wins (longest path). Same name rules as prim_candidates."""
    for cand in prim_candidates(parts[:-1], parts[-1]):
        segs = cand.split("/")
        for n in range(len(segs), 1, -1):
            q = "/".join(segs[:n])
            if q in objects:
                return objects[q].get("role"), q
    return None, None


def blender_to_ue_cm(pos_m: list) -> list:
    """Blender (Z up, right-handed, metres) -> Unreal (Z up, left-handed, cm): X forward stays, Y flips (the USD importer
    does the same: Blender's camera at (2.576, -4.466, 1.094) m is Unreal's (257.6, 446.6, 109.4) cm)."""
    return [round(pos_m[0] * 100.0, 3), round(-pos_m[1] * 100.0, 3), round(pos_m[2] * 100.0, 3)]


def radius_m(distance_max) -> float:
    """A speaker's audible radius from Blender's distance_max (the distance past which its volume stops falling; the
    default is 3.4e38, i.e. unset: then the viewer's default radius)."""
    try:
        d = float(distance_max)
    except (TypeError, ValueError):
        return DEFAULT_RADIUS_M
    return round(d, 3) if 0 < d <= MAX_RADIUS_M else DEFAULT_RADIUS_M


def sound_plan(sounds: list, taken_ids: set | None = None) -> list:
    """The sidecar `sounds` (Blender Speaker objects) -> one row per speaker, ready to copy and to write as an
    effects.json "audio" row (tmsounds.audio_row contract): {"name", "id" (the file's name, unique), "src" (the
    sidecar's relative path or None), "file": "audio/<id><ext>" or None, "position_cm" (Unreal), "volume",
    "radius_m", "pitch"}. A speaker without a sound keeps its row with file None (reported, like a sound missing from
    Twinmotion's cache). Two speakers on one file share one copy."""
    ids = set(taken_ids or ())
    by_src: dict = {}
    rows = []
    for sp in sounds:
        src = sp.get("file")
        fid = None
        if src:
            if src in by_src:
                fid = by_src[src]
            else:
                stem, ext = os.path.splitext(os.path.basename(src))
                base = re.sub(r"[^A-Za-z0-9_]+", "_", stem).strip("_") or "sound"
                fid, k = base, 2
                while fid + ext.lower() in ids:
                    fid, k = f"{base}_{k}", k + 1
                ids.add(fid + ext.lower())
                by_src[src] = fid
        pos = sp.get("position_m") or sp.get("position") or [0, 0, 0]
        ext = os.path.splitext(src or "")[1].lower()
        rows.append({"name": sp.get("name") or "Speaker", "id": fid, "src": src,
                     "file": f"audio/{fid}{ext}" if fid else None,
                     "position_cm": blender_to_ue_cm(pos), "volume": round(float(sp.get("volume", 1.0)), 4),
                     "radius_m": radius_m(sp.get("distance_max")), "pitch": sp.get("pitch")})
    return rows


def load_sidecar(usd_path: str, explicit: str | None = None):
    """(path, sidecar dict) of the USD's webship_blender.json (beside it, or `explicit`), or (path or None, None) when
    there is none. Raises on a file that is not schema 1: a newer export must not be read as if it were this one."""
    import json
    path = explicit or os.path.join(os.path.dirname(os.path.abspath(usd_path)), SIDECAR_NAME)
    if not os.path.isfile(path):
        return (None, None)
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if data.get("schema") != SIDECAR_SCHEMA:
        raise ValueError(f"{path}: sidecar schema {data.get('schema')!r}, this intake reads {SIDECAR_SCHEMA}")
    return path, data



# ---------------------------------------------------------------- Unreal

def _class_names(obj) -> list:
    """The class of obj and its bases, by name (StaticMeshComponent for an InstancedStaticMeshComponent too)."""
    out = []
    cls = type(obj)
    for c in cls.__mro__:
        out.append(c.__name__)
    return out


def _actors(world) -> list:
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))


def _components(actor) -> list:
    return list(actor.get_components_by_class(unreal.ActorComponent))


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def import_usd(usd_path: str, map_path: str, content_path: str, collapse: bool = True) -> dict:
    """The stage into a NEW level map_path, assets under content_path. An existing map is refused: a re-run deletes
    the map and the content folder ON DISK with the editor closed first (blender_intake --replace, replace_files):
    deleting them from inside the editor loads every mesh, and new_level then still found the map ("An asset already
    exists at this location", 2026-12-13). Returns {"map", "content", "seconds", "actors": [the imported actors],
    "imported": n, "assets": n}. collapse False: no collapsing by prim kind (use_prim_kinds_for_collapsing): every
    Blender mesh stays its own asset. The importer otherwise merges the meshes of a collection instance into ONE static
    mesh (the Classroom's chairs, desks, books), whose wsLightmap layouts, each over the whole square, then overlap
    (Docs/PLAN_BLENDER_BAKE.md C1)."""
    if not os.path.isfile(usd_path):
        raise FileNotFoundError(usd_path)
    if unreal.EditorAssetLibrary.does_asset_exist(map_path):
        raise FileExistsError(f"{map_path} already exists: pick another map, or --replace (deletes it with the "
                              "editor closed)")
    t0 = time.time()
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.new_level(map_path):
        raise RuntimeError(f"could not create {map_path}")
    world = _world()
    before = {a.get_path_name() for a in _actors(world)}

    opts = unreal.UsdStageImportOptions()
    for prop, value in (("import_actors", True), ("import_geometry", True), ("import_materials", True),
                        ("import_skeletal_animations", False), ("import_level_sequences", False),
                        ("merge_identical_material_slots", True), ("prim_path_folder_structure", False),
                        ("use_prim_kinds_for_collapsing", bool(collapse))):
        opts.set_editor_property(prop, value)
        if opts.get_editor_property(prop) != value:
            raise RuntimeError(f"USD import option {prop} did not take")
    task = unreal.AssetImportTask()
    for prop, value in (("filename", usd_path), ("destination_path", content_path), ("automated", True),
                        ("save", True), ("replace_existing", True), ("options", opts)):
        task.set_editor_property(prop, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    assets = list(task.get_editor_property("imported_object_paths") or [])

    world = _world()
    imported = [a for a in _actors(world) if a.get_path_name() not in before]
    if not imported:
        raise RuntimeError(f"the USD import spawned no actor ({len(assets)} assets): see the Output Log")
    return {"map": map_path, "content": content_path, "seconds": round(time.time() - t0, 1),
            "imported": len(imported), "assets": len(assets), "collapse": bool(collapse), "actors": imported}


def _chain(comp) -> list:
    """Names of comp's ancestors (top first): an actor's root component counts as the actor's label (the prim name the
    importer gave it), any other component as its own name (a child prim)."""
    names = []
    c = comp.get_attach_parent()
    while c is not None:
        owner = c.get_owner()
        if owner is not None and owner.get_editor_property("root_component") == c:
            names.append(owner.get_actor_label())
        else:
            names.append(c.get_name())
        c = c.get_attach_parent()
    return list(reversed(names))


def _own_label(comp) -> str:
    owner = comp.get_owner()
    if owner is not None and owner.get_editor_property("root_component") == comp:
        return owner.get_actor_label()
    return comp.get_name()


def _instance_transforms(ism) -> list:
    out = []
    for i in range(ism.get_instance_count()):
        t = ism.get_instance_transform(i, True)
        out.append(t[-1] if isinstance(t, tuple) else t)
    return out


def flatten(world=None, imported: list | None = None) -> dict:
    """Every mesh component of the imported actors (all actors when None) -> a Static StaticMeshActor: world transform,
    mesh, the component's materials where they differ from the mesh's, shadow casting and collision copied, label from
    the prim, the USD hierarchy as its World Outliner folder. An instanced component gives one actor per instance
    (lighting._expand_instancers: each copy its own lightmap). Invisible components are skipped (a hidden Blender
    object does not bake). Lights, cameras and skeletal meshes stay their own actors, detached and filed in the same
    folders; every other imported actor is destroyed. Returns counts, the skeletal meshes left (the rig: the Blender
    add-on freezes it, step 2) and "actors": the new StaticMeshActors."""
    world = world or _world()
    imported = imported if imported is not None else _actors(world)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    plan = []                   # (label, folder, transform, comp, ancestor names + label) per actor to make
    keep, drop, skipped_hidden, no_mesh = [], [], 0, 0
    skeletal = []
    for actor in imported:
        comps = _components(actor)
        role = actor_role([n for c in comps for n in _class_names(c)])
        if role == "keep":
            keep.append(actor)
            for c in comps:
                if isinstance(c, unreal.SkeletalMeshComponent):
                    sk = c.get_editor_property("skeletal_mesh_asset") if hasattr(c, "skeletal_mesh_asset") else None
                    skeletal.append({"actor": actor.get_actor_label(), "component": c.get_name(),
                                     "mesh": sk.get_path_name() if sk else None})
        else:
            drop.append(actor)
        for c in comps:
            if not isinstance(c, unreal.StaticMeshComponent):
                continue
            if c.static_mesh is None:
                no_mesh += 1
                continue
            if not c.is_visible():
                skipped_hidden += 1
                continue
            chain, label = _chain(c), _own_label(c)
            if isinstance(c, unreal.InstancedStaticMeshComponent):
                for t in _instance_transforms(c):
                    plan.append((label, folder_for(chain + [label]), t, c, chain + [label]))
            else:
                plan.append((label, folder_for(chain), c.get_world_transform(), c, chain + [label]))

    labels = unique_labels([p[0] for p in plan])
    made = []
    overrides = 0
    placed = []                 # (actor, prim names top first): the sidecar's roles are matched through them
    for (label, folder, t, c, parts), lab in zip(plan, labels):
        mesh = c.static_mesh
        a = eas.spawn_actor_from_class(unreal.StaticMeshActor, t.translation, t.rotation.rotator())
        if a is None:
            raise RuntimeError(f"could not spawn a StaticMeshActor for {label}")
        a.set_actor_transform(t, False, True)
        a.set_actor_label(lab)
        a.set_folder_path(folder)
        sc = a.static_mesh_component
        sc.set_mobility(unreal.ComponentMobility.STATIC)
        sc.set_static_mesh(mesh)
        for k in range(c.get_num_materials()):
            m = c.get_material(k)
            own = mesh.get_material(k)
            if m is not None and (own is None or m.get_path_name() != own.get_path_name()):
                sc.set_material(k, m)
                overrides += 1
        sc.set_editor_property("cast_shadow", c.get_editor_property("cast_shadow"))
        sc.set_collision_enabled(c.get_collision_enabled())
        if sc.static_mesh != mesh:
            raise RuntimeError(f"{lab}: the mesh did not take")
        made.append(a)
        placed.append((a, parts))

    # keepers: off their (doomed) parents, into the folders, Static where they can be; mesh components they carried
    # are now StaticMeshActors, so they go from the keeper (else the geometry would be there twice)
    removed_from_keepers = 0
    for actor in keep:
        actor.set_folder_path(folder_for(_chain(actor.get_editor_property("root_component"))))
        actor.detach_from_actor(unreal.DetachmentRule.KEEP_WORLD, unreal.DetachmentRule.KEEP_WORLD,
                                unreal.DetachmentRule.KEEP_WORLD)
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.static_mesh is not None:
                # no mesh at all, not just hidden: the bake counts (and the GPU verify reads) every Static component
                # with a mesh, so 16 hidden copies on the Classroom's blinds stood in the "not lightmapped" column
                c.set_static_mesh(None)
                if c.static_mesh is not None:
                    raise RuntimeError(f"{actor.get_actor_label()}: could not clear {c.get_name()}'s mesh")
                removed_from_keepers += 1
    doomed = {a.get_path_name() for a in drop}
    for actor in drop:
        eas.destroy_actor(actor)
    left = [a for a in _actors(world) if a.get_path_name() in doomed]   # re-listed: the effect, not the call
    if left:
        raise RuntimeError(f"{len(left)} imported actors could not be destroyed")
    return {"static_mesh_actors": len(made), "from_instances": sum(
                1 for p in plan if isinstance(p[3], unreal.InstancedStaticMeshComponent)),
            "material_overrides": overrides, "kept": [a.get_actor_label() for a in keep],
            "destroyed": len(drop), "hidden_skipped": skipped_hidden, "no_mesh": no_mesh,
            "cleared_on_keepers": removed_from_keepers, "skeletal": skeletal, "actors": made,
            "placements": placed, "kept_actors": keep}


# ---------------------------------------------------------------- the sidecar into the level (Unreal)

def _set(comp, prop: str, value, problems: list, what: str, tol: float = 0.0) -> None:
    """set_editor_property + read back: a property that did not take is listed (the effect, not the call)."""
    comp.set_editor_property(prop, value)
    got = comp.get_editor_property(prop)
    if isinstance(value, float):
        ok = abs(float(got) - value) <= max(tol, abs(value) * 1e-4)
    elif isinstance(value, unreal.Color):
        ok = (got.r, got.g, got.b) == (value.r, value.g, value.b)
    else:
        ok = got == value
    if not ok:
        problems.append(f"{what}: {prop} {got!r} (wanted {value!r})")


def _light_class(actor) -> str | None:
    for name, cls in (("point", unreal.PointLight), ("spot", unreal.SpotLight), ("rect", unreal.RectLight),
                      ("sun", unreal.DirectionalLight), ("sky", unreal.SkyLight)):
        if isinstance(actor, cls):
            return name
    return None


def apply_light(actor, conv: dict) -> list:
    """The converted values (convert_light) on an imported light actor: units set explicitly, colour, source size,
    attenuation radius, Static mobility, shadows on. Reads every property back; returns the problems ([] = all took)."""
    kind = conv["kind"]
    comp = actor.get_component_by_class(unreal.DirectionalLightComponent if kind == "sun" else unreal.LocalLightComponent)
    what = actor.get_actor_label()
    bad: list = []
    if kind != "sun":
        # units first: the intensity is then read in them (the importer leaves nits)
        _set(comp, "intensity_units", unreal.LightUnits.LUMENS, bad, what)
    _set(comp, "intensity", float(conv["intensity"]), bad, what)
    r, g, b = conv["color"]             # keywords: FColor's positional order is (B, G, R, A)
    _set(comp, "light_color", unreal.Color(r=r, g=g, b=b, a=255), bad, what)
    _set(comp, "use_temperature", False, bad, what)
    if kind in ("point", "spot"):
        _set(comp, "source_radius", float(conv["source_radius_cm"]), bad, what, 0.01)
    if kind == "spot":
        _set(comp, "outer_cone_angle", float(conv["outer_cone_deg"]), bad, what, 0.01)
        _set(comp, "inner_cone_angle", float(conv["inner_cone_deg"]), bad, what, 0.01)
    if kind == "rect":
        _set(comp, "source_width", float(conv["width_cm"]), bad, what, 0.01)
        _set(comp, "source_height", float(conv["height_cm"]), bad, what, 0.01)
    if kind == "sun":
        _set(comp, "light_source_angle", float(conv["source_angle_deg"]), bad, what, 0.001)
    else:
        _set(comp, "attenuation_radius", float(conv["attenuation_cm"]), bad, what, 0.1)
    mob = unreal.ComponentMobility.STATIONARY if kind == "sun" else unreal.ComponentMobility.STATIC
    _set(comp, "mobility", mob, bad, what)
    actor.root_component.set_editor_property("mobility", mob)
    return bad


def apply_lights(kept: list, sidecar: dict | None, units: str, keep_sun: bool, webship_sun_lux: float | None = None,
                 drop: list | None = None) -> dict:
    """BD2. The imported lights (the actors flatten() kept) take the sidecar's Blender values, converted
    (convert_light); matched by prim path, reported both ways. The world's DomeLight (a SkyLight actor) is removed
    always, and so is the sun unless keep_sun: WebShip's lighting step adds WS_Sun + WS_SkyLight from the lighting
    preset when the map has none, as for a Twinmotion import. A light with no sidecar row keeps the importer's raw
    USD values and is listed. Returns the report."""
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    rows = (sidecar or {}).get("lights") or {}
    lights = [(a, _light_class(a)) for a in kept if _light_class(a)]
    scale = light_scale(units, rows, webship_sun_lux)
    drop = set(drop or ())
    removed = {"dome": 0, "sun": 0}
    live = []
    for a, kind in lights:
        if kind == "sky" or (kind == "sun" and not keep_sun):
            removed["dome" if kind == "sky" else "sun"] += 1
            eas.destroy_actor(a)
        else:
            live.append((a, kind))
    actors = [(a.get_path_name(), str(a.get_folder_path()).split("/")[1:] if str(a.get_folder_path()) != "None" else [],
               a.get_actor_label()) for a, _ in live]
    m = match_lights(actors, rows)
    by_key = {a.get_path_name(): (a, kind) for a, kind in live}
    table, problems, dropped = [], [], []
    for key, name in m["pairs"].items():
        actor, kind = by_key[key]
        row = rows[name]
        if LIGHT_KINDS.get(row["type"]) != kind:
            problems.append(f"{actor.get_actor_label()}: Blender {row['type']} imported as {type(actor).__name__}: "
                            "left as imported")
            continue
        if name in drop:
            dropped.append(name)
            eas.destroy_actor(actor)
            continue
        conv = convert_light(row, units, scale["per_watt"])
        problems += apply_light(actor, conv)
        table.append({"name": name, "actor": actor.get_actor_label(), "folder": str(actor.get_folder_path()),
                      "type": row["type"], "blender_w": row["power_w"], "size": row.get("size"),
                      "unreal": round(conv["intensity"], 4), "unit": conv["units"],
                      "attenuation_cm": conv.get("attenuation_cm"), "color": conv["color"]})
    for key in m["actors_without_row"]:
        actor, kind = by_key[key]
        problems.append(f"no sidecar row for light {actor.get_actor_label()} ({str(actor.get_folder_path())}): kept with "
                        "the importer's raw USD value")
    if problems:
        unreal.log_warning("WebShip USD intake lights: " + "; ".join(problems[:12]))
    return {"units": units, "scale": scale, "dropped": dropped, "keep_sun": keep_sun, "converted": len(table), "table": table, "removed": removed,
            "actors_without_row": [by_key[k][0].get_actor_label() for k in m["actors_without_row"]],
            "rows_without_actor": [n for n in m["rows_without_actor"]
                                   if keep_sun or rows[n].get("type") != "SUN"],     # the sun was removed on purpose
            "problems": problems,
            "sidecar_lights": len(rows)}


def _store_light_rule(lights: dict, world: dict | None = None) -> None:
    """intake.json "blender_lights": the conversion rule the import used (a later re-conversion or a reader can see it),
    and Blender's world (the sidecar's "world" row, None when the add-on wrote none): the lighting step's sky for a
    keep_blender_sun scene (blender_sky)."""
    from webship import intake
    data = intake.load_intake()
    data["blender_lights"] = {**lights["scale"], "converted": lights["converted"], "dropped": lights["dropped"],
                              "world": world}
    intake.save_intake(data)


def apply_roles(placements: list, sidecar: dict | None, project_dir: str, map_path: str | None = None) -> dict:
    """The sidecar's object roles on the flattened actors. Tag webship-role-<role> on every actor with a role; and
    the consumers WebShip has: grabbable -> variants.json "grabbable" (mesh name + label patterns, what the Quest APK
    and the viewer read; collision leaves them out); hide -> the actor is deleted (the artist marked it not part of
    the show; a re-import brings it back). vegetation, glass, people and backdrop have NO consumer by tag yet
    (foliage and glass are found by their materials, backdrops by size and zone) and are only tagged: listed as such.
    Returns {"by_role": counts, "unmatched": n, "no_consumer": [roles], "grabbable_added": [...], "destroyed": n,
    "kept": [surviving actors]}."""
    objects = (sidecar or {}).get("objects") or {}
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    by_role: dict = {}
    unmatched = 0
    matched_paths = set()
    grab, kept, doomed = [], [], []
    for actor, parts in placements:
        role, q = role_for_parts(parts, objects)
        if q is not None:
            matched_paths.add(q)
        if role is None:
            unmatched += 1
            kept.append(actor)
            continue
        if role == "none":
            kept.append(actor)
            continue
        by_role[role] = by_role.get(role, 0) + 1
        if role == "hide":
            doomed.append(actor)
            continue
        actor.set_editor_property("tags", [unreal.Name(ROLE_TAG_PREFIX + role)])
        if role == "grabbable":
            mesh = actor.static_mesh_component.static_mesh
            grab.append({"label": actor.get_actor_label(), "meshes": [mesh.get_name()] if mesh else []})
        kept.append(actor)
    for a in doomed:
        eas.destroy_actor(a)
    added: list = []
    if grab:
        from webship import variants_edit
        path = os.path.join(project_dir, "WebShip", "variants.json")
        spec = variants_edit.load_spec(path, None)
        added = variants_edit.add_grabbable(spec, grab)
        if not spec.get("map"):
            spec["map"] = map_path                  # the menu warns when variants.json is for another map
            added = added or [None]
        if added:
            variants_edit.save_spec(path, spec)
    tagged = {r for r in by_role if r != "hide"}
    no_consumer = sorted(r for r in tagged if r not in ("grabbable",))
    return {"by_role": by_role, "unmatched": unmatched, "no_consumer": no_consumer, "grabbable_added": [x for x in added if x],
            "destroyed": len(doomed), "objects_in_sidecar": len(objects),
            "objects_without_actor": sum(1 for q, o in objects.items() if o.get("role") not in (None, "none")
                                         and q not in matched_paths),
            "kept": kept}


# ---- the artist's variant groups (the Blender add-on's Variants section, sidecar "variants"; variants_spec.py)

LIBRARY_PREFIX = "WS_MatLib_"    # the add-on's swatch objects (Tools/blender/webship_export/variants_spec.py, same name)


def library_material_of(parts: list, library: list) -> str | None:
    """The option material a flattened actor carries when it is one of the add-on's swatches (its prim or an ancestor
    is a `library` row's prim, or a part is named after a swatch object, the importer's _<n> counter allowed), else
    None. library: the sidecar's variants.library rows {material, object, prim}."""
    if not library:
        return None
    by_prim = {r["prim"]: r["material"] for r in library if r.get("prim")}
    for cand in prim_candidates(parts[:-1], parts[-1]) if parts else []:
        segs = cand.split("/")
        for n in range(len(segs), 1, -1):
            hit = by_prim.get("/".join(segs[:n]))
            if hit:
                return hit
    by_obj = {r["object"]: r["material"] for r in library if r.get("object")}
    for p in parts:
        q = clean_part(p)
        if q.startswith(LIBRARY_PREFIX):
            hit = by_obj.get(q) or by_obj.get(strip_suffix(q))
            if hit:
                return hit
    return None


def blender_variants(side: dict | None, worn: dict, swatch: dict) -> tuple:
    """The sidecar's `variants` groups with Blender material names -> variants.json groups with Unreal material paths.
    worn: {Blender material: [Unreal paths the level's meshes wear for it]} (the importer makes MI_<prim> and
    MI_<prim>_<n>_TwoSided instances, a per-mesh bake one per atlas: every one of them is a target); swatch: {Blender
    material: the Unreal path the swatch actor wore} (an option is what its swatch wore: for a material baked per mesh
    that is its bake on the swatch, not another mesh's atlas; else the first path the level wears for it).
    A group whose target no mesh wears is skipped; an option with no Unreal material is dropped; both reported.
    Returns (groups, problems)."""
    groups, problems = [], []
    for g in (side or {}).get("groups") or []:
        name = g.get("name") or g.get("target")
        targets = sorted(set(worn.get(g.get("target")) or []))
        if not targets:
            problems.append(f"group {name}: no mesh in the level wears its target {g.get('target')}: skipped")
            continue
        opts, src, at = [], g.get("options") or [], {}          # at: source option index -> its index in opts
        for i, o in enumerate(src):
            m = o.get("material")
            if m is None or m == g.get("target"):
                at[i] = len(opts)
                opts.append({"name": o.get("name") or "Original", "material": None})
                continue
            path = swatch.get(m) or next(iter(worn.get(m) or []), None)
            if path is None:
                problems.append(f"group {name}: option {o.get('name')} ({m}) has no material in Unreal: dropped")
                continue
            at[i] = len(opts)
            opts.append({"name": o.get("name") or m, "material": path})
        if len(opts) < 2:
            problems.append(f"group {name}: fewer than two options left: skipped")
            continue
        out = {"name": name, "targets": targets, "options": opts}
        d = g.get("default") or 0
        if isinstance(d, int) and at.get(d):
            out["default"] = at[d]
        groups.append(out)
    return groups, problems


def material_of_instance(mi_name: str, index: dict):
    """The sidecar row (name, row) an importer instance comes from, via usd_glass.prim_index. The importer names an
    instance MI_<prim>[_<n>_TwoSided], except that a prim already named MI_... is not prefixed again (Vol3's MI_Sofa
    came in as MI_Sofa_0_TwoSided, which mi_leaf alone reads as 'Sofa'): the name without the suffix is tried first."""
    from webship import usd_glass
    for key in (re.sub(r"_\d+_TwoSided$", "", mi_name or ""), usd_glass.mi_leaf(mi_name)):
        if key in index:
            return index[key]
    return None


def is_swatch(parts: list) -> bool:
    """True for a flattened actor that comes from one of the add-on's swatches (a prim or ancestor named WS_MatLib_*)."""
    return any(clean_part(p).startswith(LIBRARY_PREFIX) for p in parts or [])


def apply_variants(placements: list, sidecar: dict | None, project_dir: str, map_path: str | None = None) -> dict:
    """The add-on's Variants section into the level and variants.json: the swatch actors (the option materials'
    library) are read and DELETED (they only carried their materials through the USD: the level, the bake, the
    collision never see them); the groups are resolved to Unreal paths (blender_variants) and merged into
    <Project>/WebShip/variants.json with variants_edit.merge_groups (an existing file's groups are extended, never
    replaced), the grabbable patterns with merge_grabbable. Returns {"placements" (the swatches taken out), "swatches",
    "groups_added", "groups_extended", "grabbable_added", "problems"}."""
    v = (sidecar or {}).get("variants") or {}
    lib = v.get("library") or []
    lib_names = {r.get("material") for r in lib}
    from webship import usd_glass, variants_edit
    index = usd_glass.prim_index((sidecar or {}).get("materials") or {}, (sidecar or {}).get("material_atlases") or [])
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    kept, swatch, removed, problems = [], {}, 0, []
    for actor, parts in placements:
        if not is_swatch(parts):
            kept.append((actor, parts))
            continue
        comp = actor.static_mesh_component
        worn = [m for m in (comp.get_materials() if comp else []) if m is not None]
        # which option it carries: by its MATERIAL first (the sidecar's prim index; a swatch wears one option and
        # nothing else), by its name second (the importer's counters make names ambiguous: see variants_spec.SWATCH_SUFFIX)
        hit = material_of_instance(worn[0].get_name(), index) if worn else None
        mat = hit[0] if hit is not None and hit[0] in lib_names else library_material_of(parts, lib)
        if mat is not None and worn:
            swatch.setdefault(mat, worn[0].get_path_name())
        else:
            problems.append(f"swatch {actor.get_actor_label()}: its option material was not recognised")
        eas.destroy_actor(actor)                   # never left in the level, recognised or not
        removed += 1
    missing = sorted(m for m in lib_names if m and m not in swatch)
    if missing:
        problems.append(f"swatches not found for: {', '.join(missing)}")
    out = {"placements": kept, "swatches": removed, "groups_added": [], "groups_extended": {}, "grabbable_added": [],
           "problems": problems, "groups_in_sidecar": len(v.get("groups") or [])}
    if not v.get("groups") and not v.get("grabbable"):
        return out
    worn: dict = {}
    for actor, _parts in kept:
        comp = actor.static_mesh_component
        for m in (comp.get_materials() if comp else []):
            if m is None:
                continue
            hit = material_of_instance(m.get_name(), index)
            if hit is not None and m.get_path_name() not in worn.setdefault(hit[0], []):
                worn[hit[0]].append(m.get_path_name())
    groups, problems = blender_variants(v, worn, swatch)
    path = os.path.join(project_dir, "WebShip", "variants.json")
    spec = variants_edit.load_spec(path, map_path)
    merged = variants_edit.merge_groups(spec, groups)
    grab = variants_edit.merge_grabbable(spec, v.get("grabbable") or [])
    changed = bool(merged["added"] or merged["extended"] or grab)
    if not spec.get("map") and map_path:
        spec["map"] = map_path
        changed = True
    if changed:
        variants_edit.save_spec(path, spec)
    out.update({"groups_added": merged["added"], "groups_extended": merged["extended"], "grabbable_added": grab,
                "problems": out["problems"] + problems, "variants_json": path if changed else None})
    return out


def apply_sounds(sidecar: dict | None, sidecar_dir: str | None, project_dir: str) -> dict:
    """The sidecar's speakers -> the viewer's sounds. Each sound file is copied to <Project>/WebShip/audio/<id>.<ext>,
    one row per speaker is stored in intake.json "blender_sounds" (effects.find_anchors turns them back into audio
    anchors, so the Effects step keeps them), the WAVs are placed as AmbientSound actors (effects.place_sounds: the
    Unreal side, WAV only) and WebShip/effects.json gets the "audio" rows (positions in the glTF frame: effects.to_gltf
    of the Unreal position, like every other anchor). Also called with no sidecar / no speaker: a previous import's
    blender_sounds are then cleared. Returns the report."""
    import shutil
    from webship import effects, intake
    data = intake.load_intake()
    before = data.get("blender_sounds") or []
    plan = sound_plan((sidecar or {}).get("sounds") or [])
    audio_dir = os.path.join(project_dir, "WebShip", "audio")
    copied, missing = [], []
    done = set()
    for r in plan:
        r["missing"] = True
        if not r["src"]:
            r["reason"] = "the speaker has no sound"
        else:
            src = os.path.join(sidecar_dir or "", r["src"].replace("/", os.sep))
            if not os.path.isfile(src):
                r["reason"] = f"{r['src']} is not beside the sidecar"
            else:
                dest = os.path.join(project_dir, "WebShip", r["file"].replace("/", os.sep))
                if dest not in done:
                    os.makedirs(audio_dir, exist_ok=True)
                    shutil.copyfile(src, dest)
                    done.add(dest)
                    copied.append(r["file"])
                if not os.path.isfile(dest) or os.path.getsize(dest) != os.path.getsize(src):
                    raise RuntimeError(f"{r['file']}: the copy is not what was read")
                r["missing"] = False
        if r["missing"]:
            r["file"] = None
            missing.append(f"{r['name']}: {r.get('reason')}")
    anchors = [effects.blender_anchor(r) for r in plan]
    placed = {"placed": 0, "skipped": [], "removed": 0, "imported": 0}
    if plan:
        wav = [a for a in anchors if (a["sound_row"] or {}).get("file", "") and a["sound_row"]["file"].lower().endswith(".wav")]
        placed = effects.place_sounds(_world(), wav, project_dir) if wav else placed
        for a in anchors:
            f = (a["sound_row"] or {}).get("file")
            if f and not f.lower().endswith(".wav"):
                missing.append(f"{a['name']}: {f} is not a WAV: it plays in the viewer, no AmbientSound in the editor")
    data["blender_sounds"] = [{k: v for k, v in r.items() if k != "src"} for r in plan]
    if not plan:
        data.pop("blender_sounds", None)
    intake.save_intake(data)
    if plan or before:
        effects.write_json(project_dir, anchors)
    return {"speakers": len(plan), "copied": copied, "missing": missing, "ambient_sounds": placed["placed"],
            "effects_json": bool(plan or before)}



def _source_uv0(mesh) -> tuple:
    """(n source UV sets, UV0 triangles, positions) of LOD0's SOURCE model (no generated lightmap channel in it)."""
    from webship import bake_rules
    dm = bake_rules._read_source_lod0(mesh)
    n = unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm)
    if n < 1:
        return 0, [], []
    uvs, pos = bake_rules.read_lightmap_triangles(dm, 0)
    return n, uvs, pos


def _render_state(mesh) -> dict:
    """What the bake will read: the lightmap index, the RENDER DATA's UV channel count and that channel's state."""
    from webship import bake_rules
    mf = bake_rules.MeshFacts(mesh.get_path_name(), mesh)
    ch, n = mf.get("lm_channel"), mf.get("n_uv_sets")
    state = "none"
    if ch is not None and n is not None and ch < n:
        dm = mf._dynamic_mesh()
        uvs, pos = bake_rules.read_lightmap_triangles(dm, ch)
        state = uv0_state(uvs, pos)           # same test: a channel with no area carries no lightmap
    mf.release()
    return {"lm_channel": ch, "n_uv_sets": n, "state": state}


def _prim_paths(mesh) -> list:
    """The USD prim paths the importer recorded on a static mesh (UsdMeshAssetUserData), [] when it has none."""
    ud = None
    try:
        ud = mesh.get_asset_user_data_of_class(unreal.UsdMeshAssetUserData)
    except Exception:  # noqa: BLE001 - older API: the property list
        try:
            ud = next((x for x in (mesh.get_editor_property("asset_user_data") or [])
                       if isinstance(x, unreal.UsdMeshAssetUserData)), None)
        except Exception:  # noqa: BLE001
            ud = None
    if ud is None:
        return []
    try:
        return [str(p) for p in (ud.get_editor_property("prim_paths") or [])]
    except Exception:  # noqa: BLE001
        return []


def _render_uv_stats(mesh, ch: int) -> dict | None:
    """uv_stats of the RENDER data's channel ch (what Lightmass is sent), None when it cannot be read."""
    from webship import bake_rules
    mf = bake_rules.MeshFacts(mesh.get_path_name(), mesh)
    try:
        dm = mf._dynamic_mesh()
        if dm is None or ch >= unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm):
            return None
        return uv_stats(bake_rules.read_lightmap_triangles(dm, ch)[0])
    finally:
        mf.release()


def _from_blender(mesh, row: dict, lib) -> dict:
    """The add-on's wsLightmap as the mesh's lightmap channel: generation OFF, light_map_coordinate_index = the
    channel found by its UV area (pick_lightmap_channel), light_map_resolution = the add-on's resolution, the build's
    min_lightmap_resolution = the smallest one its placements get (the density step keeps that floor), and the same
    number as the asset's LM_FLOOR_TAG metadata (the lighting step's quest / final sizing keeps it). Every setting
    read back, and the RENDER data's channel must still be the add-on's layout (a build that regenerated it would
    not). Returns the row's fields; raises when a setting did not take; {"how": None, "why"} when no channel matches
    (the caller generates instead)."""
    from webship import bake_rules
    dm = bake_rules._read_source_lod0(mesh)
    n = unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm)
    stats = [uv_stats(bake_rules.read_lightmap_triangles(dm, c)[0]) for c in range(n)]
    ch, why = pick_lightmap_channel(stats, row)
    out = {"uv_sets": n, "uv0": "blender", "res": int(row["res"]), "res_min": int(row.get("res_min") or row["res"])}
    if ch is None:
        return {**out, "how": None, "why": why}
    if why:
        out["note"] = why
    s = lib.get_lod_build_settings(mesh, 0)
    s.set_editor_property("generate_lightmap_u_vs", False)
    s.set_editor_property("min_lightmap_resolution", out["res_min"])
    # full-precision UVs: the render data otherwise stores UVs as half floats (steps of 1/2048 near 1), which flattens
    # the small charts of a many-island layout (text glyphs, a crumpled paper) to zero area: the state check then reads
    # the channel as collapsed and the Cycles tile no longer lines up with what Unreal exports (C3b, 2026-12-13)
    s.set_editor_property("use_full_precision_u_vs", True)
    lib.set_lod_build_settings(mesh, 0, s)
    mesh.set_editor_property("light_map_coordinate_index", ch)
    mesh.set_editor_property("light_map_resolution", out["res"])
    eal = unreal.EditorAssetLibrary
    eal.set_metadata_tag(mesh, LM_FLOOR_TAG, str(out["res_min"]))
    if eal.get_metadata_tag(mesh, LM_FLOOR_TAG) != str(out["res_min"]):
        raise RuntimeError(f"the {LM_FLOOR_TAG} tag did not take")
    got = lib.get_lod_build_settings(mesh, 0)
    if got.get_editor_property("generate_lightmap_u_vs") or not got.get_editor_property("use_full_precision_u_vs") or \
            mesh.get_editor_property("light_map_coordinate_index") != ch or \
            mesh.get_editor_property("light_map_resolution") != out["res"]:
        raise RuntimeError(f"the {LM_UV_SET} settings did not take (generate "
                           f"{got.get_editor_property('generate_lightmap_u_vs')}, index "
                           f"{mesh.get_editor_property('light_map_coordinate_index')}, res "
                           f"{mesh.get_editor_property('light_map_resolution')})")
    rs = _render_uv_stats(mesh, ch)
    if rs is None or not uv_matches(rs, row):
        raise RuntimeError(f"the render data's channel {ch} is not the {LM_UV_SET} layout after the build "
                           f"({rs and round(rs['area'], 4)} vs {row.get('uv_area')})")
    return {**out, "how": "from_blender", "channel": ch}


def lightmap_uvs(meshes: list, blender_rows: dict | None = None) -> dict:
    """A lightmap UV channel on every static mesh, the effect checked on the render data the bake reads.
    - A mesh the sidecar gives a wsLightmap layout (blender_rows, Docs/PLAN_BLENDER_BAKE.md C1): that channel is the
      lightmap channel, nothing is generated, the add-on's resolution (_from_blender). Found by the asset's USD prim
      paths, then its name (lightmap_row_for); a mesh whose channel cannot be found falls back to the rules below.
    - UV0 with a layout: Unreal generates the lightmap UVs from it at build, as the Datasmith import does (LOD0 build
      settings generate_lightmap_u_vs, src 0, dst = after the source's UV sets (1 normally), min_lightmap_resolution
      LM_MIN_RES), the asset's light_map_coordinate_index = dst, light_map_resolution from its surface.
    - UV0 collapsed or absent (a Blender mesh with no UV map): charts from the geometry, the bake audit's own checked
      generator (bake_rules.regen_lightmap_uvs: xatlas, PatchBuilder for dense meshes; written into the source model,
      generate_lightmap_u_vs False so the build keeps them). A mesh no generator can lay out (UVCollapsed) is left
      and reported: the audit's volumetric fallback takes it.
    Raises when a setting did not take on some mesh (listed); per-mesh outcomes in "meshes"."""
    from webship import bake_rules, prep
    lib = prep._mesh_lib()                 # synchronous builds: the re-read sees the rebuilt mesh
    rows, failed = [], []
    counts = {"from_blender": 0, "from_uv0": 0, "from_geometry": 0, "already": 0, "left_to_audit": 0}
    blender_rows = blender_rows or {}
    matched = set()                        # sidecar rows some imported mesh found
    index = lightmap_path_index(blender_rows)
    for mesh in meshes:
        name = mesh.get_name()
        try:
            key, brow, fell_back = lightmap_row_for(_prim_paths(mesh), name, blender_rows, index) \
                if blender_rows else (None, None, None)
            if brow is not None:
                matched.add(key)
                got = _from_blender(mesh, brow, lib)
                if got["how"] == "from_blender":
                    row = {"mesh": name, "prim": key, **got}
                    row.update(_render_state(mesh))
                    if row["lm_channel"] != got["channel"]:
                        raise RuntimeError(f"{LM_UV_SET} channel {got['channel']} is not the lightmap index after the "
                                           f"build ({row['lm_channel']})")
                    if row["state"] == "ok":
                        counts["from_blender"] += 1
                        rows.append(row)
                        continue
                    # the layout is there but uv0_state calls it collapsed (most triangles with no UV area: text
                    # glyphs, thousands of slivers): the bake audit and count() would not take it, so it is generated
                    # as before; the floor tag goes with it
                    unreal.EditorAssetLibrary.remove_metadata_tag(mesh, LM_FLOOR_TAG)
                    got["why"] = f"{LM_UV_SET} channel {got['channel']} reads as {row['state']} after the build"
                fell_back = got["why"]
            n_src, uvs, pos = _source_uv0(mesh)
            uv0 = uv0_state(uvs, pos)
            res = lightmap_res(surface_m2(pos))
            row = {"mesh": name, "uv_sets": n_src, "uv0": uv0, "res": res}
            if fell_back:
                row["blender"] = fell_back         # the sidecar had a layout the import did not carry: generated
            s = lib.get_lod_build_settings(mesh, 0)
            if uv0 == "ok":
                dst = lightmap_channel(n_src)
                if (s.get_editor_property("generate_lightmap_u_vs") and s.get_editor_property("src_lightmap_index") == 0
                        and s.get_editor_property("dst_lightmap_index") == dst
                        and mesh.get_editor_property("light_map_coordinate_index") == dst):
                    row["how"] = "already"
                else:
                    s.set_editor_property("generate_lightmap_u_vs", True)
                    s.set_editor_property("src_lightmap_index", 0)
                    s.set_editor_property("dst_lightmap_index", dst)
                    s.set_editor_property("min_lightmap_resolution", LM_MIN_RES)
                    lib.set_lod_build_settings(mesh, 0, s)
                    row["how"] = "from_uv0"
                mesh.set_editor_property("light_map_coordinate_index", dst)
                mesh.set_editor_property("light_map_resolution", res)
                got = lib.get_lod_build_settings(mesh, 0)
                if not got.get_editor_property("generate_lightmap_u_vs") or \
                        got.get_editor_property("dst_lightmap_index") != dst:
                    raise RuntimeError("the build settings did not take")
            else:
                mesh.set_editor_property("light_map_resolution", res)
                info: dict = {}
                try:
                    bake_rules.regen_lightmap_uvs(mesh, res, info=info, tiny_res=res)
                    row["how"] = "from_geometry"
                    row["generator"] = info.get("generator")
                except bake_rules.UVNotFixed as e:
                    row["how"] = "already" if "already has" in str(e) else "left_to_audit"
                    row["why"] = str(e)[:200]
                except bake_rules.UVCollapsed as e:
                    row["how"] = "left_to_audit"
                    row["why"] = str(e)[:200]
            st = _render_state(mesh)
            if row["how"] == "from_uv0" and (st["state"] != "ok" or st["lm_channel"] is None or st["lm_channel"] < 1):
                # UV0 has a layout but Unreal's own lightmap packer collapsed it (a tiled, overlapping floor board:
                # Archiviz SM_FloorBoard_014): charts from the geometry instead, else the audit's volumetric fallback.
                try:
                    info = {}
                    bake_rules.regen_lightmap_uvs(mesh, res, info=info, tiny_res=res)
                    row["how"], row["generator"], row["note"] = "from_geometry", info.get("generator"), "uv0-collapsed-by-unreal"
                except (bake_rules.UVNotFixed, bake_rules.UVCollapsed) as e:
                    row["how"], row["why"] = "left_to_audit", str(e)[:200]
                st = _render_state(mesh)
            row.update(st)
            if row["how"] != "left_to_audit" and (st["state"] != "ok" or st["lm_channel"] is None
                                                  or st["lm_channel"] < 1):
                raise RuntimeError(f"no usable lightmap channel after the change ({st})")
            counts[row["how"]] += 1
        except Exception as e:  # noqa: BLE001 - collected: every mesh is tried, then one error lists them
            row = {"mesh": name, "how": "failed", "why": f"{type(e).__name__}: {e}"[:300]}
            failed.append(name)
        rows.append(row)
    unreal.EditorAssetLibrary.save_loaded_assets([m for m in meshes], False)
    ready = sum(1 for r in rows if r.get("state") == "ok" and (r.get("lm_channel") or 0) >= 1)
    out = {"meshes": rows, "total": len(meshes), "lightmap_ready": ready, **counts, "failed": failed,
           "blender_rows": len(blender_rows),
           "blender_fallback": [r["mesh"] for r in rows if r.get("blender")],
           "blender_unmatched": sorted(set(blender_rows) - matched)}
    if failed:
        raise RuntimeError(f"lightmap UVs not applied on {len(failed)} of {len(meshes)} meshes: {failed[:12]} "
                           f"(first: {next(r['why'] for r in rows if r['how'] == 'failed')})")
    return out


def level_meshes(actors: list) -> list:
    """The project's static meshes the given StaticMeshActors use (engine content left out), each once."""
    seen, out = set(), []
    for a in actors:
        m = a.static_mesh_component.static_mesh
        if m is None:
            continue
        p = m.get_path_name()
        if p.startswith("/Game/") and p not in seen:
            seen.add(p)
            out.append(m)
    return out


def save(map_path: str) -> dict:
    """The level and every dirty package (the importer's actors are only written with the second: spike SB1)."""
    world = _world()
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, map_path):
        raise RuntimeError(f"could not save {map_path}")
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    f = _map_file(map_path)
    return {"map_file": f, "bytes": os.path.getsize(f) if f and os.path.isfile(f) else 0}


def _map_file(map_path: str) -> str | None:
    rel = map_path.removeprefix("/Game/")
    content = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir())
    return os.path.normpath(os.path.join(content, rel + ".umap"))


def count(world) -> dict:
    """The level's shape as WebShip sees it."""
    sma = mesh_left = lights = cameras = skel = 0
    meshes = {}
    for a in _actors(world):
        if isinstance(a, unreal.StaticMeshActor):
            m = a.static_mesh_component.static_mesh
            if m is not None:
                sma += 1
                meshes[m.get_path_name()] = m
            continue
        for c in _components(a):
            if isinstance(c, unreal.StaticMeshComponent) and c.static_mesh is not None:
                mesh_left += 1
            elif isinstance(c, unreal.LightComponentBase):
                lights += 1
            elif isinstance(c, unreal.CameraComponent):
                cameras += 1
            elif isinstance(c, unreal.SkeletalMeshComponent):
                skel += 1
    ready = 0
    for m in meshes.values():
        st = _render_state(m)
        if st["state"] == "ok" and (st["lm_channel"] or 0) >= 1:
            ready += 1
    return {"static_mesh_actors": sma, "meshes": len(meshes), "lightmap_ready": ready,
            "mesh_components_left": mesh_left, "lights": lights, "cameras": cameras, "skeletal": skel}


def prove(map_path: str, expected: dict | None = None) -> dict:
    """In a FRESH editor process: the map loaded from disk and counted; problems against what the import session
    saved (proof_problems). Returns {"counts", "problems", "bytes"}."""
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    if not world:
        raise RuntimeError(f"can't load {map_path}")
    got = count(world)
    f = _map_file(map_path)
    return {"counts": got, "problems": proof_problems(expected or {}, got) if expected else
            proof_problems({"static_mesh_actors": got["static_mesh_actors"]}, got),
            "bytes": os.path.getsize(f) if f and os.path.isfile(f) else 0}


def run(usd_path: str, map_path: str, content_path: str) -> dict:
    """import_usd, flatten, the sidecar (lights, roles, sounds), lightmap_uvs, save; the import report written to
    WebShip/reports/import.md. Returns a JSON-able report (the "expected" for prove)."""
    from webship import intake, survey
    t0 = time.time()
    project_dir = intake._project_dir()
    side_path, sidecar = load_sidecar(usd_path, os.environ.get("WEBSHIP_USD_SIDECAR") or None)
    cfg = intake.load_intake().get("lighting") or {}
    units = cfg.get("blender_light_units") or LIGHT_UNITS_DEFAULT
    keep_sun = bool(cfg.get("keep_blender_sun") or (sidecar or {}).get("keep_blender_sun"))
    # intake lighting "blender_lightmap_uvs": false = generate every lightmap channel in Unreal (as before C1)
    lm_rows = blender_lightmap_rows(sidecar, cfg.get("blender_lightmap_uvs", True) is not False)
    imp = import_usd(usd_path, map_path, content_path, collapse=not lm_rows)
    world = _world()
    fl = flatten(world, imp.pop("actors"))
    placements, kept = fl.pop("placements"), fl.pop("kept_actors")
    lights = apply_lights(kept, sidecar, units, keep_sun, cfg.get("sun_intensity"), cfg.get("drop_blender_lights"))
    _store_light_rule(lights, (sidecar or {}).get("world"))
    # the Variants section first: its swatch actors leave the level before the roles, the lightmap UVs and the save
    variants = apply_variants(placements, sidecar, project_dir, map_path)
    placements = variants.pop("placements")
    roles = apply_roles(placements, sidecar, project_dir, map_path)
    fl["actors"] = roles.pop("kept")
    sounds = apply_sounds(sidecar, os.path.dirname(side_path) if side_path else None, project_dir)
    meshes = level_meshes(fl["actors"])
    lm = lightmap_uvs(meshes, lm_rows)
    saved = save(map_path)
    counts = count(world)
    seconds = round(time.time() - t0, 1)
    fl.pop("actors")
    report = {"map": map_path, "content": content_path, "source": usd_path, "seconds": seconds,
              "sidecar": side_path, "import": imp, "flatten": fl, "lights": lights, "roles": roles, "sounds": sounds,
              "variants": variants,
              "lightmap": {k: v for k, v in lm.items() if k != "meshes"},
              "saved": saved, "counts": counts,
              "lightmap_share": share(counts["lightmap_ready"], counts["meshes"])}
    stats = survey.survey(world)
    md = survey.to_markdown(stats, f"Import report: {os.path.basename(usd_path)} ({seconds} s)")
    md += "\n" + to_markdown(report, lm["meshes"])
    report["report"] = intake.write_report("import", md)
    return report


def sidecar_markdown(report: dict) -> list:
    """The lights, roles and sounds part of the import report."""
    side = report.get("sidecar")
    if not side:
        return ["", "## Sidecar", "", "No webship_blender.json beside the USD: lights keep the importer's raw USD values, "
                "no roles, no sounds."]
    li, ro, so = report["lights"], report["roles"], report["sounds"]
    out = ["", "## Sidecar", "", f"`{side}`", "",
           f"- light scale: {li['scale']['per_watt']:.4g} lm per Blender W ({li['units']}; Blender sun "
           f"{li['scale']['blender_sun_w_m2']} W/m2 -> WebShip sun {li['scale']['webship_sun_lux']} lux"
           f"{'; FALLBACK ' + str(li['scale']['fallback']) if li['scale']['fallback'] else ''}); dropped by "
           f"lighting.drop_blender_lights: {li['dropped'] or 'none'}",
           f"- lights: {li['converted']} converted ({li['units']} units; sidecar had {li['sidecar_lights']}), dome "
           f"removed {li['removed']['dome']}, sun {'kept' if li['keep_sun'] else 'removed (WebShip sun/sky take over)'}"
           f" ({li['removed']['sun']} removed); actors without a row: {li['actors_without_row'] or 'none'}; rows without an "
           f"actor: {li['rows_without_actor'] or 'none'}",
           f"- roles: {ro['by_role'] or 'none'}; {ro['unmatched']} flattened actors matched no sidecar object; "
           f"{ro['objects_without_actor']} sidecar objects with a role matched no actor; hidden (deleted): {ro['destroyed']}; "
           f"grabbable patterns added to variants.json: {len(ro['grabbable_added'])}; tagged but no consumer yet: "
           f"{ro['no_consumer'] or 'none'}",
           f"- sounds: {so['speakers']} speakers, {len(so['copied'])} files copied, {so['ambient_sounds']} AmbientSounds"
           + (f", problems: {so['missing']}" if so["missing"] else ""),
           *variants_markdown(report.get("variants")), "",
           "| Light | Type | Blender W | Unreal | Unit | Attenuation cm | Actor |", "|---|---|---|---|---|---|---|"]
    for r in li["table"]:
        out.append(f"| {r['name']} | {r['type']} | {r['blender_w']} | {r['unreal']} | {r['unit']} | "
                   f"{r['attenuation_cm']} | {r['folder']}/{r['actor']} |")
    for p in li["problems"]:
        out.append(f"\n- {p}")
    return out


def variants_markdown(va: dict | None) -> list:
    """The Variants line(s) of the import report (apply_variants' result); nothing when the sidecar had none."""
    if not va or not (va.get("groups_in_sidecar") or va.get("swatches") or va.get("grabbable_added")):
        return []
    ext = va.get("groups_extended") or {}
    out = [f"- variants: {va.get('groups_in_sidecar', 0)} groups in the sidecar, added to variants.json: "
           f"{', '.join(va.get('groups_added') or []) or 'none'}; extended: "
           f"{', '.join(f'{k} (+{n})' for k, n in ext.items()) or 'none'}; grabbable patterns added: "
           f"{len(va.get('grabbable_added') or [])}; material swatches read and removed: {va.get('swatches', 0)}"]
    out += [f"  - {p}" for p in va.get("problems") or []]
    return out


def to_markdown(report: dict, mesh_rows: list) -> str:
    fl, lm, c = report["flatten"], report["lightmap"], report["counts"]
    lines = [f"## USD intake (Blender)", "", f"Source: `{report['source']}`", "",
             f"- imported: {report['import']['imported']} actors, {report['import']['assets']} assets in "
             f"{report['import']['seconds']} s",
             f"- flattened: {fl['static_mesh_actors']} StaticMeshActors ({fl['from_instances']} from instances), "
             f"{fl['destroyed']} source actors removed, {fl['hidden_skipped']} hidden components skipped",
             f"- kept as their own actors: {len(fl['kept'])} ({', '.join(fl['kept'][:20])})",
             f"- skeletal meshes left (the rig; frozen by the Blender add-on later): {len(fl['skeletal'])}",
             f"- lightmap UVs: {lm.get('from_blender', 0)} from Blender ({LM_UV_SET}; the sidecar had "
             f"{lm.get('blender_rows', 0)}, {len(lm.get('blender_unmatched') or [])} matched no mesh, "
             f"{len(lm.get('blender_fallback') or [])} generated instead), {lm['from_uv0']} from UV0, "
             f"{lm['from_geometry']} from the geometry (no UV map), {lm['already']} already set, "
             f"{lm['left_to_audit']} left to the audit",
             f"- level: {c['static_mesh_actors']} StaticMeshActors, {c['meshes']} meshes, {c['lightmap_ready']} with a "
             f"lightmap UV channel ({report['lightmap_share']:.0%}), {c['lights']} lights, {c['cameras']} cameras",
             "", "| Mesh | UV sets | UV0 | Lightmap UVs | Res | Channel |", "|---|---|---|---|---|---|"]
    for r in mesh_rows:
        extra = r.get("generator") or r.get("blender") or r.get("note")
        lines.append(f"| {r['mesh']} | {r.get('uv_sets', '')} | {r.get('uv0', '')} | {r['how']}"
                     f"{' (' + extra + ')' if extra else ''} | {r.get('res', '')} | "
                     f"{r.get('lm_channel', '')} |")
    for s in fl["skeletal"]:
        lines.append(f"\nSkeletal: {s['actor']} / {s['component']} ({s['mesh']})")
    lines += sidecar_markdown(report)
    return "\n".join(lines) + "\n"
