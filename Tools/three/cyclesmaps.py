"""Cycles lightmaps for the web export (Docs/PLAN_BLENDER_BAKE.md C3): the Python half of export-all.ps1's `cyclesmaps`
step.  The Node half (cycles_lightmaps.mjs) encodes the atlases into Unreal's HQ lightmap format and swaps them into
scene.glb; this file decides whether Blender must bake first, and which glTF node gets which Cycles tile.

    python cyclesmaps.py plan  <Project>                      the step's plan: baker, .blend, job, stale or not
    python cyclesmaps.py stamp <Project>                      after a bake that PASSed: remember what it was made from
    python cyclesmaps.py match <scene.glb> <bake.json> <out.json> [--intake <intake.json>]
    python cyclesmaps.py lights <Project>                     after the lights step: Cycles baked them (below)

Engine Python or any Python 3.9+: no numpy, no bpy.

plan
  intake.json `lighting.baker`: "lightmass" (the default, until the owner flips it after C8) or "cycles".
  `lighting.cycles`: the light bake job's keys (Tools/blender/webship_export/light_bake.py DEFAULT_JOB: preset,
  atlas_max, samples, ...), plus `blend` when intake.json has no `source_blend`.  The bake goes to
  <Project>/WebShip/cycles/ (job.json, bake.json, lightmaps/).  It is STALE (bake again) when bake.json is missing,
  when the .blend changed (size or time), or when the job changed; stamp.json records what the last good bake was
  made from.  uv_cache: the export's wsLightmap_cache.json next to the USD (exporter.py writes it): the bake puts those
  layouts back instead of laying every mesh out again; not part of the job's identity (the layouts are the same).
  Prints `CYCLESMAPS_PLAN {json}`.

match (placements of bake.json -> nodes of the Unreal glTF export of the level imported from the same USD)
  Names cannot carry it: under a collection instance the USD writer renames the data prims, and Unreal labels actors
  after the mesh prim and dedups identical meshes into one asset (node "Cylinder_027_frozen_0" draws
  SM_Cylinder_055_frozen).  So a node and a placement are paired by WHERE they are and WHAT they draw:
    1. the world matrix: Blender's matrix_world taken into the glTF frame (x, z, -y) equals the node's world matrix
       (translation within 1 mm, the 3x3 within 1e-3);
    2. among the placements there (the parts of one chair share the chair's matrix): the lightmap UV signature
       decides (3.), then the evaluated mesh's local box (bake.json placements' bbox vs the glTF POSITION min / max,
       2 mm + 10 % of its size) and the name break ties;
    3. the check: the node's lightmap channel (the texCoord of its EPIC_lightmap_textures entry) must carry the
       bake's layout: its uv_signature (area + area-weighted centroid, order-free; lightmap_uv.uv_signature) within
       AREA_TOL / one texel of the bake's.  A loop-order hash (bake.json uv_hash) cannot be compared after USD ->
       Unreal -> glTF re-indexes the mesh; the C1 intake also falls back to Unreal's own lightmap UVs on a few
       meshes (area mismatch), and those must not get a Cycles tile laid out for another layout.
  A node that fails is never left unlit: it keeps its Lightmass lightmap (fallback "lightmass"); a node with no
  lightmap at all stays as the export made it (the viewer's unlit fill).  Both are listed, with the reason.
  Non-receivers (bake.json non_receivers: placements the bake left out BY DESIGN, at the node's matrix and box):
  glass and emission-only objects (window glass, lamp shades) lose their lightmap (fallback "none": Cycles bakes no
  light on them, their own glass / emissive material and the viewer's fill draw them; a Lightmass map baked under
  other lights would be wrong there), camera-invisible helpers (a light portal) are not drawn (fallback "hidden").
  Writes {gain, matched: [{node, name, key, atlas, scale_bias, texCoord, [uv_repack]}], unmatched_nodes,
  unused_placements, counts}.  L3: a placement baked with its charts scaled apart (bake.json uv_repack) is matched on
  its ORIGINAL layout (uv_sig) and passes the per-chart map on (cycles_lightmaps.mjs / lightmap_repack.mjs).  gain = intake blender_lights.per_watt: Cycles bakes Blender's units, the rest of the export (Lightmass
  fallbacks, probes, sky) is in Unreal's, which the intake converted with per_watt (the six-way comparison's unit
  rule, PLAN_BLENDER_BAKE 6c): the encode multiplies by it so one exposure fits the whole scene.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import sys
from array import array

EXT = "EPIC_lightmap_textures"
TAG = "CYCLESMAPS_PLAN"
BAKERS = ("lightmass", "cycles")
AREA_TOL = 0.05          # relative: Unreal re-triangulates n-gons and drops degenerate triangles (C1: 2-4 % on 3 meshes)
CENTROID_TEXELS = 1.0    # the centroid within one texel of the mesh's resolution...
CENTROID_MIN = 0.004     # ...and never tighter than this (a 1024 mesh)
POS_TOL = 1e-3           # metres
LIN_TOL = 1e-3
BBOX_TOL = 2e-3          # metres, plus BBOX_REL of the box's largest side: the box only tells apart the parts of one
BBOX_REL = 0.1           # instance at one matrix; it differs by millimetres when the bake's and the USD's evaluation do
JOB_IGNORE = ("uv_cache", "out_dir", "oidn_dir", "compute_type")   # job keys that do not change the bake's result
BAKE_REV = "S1"          # the bake code's revision for the job (light_bake.py DEFAULT_JOB rev): a new one re-bakes.
                         # S1: the scene's render settings (preset "scene") and every face's own material in the bake
                         # copies (light_bake.set_materials; before, a multi-material mesh bounced its first material)


# =============================================================================================== intake / plan

def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def baker_of(intake: dict) -> str:
    b = str(((intake or {}).get("lighting") or {}).get("baker") or "lightmass").lower()
    return b if b in BAKERS else "lightmass"


def gain_of(intake: dict) -> float:
    """Blender units -> Unreal units: the intake's per_watt (1 when the scene did not come from Blender's lights)."""
    try:
        g = float(((intake or {}).get("blender_lights") or {}).get("per_watt") or 1.0)
        return g if g > 0 else 1.0
    except (TypeError, ValueError):
        return 1.0


def blend_of(intake: dict) -> str | None:
    lt = (intake or {}).get("lighting") or {}
    b = (lt.get("cycles") or {}).get("blend") or intake.get("source_blend")
    if not b and str(intake.get("source") or "").lower().endswith(".blend"):
        b = intake["source"]
    return b or None


def uv_cache_of(intake: dict) -> str | None:
    """The export's wsLightmap_cache.json next to the USD the level was imported from (None when absent)."""
    usd = intake.get("source_usd") or intake.get("source")
    if not usd or not str(usd).lower().endswith((".usd", ".usda", ".usdc", ".usdz")):
        return None
    f = os.path.join(os.path.dirname(usd), "wsLightmap_cache.json")
    return f if os.path.isfile(f) else None


def job_for(intake: dict, out_dir: str, sidecar: dict | None = None) -> dict:
    """The light bake job: lighting.cycles' keys (minus blend), the profile's density bands, the out folder.
    The settings: an explicit lighting.cycles.preset (preview / production / final) wins; "scene", or none for a
    Blender source, bakes with the scene's own render settings: the export's copy of them (the sidecar's `render`:
    samples, device, light paths, clamps, denoise) goes in the job as `render`, its compute type as `compute_type`
    (sidecar: None = intake.json steps.import.sidecar or next to the USD)."""
    lt = (intake or {}).get("lighting") or {}
    job = {k: v for k, v in (lt.get("cycles") or {}).items() if k != "blend"}
    b = blend_of(intake)
    job["preset"] = str(job.get("preset") or ("scene" if b else "production")).lower()
    if job["preset"] == "scene":
        r = (sidecar if sidecar is not None else sidecar_of(intake)).get("render")
        if isinstance(r, dict) and "render" not in job:
            job["render"] = {k: v for k, v in r.items() if k != "compute_type"}
            if r.get("compute_type") and "compute_type" not in job:
                job["compute_type"] = r["compute_type"]
    job.setdefault("lightmaps", intake.get("profile") or "interior")
    job["out_dir"] = out_dir
    if b:
        job["blend"] = b
    c = uv_cache_of(intake)
    if c and "uv_cache" not in job:
        job["uv_cache"] = c
    o = engine_oidn_dir()
    if o and "oidn_dir" not in job:
        job["oidn_dir"] = o
    job.setdefault("rev", BAKE_REV)
    return job


def engine_oidn_dir(exe=None) -> str | None:
    """The OpenImageDenoise of the Unreal Engine running this step (Engine/Binaries/Win64; GPU Lightmass ships it WITH
    the RTLightmap weights Blender's build lacks), when this is the engine's Python; else None (the bake then looks
    for one itself, light_bake.oidn_candidates)."""
    exe = os.path.abspath(exe or sys.executable)
    parts = os.path.normpath(exe).split(os.sep)
    low = [x.lower() for x in parts]
    if "binaries" not in low:
        return None
    i = len(low) - 1 - low[::-1].index("binaries")
    d = os.sep.join(parts[:i + 1] + ["Win64"])
    return d if os.path.isfile(os.path.join(d, "OpenImageDenoise.dll")) else None


def job_hash(job: dict) -> str:
    keep = {k: v for k, v in job.items() if k not in JOB_IGNORE}
    return hashlib.sha1(json.dumps(keep, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def blend_state(blend: str | None) -> dict | None:
    if not blend or not os.path.isfile(blend):
        return None
    st = os.stat(blend)
    return {"path": os.path.normcase(os.path.abspath(blend)), "size": st.st_size, "mtime": int(st.st_mtime)}


def staleness(bake_dir: str, job: dict, blend: str | None) -> str | None:
    """Why the bake must run again (None: bake.json is current)."""
    if not os.path.isfile(os.path.join(bake_dir, "bake.json")):
        return "no bake.json yet"
    stamp = read_json(os.path.join(bake_dir, "stamp.json"))
    if not stamp:
        return "no stamp.json (made outside this step)"
    if stamp.get("job") != job_hash(job):
        return "the job changed"
    now = blend_state(blend)
    if now and stamp.get("blend") != now:
        return "the .blend changed"
    uc = uv_cache_state(job.get("uv_cache"))
    if uc and stamp.get("uv_cache") != uc:
        # the export laid some meshes out again: the bake's tiles would hold the old layouts, and cyclesmaps' match then
        # refuses those nodes (Vol3, 2026-12-15: the walls and the candlestick left on the unlit fill)
        return "the export's lightmap UVs changed"
    d = read_json(os.path.join(bake_dir, "bake.json"), {})
    for a in d.get("atlases") or []:
        if not os.path.isfile(os.path.join(bake_dir, a.get("file") or "")):
            return "atlas %s missing" % a.get("file")
        if a.get("dir_file") and not os.path.isfile(os.path.join(bake_dir, a["dir_file"])):
            return "direction %s missing" % a.get("dir_file")
        if a.get("sun_file") and not os.path.isfile(os.path.join(bake_dir, a["sun_file"])):
            return "sun mask %s missing" % a.get("sun_file")
    return None


def uv_cache_state(path: str | None) -> str | None:
    """A hash of the export's wsLightmap_cache.json (the layouts the USD holds), or None without one. Not part of the
    job's identity (the bake only reuses it), but a new export with other layouts makes the last bake stale."""
    if not path:
        return None
    f = path if path.lower().endswith(".json") else os.path.join(path, "wsLightmap_cache.json")
    if not os.path.isfile(f):
        return None
    with open(f, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()[:16]


def find_blender() -> str | None:
    """machine.json blender_exe, else the newest Blender 4.2+ in Program Files (webship.machine)."""
    env = os.environ.get("WEBSHIP_BLENDER")
    if env and os.path.isfile(env):
        return env
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    sys.path.insert(0, os.path.join(root, "Plugins", "WebShip", "Content", "Python"))
    try:
        from webship import machine
        b = machine.find_blender()
        return b["exe"] if b else None
    except Exception:
        return None


def plan(project: str) -> dict:
    intake_path = os.path.join(project, "WebShip", "intake.json")
    intake = read_json(intake_path, {}) or {}
    bake_dir = os.path.join(project, "WebShip", "cycles")
    out = {"baker": baker_of(intake), "bake_dir": bake_dir, "gain": gain_of(intake), "intake": intake_path}
    if out["baker"] != "cycles":
        return out
    job = job_for(intake, bake_dir)
    blend = job.get("blend")
    out.update(blend=blend, job=os.path.join(bake_dir, "job.json"), uv_cache=job.get("uv_cache"),
               blender=find_blender(), problems=[])
    if not blend:
        out["problems"].append("no .blend: intake.json has no source_blend (set lighting.cycles.blend)")
    elif not os.path.isfile(blend):
        out["problems"].append("the .blend %s does not exist" % blend)
    os.makedirs(bake_dir, exist_ok=True)
    old = read_json(out["job"])
    if old != job:
        with open(out["job"], "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1)
    out["stale"] = staleness(bake_dir, job, blend)
    return out


def stamp(project: str) -> dict:
    bake_dir = os.path.join(project, "WebShip", "cycles")
    job = read_json(os.path.join(bake_dir, "job.json"), {})
    s = {"job": job_hash(job), "blend": blend_state(job.get("blend")), "uv_cache": uv_cache_state(job.get("uv_cache"))}
    with open(os.path.join(bake_dir, "stamp.json"), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    return s


# =============================================================================================== glTF reading

def read_glb(path: str):
    with open(path, "rb") as f:
        b = f.read()
    if struct.unpack_from("<I", b, 0)[0] != 0x46546C67:
        raise ValueError("%s is not a GLB" % path)
    o, js, bin_ = 12, None, None
    while o < len(b):
        ln, t = struct.unpack_from("<II", b, o)
        body = b[o + 8:o + 8 + ln]
        if t == 0x4E4F534A:
            js = json.loads(body.decode("utf-8"))
        elif t == 0x004E4942 and bin_ is None:
            bin_ = body
        o += 8 + ln
    return js, bin_


_CT = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}


def accessor(js, bin_, i):
    """An accessor as a flat list of numbers (normalized integers scaled to 0..1)."""
    a = js["accessors"][i]
    n, ct = _NC[a["type"]], a["componentType"]
    t = _CT[ct]
    size = array(t).itemsize
    if "bufferView" not in a:
        return [0.0] * (a["count"] * n)
    bv = js["bufferViews"][a["bufferView"]]
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or size * n
    if stride == size * n:
        out = array(t)
        out.frombytes(bin_[off:off + a["count"] * n * size])
        if sys.byteorder != "little":
            out.byteswap()
        out = list(out)
    else:
        out = []
        for k in range(a["count"]):
            out.extend(struct.unpack_from("<%d%s" % (n, t), bin_, off + k * stride))
    if a.get("normalized") and ct in _NORM:
        out = [v / _NORM[ct] for v in out]
    return out


def gltf_uv_signature(js, bin_, mesh_index, channel):
    """uv_signature (lightmap_uv.py) of one glTF mesh's TEXCOORD_<channel>, all primitives; the centroid's v in
    Blender's convention (v up: glTF v = 1 - Blender v).  None when a primitive lacks the channel."""
    a = cu = cv = 0.0
    for pr in js["meshes"][mesh_index]["primitives"]:
        att = pr.get("attributes") or {}
        k = "TEXCOORD_%d" % channel
        if k not in att or pr.get("mode", 4) != 4:
            return None
        uv = accessor(js, bin_, att[k])
        idx = accessor(js, bin_, pr["indices"]) if "indices" in pr else list(range(len(uv) // 2))
        for t in range(0, len(idx) - 2, 3):
            i0, i1, i2 = 2 * idx[t], 2 * idx[t + 1], 2 * idx[t + 2]
            ax, ay, bx, by, cx, cy = uv[i0], uv[i0 + 1], uv[i1], uv[i1 + 1], uv[i2], uv[i2 + 1]
            ar = abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)) * 0.5
            a += ar
            cu += ar * (ax + bx + cx) / 3.0
            cv += ar * (ay + by + cy) / 3.0
    if a <= 1e-12:
        return {"area": 0.0, "centroid": [0.0, 0.0]}
    return {"area": a, "centroid": [cu / a, 1.0 - cv / a]}


def gltf_bbox(js, mesh_index):
    """The mesh's local box from the POSITION accessors' min / max (glTF requires them)."""
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for pr in js["meshes"][mesh_index]["primitives"]:
        a = js["accessors"][(pr.get("attributes") or {}).get("POSITION", -1)] if "POSITION" in (pr.get("attributes") or {}) else None
        if not a or "min" not in a or "max" not in a:
            return None
        lo = [min(x, y) for x, y in zip(lo, a["min"])]
        hi = [max(x, y) for x, y in zip(hi, a["max"])]
    return [lo, hi]


def _mat_trs(n):
    """A node's local 4x4 (row-major lists) from matrix or TRS."""
    if "matrix" in n:
        m = n["matrix"]                       # column-major
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    t = n.get("translation", [0, 0, 0])
    x, y, z, w = n.get("rotation", [0, 0, 0, 1])
    s = n.get("scale", [1, 1, 1])
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[r[i][0] * s[0], r[i][1] * s[1], r[i][2] * s[2], t[i]] for i in range(3)] + [[0, 0, 0, 1]]


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def world_matrices(js):
    """node index -> world 4x4 (row-major), through the default scene's hierarchy (every node when no scene)."""
    out = {}
    kids = {i: n.get("children", []) for i, n in enumerate(js.get("nodes", []))}
    scenes = js.get("scenes") or []
    roots = scenes[js.get("scene", 0)]["nodes"] if scenes else list(range(len(js.get("nodes", []))))
    stack = [(r, None) for r in roots]
    while stack:
        i, parent = stack.pop()
        m = _mat_trs(js["nodes"][i])
        out[i] = m if parent is None else _mul(parent, m)
        stack.extend((c, out[i]) for c in kids[i])
    return out


# Blender (x, y, z), Z up -> glTF (x, z, -y), Y up (USD -> Unreal flips Y; Unreal -> glTF swaps Y / Z)
_C = [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]
_CT4 = [[_C[j][i] for j in range(4)] for i in range(4)]


def gltf_from_blender(m16, unit=1.0):
    """bake.json matrix_world (row-major 16) -> the glTF world matrix of the same placement."""
    m = [[m16[r * 4 + c] for c in range(4)] for r in range(4)]
    for r in range(3):
        m[r][3] *= unit
    return _mul(_mul(_C, m), _CT4)


def bbox_to_gltf(bb, unit=1.0):
    """bake.json meshes.bbox (Blender local, [min, max]) -> the glTF local box (x, z, -y)."""
    (x0, y0, z0), (x1, y1, z1) = bb
    return [[x0 * unit, z0 * unit, -y1 * unit], [x1 * unit, z1 * unit, -y0 * unit]]


def _close_matrix(a, b):
    if max(abs(a[i][3] - b[i][3]) for i in range(3)) > POS_TOL * max(1.0, max(abs(a[i][3]) for i in range(3))):
        return False
    return max(abs(a[i][j] - b[i][j]) for i in range(3) for j in range(3)) <= LIN_TOL * max(
        1.0, max(abs(a[i][j]) for i in range(3) for j in range(3)))


def _bbox_close(a, b):
    if not a or not b:
        return None
    ext = max(b[1][i] - b[0][i] for i in range(3))
    return all(abs(a[k][i] - b[k][i]) <= BBOX_TOL + BBOX_REL * ext for k in (0, 1) for i in range(3))


def sig_close(g, b, res):
    """(ok, why) for the exported channel's signature g against the bake's b (lightmap_uv.uv_signature)."""
    if g is None:
        return False, "no such UV channel"
    if not b or not b.get("area"):
        return False, "the bake has no UV signature"
    da = abs(g["area"] - b["area"]) / b["area"]
    if da > AREA_TOL:
        return False, "lightmap UV area %.4g, the bake's %.4g (%+.1f %%): Unreal's own lightmap UVs?" % (
            g["area"], b["area"], 100 * (g["area"] / b["area"] - 1))
    tol = max(CENTROID_MIN, CENTROID_TEXELS / max(int(res or 32), 1))
    dc = max(abs(g["centroid"][0] - b["centroid"][0]), abs(g["centroid"][1] - b["centroid"][1]))
    if dc > tol:
        return False, "lightmap UV layout moved (centroid off by %.4f, tolerance %.4f)" % (dc, tol)
    return True, None


def uv_channels(js, mesh_index):
    """The TEXCOORD_<n> sets EVERY primitive of the mesh has, the likely lightmap channels first (1, 2, ..., then 0):
    where a node without a Lightmass lightmap looks for the bake's layout (match())."""
    sets = [{int(k[9:]) for k in (pr.get("attributes") or {}) if k.startswith("TEXCOORD_") and k[9:].isdigit()}
            for pr in js["meshes"][mesh_index]["primitives"]]
    common = set.intersection(*sets) if sets else set()
    return sorted(common, key=lambda c: (c == 0, c))


def _base(name):
    return re.sub(r"(_\d+)+$", "", str(name or ""))


def match(js, bin_, bake: dict, unit=1.0) -> dict:
    """Pair the glTF nodes with bake.json placements (the module docstring's rules)."""
    W = world_matrices(js)
    lms = ((js.get("extensions") or {}).get(EXT) or {}).get("lightmaps") or []
    meshes = bake.get("meshes") or {}
    pls = bake.get("placements") or []
    G = [gltf_from_blender(p["matrix_world"], unit) for p in pls]
    grid = {}
    for k, g in enumerate(G):
        grid.setdefault(tuple(int(math.floor(g[i][3] / 0.01)) for i in range(3)), []).append(k)
    sig_cache, bb_cache = {}, {}
    pairs = []
    nodes = [i for i, n in enumerate(js.get("nodes", [])) if "mesh" in n]
    lm_nodes = {}
    for i in nodes:
        n = js["nodes"][i]
        e = (n.get("extensions") or {}).get(EXT)
        lm = lms[e["lightmap"]] if e and 0 <= e.get("lightmap", -1) < len(lms) else None
        lm_nodes[i] = lm
        if i not in W:
            continue
        w = W[i]
        cell = tuple(int(math.floor(w[r][3] / 0.01)) for r in range(3))
        cands = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    cands.extend(grid.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), []))
        mi = n["mesh"]
        if mi not in bb_cache:
            bb_cache[mi] = gltf_bbox(js, mi)
        ch = lm["texture"].get("texCoord", 0) if lm else None
        # no Lightmass entry (an exterior lit dynamically in Unreal: no Lightmass bake at all; or a node Unreal did not
        # lightmap): the channel is whichever TEXCOORD carries the bake's layout, and the node gets a NEW entry
        chans = [ch] if ch is not None else uv_channels(js, mi)
        for k in cands:
            if not _close_matrix(w, G[k]):
                continue
            p = pls[k]
            row = meshes.get(p["mesh"]) or {}
            pbb, psig = p.get("bbox") or row.get("bbox"), p.get("uv_sig") or row.get("uv_sig")
            bbok = _bbox_close(bb_cache[mi], bbox_to_gltf(pbb, unit)) if pbb else None
            sok, got = False, None
            for c in chans:
                if (mi, c) not in sig_cache:
                    sig_cache[(mi, c)] = gltf_uv_signature(js, bin_, mi, c)
                g = sig_cache[(mi, c)]
                if sig_close(g, psig, row.get("res") or p.get("res"))[0] if psig else _area_only(g, row):
                    sok, got = True, c
                    break
            # a tiny placement (L2) reads ONE texel whatever its UVs: where it stands and its box decide
            if not sok and p.get("tiny") and bbok and chans:
                sok, got = True, chans[0]
            name = _base(n.get("name")) in (_base(p.get("mesh_prim")), _base((p.get("prim") or "").rsplit("/", 1)[-1]))
            err = max(abs(w[r][3] - G[k][r][3]) for r in range(3))
            pairs.append((sok, {True: 2, None: 1, False: 0}[bbok], name, -err, i, k, bbok, got))
    # the UV check decides (it is what the tile needs); the box, then the name, break ties between placements at one
    # matrix; a node whose best candidate has the same box but other UVs is REFUSED (same mesh, Unreal's own UVs)
    pairs.sort(key=lambda t: t[:4], reverse=True)
    used_n, used_p, matched, refused = set(), set(), [], {}
    for sok, bbs, name, _err, i, k, had_bb, got in pairs:
        if i in used_n or k in used_p:
            continue
        if not sok:
            if bbs and i not in refused:
                refused[i] = k                         # remembered; a later pair cannot take the node (UVs failed)
            continue
        used_n.add(i)
        used_p.add(k)
        p, lm = pls[k], lm_nodes[i]
        row = {"node": i, "name": js["nodes"][i].get("name"), "key": p["key"], "atlas": p["atlas"],
               "scale_bias": p["scale_bias"], "texCoord": got,
               "by": "matrix+uv" + ("+bbox" if had_bb else "") + ("+name" if name else "")}
        if lm is None:                            # cycles_lightmaps.mjs adds the node's EPIC_lightmap_textures entry
            row["new_entry"] = True
        if p.get("tiny"):                         # off the atlas: cycles_lightmaps.mjs gives it a constant tile
            row.update(tiny={"rgb": p["tiny"]["rgb"], "dir": p["tiny"]["dir"]}, by=row["by"] + "+tiny")
        if p.get("uv_repack"):                    # L3: its charts were baked scaled apart; lightmap_repack.mjs maps
            row["uv_repack"] = p["uv_repack"]     # the node's lightmap UVs the same way (matched on the original)
        matched.append(row)
    unmatched = []
    refused = {i: k for i, k in refused.items() if i not in used_n}
    nrs = bake.get("non_receivers") or []
    NG = [gltf_from_blender(r["matrix_world"], unit) for r in nrs]
    for i in nodes:
        if i in used_n:
            continue
        lm = lm_nodes[i]
        if i in refused:
            k = refused[i]
            mi = js["nodes"][i]["mesh"]
            row = meshes.get(pls[k]["mesh"]) or {}
            psig = pls[k].get("uv_sig") or row.get("uv_sig")
            if lm is None:
                why = "no UV channel (%s) carries the bake's layout" % (
                    ", ".join("TEXCOORD_%d" % c for c in uv_channels(js, mi)) or "none")
            else:
                ch = lm["texture"].get("texCoord", 0)
                why = sig_close(sig_cache.get((mi, ch)), psig, row.get("res") or pls[k].get("res"))[1] if psig \
                    else "lightmap UV area differs from the bake's"
            why = "placement %s: %s" % (pls[k]["key"], why)
        else:
            nr = non_receiver_at(W.get(i), bb_cache.get(js["nodes"][i]["mesh"]) or gltf_bbox(js, js["nodes"][i]["mesh"]),
                                 nrs, NG, unit)
            if nr is not None:
                fb = "hidden" if nr["kind"] == "camera_invisible" else "none"
                unmatched.append({"node": i, "name": js["nodes"][i].get("name"),
                                  "mesh": js["meshes"][js["nodes"][i]["mesh"]].get("name"), "fallback": fb,
                                  "why": "%s: not a Cycles receiver (%s)%s" % (
                                      nr["object"], nr["kind"].replace("_", " "),
                                      ": not drawn, as in Blender's camera" if fb == "hidden" else
                                      ": no lightmap, its own material and the viewer's fill")})
                continue
            why = "no lightmap in the export (not lightmapped in Unreal)" if lm is None else \
                "no baked placement here (a mesh the bake skipped)"
        unmatched.append({"node": i, "name": js["nodes"][i].get("name"),
                          "mesh": js["meshes"][js["nodes"][i]["mesh"]].get("name"),
                          "fallback": "lightmass" if lm is not None else "unlit fill", "why": why})
    unused = [{"key": pls[k]["key"], "object": pls[k].get("object"), "mesh": pls[k].get("mesh")}
              for k in range(len(pls)) if k not in used_p]
    return {"matched": matched, "unmatched_nodes": unmatched, "unused_placements": unused,
            "counts": {"mesh_nodes": len(nodes), "lightmapped_nodes": sum(1 for i in nodes if lm_nodes[i] is not None),
                       "matched": len(matched), "unmatched": len(unmatched),
                       "new_entries": sum(1 for m in matched if m.get("new_entry")),
                       "tiny": sum(1 for m in matched if m.get("tiny")),
                       "fallback_lightmass": sum(1 for u in unmatched if u["fallback"] == "lightmass"),
                       "fallback_unlit": sum(1 for u in unmatched if u["fallback"] == "unlit fill"),
                       "non_receivers": sum(1 for u in unmatched if u["fallback"] == "none"),
                       "hidden": sum(1 for u in unmatched if u["fallback"] == "hidden"),
                       "refused_uv": len(refused), "placements": len(pls), "unused_placements": len(unused)}}


def non_receiver_at(w, gbb, nrs, NG, unit=1.0):
    """The bake.json non_receivers row standing where a node stands (world matrix as in match(); the box, when both
    have one, must agree too), else None.  w: the node's world matrix, gbb: its mesh's glTF box."""
    if w is None:
        return None
    best = None
    for r, g in zip(nrs, NG):
        if not _close_matrix(w, g):
            continue
        bbok = _bbox_close(gbb, bbox_to_gltf(r["bbox"], unit)) if gbb and r.get("bbox") else None
        if bbok is False:
            continue
        if best is None or (bbok and not best[0]):
            best = (bool(bbok), r)
    return best[1] if best else None


def _area_only(g, row):
    """An older bake.json (no uv_sig): the area alone."""
    if g is None or not row.get("uv_area"):
        return False
    return abs(g["area"] - row["uv_area"]) <= AREA_TOL * row["uv_area"]


def safe_leaf(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", name or "")


def glass_by_leaf(sidecar: dict) -> dict:
    """{USD material prim leaf: glass response} of a Blender export's sidecar (exporter.py writes a material's
    `glass_response`, webship_export/glass_response.py): the row's own prim, its variants' and its mesh-mode atlases'
    prims (the Unreal material instances are named after those leaves: MI_<leaf>[_<n>_TwoSided]; plugin
    webship/usd_glass.py prim_index reads them the same way). Pure."""
    out = {}
    mats = (sidecar or {}).get("materials") or {}
    atlases = (sidecar or {}).get("material_atlases") or []
    for name, row in mats.items():
        if not isinstance(row, dict) or not isinstance(row.get("glass_response"), dict):
            continue
        resp = row["glass_response"]
        prims = [row.get("prim")] + [v.get("prim") for v in row.get("variants") or [] if isinstance(v, dict)]
        for a in atlases:
            if a.get("mesh") in (row.get("atlases") or []) and name in (a.get("materials") or [name]):
                prims += list(a.get("prims") or [])
        leaves = {p.rsplit("/", 1)[-1] for p in prims if p}
        if not leaves:
            leaves = {safe_leaf(name)}
        for leaf in leaves:
            out[leaf] = resp
    return out


def sidecar_of(intake: dict) -> dict:
    """The Blender export's sidecar the level was imported from (intake.json steps.import.sidecar, else next to the
    USD), or {}."""
    p = (((intake or {}).get("steps") or {}).get("import") or {}).get("sidecar")
    if not p:
        usd = (intake or {}).get("source_usd") or (intake or {}).get("source")
        p = os.path.join(os.path.dirname(usd), "webship_blender.json") if usd else None
    return read_json(p, {}) if p and os.path.isfile(p) else {}


def sun_for_viewer(sun: dict | None, gain: float) -> dict | None:
    """X1: bake.json's sun row in the viewer's terms (cycles_lightmaps.mjs puts it in asset.extras.webship_cycles.sun):
    to_sun in the glTF frame (Blender (x, y, z) -> (x, z, -y)), irradiance = three's units of the sun on an unshadowed
    facing surface: the bake's value (strength x colour / pi) x pi (three's irradiance x albedo / pi) x gain (the
    lightmaps' Unreal units: intake blender_lights.per_watt), i.e. strength x colour x gain."""
    if not sun:
        return None
    x, y, z = sun["to_sun"]
    return {"light": sun.get("light"), "to_sun": [round(x, 6), round(z, 6), round(-y, 6)],
            "irradiance": [round(v * math.pi * gain, 6) for v in sun["bake_irradiance"]],
            "mask_scale": sun.get("mask_scale"), "strength": sun.get("strength"), "colour": sun.get("colour"),
            "angle_deg": sun.get("angle_deg")}


def match_files(glb: str, bake_json: str, out: str, intake_path: str | None = None) -> dict:
    js, bin_ = read_glb(glb)
    bake = read_json(bake_json)
    if not bake:
        raise ValueError("cannot read %s" % bake_json)
    intake = read_json(intake_path, {}) if intake_path else {}
    r = match(js, bin_, bake)
    r.update({"glb": os.path.abspath(glb), "bake": os.path.abspath(bake_json), "gain": gain_of(intake),
              # Cycles' glass for the viewer (W + G): cycles_lightmaps.mjs injectGlass puts it in the materials' markers
              "glass": glass_by_leaf(sidecar_of(intake)),
              "uv_sig": all(p.get("uv_sig") or ((bake.get("meshes") or {}).get(p.get("mesh")) or {}).get("uv_sig")
                            for p in bake.get("placements") or []),
              "atlases": [{"index": a["index"], "file": os.path.join(os.path.dirname(os.path.abspath(bake_json)), a["file"]),
                           "width": a["width"], "height": a["height"],
                           # C4: the MonoSH direction (light_bake.py WSLM_<n>_dir.exr), when the bake wrote one
                           "dir_file": (os.path.join(os.path.dirname(os.path.abspath(bake_json)), a["dir_file"])
                                        if a.get("dir_file") else None),
                           # X1: the sun's visibility (light_bake.py WSLM_<n>_sun.png), when the bake took the sun out
                           "sun_file": (os.path.join(os.path.dirname(os.path.abspath(bake_json)), a["sun_file"])
                                        if a.get("sun_file") else None),
                           "sun_scale": a.get("sun_scale")} for a in bake.get("atlases") or []],
              "sun": sun_for_viewer(bake.get("sun"), gain_of(intake))})
    with open(out, "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1)
    return r


def mark_lights_baked(lights: dict) -> int:
    """A Cycles bake holds the direct AND bounced light of every lamp, the sun and the world (light_bake.py bakes the
    scene's own lighting, BC7): in lights.json they are baked lights, whatever mobility Unreal gave them. An exterior
    profile lights the Unreal level dynamically (Movable sun + sky, no Lightmass), and the viewer would then add that sun
    LIVE on top of lightmaps that already hold it (lights.js: only "static" is skipped). Each light's Unreal mobility is
    kept as `mobility_unreal`; `baked_by` "cycles". Returns how many changed (0 on a second run)."""
    n = 0
    for l in lights.get("lights") or []:
        if l.get("baked_by") == "cycles":
            continue
        l["mobility_unreal"] = l.get("mobility")
        l["mobility"] = "static"
        l["baked_by"] = "cycles"
        n += 1
    return n


def lights_step(project: str) -> dict:
    """export-all's lights step on a Cycles scene: three/lights.json marked baked (mark_lights_baked) when scene.glb
    carries the Cycles lightmaps (asset.extras.webship_cycles); left alone otherwise (a failed cyclesmaps step keeps the
    Lightmass / dynamic lighting it had)."""
    three = os.path.join(project, "WebShip", "three")
    lp, glb = os.path.join(three, "lights.json"), os.path.join(three, "scene.glb")
    if not os.path.isfile(lp) or not os.path.isfile(glb):
        return {"changed": 0, "why": "no lights.json or scene.glb"}
    js, _ = read_glb(glb)
    if not ((js.get("asset") or {}).get("extras") or {}).get("webship_cycles"):
        return {"changed": 0, "why": "scene.glb carries no Cycles lightmaps"}
    data = read_json(lp)
    n = mark_lights_baked(data)
    if n:
        with open(lp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    return {"changed": n, "lights": len(data.get("lights") or [])}


def main(argv):
    if len(argv) >= 2 and argv[0] == "plan":
        print(TAG, json.dumps(plan(argv[1])))
        return 0
    if len(argv) >= 2 and argv[0] == "stamp":
        print("CYCLESMAPS_STAMP", json.dumps(stamp(argv[1])))
        return 0
    if len(argv) >= 2 and argv[0] == "lights":
        print("CYCLESMAPS_LIGHTS", json.dumps(lights_step(argv[1])))
        return 0
    if len(argv) >= 4 and argv[0] == "match":
        intake = argv[argv.index("--intake") + 1] if "--intake" in argv else None
        r = match_files(argv[1], argv[2], argv[3], intake)
        c = r["counts"]
        print("CYCLESMAPS_MATCH matched %d of %d mesh nodes (%d with a Lightmass lightmap, %d given a new entry); %d keep "
              "Lightmass, %d unlit fill (%d refused on their UVs); %d of %d placements unused%s" % (
                  c["matched"], c["mesh_nodes"], c["lightmapped_nodes"], c["new_entries"], c["fallback_lightmass"], c["fallback_unlit"],
                  c["refused_uv"], c["unused_placements"], c["placements"],
                  "" if r["uv_sig"] else " (bake.json without uv_sig: UV area checked only)"))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
