"""WebShip for Blender: the light bake core (Docs/PLAN_BLENDER_BAKE.md, workstream C2).

The artist's lighting, rendered by Cycles, baked into lightmap atlases: a job in, linear EXR atlases and `bake.json`
out.  What it does, on a THROWAWAY session (the headless runner Tools/blender/bake_blend.py, or the child Blender the
panel's "Bake lighting (Cycles)" button starts on a saved copy): it changes the scene freely and never saves it.

  1. prepare: linked data made local (so it can be frozen and laid out), every object evaluated as a render would
     (render subdivision levels, render-only modifiers, render visibility), objects the export freezes frozen the
     same way (rigs, shape keys, face-duplicating modifiers, curves / text: exporter.py's rules, the frozen mesh named
     `<object>_frozen` as there), then lightmap UVs: `wsLightmap`, one layout per mesh DATA block, made by C1's
     lightmap_uv.make_lightmap_uvs (mode auto: a clean layout already in the file is kept).
  2. placements (BC4): every render-visible mesh instance of the depsgraph, collection instances included, is a
     placement.  Geometry stays shared (one layout per mesh); each placement gets its own atlas TILE, a square of
     `res` texels whose inner res - 2 hold the UVs 0..1 (one texel of padding per side, as Lightmass pads its
     mappings: C1's margins are planned on res - 2).  res = the lighting step's band rule for this placement (a
     small placement of a big mesh is lowered, never under the mesh's res_min), times the job's resolution scale,
     halved while the texel budget is exceeded.  Recorded per placement: the viewer's `coordinateScaleBias` (glTF
     convention, v down, row 0 = the EXR's top row) and Blender's (v up).
  3. pack: power-of-two squares, largest first, along a Z-order curve: no gaps, deterministic; an atlas is the
     smallest power-of-two square (or 2:1 rectangle) holding its tiles, never over the job's cap.
  4. bake: each placement is copied ("realised" only in this session) with a `wsAtlas` UV = wsLightmap x scale +
     bias, all copies joined into one object (one scene sync), materials copied per (material, atlas) with the atlas
     image node active; Cycles DIFFUSE, direct + indirect, colour OFF = irradiance, margin 0 (the alpha channel then
     says which texels a triangle covers); the originals of the receivers are hidden for the bake, everything else
     (glass, lamps, portals, the world) lights the scene as the artist made it.  Materials with no diffuse closure
     (chrome) bake as white diffuse (else their diffuse pass is 0); glass / emission-only / camera-invisible objects
     are not receivers.  Device: OptiX, else CUDA (HIP / oneAPI / Metal), else CPU; the one used is reported.
  5. post: per atlas, uncovered texels of every tile are filled from their covered neighbours (DILATE_STEPS texels,
     then the tile's mean, so bilinear filtering and mips never pull black, and the denoiser never sees a chart
     border against black), OpenImageDenoise (Blender's own library, HDR, colour only), covered texels kept and the
     fill redone around them, then seams stitched (texels on both sides of a UV seam of one edge set to their mean).
  6. out: `lightmaps/WSLM_<n>.exr` (linear, half float, RGB, Blender's irradiance units), `WSLM_<n>_mask.png`
     (covered texels), `WSLM_<n>_preview.png` (tone-mapped, for eyes only) and bake.json (bake_record /
     validate_bake), with the lightmap audit's black share and noise per placement measured on the covered texels,
     on the float atlas and as the audit would read it after an HQ encode (hq_luminance: C3's encoding simulated).

Pure parts (presets, the job, placement resolution, the budget, packing, scale / bias, device choice, bake.json
validation, the PASS line) need neither Blender nor numpy (Tools/blender/tests/test_light_bake.py).  The numpy parts
(dilate, fill, stitch, metrics, HQ simulation, OIDN) run in Blender's Python; the bpy part is `bake()`.
"""
import hashlib
import json
import math
import os
import sys
import time

from . import lightmap_uv as lmu
from . import sidecar as sc
from . import texel_density as td

SCHEMA = 1
KIND = "webship_cycles_lightmaps"
BAKE_JSON = "bake.json"
UV_ATLAS = "wsAtlas"              # the bake-only UV (wsLightmap placed in the atlas); never exported
PAD = 1                           # texels of padding per tile side (Lightmass: bPadMappings)
DILATE_STEPS = 4                  # texels filled from covered neighbours before the tile mean takes over
STITCH_PASSES = 2
BLACK_ABS, BLACK_REL = 0.002, 0.01   # lightmap_audit.mjs: black = L < max(BLACK_ABS, BLACK_REL * the node's p95)
NOISE_EPS = 1e-4                  # lightmap_audit.mjs: |L - med3x3| / (mean3x3 + NOISE_EPS)
LUMA = (0.2126, 0.7152, 0.0722)
PASS_TAG = "WEBSHIP_BLENDER_LIGHTBAKE"
PROGRESS_TAG = "WEBSHIP_BLENDER_PROGRESS"

# BC5.  "directional" = C4's MonoSH term (three tilted bakes more: L0 colour + an L1 luminance direction per texel)
# "density" = L3: "importance" spends the band rule's texels where the cameras / walk grid see them and the light
# changes (texel_density.py: a point pre-bake, a greedy allocation, charts of a big surface scaled apart); "bands" = the
# band rule alone (C1-C4), the Preview's: no pre-bake.  "scene" (the default): the scene's own Cycles render settings
# (Render Properties: samples, device, denoise; the light paths are applied in every preset), with Production's
# direction and texel density; samples None = the scene's (scene_settings)
PRESETS = {
    "scene": {"samples": None, "directional": True, "density": "importance", "label": "Scene render"},
    "preview": {"samples": 64, "directional": False, "density": "bands", "label": "Preview"},
    "production": {"samples": 512, "directional": True, "density": "importance", "label": "Production"},
    "final": {"samples": 2048, "directional": True, "density": "importance", "label": "Final"},
}
GPU_ORDER = ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL")
DENOISERS = ("RT", "RTLightmap")
DENOISE_GUARD = 8                 # texels of a chart's own extension around it in its denoise crop
TINY_TILE = 4                     # texels a side of a tiny placement's constant tile in the web atlas (cycles_lightmaps.mjs:
                                  # one UASTC / BC block, so block compression keeps the colour exact)
VEG_SCRATCH_RES = 16              # texels a side of a vegetation placement's scratch tile (job vegetation "constant"): enough
                                  # for one colour + an L1 direction; the Pavilion garden's 9.6 k plants at their band
                                  # sizes would need 55 M scratch texels
TINY_RIDGE = 0.02                 # the L1 fit's ridge on d (x the texel count): a prop seen from one side keeps no direction
TINY_DIR_MAX = 2.0                # |d| of E(n) = c (1 + d.n): 2 = a single distant light's clamped cosine
# C4 (MonoSH): the irradiance against the surface normal n0 and three normals tilted DIR_TILT_DEG from it (azimuths
# DIR_AZIMUTHS in the texel's tangent frame), solved per texel for E(n) = A + B . n (the L1 cosine-convolved form)
SUN_MASK_SCALES = (1, 2, 4)
SUN_RESIDUAL_WARN = 0.05          # X1: a texel whose sun-less light went under -this x the sun's own (clipped to 0) is a
                                  # mismatch between the full bake and the mask (counted in bake.json sun.clipped_share)
DIR_TILT_DEG = 45.0
DIR_AZIMUTHS = (0.0, 120.0, 240.0)
DIR_FRAME_Z = 0.9                 # the tangent frame: T = cross(ref, n), ref = Z when |n.z| < this, else X (the bake's
                                  # node group computes the same, light_bake._tilt_group)
DIR_FRAME_EPS = 0.01              # texels this close to the switch keep no direction (GPU and numpy may pick differently)
DIR_UT_MAX = 2.0                  # cap on |the tangential gradient| u_t = B_t / E(n0) (grazing light: E small, B large)
DIR_UN_RANGE = (0.0, 0.0)         # cap on u_n = B_n / E(n0) (d = u / (1 - u_n), k = 1 / (1 - u_n)). Measured on the
                                  # Classroom: u_n is mostly > 0.6, and any k != 1 makes the LEVEL depend on reading d
                                  # against its own normal (the decode at n0 is E(n0) (1 + d . n0) / k): a thin tube or
                                  # frame whose texels are mixed around its circumference (bilinear, mips) averages d's
                                  # normal parts away and reads E(n0) / k, up to 0.3 stop dark (chair legs, window
                                  # frames). With u_n = 0 (k = 1, d tangent to the surface) a mixed d reads ~ E(n0);
                                  # what is lost is only the second-order term u_n (cos(tilt) - 1): under 2 % at 15
                                  # degrees of normal-map tilt, 7 % at 30

DEFAULT_JOB = {
    "scene": None,                # None: the file's current scene
    "preset": "scene",            # scene: the scene's render settings (samples, device, denoise, light paths); preview /
                                  # production / final: the preset's samples and denoise on the scene's light paths
    "out_dir": None,              # required
    "atlas_max": 2048,            # the largest atlas side (Quest: 2k)
    "texel_budget": 32 * 1024 * 1024,   # allocated tile texels; over it every tile is halved (warned)
    "resolution_scale": 1.0,      # a power of two: 2 = four times the texels (the reference bakes' "x2")
    "lightmaps": "interior",      # lightmap_uv.settings_from: a profile name, a profile or its "bake" block
    "lightmap_mode": "auto",      # auto: keep a clean wsLightmap already in the file; refresh: make them all again
    "device": "AUTO",             # AUTO | GPU | OPTIX | CUDA | HIP | ONEAPI | METAL | CPU; AUTO in preset "scene" = the
                                  # scene's device (GPU: compute_type, else the first of GPU_ORDER present)
    "compute_type": None,         # the Cycles compute device type of the session that made the job (a user preference:
                                  # the runner's --factory-startup Blender has none); None: the first of GPU_ORDER
    "render": None,               # the scene's render settings as the export saw them (sidecar.render_row: the sidecar's
                                  # "render"); None: read from the scene being baked. Its keys win over the scene's
    "samples": None,              # None: the preset's (preset "scene": the scene's)
    "denoise": None,              # None: preset "scene" = the scene's use_denoising, a preset = on. The denoiser is
                                  # the bake's own per-chart OIDN either way (lightmaps, not the camera's denoiser)
    "denoiser": "RT",             # RT (OIDN's camera filter, HDR, colour only) or RTLightmap (its lightmap filter, from a
                                  # library that has the weights; missing everywhere = RT with a warning). L2 measured
                                  # RTLightmap on the Classroom: smoother (audit noise 0.0019 vs 0.0047) but dark / tinted
                                  # blotches on the front wall at any inputScale, so RT stays the default
    "denoise_scope": "chart",     # chart: each UV chart denoised alone, inside its own extension (nothing bleeds
                                  # between charts); atlas: the whole atlas at once (C2's way, for A/B)
    "oidn_dir": None,             # a folder holding an OpenImageDenoise library WITH the RTLightmap weights (Blender's
                                  # has none); None: WEBSHIP_OIDN_DIR, else the Unreal Engine installs are tried
    "directional": None,          # C4 MonoSH: also bake three tilted normals and write WSLM_<n>_dir.exr (None: the
                                  # preset's; production and final bake it)
    "dir_tilt": DIR_TILT_DEG,     # degrees between the surface normal and the tilted bake normals
    "vegetation": "constant",     # placements with the vegetation role (sidecar roles: the object's / its instancer's
                                  # webship_role, else a collection name): "constant" = off the atlas like tiny props,
                                  # one colour + an L1 direction per plant (X2 replaces it with a probe grid); "atlas" =
                                  # a tile each, as any mesh. Pavilion garden: 9.6 k plants took 95 % of the tile
                                  # texels, the texel budget then quartered every tile (ground 256, pavilion ~1 %)
    "tiny_m": 0.1,                # placements smaller than this (metres, the box's largest side) leave the atlas: their
                                  # light is one colour + an L1 direction (fitted to a scratch bake), 0 = off
    "stitch": True,
    "normal_maps": False,         # False: irradiance on the smooth normal (normal maps / bump cut in the bake copies)
    "previews": True,
    "buried": True,               # texels inside other geometry filled from their neighbours, as Lightmass does
    "keep_raw": False,
    "lit_view": False,            # debug: also render the baked lighting from the scene camera (lit_view.png)            # also write the bake before denoise / dilation (WSLM_<n>_raw.exr) and measure it
    "blend": None,                # informational: the .blend the job is for (the runner warns on a mismatch)
    "rev": None,                  # informational: the web export's bake revision (cyclesmaps.py BAKE_REV; a new one
                                  # changes the job, so the step bakes again after the bake code changed)
    "uv_cache": None,             # the export's wsLightmap_cache.json (or its folder): its layouts are put back on the
                                  # same geometry instead of being made again (C3: ~108 s on the Classroom)
    "density": None,              # L3: "importance" | "bands" (None: the preset's; texel_density.py)
    "density_goal": "band",       # goal_res: "band" (default: the floors of the automatic budget, texel_density plan_auto); "high" = the real texel density (the layout's UV use counted) at the band's
                                  # upper end for structure, its lower end for props; "band" = the band rule as before
    "density_opts": None,         # L3: texel_density.DEFAULTS overrides
    "views": None,                # L3: extra viewpoints [{"pos": [x, y, z] Blender world, "weight": w}] besides the
                                  # scene's cameras and their walk grid
    "sun_mask": None,             # X1 (Docs/PLAN_BLENDER_BAKE.md "X1 sun"): the strongest render-visible Sun lamp's DIRECT
                                  # light leaves the atlases and its visibility is baked as a mask (WSLM_<n>_sun.png, the
                                  # viewer adds the sun live x the mask: lightmap_decode.js SUN_MASK). None = auto: on for an
                                  # exterior profile (lightmaps "exterior") with a sun, off otherwise; true / false forces
    "sun_mask_scale": 2,          # X1: mask texels per lightmap texel side (1, 2 or 4): the same UVs at that density
    "pack_shuffle": 0,            # debug (L3's control): > 0 packs tiles of equal size in an order seeded by it, so
                                  # the same allocation lands elsewhere in the atlas: Cycles' bake noise follows the
                                  # texel's position, this measures how much a region moves from that alone
}


# =============================================================================================== pure: the job

def is_pow2(n):
    return isinstance(n, int) and n > 0 and not (n & (n - 1))


def job_from(data):
    """(job, problems): the job dict completed with DEFAULT_JOB and checked.  A job with problems must not run."""
    job = dict(DEFAULT_JOB)
    probs = []
    if not isinstance(data, dict):
        return job, ["the job is not a JSON object"]
    unknown = sorted(k for k in data if k not in DEFAULT_JOB)
    if unknown:
        probs.append("unknown job keys: %s" % ", ".join(unknown))
    job.update({k: v for k, v in data.items() if k in DEFAULT_JOB})
    job["preset"] = str(job["preset"] or "").lower()
    if job["preset"] not in PRESETS:
        probs.append("preset %r: one of %s" % (job["preset"], sorted(PRESETS)))
    if not job["out_dir"] or not isinstance(job["out_dir"], str):
        probs.append("out_dir is required")
    try:
        job["atlas_max"] = int(job["atlas_max"])
        if not is_pow2(job["atlas_max"]) or not 64 <= job["atlas_max"] <= 16384:
            probs.append("atlas_max %s: a power of two in 64..16384" % job["atlas_max"])
    except (TypeError, ValueError):
        probs.append("atlas_max must be an integer")
    if job["texel_budget"] is not None:
        try:
            job["texel_budget"] = int(job["texel_budget"])
            if job["texel_budget"] <= 0:
                probs.append("texel_budget must be positive")
        except (TypeError, ValueError):
            probs.append("texel_budget must be an integer or null")
    try:
        rs = float(job["resolution_scale"])
        if rs <= 0 or abs(math.log2(rs) - round(math.log2(rs))) > 1e-9:
            probs.append("resolution_scale %s: a power of two (0.5, 1, 2, ...)" % rs)
        job["resolution_scale"] = rs
    except (TypeError, ValueError):
        probs.append("resolution_scale must be a number")
    job["device"] = str(job["device"] or "AUTO").upper()
    if job["compute_type"] is not None:
        job["compute_type"] = str(job["compute_type"]).upper()
        if job["compute_type"] in ("NONE", ""):
            job["compute_type"] = None
        elif job["compute_type"] not in GPU_ORDER:
            probs.append("compute_type %r: null or one of %s" % (job["compute_type"], ", ".join(GPU_ORDER)))
    if job["render"] is not None:
        probs.extend(sc.validate_render(job["render"]))
    if job["denoise"] is not None and not isinstance(job["denoise"], bool):
        probs.append("denoise must be true, false or null")
    if job["device"] not in ("AUTO", "GPU", "CPU") + GPU_ORDER:
        probs.append("device %r: AUTO, CPU or one of %s" % (job["device"], ", ".join(GPU_ORDER)))
    if job["samples"] is not None:
        try:
            job["samples"] = int(job["samples"])
            if job["samples"] < 1:
                probs.append("samples must be at least 1")
        except (TypeError, ValueError):
            probs.append("samples must be an integer or null")
    if job["uv_cache"] is not None and not isinstance(job["uv_cache"], str):
        probs.append("uv_cache must be a path or null")
    if str(job["denoiser"]) not in DENOISERS:
        probs.append("denoiser %r: one of %s" % (job["denoiser"], ", ".join(DENOISERS)))
    if job["denoise_scope"] not in ("chart", "atlas"):
        probs.append("denoise_scope %r: chart or atlas" % job["denoise_scope"])
    if job["oidn_dir"] is not None and not isinstance(job["oidn_dir"], str):
        probs.append("oidn_dir must be a path or null")
    if job["density_goal"] not in DENSITY_GOALS:
        probs.append("density_goal %r: one of %s" % (job["density_goal"], ", ".join(DENSITY_GOALS)))
    if job["vegetation"] not in ("constant", "atlas"):
        probs.append("vegetation %r: constant or atlas" % job["vegetation"])
    try:
        job["tiny_m"] = float(job["tiny_m"] or 0.0)
        if job["tiny_m"] < 0:
            probs.append("tiny_m must be >= 0")
    except (TypeError, ValueError):
        probs.append("tiny_m must be a number")
    if job["directional"] is not None and not isinstance(job["directional"], bool):
        probs.append("directional must be true, false or null")
    try:
        job["dir_tilt"] = float(job["dir_tilt"])
        if not 10.0 <= job["dir_tilt"] <= 75.0:
            probs.append("dir_tilt %s: 10..75 degrees" % job["dir_tilt"])
    except (TypeError, ValueError):
        probs.append("dir_tilt must be a number")
    if job["sun_mask"] is not None and not isinstance(job["sun_mask"], bool):
        probs.append("sun_mask must be true, false or null")
    try:
        job["sun_mask_scale"] = int(job["sun_mask_scale"])
        if job["sun_mask_scale"] not in SUN_MASK_SCALES:
            probs.append("sun_mask_scale %s: one of %s" % (job["sun_mask_scale"], SUN_MASK_SCALES))
    except (TypeError, ValueError):
        probs.append("sun_mask_scale must be an integer")
    if job["lightmap_mode"] not in ("auto", "refresh"):
        probs.append("lightmap_mode %r: auto or refresh" % job["lightmap_mode"])
    if job["density"] is not None and job["density"] not in td.MODES:
        probs.append("density %r: one of %s (or null: the preset's)" % (job["density"], ", ".join(td.MODES)))
    probs.extend(td.opts_from(job["density_opts"])[1])
    try:
        job["pack_shuffle"] = int(job["pack_shuffle"] or 0)
    except (TypeError, ValueError):
        probs.append("pack_shuffle must be an integer")
    if job["views"] is not None:
        if not isinstance(job["views"], list) or not all(
                isinstance(v, dict) and isinstance(v.get("pos"), list) and len(v["pos"]) == 3 and all(map(_num, v["pos"]))
                for v in job["views"]):
            probs.append("views: a list of {\"pos\": [x, y, z], \"weight\": w}")
    try:
        lmu.settings_from(job["lightmaps"])
    except (ValueError, AttributeError, TypeError) as e:
        probs.append("lightmaps: %s" % e)
    return job, probs


FALLBACK_SAMPLES = 512           # preset "scene" with no samples to read (Production's)
ADAPTIVE_NOTE = ("Cycles bakes have no adaptive sampling: every texel takes the samples (the scene's maximum); the "
                 "scene's noise threshold and minimum samples apply to its camera renders only")


def scene_settings(scene_row, job_row=None):
    """(render row, keys that differ): the scene's own render settings (sidecar.render_row of the .blend being baked)
    overlaid with the job's `render` (the export's copy: it wins, the differences are reported).  Pure."""
    row = dict(scene_row or {})
    diffs = []
    for k, v in (job_row or {}).items():
        if k in row and row[k] != v and k != "compute_type":
            diffs.append(k)
        row[k] = v
    return row, sorted(diffs)


def samples_of(job, render=None):
    """(samples, from): the job's samples, else the preset's, else (preset "scene") the scene's render samples."""
    if job.get("samples"):
        return int(job["samples"]), "job"
    s = PRESETS[job["preset"]]["samples"]
    if s:
        return int(s), "preset"
    if render and render.get("samples"):
        return int(render["samples"]), "scene"
    return FALLBACK_SAMPLES, "fallback"


def denoise_of(job, render=None):
    """(on, from): the job's denoise, else (preset "scene") the scene's use_denoising, else on."""
    if job.get("denoise") is not None:
        return bool(job["denoise"]), "job"
    if job.get("preset") == "scene" and render and "use_denoising" in render:
        return bool(render["use_denoising"]), "scene"
    return True, "preset"


def device_of(job, render=None):
    """The device wanted (setup_device / pick_device): an explicit job device wins; preset "scene" takes the scene's
    device (CPU, or GPU = the compute type the job carries, else the render row's, else the best GPU present); a
    preset takes the job's compute type when it carries one, else the best GPU (AUTO).  Pure."""
    d = (job.get("device") or "AUTO").upper()
    if d != "AUTO":
        return d
    ct = job.get("compute_type") or (render or {}).get("compute_type")
    if job.get("preset") == "scene" and (render or {}).get("device") == "CPU":
        return "CPU"
    return ct if ct in GPU_ORDER else "AUTO"


def density_of(job):
    """L3: this job's texel density mode: the job's own, else the preset's."""
    return job["density"] if job.get("density") else PRESETS[job["preset"]].get("density", "bands")


def sun_mask_of(job, has_sun):
    """X1: whether this job bakes the sun as a mask: the job's own choice (true needs a sun), else on for an exterior
    lightmap profile with a sun.  An interior's window sun stays in its lightmap (Classroom: untouched)."""
    if not has_sun:
        return False
    if job.get("sun_mask") is not None:
        return bool(job["sun_mask"])
    lm = job.get("lightmaps")
    return lm == "exterior" or (isinstance(lm, dict) and (lm.get("name") == "exterior" or lm.get("profile") == "exterior"))


def directional_of(job):
    """C4: whether this job bakes the directional (MonoSH) term: the job's own choice, else the preset's."""
    return bool(job["directional"]) if job.get("directional") is not None else bool(PRESETS[job["preset"]]["directional"])


def tilt_normals_local(theta_deg=DIR_TILT_DEG):
    """The four bake normals in the texel's tangent frame (T, B, n): n0 = (0, 0, 1), then three tilted theta_deg from
    it at DIR_AZIMUTHS.  Pure."""
    t = math.radians(theta_deg)
    out = [(0.0, 0.0, 1.0)]
    for a in DIR_AZIMUTHS:
        r = math.radians(a)
        out.append((math.sin(t) * math.cos(r), math.sin(t) * math.sin(r), math.cos(t)))
    return out


def monosh_from_u(ut, vt, un):
    """The stored direction d (local frame) and k = 1 + d . n0 from the measured relative gradient u = B / E(n0)
    (ut, vt tangential, un normal), capped (DIR_UT_MAX, DIR_UN_RANGE).  d = u / (1 - u_n) is the one direction for which
    the decode's E(n) = E(n0) (1 + d . n) / (1 + d . n0) has gradient u at n0: the tangential response (what a normal
    map tilts into) is kept exactly, only the second-order normal part is capped.  Pure (floats)."""
    m = math.hypot(ut, vt)
    if m > DIR_UT_MAX:
        ut, vt = ut * DIR_UT_MAX / m, vt * DIR_UT_MAX / m
    un = min(max(un, DIR_UN_RANGE[0]), DIR_UN_RANGE[1])
    k = 1.0 / (1.0 - un)
    return (ut * k, vt * k, un * k), k


# =============================================================================================== pure: resolution

def placement_res(row, side_m, size_m, cfg):
    """The tile resolution of one placement of a mesh laid out by C1 (row: its lightmap_uv row with res / res_min):
    the lighting step's band rule for THIS placement (bake_budget.band_res: a placement over its band's high end is
    lowered, one under the low end raised), never under the mesh's res_min (C1 planned the margins for it, and a
    raised mesh keeps its floor)."""
    res, res_min = int(row["res"]), int(row["res_min"])
    band = (cfg.get("density_texels_per_m") or {}).get(lmu.class_of(size_m, cfg))
    if band and side_m > 0:
        r = lmu.band_res(res, side_m, (float(band[0]), float(band[1])), int(cfg["lightmap_min"]),
                         int(cfg["lightmap_max"]))
    else:
        r = res
    return max(int(r), res_min)


DENSITY_GOALS = ("high", "band")
MIN_UTIL = 0.05                   # a layout's UV use is never taken under this (a broken one would ask for huge tiles)


def goal_res(row, side_m, size_m, cfg, atlas_max, goal="high"):
    """The tile resolution one placement gets.  "band" = placement_res (the lighting step's band rule, Lightmass'
    numbers: it reads res / side as the density, i.e. a UV square the mesh fills entirely).  "high" (the default):
    the density the texels really give, (res - 2) x sqrt(uv_area) / side, brought up to the band's UPPER end for
    structure (walls, floors, ceilings: the surfaces the eye rests on; interior 40 texels/m) and its lower end for
    props, never under the band rule, at most atlas_max.  Vol3's room walls (312 m2, 12 % UV use at 1024) came out at
    20 texels/m under the band rule's "40 per metre", the ceiling at 14.  Pure."""
    r0 = placement_res(row, side_m, size_m, cfg)
    if goal != "high" or side_m <= 0:
        return r0
    band = (cfg.get("density_texels_per_m") or {}).get(lmu.class_of(size_m, cfg))
    if not band:
        return r0
    target = float(band[1] if lmu.class_of(size_m, cfg) == "structure" else band[0])
    u = max(float(row.get("uv_area") or 1.0), MIN_UTIL)
    need = target * side_m / math.sqrt(u) + 2 * PAD
    r = 2 ** int(math.ceil(math.log2(max(need, 4.0))))
    return int(min(max(r, r0), int(atlas_max)))


def scaled_res(res, scale, atlas_max):
    """res x scale (a power of two), at least 4 texels (two of padding, two of chart), at most the atlas."""
    r = int(round(res * scale))
    r = 2 ** max(2, int(round(math.log2(max(r, 1)))))
    return min(r, int(atlas_max))


def fit_budget(resolutions, budget, atlas_max, scale=1.0):
    """(scale, resolutions): the job's resolution scale halved until the tiles' texels fit the budget (None = no
    budget).  Halving stops when every tile is at its 4-texel floor."""
    s = float(scale)
    while True:
        rs = [scaled_res(r, s, atlas_max) for r in resolutions]
        if budget is None or sum(r * r for r in rs) <= budget or all(r <= 4 for r in rs):
            return s, rs
        s /= 2.0


# =============================================================================================== pure: packing

def morton_xy(i):
    """Z-order cell i -> (x, y): x from the even bits, y from the odd ones (cells 0, 1 lie side by side)."""
    x = y = 0
    b = 0
    while i:
        x |= (i & 1) << b
        i >>= 1
        y |= (i & 1) << b
        i >>= 1
        b += 1
    return x, y


def atlas_shape(used_texels):
    """The smallest (width, height) holding the first `used_texels` cells of a Z-order curve: a power-of-two square,
    or a 2:1 rectangle (width = 2 x height)."""
    m = 0
    while (1 << m) < used_texels:
        m += 1
    return (1 << ((m + 1) // 2), 1 << (m // 2))


def pack_tiles(sizes, atlas_max):
    """Power-of-two squares into atlases of at most atlas_max x atlas_max.  sizes: [res]; returns (places, atlases):
    places[i] = (atlas, x, y) with y counted from the TOP row (glTF / file order), atlases = [(width, height)].
    Largest first (ties in input order), each tile at the next Z-order cell of its size: tiles sorted by decreasing
    power of two always land on a cell boundary, so an atlas has no gap until its last tile."""
    cap = int(atlas_max)
    order = sorted(range(len(sizes)), key=lambda i: (-int(sizes[i]), i))
    places = [None] * len(sizes)
    used = []
    cur = -1
    cursor = cap * cap
    for i in order:
        s = int(sizes[i])
        if not is_pow2(s) or s > cap:
            raise ValueError("tile %d: size %s is not a power of two up to %d" % (i, s, cap))
        if cursor + s * s > cap * cap:
            used.append(0)
            cur += 1
            cursor = 0
        x, y = morton_xy(cursor)
        places[i] = (cur, x, y)
        cursor += s * s
        used[cur] = cursor
    return places, [atlas_shape(u) for u in used]


def scale_bias(x, y_top, res, width, height, pad=PAD):
    """The tile's mapping of the UVs 0..1 onto its inner res - 2 * pad texels.
    gltf: [su, sv, bu, bv] for uv' = uv * s + b in glTF / the viewer's convention (v down, v' = 0 at the EXR's top
    row: the viewer's coordinateScaleBias); blender: the same in Blender's (v up, row 0 at the bottom)."""
    inner = res - 2 * pad
    su, sv = inner / float(width), inner / float(height)
    bu = (x + pad) / float(width)
    return {"gltf": [su, sv, bu, (y_top + pad) / float(height)],
            "blender": [su, sv, bu, (height - y_top - res + pad) / float(height)]}


# =============================================================================================== pure: device

def pick_device(available, wanted="AUTO"):
    """(type, names) from {type: [device names]} (what Cycles lists per compute type): AUTO / GPU = the first of
    GPU_ORDER that has a device, else CPU; a named type when it has a device, else CPU (the caller warns)."""
    wanted = (wanted or "AUTO").upper()
    order = GPU_ORDER if wanted in ("AUTO", "GPU") else ((wanted,) if wanted != "CPU" else ())
    for t in order:
        if available.get(t):
            return t, list(available[t])
    return "CPU", list(available.get("CPU") or ["CPU"])


# =============================================================================================== pure: bake.json

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def validate_bake(d, out_dir=None):
    """Problems with a bake.json dict (empty list = valid).  out_dir: also check the atlas files exist there."""
    p = []
    if not isinstance(d, dict):
        return ["bake.json is not an object"]
    for k, t in (("schema", int), ("kind", str), ("preset", str), ("samples", int), ("device", dict),
                 ("atlases", list), ("placements", list), ("meshes", dict), ("times", dict), ("texels", dict),
                 ("warnings", list), ("settings", dict), ("uv_set", str)):
        if not isinstance(d.get(k), t) or isinstance(d.get(k), bool):
            p.append("%s: missing or not %s" % (k, t.__name__))
    if p:
        return p
    if d["schema"] != SCHEMA or d["kind"] != KIND:
        p.append("schema / kind: %s / %s" % (d["schema"], d["kind"]))
    if d["preset"] not in PRESETS:
        p.append("preset %r unknown" % d["preset"])
    if d["samples"] < 1:
        p.append("samples %s" % d["samples"])
    if not isinstance(d["device"].get("type"), str):
        p.append("device.type missing")
    if d["uv_set"] != lmu.LM_UV:
        p.append("uv_set %r, expected %r" % (d["uv_set"], lmu.LM_UV))
    cap = d["settings"].get("atlas_max")
    sizes = []
    for i, a in enumerate(d["atlases"]):
        w, h = a.get("width"), a.get("height")
        if a.get("index") != i:
            p.append("atlas %d: index %s" % (i, a.get("index")))
        if not (is_pow2(w) and is_pow2(h)) or (cap and (w > cap or h > cap)):
            p.append("atlas %d: size %sx%s (powers of two up to %s)" % (i, w, h, cap))
        if not isinstance(a.get("file"), str) or not a["file"]:
            p.append("atlas %d: no file" % i)
        elif out_dir and not os.path.isfile(os.path.join(out_dir, a["file"])):
            p.append("atlas %d: %s not written" % (i, a["file"]))
        if a.get("dir_file") is not None and out_dir and not os.path.isfile(os.path.join(out_dir, a["dir_file"])):
            p.append("atlas %d: %s not written" % (i, a["dir_file"]))
        if a.get("sun_file") is not None and out_dir and not os.path.isfile(os.path.join(out_dir, a["sun_file"])):
            p.append("atlas %d: %s not written" % (i, a["sun_file"]))
        if a.get("sun_file") is not None and not isinstance(d.get("sun"), dict):
            p.append("atlas %d: a sun_file without the bake's sun row" % i)
        sizes.append((w or 0, h or 0))
    if not d["placements"]:
        p.append("no placement baked")
    keys = set()
    rects = {}
    alloc = 0
    for j, r in enumerate(d["placements"]):
        tag = "placement %d (%s)" % (j, r.get("object"))
        if r.get("tiny") is not None:                 # off the atlas: one colour + an L1 direction
            t = r["tiny"]
            if r.get("atlas") is not None or r.get("tile") is not None:
                p.append("%s: tiny, yet has an atlas tile" % tag)
            if not isinstance(t, dict) or not all(isinstance(t.get(k), list) and len(t[k]) == 3 and all(map(_num, t[k]))
                                                  for k in ("rgb", "dir")):
                p.append("%s: tiny needs rgb and dir (3 numbers each)" % tag)
            if r.get("key") in keys:
                p.append("%s: key %r twice" % (tag, r.get("key")))
            keys.add(r.get("key"))
            continue
        for k in ("key", "object", "mesh", "atlas", "tile", "scale_bias", "scale_bias_blender", "res"):
            if k not in r:
                p.append("%s: no %s" % (tag, k))
        if any(k not in r for k in ("atlas", "tile", "scale_bias", "res")):
            continue
        if r["key"] in keys:
            p.append("%s: key %r twice" % (tag, r["key"]))
        keys.add(r["key"])
        if r.get("mesh") not in d["meshes"]:
            p.append("%s: mesh %r not in meshes" % (tag, r.get("mesh")))
        a = r["atlas"]
        if not isinstance(a, int) or not 0 <= a < len(sizes):
            p.append("%s: atlas %r" % (tag, a))
            continue
        x, y, w, h = r["tile"]
        W, H = sizes[a]
        if w != r["res"] or h != r["res"] or not is_pow2(r["res"]):
            p.append("%s: tile %s for res %s" % (tag, r["tile"], r["res"]))
        if x < 0 or y < 0 or x + w > W or y + h > H:
            p.append("%s: tile %s outside atlas %dx%d" % (tag, r["tile"], W, H))
        want = scale_bias(x, y, r["res"], W, H)
        for name, got in (("gltf", r["scale_bias"]), ("blender", r.get("scale_bias_blender"))):
            if not isinstance(got, list) or len(got) != 4 or any(abs(g - e) > 1e-9 for g, e in zip(got, want[name])):
                p.append("%s: scale_bias (%s) %s, expected %s" % (tag, name, got, want[name]))
        alloc += w * h
        rects.setdefault(a, []).append((x, y, w, h, j))
        rp = r.get("uv_repack")
        if rp is not None:                            # L3: the charts' map must keep every chart inside the square
            ch = rp.get("charts") if isinstance(rp, dict) else None
            if not isinstance(ch, list) or len(ch) < 2 or not all(
                    isinstance(c, dict) and isinstance(c.get("box"), list) and len(c["box"]) == 4 and all(map(_num, c["box"]))
                    and _num(c.get("s")) and c["s"] > 0 and isinstance(c.get("o"), list) and len(c["o"]) == 2
                    and all(map(_num, c["o"])) for c in ch) or not _num(rp.get("tol")):
                p.append("%s: uv_repack needs tol and 2+ charts {box, s, o}" % tag)
            else:
                for c in ch:
                    b, s_, o = c["box"], c["s"], c["o"]
                    lo = (s_ * b[0] + o[0], s_ * b[1] + o[1])
                    hi = (s_ * b[2] + o[0], s_ * b[3] + o[1])
                    if min(lo) < -1e-4 or max(hi) > 1.0 + 1e-4:
                        p.append("%s: uv_repack moves chart %s outside the UV square" % (tag, b))
                        break
    for a, rs in rects.items():                       # no two tiles overlap (sweep on x)
        rs.sort()
        active = []
        for x, y, w, h, j in rs:
            active = [t for t in active if t[0] + t[2] > x]
            for ax, ay, aw, ah, aj in active:
                if ay < y + h and y < ay + ah:
                    p.append("atlas %d: tiles of placements %d and %d overlap" % (a, aj, j))
            active.append((x, y, w, h, j))
    if d["texels"].get("allocated") != alloc:
        p.append("texels.allocated %s, tiles hold %d" % (d["texels"].get("allocated"), alloc))
    for k, v in d["times"].items():
        if not _num(v):
            p.append("times.%s: %r" % (k, v))
    return p


def pass_line(d, out_dir, seconds=None):
    """The runner's last line when bake.json was written and checked."""
    q = (d.get("quality") or {}).get("hq") or (d.get("quality") or {}).get("float") or {}
    return ("%s PASS preset=%s spp=%d device=%s placements=%d atlases=%d (%s) texels=%d covered=%d black=%s noise=%s "
            "seconds=%s out=%s" % (
                PASS_TAG, d["preset"], d["samples"], d["device"].get("type"), len(d["placements"]),
                len(d["atlases"]), ",".join("%dx%d" % (a["width"], a["height"]) for a in d["atlases"]),
                d["texels"].get("allocated", 0), d["texels"].get("covered", 0), _fmt(q.get("black_share_median")),
                _fmt(q.get("noise_median")), seconds if seconds is not None else d["times"].get("total"), out_dir))


def _fmt(v):
    return "-" if v is None else ("%.4g" % v)


def median(vals):
    """lightmap_audit's median: the sorted value at round(0.5 * (n - 1)) (no averaging)."""
    v = sorted(x for x in vals if x is not None)
    return v[int(round(0.5 * (len(v) - 1)))] if v else None


def summarize(rows):
    """Medians over placements (the audit reports medians per node) + the worst black / noise."""
    ok = [r for r in rows if r.get("covered")]
    return {"placements": len(ok),
            "black_share_median": median([r.get("black_share") for r in ok]),
            "noise_median": median([r.get("noise") for r in ok]),
            "black_share_mean": (sum(r["black_share"] for r in ok) / len(ok)) if ok else None,
            "covered": sum(r["covered"] for r in ok)}


# =============================================================================================== numpy (in Blender)

def _np():
    import numpy as np
    return np


def _shift(a, dy, dx, fill):
    """out[y, x] = a[y + dy, x + dx], `fill` outside."""
    np = _np()
    out = np.full_like(a, fill)
    H, W = a.shape[:2]
    ys, yd = (slice(dy, H), slice(0, H - dy)) if dy >= 0 else (slice(0, H + dy), slice(-dy, H))
    xs, xd = (slice(dx, W), slice(0, W - dx)) if dx >= 0 else (slice(0, W + dx), slice(-dx, W))
    out[yd, xd] = a[ys, xs]
    return out


_N8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def dilate(rgb, filled, tid, steps=DILATE_STEPS):
    """Unfilled texels of a tile take the mean of their filled 8-neighbours OF THE SAME TILE, `steps` times.
    rgb (H, W, 3) float32, filled bool (H, W), tid int32 (H, W), -1 outside tiles.  Returns (rgb, filled) copies."""
    np = _np()
    rgb = rgb.copy()
    filled = filled.copy()
    same = [(_shift(tid, dy, dx, -1) == tid) & (tid >= 0) for dy, dx in _N8]
    for _ in range(steps):
        todo = (~filled) & (tid >= 0)
        if not todo.any():
            break
        acc = np.zeros_like(rgb)
        cnt = np.zeros(filled.shape, np.float32)
        for (dy, dx), sm in zip(_N8, same):
            ok = todo & sm & _shift(filled, dy, dx, False)
            acc += _shift(rgb, dy, dx, 0.0) * ok[..., None]
            cnt += ok
        new = cnt > 0
        rgb[new] = acc[new] / cnt[new][:, None]
        filled |= new
    return rgb, filled


def fill_tiles(rgb, filled, tid, n_tiles):
    """Texels still unfilled: their tile's mean (of its filled texels); outside every tile: the atlas mean."""
    np = _np()
    rgb = rgb.copy()
    t = tid[filled]
    cnt = np.bincount(t[t >= 0], minlength=n_tiles).astype(np.float64)
    means = np.zeros((n_tiles, 3))
    for c in range(3):
        means[:, c] = np.bincount(t[t >= 0], weights=rgb[..., c][filled][t >= 0], minlength=n_tiles)
    means /= np.maximum(cnt, 1)[:, None]
    hole = (~filled) & (tid >= 0)
    rgb[hole] = means[tid[hole]].astype(rgb.dtype)
    out = tid < 0
    if out.any():
        rgb[out] = rgb[filled].mean(axis=0) if filled.any() else 0.0
    return rgb


def stitch(rgb, ia, ib, passes=STITCH_PASSES):
    """Seam stitching: ia[k], ib[k] = flat texel indices on the two sides of a UV seam at the same point of one
    edge; both get the mean of the pair (a texel in several pairs: the mean of its pairs).  `passes` times."""
    np = _np()
    if not len(ia):
        return rgb
    H, W, _ = rgb.shape
    flat = rgb.reshape(-1, 3)
    for _ in range(passes):
        avg = 0.5 * (flat[ia] + flat[ib])
        acc = np.zeros_like(flat)
        cnt = np.zeros(len(flat), np.float32)
        np.add.at(acc, ia, avg)
        np.add.at(acc, ib, avg)
        np.add.at(cnt, ia, 1.0)
        np.add.at(cnt, ib, 1.0)
        m = cnt > 0
        flat[m] = acc[m] / cnt[m][:, None]
    return flat.reshape(H, W, 3)


def label_charts(mask, tid):
    """The UV charts as the bake sees them: 8-connected components of `mask` texels of ONE tile (a component never
    crosses a tile border).  Row runs, joined to the overlapping runs of the row above (union-find over runs, so the
    Python loop is per run, not per texel).  Returns (labels int32 (H, W), -1 outside; count, boxes int (n, 4):
    y0, y1, x0, x1 inclusive)."""
    np = _np()
    H, W = mask.shape
    m = mask & (tid >= 0)
    same = np.zeros_like(m)
    same[:, 1:] = m[:, 1:] & m[:, :-1] & (tid[:, 1:] == tid[:, :-1])
    start = m & ~same
    end = m.copy()
    end[:, :-1] &= ~same[:, 1:]
    ys, xs = np.nonzero(start)
    _, xe = np.nonzero(end)
    n = len(ys)
    lab = np.full((H, W), -1, np.int32)
    if not n:
        return lab, 0, np.zeros((0, 4), np.int64)
    rt = tid[ys, xs]
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    row_first = np.searchsorted(ys, np.arange(H + 1))
    ysl, xsl, xel, rtl = ys.tolist(), xs.tolist(), xe.tolist(), rt.tolist()
    rfl = row_first.tolist()
    for y in range(1, H):
        a0, a1 = rfl[y - 1], rfl[y]          # runs of the row above
        b0, b1 = rfl[y], rfl[y + 1]          # runs of this row
        i = a0
        for j in range(b0, b1):
            lo, hi = xsl[j] - 1, xel[j] + 1   # 8-connected: diagonal neighbours count
            while i < a1 and xel[i] < lo:
                i += 1
            k = i
            while k < a1 and xsl[k] <= hi:
                if rtl[k] == rtl[j]:
                    ra, rb = find(k), find(j)
                    if ra != rb:
                        parent[max(ra, rb)] = min(ra, rb)
                k += 1
    roots = np.array([find(a) for a in range(n)], np.int64)
    uniq, comp = np.unique(roots, return_inverse=True)
    lens = xe - xs + 1
    flat = np.repeat(ys * W + xs - np.concatenate(([0], np.cumsum(lens)[:-1])), lens) + np.arange(lens.sum())
    lab.ravel()[flat] = np.repeat(comp, lens).astype(np.int32)
    k = len(uniq)
    boxes = np.empty((k, 4), np.int64)
    boxes[:, 0] = H
    boxes[:, 1] = -1
    boxes[:, 2] = W
    boxes[:, 3] = -1
    np.minimum.at(boxes[:, 0], comp, ys)
    np.maximum.at(boxes[:, 1], comp, ys)
    np.minimum.at(boxes[:, 2], comp, xs)
    np.maximum.at(boxes[:, 3], comp, xe)
    return lab, k, boxes


def push_pull(rgb, known):
    """Every texel not `known` filled smoothly from the known ones (a pull-push pyramid: means of the known texels
    2 x 2 at a time going down, then each level's holes from the coarser level, bilinear, coming up).  rgb (h, w, 3)."""
    np = _np()
    h, w = known.shape
    if known.all() or not known.any() or (h <= 1 and w <= 1):
        return rgb if known.any() else np.zeros_like(rgb)
    H2, W2 = (h + 1) // 2, (w + 1) // 2
    k = np.zeros((2 * H2, 2 * W2), np.float32)
    k[:h, :w] = known
    a = np.zeros((2 * H2, 2 * W2, 3), np.float32)
    a[:h, :w] = rgb * known[..., None]
    sk = k.reshape(H2, 2, W2, 2).sum(axis=(1, 3))
    sa = a.reshape(H2, 2, W2, 2, 3).sum(axis=(1, 3))
    coarse = push_pull(np.where(sk[..., None] > 0, sa / np.maximum(sk, 1e-9)[..., None], 0.0).astype(np.float32),
                       sk > 0)
    # bilinear up: the fine texel centre (y + 0.5) / 2 - 0.5 in the coarse grid
    yy = np.clip((np.arange(h) + 0.5) / 2.0 - 0.5, 0, H2 - 1)
    xx = np.clip((np.arange(w) + 0.5) / 2.0 - 0.5, 0, W2 - 1)
    y0, x0 = np.floor(yy).astype(int), np.floor(xx).astype(int)
    y1, x1 = np.minimum(y0 + 1, H2 - 1), np.minimum(x0 + 1, W2 - 1)
    fy, fx = (yy - y0)[:, None, None], (xx - x0)[None, :, None]
    up = ((coarse[y0][:, x0] * (1 - fx) + coarse[y0][:, x1] * fx) * (1 - fy) +
          (coarse[y1][:, x0] * (1 - fx) + coarse[y1][:, x1] * fx) * fy)
    return np.where(known[..., None], rgb, up).astype(np.float32)


def chart_crops(rgb, valid, lab, boxes, guard=DENOISE_GUARD):
    """One denoise crop per chart: its box + `guard` texels, the chart's valid texels as baked and everything else
    its OWN extension (DILATE_STEPS rings from its texels, then pull-push): no other chart, no tile mean, so the
    denoiser sees one continuous surface and nothing leaks between charts.  Returns [(chart, y0, x0, crop)];
    a chart with no valid texel (all buried) gets no crop."""
    np = _np()
    H, W = lab.shape
    out = []
    for c in range(len(boxes)):
        by0, by1, bx0, bx1 = (int(v) for v in boxes[c])
        y0, y1 = max(0, by0 - guard), min(H, by1 + 1 + guard)
        x0, x1 = max(0, bx0 - guard), min(W, bx1 + 1 + guard)
        own = (lab[y0:y1, x0:x1] == c) & valid[y0:y1, x0:x1]
        if not own.any():
            continue
        sub = np.where(own[..., None], rgb[y0:y1, x0:x1], 0.0).astype(np.float32)
        zero = np.zeros(own.shape, np.int32)
        sub, f = dilate(sub, own, zero)
        out.append((c, y0, x0, push_pull(sub, f)))
    return out


def input_scale_of(rgb, valid):
    """OIDN's inputScale for the whole bake, as its own HDR auto-exposure computes it (0.18 / the geometric mean of the
    luminance), from the valid texels of every atlas: ONE value, so every chart is denoised alike (no seam)."""
    np = _np()
    L = luminance(rgb)[valid]
    L = L[L > 1e-8]
    if not len(L):
        return 1.0
    return float(0.18 / math.exp(float(np.log(L).mean())))


def fit_tiny(E, N, ridge=TINY_RIDGE, dmax=TINY_DIR_MAX):
    """One placement's irradiance as one colour and an L1 direction: E(n) ~ rgb (1 + d . n).  E (k, 3) irradiance of
    its covered texels, N (k, 3) their unit world normals.  Luminance L = a + b . n by least squares with a ridge on b
    (x k: a prop seen from one side only keeps no direction); rgb = a x the texels' mean chroma, d = b / a clamped to
    |d| <= dmax.  Returns (rgb, d, rmse relative to the mean L)."""
    np = _np()
    E = np.asarray(E, np.float64)
    N = np.asarray(N, np.float64)
    k = len(E)
    L = E @ np.array(LUMA)
    if k == 0:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], None
    A = np.concatenate([np.ones((k, 1)), N], axis=1)
    R = np.diag([0.0, 1.0, 1.0, 1.0]) * ridge * k
    x = np.linalg.solve(A.T @ A + R, A.T @ L)
    a, b = float(x[0]), x[1:]
    Lm = float(L.mean())
    if a <= 1e-9:                          # a direction cannot be read off nothing: the mean, no direction
        a, b = max(Lm, 0.0), np.zeros(3)
    d = b / max(a, 1e-12)
    n = float(np.linalg.norm(d))
    if n > dmax:
        d *= dmax / n
    chroma = E.sum(axis=0) / max(float(L.sum()), 1e-12) if L.sum() > 1e-12 else np.ones(3)
    rgb = chroma * a
    pred = a * (1.0 + N @ d)
    rmse = float(np.sqrt(np.mean((pred - L) ** 2)) / max(Lm, 1e-9))
    return [float(v) for v in rgb], [float(v) for v in d], rmse


def tangent_frame(N):
    """Per texel (..., 3) normals -> (n, T, B, ambiguous): the frame the bake's tilt node group builds (T = cross(ref,
    n) normalised, ref = Z when |n.z| < DIR_FRAME_Z else X; B = cross(n, T)); ambiguous = within DIR_FRAME_EPS of the
    switch (the GPU's normal and this one may pick different references there)."""
    np = _np()
    n = np.asarray(N, np.float64)
    n = n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12)
    az = np.abs(n[..., 2])
    use_z = az < DIR_FRAME_Z
    ref = np.zeros_like(n)
    ref[..., 2] = use_z
    ref[..., 0] = ~use_z
    T = np.cross(ref, n)
    T = T / np.maximum(np.linalg.norm(T, axis=-1, keepdims=True), 1e-12)
    B = np.cross(n, T)
    return n, T, B, np.abs(az - DIR_FRAME_Z) < DIR_FRAME_EPS


def tilted_normals(N, theta_deg=DIR_TILT_DEG):
    """The four bake normals in world space for per-texel normals N (..., 3): [n0, t1, t2, t3]."""
    n, T, B, _ = tangent_frame(N)
    return [T * a + B * b + n * c for a, b, c in tilt_normals_local(theta_deg)]


def solve_monosh(Ls, N, theta_deg=DIR_TILT_DEG, eps=1e-8):
    """C4's per-texel solve.  Ls = four luminance arrays (...): the irradiance baked against n0 and the three tilted
    normals (tilted_normals); N (..., 3) = n0.  E(n) = A + B . n through the four (exactly determined: one constant 4 x
    4 inverse in the tangent frame), u = B / E(n0), then monosh_from_u's caps.  Returns (d (..., 3) in N's frame, k =
    1 + d . n0 (...)): E(n) ~ E(n0) (1 + d . n) / k.  Texels with E(n0) <= eps, or on the frame's switch: d = 0, k = 1."""
    np = _np()
    M = np.array([[1.0] + list(m) for m in tilt_normals_local(theta_deg)])
    x = np.stack([np.asarray(L, np.float64) for L in Ls], axis=-1) @ np.linalg.inv(M).T   # (A, b_t, b_b, b_n)
    n, T, B, amb = tangent_frame(N)
    E0 = np.asarray(Ls[0], np.float64)
    ok = (E0 > eps) & ~amb
    E0s = np.where(ok, E0, 1.0)
    ut, vt, un = [np.where(ok, x[..., i] / E0s, 0.0) for i in (1, 2, 3)]
    m = np.hypot(ut, vt)
    f = np.where(m > DIR_UT_MAX, DIR_UT_MAX / np.maximum(m, 1e-12), 1.0)
    ut, vt = ut * f, vt * f
    un = np.clip(un, DIR_UN_RANGE[0], DIR_UN_RANGE[1])
    k = 1.0 / (1.0 - un)
    d = (T * (ut * k)[..., None] + B * (vt * k)[..., None] + n * (un * k)[..., None])
    return d, k


def luminance(rgb):
    np = _np()
    return (rgb[..., 0] * LUMA[0] + rgb[..., 1] * LUMA[1] + rgb[..., 2] * LUMA[2]).astype(np.float64)


# ---- X1: the sun as a visibility mask (pure: tested without Blender) ------------------------------------------------
# Cycles' DIFFUSE bake (colour pass off) of a sun of strength S (W/m2) and colour c on a texel facing it, unshadowed:
# S c / pi (tests/test_light_bake_blender.py checks it). The sun pass bakes that sun ALONE, direct light only, every BSDF's
# normal turned toward the sun: S c / pi x V, V = the visible fraction of the sun's disc (cut-outs, penumbrae). Then
# the sun's direct share of any bake against a normal n is S c / pi x V x max(0, n . s), taken out of the main bake and
# of C4's three tilted ones, so the lightmap and its MonoSH direction hold everything but the sun.

def sun_bake_irradiance(strength, colour):
    """The bake's value of the sun on an unshadowed texel facing it: strength x colour / pi (Blender's units)."""
    return [float(strength) * float(c) / math.pi for c in colour[:3]]


def visibility_from(S_rgb, E_rgb):
    """V (H, W) in [0, 1] from the sun pass (H, W, 3) and sun_bake_irradiance."""
    np = _np()
    e = max(float(luminance(np.asarray(E_rgb, np.float64)[None, None, :])[0, 0]), 1e-12)
    return np.clip(luminance(S_rgb) / e, 0.0, 1.0).astype(np.float32)


def downsample_mask(Vk, cov_k, k):
    """A k x denser mask to the lightmap's density: the covered texels' mean in each k x k block (the plain mean where a
    block has none).  Vk, cov_k (H k, W k) -> V1 (H, W) float32, cov1 bool (any covered)."""
    np = _np()
    if k == 1:
        return Vk.astype(np.float32), cov_k.astype(bool)
    H, W = Vk.shape[0] // k, Vk.shape[1] // k
    v = Vk.reshape(H, k, W, k).astype(np.float64)
    c = cov_k.reshape(H, k, W, k).astype(np.float64)
    n = c.sum(axis=(1, 3))
    s = (v * c).sum(axis=(1, 3))
    return np.where(n > 0, s / np.maximum(n, 1), v.mean(axis=(1, 3))).astype(np.float32), n > 0


def upsample_mask(V1, k):
    """Nearest upsampling of a lightmap-density mask to k x (the gutters of the dense mask take it)."""
    np = _np()
    return V1 if k == 1 else np.repeat(np.repeat(V1, k, axis=0), k, axis=1)


def sun_direct(E_rgb, V, N, to_sun):
    """The sun's direct share of a bake against normals N (H, W, 3): E x V x max(0, N . s) -> (H, W, 3)."""
    np = _np()
    s = np.asarray(to_sun, np.float64)
    s = s / max(np.linalg.norm(s), 1e-12)
    cos = np.maximum(np.asarray(N, np.float64) @ s, 0.0)
    return (np.asarray(E_rgb, np.float64)[None, None, :] * (V * cos)[..., None]).astype(np.float32)


def remove_sun(rgb, E_rgb, V, N, to_sun, covered=None):
    """rgb minus the sun's direct share, clipped at 0.  Returns (the sun-less rgb, the share of covered texels whose
    residual went under -SUN_RESIDUAL_WARN x the sun's own: a mismatch the clip hid)."""
    np = _np()
    sd = sun_direct(E_rgb, V, N, to_sun)
    out = rgb - sd
    bad = luminance(out) < -SUN_RESIDUAL_WARN * np.maximum(luminance(sd), 1e-9)
    if covered is not None:
        bad &= covered
        n = max(int(covered.sum()), 1)
    else:
        n = max(bad.size, 1)
    return np.maximum(out, 0.0), float(bad.sum()) / n


# C3's encoding as the SB2 spike did it (spike encode_hq.py = Tools/three/lightmap_codec.mjs encodeTexel with k = 1
# and fixed Scale / Add), and lightmap_audit.mjs's decode: what the audit will read from the viewer's atlas.
HQ_LOG_BLACK = 0.01858136
HQ_DIR = 0.6
HQ_SCALE = (2.0, 2.0, 2.0, 12.0)
HQ_ADD_W = math.log2(HQ_LOG_BLACK)


def hq_luminance(rgb):
    """Luminance after an HQ encode (8-bit sRGB of sqrt(UVW / 2), 16-bit LogL over 12 stops) and the audit's decode."""
    np = _np()
    c = np.maximum(rgb.astype(np.float64), 0.0) / HQ_DIR
    L = c @ np.array(LUMA)
    uvw = np.where(L[..., None] > 1e-12, c / np.maximum(L, 1e-12)[..., None], 1.0)
    t = np.clip(uvw / HQ_SCALE[0], 0.0, 1.0)
    s = np.sqrt(t)
    srgb = np.where(s <= 0.0031308, 12.92 * s, 1.055 * np.power(s, 1 / 2.4) - 0.055)
    b = np.round(srgb * 255.0)
    n = np.where(L > 0, (np.log2(L + HQ_LOG_BLACK) - HQ_ADD_W) / HQ_SCALE[3], -0.5 / 255)
    n = np.clip(n, -0.5 / 255, 1 + 0.5 / 255)
    a0 = np.clip(np.round(n * 255), 0, 255)
    a1 = np.clip(np.round((n * 255 - a0 + 0.5) * 255), 0, 255)
    logl = (a0 / 255 + a1 / 255 / 255 - 0.5 / 255) * HQ_SCALE[3] + HQ_ADD_W
    lev = np.maximum(np.power(2.0, logl) - HQ_LOG_BLACK, 0.0) * HQ_DIR
    v = b / 255.0
    lin = np.where(v <= 0.04045, v / 12.92, np.power((v + 0.055) / 1.055, 2.4))   # the audit's SRGB_LUT
    return lev * ((lin * lin * HQ_SCALE[0]) @ np.array(LUMA))


def placement_metrics(L, covered, tid, n_tiles):
    """lightmap_audit.mjs's per-node numbers on covered texels, per tile: black share (L < max(BLACK_ABS, BLACK_REL x
    the tile's p95)), noise (median over texels whose 3x3 is covered by the same tile of |L - med3x3| / (mean3x3 +
    NOISE_EPS)), covered, p50 / p95.  Returns a list of dicts, one per tile id."""
    np = _np()
    L = L.astype(np.float32)
    st = np.stack([L] + [_shift(L, dy, dx, 0.0) for dy, dx in _N8])
    full = covered.copy()
    for dy, dx in _N8:
        full &= _shift(covered, dy, dx, False) & (_shift(tid, dy, dx, -1) == tid)
    v9 = st[:, full]
    ratio = np.abs(v9[0] - np.median(v9, axis=0)) / (v9.mean(axis=0) + NOISE_EPS)
    rt = tid[full]
    out = [{"covered": 0} for _ in range(n_tiles)]
    ct = tid[covered]
    cl = L[covered]
    o = np.argsort(ct, kind="stable")
    ct, cl = ct[o], cl[o]
    bounds = np.searchsorted(ct, np.arange(n_tiles + 1))
    o2 = np.argsort(rt, kind="stable")
    rt, ratio = rt[o2], ratio[o2]
    rb = np.searchsorted(rt, np.arange(n_tiles + 1))
    for t in range(n_tiles):
        vals = np.sort(cl[bounds[t]:bounds[t + 1]])
        n = len(vals)
        if not n:
            continue
        p95 = float(vals[int(round(0.95 * (n - 1)))])
        thr = max(BLACK_ABS, BLACK_REL * p95)
        rr = np.sort(ratio[rb[t]:rb[t + 1]])
        out[t] = {"covered": int(n), "black_share": float((vals < thr).sum()) / n,
                  "noise": float(rr[int(round(0.5 * (len(rr) - 1)))]) if len(rr) else None,
                  "noise_samples": int(len(rr)), "p50": float(vals[int(round(0.5 * (n - 1)))]), "p95": p95}
    return out


def _blender_oidn_dir():
    """The folder of Blender's own OpenImageDenoise library (it ships with Cycles), or None."""
    from . import oidn_worker as ow
    try:
        import bpy
        base = os.path.dirname(bpy.app.binary_path)
    except Exception:
        base = os.path.dirname(sys.executable)
    for d in (os.path.join(base, "blender.shared"), base, os.path.join(base, "lib"),
              os.path.join(base, "..", "Resources", "lib"), os.path.join(base, "..", "lib")):
        if ow.library_file(d):
            return os.path.abspath(d)
    return None


def oidn_candidates(job_dir=None, env=None, program_files=None):
    """Folders to try for an OpenImageDenoise WITH the RTLightmap weights, in order: the job's oidn_dir, the
    WEBSHIP_OIDN_DIR variable, then Unreal Engine installs (newest first; GPU Lightmass denoises with RTLightmap, so
    Epic's build carries the weights).  Pure: the caller probes them."""
    import glob
    import re as _re
    out = []
    env = os.environ if env is None else env
    for d in (job_dir, env.get("WEBSHIP_OIDN_DIR")):
        if d and d not in out:
            out.append(d)
    if sys.platform == "win32" or program_files:
        roots = [program_files] if program_files else [env.get("ProgramFiles", r"C:\Program Files")]
        found = []
        for root in roots:
            for d in glob.glob(os.path.join(root, "Epic Games", "UE_*", "Engine", "Binaries", "Win64")):
                m = _re.search(r"UE_(\d+)\.(\d+)", d)
                found.append(((int(m.group(1)), int(m.group(2))) if m else (0, 0), d))
        out.extend(d for _v, d in sorted(found, reverse=True) if d not in out)
    return out


def _worker_python():
    """A Python with numpy for the denoise worker: Blender's bundled one (sys.executable inside Blender)."""
    exe = sys.executable
    if exe and os.path.basename(exe).lower().startswith("python"):
        return exe
    try:
        import bpy
        base = os.path.dirname(bpy.app.binary_path)
        v = "%d.%d" % bpy.app.version[:2]
        for f in (os.path.join(base, v, "python", "bin", "python.exe"), os.path.join(base, v, "python", "bin", "python3")):
            if os.path.isfile(f):
                return f
    except Exception:
        pass
    return exe


def choose_denoiser(job, report):
    """{"filter", "where": "blender" | "worker", "dir", "version"} for this bake, or None (no OpenImageDenoise at all).
    job denoiser "RT": Blender's library.  "RTLightmap": Blender's own library when it has the weights (Blender 5.3 does
    not), else another build run in a child process (oidn_worker.py), else RT from Blender's library with a warning."""
    import subprocess
    from . import oidn_worker as ow
    want = str(job.get("denoiser") or "RT")
    bdir = _blender_oidn_dir()
    blib = None
    if bdir:
        try:
            blib = ow.load(bdir)
        except Exception as e:
            report["warnings"].append("Blender's OpenImageDenoise did not load: %s" % e)
    if want != "RT":
        if blib is not None:
            ok, v = ow.probe(blib, "RTLightmap")
            if ok:
                return {"filter": "RTLightmap", "where": "blender", "dir": bdir, "version": v, "lib": blib}
        tried = []
        py = _worker_python()
        for d in oidn_candidates(job.get("oidn_dir")):
            if not ow.library_file(d):
                tried.append("%s: no library" % d)
                continue
            try:
                r = subprocess.run([py, os.path.abspath(ow.__file__), d, "--probe", "RTLightmap"], capture_output=True,
                                   text=True, timeout=120)
                line = ([x for x in r.stdout.splitlines() if x.startswith("OIDN_PROBE")] or ["OIDN_PROBE FAIL ?"])[-1]
            except Exception as e:
                line = "OIDN_PROBE FAIL %s" % e
            if line.startswith("OIDN_PROBE OK"):
                return {"filter": "RTLightmap", "where": "worker", "dir": d, "version": line.split()[-1], "python": py}
            tried.append("%s: %s" % (d, line[len("OIDN_PROBE FAIL "):][:120]))
        report["warnings"].append("no OpenImageDenoise with the RTLightmap weights (Blender's has none; tried %s): RT "
                                  "used instead (set the job's oidn_dir)" % ("; ".join(tried) or "nothing"))
    if blib is None:
        return None
    return {"filter": "RT", "where": "blender", "dir": bdir, "version": ow.probe(blib, "RT")[1], "lib": blib}


def oidn_denoise_crops(den, crops, input_scale, tmp_dir):
    """Denoise a list of (h, w, 3) float32 crops with the chosen denoiser (choose_denoiser): in process on Blender's
    library, or through oidn_worker.py in a child process (the crops go through one .npz each way)."""
    import subprocess
    np = _np()
    from . import oidn_worker as ow
    if not crops:
        return []
    if den["where"] == "blender":
        return ow.denoise_all(den["lib"], crops, den["filter"], input_scale)
    data, shapes = ow.pack(crops)
    fin, fout = os.path.join(tmp_dir, "_oidn_in.npz"), os.path.join(tmp_dir, "_oidn_out.npz")
    np.savez(fin, data=data, shapes=shapes, filter=np.array(den["filter"]), input_scale=np.array(float(input_scale)))
    try:
        r = subprocess.run([den["python"], os.path.abspath(ow.__file__), den["dir"], fin, fout], capture_output=True,
                           text=True, timeout=3600)
        line = ([x for x in r.stdout.splitlines() if x.startswith("OIDN_WORKER")] or ["OIDN_WORKER FAIL no output: %s"
                                                                                       % (r.stderr or "")[-300:]])[-1]
        if not line.startswith("OIDN_WORKER OK"):
            raise RuntimeError(line)
        z = np.load(fout, allow_pickle=False)
        out = ow.unpack(z["data"], z["shapes"])
        z.close()
        return out
    finally:
        for f in (fin, fout):
            try:
                os.remove(f)
            except OSError:
                pass


def tonemap_preview(rgb, covered):
    """8-bit sRGB preview: exposure putting the covered texels' median luminance at 0.18, then x / (1 + x)."""
    np = _np()
    L = luminance(rgb)
    med = float(np.median(L[covered])) if covered.any() else 1.0
    x = np.maximum(rgb, 0.0) * (0.18 / max(med, 1e-6)) * 2.0
    x = x / (1.0 + x)
    s = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)
    return np.clip(np.round(s * 255), 0, 255).astype(np.uint8)


def write_exr(path, arr):
    """A half-float ZIP EXR of (H, W, C) floats in Blender's row order (row 0 at the bottom), through OpenImageIO."""
    np = _np()
    import OpenImageIO as oiio
    H, W, C = arr.shape
    spec = oiio.ImageSpec(W, H, C, oiio.HALF)
    spec.attribute("compression", "zip")
    out = oiio.ImageOutput.create(path)
    if out is None:
        raise RuntimeError("OpenImageIO cannot write %s: %s" % (path, oiio.geterror()))
    out.open(path, spec)
    ok = out.write_image(np.ascontiguousarray(arr[::-1].astype(np.float32)))
    out.close()
    if not ok:
        raise RuntimeError("OpenImageIO failed writing %s" % path)
    return os.path.getsize(path)


def write_atlas_files(path_exr, rgb, covered, preview_path=None, mask_path=None):
    """The EXR (linear half RGB, ZIP) through OpenImageIO (Blender 4.x / 5.x ship it), the mask and the preview PNGs.
    Arrays are Blender's (row 0 at the bottom): flipped to file order.  Returns the EXR's bytes."""
    np = _np()
    import OpenImageIO as oiio
    H, W, _ = rgb.shape

    def put(path, arr, chans, fmt, comp=None):
        spec = oiio.ImageSpec(W, H, chans, fmt)
        if comp:
            spec.attribute("compression", comp)
        out = oiio.ImageOutput.create(path)
        if out is None:
            raise RuntimeError("OpenImageIO cannot write %s: %s" % (path, oiio.geterror()))
        out.open(path, spec)
        ok = out.write_image(np.ascontiguousarray(arr[::-1]))
        out.close()
        if not ok:
            raise RuntimeError("OpenImageIO failed writing %s: %s" % (path, out.geterror()))

    put(path_exr, rgb.astype(np.float32), 3, oiio.HALF, "zip")
    if mask_path:
        put(mask_path, (covered.astype(np.uint8) * 255)[..., None], 1, oiio.UINT8)
    if preview_path:
        put(preview_path, tonemap_preview(rgb, covered), 3, oiio.UINT8)
    return os.path.getsize(path_exr)


def write_mask_png(path, V):
    """X1: an 8-bit linear grey PNG of a visibility mask (H, W) in [0, 1], Blender's row order (flipped to file order).
    Returns its bytes."""
    np = _np()
    import OpenImageIO as oiio
    H, W = V.shape
    spec = oiio.ImageSpec(W, H, 1, oiio.UINT8)
    out = oiio.ImageOutput.create(path)
    if out is None:
        raise RuntimeError("OpenImageIO cannot write %s: %s" % (path, oiio.geterror()))
    out.open(path, spec)
    ok = out.write_image(np.ascontiguousarray(np.clip(np.round(V[::-1] * 255.0), 0, 255).astype(np.uint8)[..., None]))
    out.close()
    if not ok:
        raise RuntimeError("OpenImageIO failed writing %s" % path)
    return os.path.getsize(path)


# =============================================================================================== bpy

try:
    import bpy
except ImportError:          # the pure part is tested without Blender
    bpy = None


def progress(i, n, what):
    print("%s %d/%d %s" % (PROGRESS_TAG, i, n, what), flush=True)


DIFFUSE_NODES = {"BSDF_DIFFUSE", "BSDF_PRINCIPLED", "SUBSURFACE_SCATTERING", "BSDF_TOON", "BSDF_SHEEN"}
GLOSSY_NODES = {"BSDF_GLOSSY", "BSDF_ANISOTROPIC", "BSDF_METALLIC"}


def _node_types(nt, seen=None):
    seen = seen if seen is not None else set()
    out = set()
    if nt is None or nt.name in seen:
        return out
    seen.add(nt.name)
    for n in nt.nodes:
        out.add(n.type)
        if n.type == "GROUP" and n.node_tree:
            out |= _node_types(n.node_tree, seen)
        if n.type == "BSDF_PRINCIPLED":
            for name, tag in (("Metallic", "_METAL"), ("Transmission Weight", "_GLASS"), ("Transmission", "_GLASS")):
                s = n.inputs.get(name)
                if s is not None and not s.is_linked and s.default_value > 0.99:
                    out.add(tag)
    return out


def non_receiver_kind(kinds):
    """Why a placement whose materials classify as `kinds` (classify_material per slot) is not a receiver: "glass"
    when a slot is glass (a Principled with transmission), else "emission" (emission-only / transparent-only: lamp
    shades, light portals).  Pure."""
    return "glass" if "glass" in kinds else "emission"


GLASS_NODES = {"BSDF_GLASS", "BSDF_REFRACTION"}


def classify_material(m):
    """diffuse | metal | glass | skip, for the bake: a metal (no diffuse closure) bakes as white diffuse; glass (a
    Principled with transmission, a Glass / Refraction BSDF with no diffuse closure) and emission / transparent-only
    materials ("skip") are not receivers (they still light and shadow the scene as they are)."""
    if m is None or not getattr(m, "node_tree", None):
        return "diffuse"
    t = _node_types(m.node_tree)
    other_diffuse = t & (DIFFUSE_NODES - {"BSDF_PRINCIPLED"})
    if "BSDF_PRINCIPLED" in t and "_GLASS" in t and not other_diffuse:
        return "glass"
    if (t & DIFFUSE_NODES) and not ("_METAL" in t and not other_diffuse):
        return "diffuse"
    # "fake glass" (a Transparent BSDF under reflections, no diffuse, no image: the Pavilion's glass_architectural,
    # Mix(Facing, Add(Transparent, Glossy), Glossy)) is glass, not a metal: as a "metal" each pane's bake copy became
    # white diffuse and the panes boxed the pavilion in during the bake (interior black shares 0.37-0.73). An image in
    # the tree makes it a cut-out metal (the Classroom's dustBin_wireframe: its mask is an image): it stays a metal
    if "BSDF_TRANSPARENT" in t and t & GLOSSY_NODES and "TEX_IMAGE" not in t:
        return "glass"
    if t & GLOSSY_NODES or "_METAL" in t:
        return "metal"
    return "glass" if t & GLASS_NODES else "skip"


NORMAL_INPUTS = ("Normal", "Coat Normal", "Clearcoat Normal")


def strip_normals(nt, seen=None):
    """Irradiance is baked on the surface's own (smooth) normal: links into the BSDFs' normal inputs (normal maps,
    bump) and into the output's Displacement are cut, in node groups too.  Normal-map detail is not irradiance: at
    lightmap density it aliases into texel noise, and the viewer applies the normal map itself (C4's directional
    term is where it reacts to baked light, as with Unreal's HQ lightmaps).  Returns the links cut."""
    seen = seen if seen is not None else set()
    if nt is None or nt.name in seen:
        return 0
    seen.add(nt.name)
    cut = 0
    for n in nt.nodes:
        if n.type == "GROUP" and n.node_tree:
            cut += strip_normals(n.node_tree, seen)
        names = NORMAL_INPUTS + (("Displacement",) if n.type == "OUTPUT_MATERIAL" else ())
        for s in n.inputs:
            if s.name in names and s.is_linked and (n.type.startswith("BSDF") or n.type in (
                    "OUTPUT_MATERIAL", "SUBSURFACE_SCATTERING", "PRINCIPLED_VOLUME")):
                for l in list(s.links):
                    nt.links.remove(l)
                    cut += 1
    return cut


def set_materials(me, mats):
    """Replace a mesh's material list with `mats`, keeping every face's slot.  `Mesh.materials.clear()` also resets
    every face's material_index to 0: the bake copies of a multi-material mesh then bounced light off their FIRST
    material everywhere (Vol3's room walls: the white plaster's 0.73 on the dark wood, Diffuse Color 0.04 -> 0.70 in
    the bake session, bounced light +1.0 to +1.8 stops; Docs/PLAN_BLENDER_BAKE.md "Vol3 through Blender")."""
    np = _np()
    n = len(me.polygons)
    idx = None
    if n:
        idx = np.empty(n, np.int32)
        me.polygons.foreach_get("material_index", idx)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    if idx is not None:
        me.polygons.foreach_set("material_index", idx)
        me.update()


def _ctx(scene, vl, **kw):
    return bpy.context.temp_override(scene=scene, view_layer=vl, **kw)


def _depsgraph(scene, vl):
    with _ctx(scene, vl):
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
    return dg


def _make_local(report):
    """Linked collections, objects and meshes made local (this session only): they get frozen, laid out, hidden."""
    n = 0
    for coll in (bpy.data.collections, bpy.data.objects, bpy.data.meshes):
        for idb in list(coll):
            if idb.library is not None:
                try:
                    idb.make_local()
                    n += 1
                except Exception as e:
                    report["warnings"].append("could not make %s local: %s" % (idb.name, e))
    return n


def _render_visibility(scene, vl):
    """The viewport depsgraph (the only one Python has) made to evaluate what a render evaluates: render-only
    modifiers on, render subdivision levels, render-hidden things hidden and render-visible things shown."""
    for o in bpy.data.objects:
        if o.library is not None:
            continue
        for m in getattr(o, "modifiers", ()):
            if m.show_viewport != m.show_render:
                m.show_viewport = m.show_render
            if hasattr(m, "render_levels") and hasattr(m, "levels") and m.levels != m.render_levels:
                m.levels = m.render_levels
        if o.hide_viewport != o.hide_render:
            o.hide_viewport = o.hide_render
    for c in bpy.data.collections:
        if c.library is None and c.hide_viewport != c.hide_render:
            c.hide_viewport = c.hide_render

    def walk(lc):
        lc.hide_viewport = False
        for ch in lc.children:
            walk(ch)
    walk(vl.layer_collection)
    for o in vl.objects:
        if o.hide_get():
            o.hide_set(False)
    vl.update()


def _freeze(scene, vl, report):
    """The export's freeze (exporter.py), in place: rigs / shape keys, face-duplicating modifiers and curves / text
    with a surface become static meshes named `<object>_frozen`, modifiers removed; scene objects and those inside
    instanced collections (each frozen once: every instance shows the frozen mesh)."""
    from . import exporter as ex
    dg = _depsgraph(scene, vl)
    todo = {}
    for inst in dg.object_instances:
        o = inst.object.original
        if o.library is not None or o.hide_render:
            continue
        if o.type == "MESH" and (ex._is_deformed(o) or lmu.needs_freeze(o)):
            todo[o.as_pointer()] = (o, "mesh")
        elif o.type in ex.GEOMETRY_TYPES:
            todo[o.as_pointer()] = (o, "curve")
    jobs = []
    for o, kind in todo.values():
        try:
            me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        except Exception as e:
            report["warnings"].append("could not freeze %s: %s" % (o.name, e))
            continue
        jobs.append((o, kind, me))
    n = 0
    for o, kind, me in jobs:
        if me is None or not len(me.polygons):
            if kind == "curve":
                o.hide_render = o.hide_viewport = True
            continue
        me.name = o.name + "_frozen"
        if kind == "mesh":
            mats = [(s.link, s.material) for s in o.material_slots]
            o.modifiers.clear()
            o.data = me
            for i, (link, m) in enumerate(mats):
                if link == "OBJECT" and i < len(o.material_slots):
                    o.material_slots[i].link = "OBJECT"
                    o.material_slots[i].material = m
        else:
            name = o.name
            no = bpy.data.objects.new(name + "__ws_mesh", me)
            no.matrix_world = o.matrix_world.copy()
            for c in (o.users_collection or [scene.collection]):
                c.objects.link(no)
            o.hide_render = o.hide_viewport = True
            o.name = name + "__ws_src"
            no.name = name
        n += 1
    # children of armatures / lattices keep their world placement (the export hides rigs)
    for o in bpy.data.objects:
        if o.library is None and o.type == "MESH" and o.parent is not None and o.parent.type in ex.EXCLUDED_RIG_TYPES:
            mw = o.matrix_world.copy()
            o.parent = None
            o.matrix_world = mw
    vl.update()
    return n


def _uv_hash(me, layer=lmu.LM_UV):
    """A short hash of a mesh's wsLightmap (loop order, 1e-5 grid): C3 checks the exported mesh against it."""
    lay = me.uv_layers.get(layer)
    if lay is None:
        return None
    np = _np()
    buf = np.empty(2 * len(me.loops), np.float32)
    lay.data.foreach_get("uv", buf)
    return hashlib.sha1(np.round(buf.astype(np.float64) * 1e5).astype(np.int64).tobytes()).hexdigest()[:16]


def _seams(me, layer=lmu.LM_UV):
    """UV seams of a mesh's wsLightmap: (A0, A1, B0, B1), each (n, 2): the two UV segments of every edge with two
    face corners whose UVs differ (A0 / B0 at the same vertex)."""
    np = _np()
    nl = len(me.loops)
    if not nl or me.uv_layers.get(layer) is None:
        z = np.zeros((0, 2), np.float64)
        return z, z, z, z
    uv = np.empty(2 * nl, np.float32)
    me.uv_layers[layer].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2).astype(np.float64)
    vi = np.empty(nl, np.int64)
    ei = np.empty(nl, np.int64)
    me.loops.foreach_get("vertex_index", vi)
    me.loops.foreach_get("edge_index", ei)
    ls = np.empty(len(me.polygons), np.int64)
    lt = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    poly = np.repeat(np.arange(len(ls)), lt)
    idx = np.arange(nl)
    nxt = np.where(idx + 1 < ls[poly] + lt[poly], idx + 1, ls[poly])
    o = np.argsort(ei, kind="stable")
    e_sorted = ei[o]
    uniq, start, cnt = np.unique(e_sorted, return_index=True, return_counts=True)
    two = cnt == 2
    a = o[start[two]]
    b = o[start[two] + 1]
    same = vi[a] == vi[b]                     # b runs the same way as a (unusual winding)
    a0, a1 = uv[a], uv[nxt[a]]
    b0 = np.where(same[:, None], uv[b], uv[nxt[b]])
    b1 = np.where(same[:, None], uv[nxt[b]], uv[b])
    seam = (np.abs(a0 - b0).max(axis=1) > 1e-6) | (np.abs(a1 - b1).max(axis=1) > 1e-6)
    return a0[seam], a1[seam], b0[seam], b1[seam]


def _seam_texels(seams, sb_blender, W, H, res):
    """Flat texel indices (Blender row order) of matched points along every seam of one placement."""
    np = _np()
    a0, a1, b0, b1 = seams
    if not len(a0):
        e = np.zeros(0, np.int64)
        return e, e
    su, sv, bu, bv = sb_blender
    sc = np.array([su * W, sv * H])
    bb = np.array([bu * W, bv * H])
    la = np.linalg.norm((a1 - a0) * sc, axis=1)
    lb = np.linalg.norm((b1 - b0) * sc, axis=1)
    k = np.clip(np.ceil(np.maximum(la, lb) * 2).astype(np.int64) + 1, 2, 4 * res)
    rep = np.repeat(np.arange(len(a0)), k)
    t = (np.arange(len(rep)) - np.repeat(np.cumsum(k) - k, k)) / np.repeat(k - 1, k)
    t = t[:, None]
    pa = (a0[rep] * (1 - t) + a1[rep] * t) * sc + bb
    pb = (b0[rep] * (1 - t) + b1[rep] * t) * sc + bb
    xa = np.clip(np.floor(pa[:, 0]).astype(np.int64), 0, W - 1)
    ya = np.clip(np.floor(pa[:, 1]).astype(np.int64), 0, H - 1)
    xb = np.clip(np.floor(pb[:, 0]).astype(np.int64), 0, W - 1)
    yb = np.clip(np.floor(pb[:, 1]).astype(np.int64), 0, H - 1)
    ia, ib = ya * W + xa, yb * W + xb
    keep = ia != ib
    return ia[keep], ib[keep]


def apply_render(scene, row):
    """The light paths of a render row (sidecar.LIGHT_PATH_KEYS: bounces, clamps, caustics, filter glossy, fast GI) set
    on the scene, explicitly; returns what is now set (read back), for bake.json."""
    cy = scene.cycles
    out = {}
    for k in sc.LIGHT_PATH_KEYS:
        if k in row and hasattr(cy, k):
            try:
                setattr(cy, k, row[k])
            except (TypeError, ValueError, AttributeError):
                pass
        if hasattr(cy, k):
            v = getattr(cy, k)
            out[k] = round(v, 6) if isinstance(v, float) else v
    return out


def setup_device(scene, wanted, report):
    """Cycles on the best device: (type, names).  The add-on's preferences are this session's (the runner runs
    --factory-startup or on a throwaway copy), so they are set freely."""
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        report["warnings"].append("the Cycles add-on is not enabled: CPU")
        scene.cycles.device = "CPU"
        return "CPU", ["CPU"]
    avail = {}
    for t in GPU_ORDER:
        try:
            prefs.compute_device_type = t
        except TypeError:
            continue
        try:
            if hasattr(prefs, "refresh_devices"):
                prefs.refresh_devices()
            else:
                prefs.get_devices()
        except Exception:
            pass
        names = [d.name for d in prefs.devices if d.type == t]
        if names:
            avail[t] = names
    avail["CPU"] = [d.name for d in prefs.devices if d.type == "CPU"] or ["CPU"]
    typ, names = pick_device(avail, wanted)
    if wanted not in ("AUTO", "GPU", "CPU", typ):
        report["warnings"].append("device %s not available: %s" % (wanted, typ))
    if typ == "CPU":
        scene.cycles.device = "CPU"
    else:
        prefs.compute_device_type = typ
        try:
            prefs.refresh_devices() if hasattr(prefs, "refresh_devices") else prefs.get_devices()
        except Exception:
            pass
        for d in prefs.devices:
            d.use = d.type == typ
        scene.cycles.device = "GPU"
    return typ, names


BURIED_SHARE = 0.4        # a covered texel whose indirect rays see more back faces than this is buried (Lightmass' rule)
BURIED_SAMPLES = 16


def _probe_material():
    """The buried-texel probe: front faces emit green, back faces red, on a white diffuse (the receiver's DIFFUSE
    pass then reads which side its rays hit)."""
    m = bpy.data.materials.new("_wslb_buried_probe")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs[6].default_value = (0.0, 1.0, 0.0, 1.0)
    mix.inputs[7].default_value = (1.0, 0.0, 0.0, 1.0)
    nt.links.new(geo.outputs["Backfacing"], mix.inputs[0])
    em = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(mix.outputs[2], em.inputs["Color"])
    df = nt.nodes.new("ShaderNodeBsdfDiffuse")
    add = nt.nodes.new("ShaderNodeAddShader")
    nt.links.new(df.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])
    return m


def _buried_bake(scene, vl, joined, images, tex_nodes, report):
    """Lightmass treats a texel whose rays mostly hit BACK faces as inside geometry (a desk leg's foot in the floor, a
    board against a wall) and fills it from its valid neighbours; Cycles bakes it black, and bilinear filtering then
    pulls that black along every contact line.  One extra low-sample bake finds them: every surface (view-layer
    material override) emits green on its front and red on its back, lights and world off, one bounce; per texel the
    red share of the indirect light.  Returns, per atlas, that share (H, W) or None.  Runs after the light bake: the
    scene's lights, world and bounces are left changed (throwaway session)."""
    np = _np()
    probe = _probe_material()
    back_imgs = [bpy.data.images.new("WSLM_back_%d" % a, i.size[0], i.size[1], alpha=True, float_buffer=True)
                 for a, i in enumerate(images)]
    for (name, a), tn in tex_nodes.items():
        tn.image = back_imgs[a]
    vl.material_override = probe
    scene.world = None
    for o in scene.objects:
        if o.type == "LIGHT":
            o.hide_render = True
    cy = scene.cycles
    cy.samples = BURIED_SAMPLES
    cy.max_bounces = cy.diffuse_bounces = 1
    try:
        with _ctx(scene, vl, active_object=joined, object=joined, selected_objects=[joined],
                  selected_editable_objects=[joined]):
            r = bpy.ops.object.bake(type="DIFFUSE", pass_filter={"INDIRECT"}, margin=0, use_clear=True,
                                    uv_layer=UV_ATLAS, target="IMAGE_TEXTURES")
    except RuntimeError as e:
        report["warnings"].append("buried-texel bake failed (%s): buried texels stay black" % e)
        return [None] * len(images)
    finally:
        vl.material_override = None
    if "FINISHED" not in r:
        return [None] * len(images)
    out = []
    for img in back_imgs:
        W, H = img.size
        px = np.empty(W * H * 4, np.float32)
        img.pixels.foreach_get(px)
        px = px.reshape(H, W, 4)
        red, green = np.maximum(px[..., 0] - px[..., 2], 0), np.maximum(px[..., 1] - px[..., 2], 0)
        out.append(np.where(red + green > 1e-6, red / np.maximum(red + green, 1e-6), 0.0))
    return out


def _normal_bake(scene, vl, joined, images, tex_nodes, atlases, report):
    """World normals of the texels of the given (scratch) atlases: Cycles' NORMAL bake in object space, the joined
    copies standing at identity (their placements' matrices are in the mesh), so object = world.  Normal and bump
    maps were cut from the bake copies: the smooth shading normal.  The other atlases bake into a 4 x 4 dummy.
    Returns {atlas: (H, W, 3) unit normals}."""
    np = _np()
    atlases = set(atlases)
    imgs = [bpy.data.images.new("WSLM_nrm_%d" % a, *(i.size if a in atlases else (4, 4)), alpha=True,
                                float_buffer=True) for a, i in enumerate(images)]
    for (name, a), tn in tex_nodes.items():
        tn.image = imgs[a]
    cy = scene.cycles
    spp = cy.samples
    cy.samples = 4
    try:
        with _ctx(scene, vl, active_object=joined, object=joined, selected_objects=[joined],
                  selected_editable_objects=[joined]):
            r = bpy.ops.object.bake(type="NORMAL", normal_space="OBJECT", normal_r="POS_X", normal_g="POS_Y",
                                    normal_b="POS_Z", margin=0, use_clear=True, uv_layer=UV_ATLAS,
                                    target="IMAGE_TEXTURES")
    except RuntimeError as e:
        report["warnings"].append("normal bake for the tiny props failed (%s): they keep no direction" % e)
        return {}
    finally:
        cy.samples = spp
    if "FINISHED" not in r:
        return {}
    out = {}
    for a in atlases:
        W, H = imgs[a].size
        px = np.empty(W * H * 4, np.float32)
        imgs[a].pixels.foreach_get(px)
        out[a] = px.reshape(H, W, 4)[..., :3] * 2.0 - 1.0
    return out


def _tilt_group():
    """C4: a shader node group giving the bake its tilted normal.  Inputs (tx, ty, tz) = the tilted normal in the
    texel's tangent frame (tilt_normals_local); output = that normal in world space on CAMERA rays only (the bake's
    own shading point: Cycles starts a bake path as a camera ray), the surface's own normal on every other ray, so the
    light bouncing around the room is the untilted scene's.  The frame is tangent_frame's: T = normalize(cross(ref,
    n)), ref = Z when |n.z| < DIR_FRAME_Z else X, B = cross(n, T)."""
    g = bpy.data.node_groups.new("_wslb_tilt", "ShaderNodeTree")
    for nm in ("tx", "ty", "tz"):
        g.interface.new_socket(name=nm, in_out="INPUT", socket_type="NodeSocketFloat")
    g.interface.new_socket(name="Normal", in_out="OUTPUT", socket_type="NodeSocketVector")
    N, L = g.nodes, g.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
    geo, lp = N.new("ShaderNodeNewGeometry"), N.new("ShaderNodeLightPath")
    n = geo.outputs["Normal"]

    def math_(op, a, b=None):
        m = N.new("ShaderNodeMath")
        m.operation = op
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            else:
                L.new(v, m.inputs[i])
        return m.outputs[0]

    def vm(op, a, b=None, scale=None):
        m = N.new("ShaderNodeVectorMath")
        m.operation = op
        L.new(a, m.inputs[0])
        if b is not None:
            L.new(b, m.inputs[1])
        if scale is not None:
            L.new(scale, m.inputs[3])
        return m.outputs[0]

    sep = N.new("ShaderNodeSeparateXYZ")
    L.new(n, sep.inputs[0])
    lt = math_("LESS_THAN", math_("ABSOLUTE", sep.outputs[2]), DIR_FRAME_Z)
    ref = N.new("ShaderNodeCombineXYZ")
    L.new(math_("SUBTRACT", 1.0, lt), ref.inputs[0])
    L.new(lt, ref.inputs[2])
    t = vm("NORMALIZE", vm("CROSS_PRODUCT", ref.outputs[0], n))
    b = vm("CROSS_PRODUCT", n, t)
    v = vm("ADD", vm("ADD", vm("SCALE", t, scale=gi.outputs["tx"]), vm("SCALE", b, scale=gi.outputs["ty"])),
           vm("SCALE", n, scale=gi.outputs["tz"]))
    v = vm("NORMALIZE", v)
    out = vm("ADD", n, vm("SCALE", vm("SUBTRACT", v, n), scale=lp.outputs["Is Camera Ray"]))
    L.new(out, go.inputs["Normal"])
    return g


def _inject_tilt(trees, group):
    """Every BSDF's unlinked Normal input in the bake copies' node trees (node groups included, once each) fed by one
    instance of the tilt group per tree.  Returns the group nodes (their tx / ty / tz set per tilted bake) and the
    links made (removed by _remove_tilt)."""
    nodes, links, seen = [], [], set()

    def walk(nt):
        # by pointer: every material's embedded tree is called "Shader Nodetree"
        if nt is None or nt.as_pointer() in seen:
            return
        seen.add(nt.as_pointer())
        gn = None
        for nd in list(nt.nodes):
            if nd.type == "GROUP" and nd.node_tree is not None and nd.node_tree != group:
                walk(nd.node_tree)
            # a BSDF, or a group exposing a Normal input (a material wrapper whose BSDF reads it)
            if not (nd.type.startswith("BSDF") or nd.type in ("SUBSURFACE_SCATTERING", "GROUP")):
                continue
            s = nd.inputs.get("Normal")
            if s is None or s.is_linked:
                continue
            if gn is None:
                gn = nt.nodes.new("ShaderNodeGroup")
                gn.node_tree = group
                nodes.append(gn)
            links.append((nt, nt.links.new(gn.outputs["Normal"], s)))
    for nt in trees:
        walk(nt)
    return nodes, links


def _remove_tilt(nodes, links):
    for nt, l in links:
        try:
            nt.links.remove(l)
        except (RuntimeError, ReferenceError):
            pass
    for gn in nodes:
        try:
            gn.id_data.nodes.remove(gn)
        except (RuntimeError, ReferenceError):
            pass


def _tilt_bakes(scene, vl, joined, images, tex_nodes, copies, theta, report):
    """C4: the irradiance against the three tilted normals (tilt_normals_local[1:]), the same Cycles DIFFUSE bake as
    the main one (direct + indirect, colour off, the job's samples) into fresh images.  Returns [per tilt: [per atlas:
    (H, W, 4) float32]] or None (a warning) when a bake failed."""
    np = _np()
    group = _tilt_group()
    gnodes, glinks = _inject_tilt([c.node_tree for c in copies.values()], group)
    report["tilt_inputs"] = len(glinks)
    out = []
    try:
        for k, (tx, ty, tz) in enumerate(tilt_normals_local(theta)[1:]):
            for gn in gnodes:
                gn.inputs["tx"].default_value, gn.inputs["ty"].default_value, gn.inputs["tz"].default_value = tx, ty, tz
            imgs = [bpy.data.images.new("WSLM_tilt%d_%d" % (k, a), i.size[0], i.size[1], alpha=True, float_buffer=True)
                    for a, i in enumerate(images)]
            for (name, a), tn in tex_nodes.items():
                tn.image = imgs[a]
            with _ctx(scene, vl, active_object=joined, object=joined, selected_objects=[joined],
                      selected_editable_objects=[joined]):
                r = bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, margin=0, use_clear=True,
                                        uv_layer=UV_ATLAS, target="IMAGE_TEXTURES")
            if "FINISHED" not in r:
                raise RuntimeError("tilted bake %d did not finish: %s" % (k, r))
            got = []
            for img in imgs:
                W, H = img.size
                px = np.empty(W * H * 4, np.float32)
                img.pixels.foreach_get(px)
                got.append(px.reshape(H, W, 4))
            out.append(got)
            print("light bake: tilted bake %d (%.3f, %.3f, %.3f): %d normal inputs, mean %s" % (
                k, tx, ty, tz, len(glinks), [float(g[..., :3].mean()) for g in got]), flush=True)
    except RuntimeError as e:
        report["warnings"].append("directional (C4) bakes failed (%s): no direction written" % e)
        return None
    finally:
        _remove_tilt(gnodes, glinks)
        for (name, a), tn in tex_nodes.items():
            tn.image = images[a]
    return out


def _pick_sun(scene, vl):
    """X1: the strongest render-visible Sun lamp with energy (None when there is none)."""
    best = None
    for o in scene.objects:
        if o.type != "LIGHT" or o.data.type != "SUN" or o.hide_render or not (o.data.energy > 0):
            continue
        if best is None or o.data.energy > best.data.energy:
            best = o
    return best


def _sun_group(to_sun):
    """X1: a node group whose Normal output is the constant direction toward the sun (world space)."""
    g = bpy.data.node_groups.new("_wslb_sun", "ShaderNodeTree")
    g.interface.new_socket(name="Normal", in_out="OUTPUT", socket_type="NodeSocketVector")
    c = g.nodes.new("ShaderNodeCombineXYZ")
    for i in range(3):
        c.inputs[i].default_value = float(to_sun[i])
    go = g.nodes.new("NodeGroupOutput")
    g.links.new(c.outputs[0], go.inputs["Normal"])
    return g


def _sun_bake(scene, vl, joined, images, tex_nodes, copies, sun, to_sun, scale, n_real, report):
    """X1: the sun alone, direct light only, every receiver's BSDF normal turned toward it (_sun_group), into images
    `scale` x the real atlases (same UVs; the scratch atlases bake into 4 x 4 dummies).  World off, every other lamp
    hidden, both put back after.  Returns [per real atlas: (S rgb (H k, W k, 3) float32, covered (H k, W k))] or None
    (a warning) when the bake failed."""
    np = _np()
    imgs = []
    for a, i in enumerate(images):
        W, H = i.size
        size = (W * scale, H * scale) if a < n_real else (4, 4)
        imgs.append(bpy.data.images.new("WSLM_sun_%d" % a, size[0], size[1], alpha=True, float_buffer=True))
    for (name, a), tn in tex_nodes.items():
        tn.image = imgs[a]
    group = _sun_group(to_sun)
    gnodes, glinks = _inject_tilt([c.node_tree for c in copies.values()], group)
    report["sun_inputs"] = len(glinks)
    world = scene.world
    hidden = [o for o in scene.objects if o.type == "LIGHT" and o != sun and not o.hide_render]
    for o in hidden:
        o.hide_render = True
    scene.world = None
    out = None
    try:
        with _ctx(scene, vl, active_object=joined, object=joined, selected_objects=[joined],
                  selected_editable_objects=[joined]):
            r = bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT"}, margin=0, use_clear=True,
                                    uv_layer=UV_ATLAS, target="IMAGE_TEXTURES")
        if "FINISHED" not in r:
            raise RuntimeError("the sun bake did not finish: %s" % (r,))
        out = []
        for a in range(n_real):
            W, H = imgs[a].size
            px = np.empty(W * H * 4, np.float32)
            imgs[a].pixels.foreach_get(px)
            px = px.reshape(H, W, 4)
            out.append((np.maximum(np.nan_to_num(px[..., :3], nan=0.0, posinf=0.0, neginf=0.0), 0.0).copy(),
                        px[..., 3] > 0.5))
            del px
    except RuntimeError as e:
        report["warnings"].append("sun mask (X1) bake failed (%s): the sun stays in the lightmaps" % e)
        out = None
    finally:
        _remove_tilt(gnodes, glinks)
        scene.world = world
        for o in hidden:
            o.hide_render = False
        for (name, a), tn in tex_nodes.items():
            tn.image = images[a]
        for im in imgs:
            try:
                bpy.data.images.remove(im)
            except (RuntimeError, ReferenceError):
                pass
    return out


def _lit_view(scene, vl, copies, exr_paths, path, exposure=1.0, size=(1280, 720)):
    """Debug: the baked lighting seen from the scene camera.  Every bake material copy becomes emission = its atlas
    (wsAtlas UV) x exposure, so receivers show their lightmap only (white albedo); non-receivers keep their own
    materials; lights and world are off.  Rendered with Cycles at 16 spp to `path` (PNG, the scene's view transform) and
    next to it as linear EXR (<path>.exr: the irradiance itself, to compare with a render's Diffuse Direct + Indirect)."""
    if scene.camera is None:
        return None
    imgs = [bpy.data.images.load(p, check_existing=False) for p in exr_paths]
    for (name, a), c in copies.items():
        if not 0 <= a < len(imgs):
            continue        # a tiny prop's scratch atlas (never written): it keeps its own material
        nt = c.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        uv = nt.nodes.new("ShaderNodeUVMap")
        uv.uv_map = UV_ATLAS
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = imgs[a]
        tex.interpolation = "Linear"
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Strength"].default_value = exposure
        nt.links.new(uv.outputs[0], tex.inputs[0])
        nt.links.new(tex.outputs[0], em.inputs["Color"])
        nt.links.new(em.outputs[0], out.inputs["Surface"])
    vl.material_override = None
    scene.world = None
    for o in scene.objects:
        if o.type == "LIGHT":
            o.hide_render = True
    scene.cycles.samples = 16
    scene.cycles.max_bounces = 0
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = path
    with _ctx(scene, vl):
        bpy.ops.render.render(write_still=True)
    im = scene.render.image_settings
    try:
        if hasattr(im, "media_type"):
            im.media_type = "IMAGE"
        im.file_format = "OPEN_EXR"
        im.color_depth = "32"
        bpy.data.images["Render Result"].save_render(os.path.splitext(path)[0] + ".exr", scene=scene)
    except (KeyError, TypeError, RuntimeError):
        pass
    return path


def _predicted_prims(o_src, inst):
    """Prim paths as the export names them (exporter._compute_mapping): an object placed directly is
    /root/<parents>/<object> with its mesh as a child named after the data; one inside a collection instance sits
    under the instancer's prim, whose children the USD writer may suffix (_<n>): the instancer path is exact, the
    rest a prediction (C3 matches by instancer, object, mesh and world matrix)."""
    from . import exporter as ex
    from . import sidecar as sc
    if inst.is_instance and inst.parent is not None:
        par = inst.parent.original
        ip = sc.prim_path(ex.ROOT_PRIM, ex._chain(par))
        return ip, ip + "/" + sc.safe_prim_name(o_src.name)
    return None, sc.prim_path(ex.ROOT_PRIM, ex._chain(o_src))


def _importance(scene, vl, job, pls, main, band, rows, templates, unit, report, log):
    """L3 (texel_density.py) over the main placements: views, candidates, the point pre-bake, the error model, chart
    repacks of single placements, the greedy allocation within the band rule's atlases.  Sets p["repack"] on the
    placements whose charts move; returns (res list, the bake.json `density` block)."""
    import time
    np = _np()
    opts, _ = td.opts_from(job.get("density_opts"))
    t0 = time.time()
    views, vinfo = td.scene_views(scene, opts, job.get("views"))
    if not views:
        report["warnings"].append("texel density (L3): no camera and no job view, the band rule kept")
        return band, {"mode": "bands", "why": "no camera and no job view"}
    count = {}
    for p in pls:
        count[p["src"]] = count.get(p["src"], 0) + 1
    tris = {}
    items = []
    for p in main:
        if p["src"] not in tris:
            tris[p["src"]] = td.mesh_tris(templates[p["src"]][0], lmu.LM_UV)
        items.append({"key": p["key"], "src": p["src"], "tris": tris[p["src"]], "matrix": p["matrix"],
                      "size_m": p["size_m"], "single": count[p["src"]] == 1})
    ready = []

    def device_ready():
        if not ready:
            scene.render.engine = "CYCLES"
            setup_device(scene, job["device"], {"warnings": []})
            ready.append(True)
    rows_d, t = td.analyse(scene, vl, items, views, opts, unit, log=log, device_ready=device_ready)
    res_min = [int(rows[p["mesh"]]["res_min"]) for p in main]

    def pack(rs, side=None):
        return pack_tiles(rs, side or job["atlas_max"])
    _, base_shapes = pack(band)
    sunm = sun_mask_of(job, _pick_sun(scene, vl) is not None)
    res, repacks, info = td.plan(rows_d, band, res_min, job["atlas_max"], opts, pack, base_shapes, lmu.MARGIN_TEXELS,
                                 sun=sunm)
    if info.get("res_quest"):
        for p, rq in zip(main, info["res_quest"]):
            p["res_quest"] = int(rq)
    n_rep = 0
    for p, it, rp, row, rm in zip(main, items, repacks, rows_d, res_min):
        if rp is None:
            continue
        lab = row["charts"][0]
        _, _, loops = it["tris"]
        lab_loops = np.full(len(templates[p["src"]][0].loops), -1, np.int64)
        lab_loops[loops.ravel()] = np.repeat(lab, 3)
        # the web export finds each chart of the glTF's lightmap UVs by its box: a quarter texel at the layout's res_min
        # (the charts are MARGIN_TEXELS apart there)
        p["repack"] = {"xf": rp["xf"], "loops": lab_loops, "k": rp["k"], "boxes": rp["boxes"],
                       "tol": round(0.25 / max(rm - 2 * PAD, 1), 6),
                       "err_band": rp["err_band"], "err_repack": rp["err_repack"], "charts": rp["charts"]}
        n_rep += 1
    # per class (lightmap_uv.class_of: structure / prop by the placed size) the texels before / after
    by_class = {}
    for p, b, r in zip(main, band, res):
        c = by_class.setdefault(lmu.class_of(p["size_m"], lmu.settings_from(job["lightmaps"])),
                                {"placements": 0, "texels_band": 0, "texels": 0})
        c["placements"] += 1
        c["texels_band"] += int(b) ** 2
        c["texels"] += int(r) ** 2
    for p, row, b, r in zip(main, rows_d, band, res):
        p["density"] = {"band_res": int(b), "D_px_per_m": round(row["D_mean"], 2),
                        "C_stops_per_m": round(row["C_mean"], 4), "candidates": row["n_cand"],
                        "clusters": row["n_clusters"]}
    keys = [p["key"] for p in main]
    block = {"mode": "importance", "opts": {k: v for k, v in opts.items()},
             "views": {"cameras": vinfo["cameras"], "walk_points": vinfo["walk"], "extra": vinfo["extra"]},
             "budget": info["budget"], "budget_used": info["budget_used"], "tries": info["tries"],
             "method": info["method"],
             "texels_band": info["texels_band"], "texels": info["texels"],
             "atlases_band": info["base_shapes"], "atlases": info["shapes"],
             "error_band": round(info["error_band"], 4), "error": round(info["error"], 4),
             "repacked": [{"key": p["key"], "charts": p["repack"]["charts"],
                           "scales": [round(x[0], 5) for x in p["repack"]["xf"]],
                           "err_band": round(p["repack"]["err_band"], 4), "err_repack": round(p["repack"]["err_repack"], 4)}
                          for p in main if p.get("repack")],
             "by_class": by_class, "movers": td.movers(keys, band, res, rows_d),
             "tiers": info.get("tiers"),
             "pre_bake": {"points": t["points"], "samples": opts["samples"], "luminance_floor": round(t["floor"], 6)},
             "times": {"sample": t["sample"], "prebake": t["prebake"], "model": t["model"],
                       "total": round(time.time() - t0, 2)}}
    log("texel density (L3): %d views (%d cameras, %d walk), %d pre-bake points, %d placements, %d repacked; texels "
        "%d -> %d (budget %s), predicted error %.4g -> %.4g, atlases %s -> %s, %.1f s" % (
            len(views), len(vinfo["cameras"]), vinfo["walk"], t["points"], len(main), n_rep, info["texels_band"],
            info["texels"], info["budget"], info["error_band"], info["error"], info["base_shapes"], info["shapes"],
            time.time() - t0))
    for name, tr in sorted((info.get("tiers") or {}).items()):
        if tr.get("floors_halved"):
            report["warnings"].append("texel density: the %s tier's floors were halved %d x to fit its cap (%.1f MB resident "
                                      "for %.0f MB; this tier only, the bake keeps the desktop allocation)"
                                      % (name, tr["floors_halved"], tr["resident_mb"], tr["caps"]["resident_mb"]))
        if tr.get("over_cap"):
            report["warnings"].append("texel density: the %s tier is over its cap (%.1f MB resident for %.0f MB, %d atlases "
                                      "for %d)" % (name, tr["resident_mb"], tr["caps"]["resident_mb"], len(tr["atlases"]),
                                                   tr["caps"]["max_atlases"]))
        log("texel density, tier %s: %s, %d texels in %s, %.1f MB resident, %.1f MB download, predicted error %.4g"
            % (name, tr["stop"], tr["texels"], tr["atlases"], tr["resident_mb"], tr["download_mb"], tr["predicted_error"]))
    return res, block


def bake(job, log=print, allow_interactive=False):
    """Run a light bake job (job_from's dict) on the current file.  Writes <out_dir>/bake.json and the atlases;
    returns (bake dict, problems).  The scene is changed and never restored: run it headless (bake_blend.py) or in
    the child Blender the panel starts on a saved copy."""
    if not bpy.app.background and not allow_interactive:
        raise RuntimeError("light_bake.bake changes the scene: run it headless (Tools/blender/bake_blend.py)")
    np = _np()
    T = {}
    t_all = time.time()
    tick = [time.time()]

    def phase(name):
        now = time.time()
        T[name] = round(now - tick[0], 2)
        tick[0] = now

    NPH = 9
    report = {"warnings": []}
    scene = bpy.data.scenes.get(job["scene"]) if job.get("scene") else bpy.context.scene
    if scene is None:
        return None, ["no scene named %r (have %s)" % (job["scene"], [s.name for s in bpy.data.scenes])]
    for lib in bpy.data.libraries:
        if getattr(lib, "is_missing", False):
            return None, ["missing linked library %s" % lib.filepath]
    if bpy.context.window is not None and bpy.context.window.scene != scene:
        bpy.context.window.scene = scene
    vl = scene.view_layers[0]
    out_dir = os.path.abspath(job["out_dir"])
    lm_dir = os.path.join(out_dir, "lightmaps")
    os.makedirs(lm_dir, exist_ok=True)
    cfg = lmu.settings_from(job["lightmaps"])
    # the render settings: the scene's own (Render Properties), the job's `render` (the export's copy) over them; the
    # light paths applied explicitly (a preset changes samples / denoise only), samples / denoise / device per preset
    scene.render.engine = "CYCLES"
    rset, rdiff = scene_settings(sc.render_row(scene.cycles, job.get("compute_type")), job.get("render"))
    if rdiff:
        report["warnings"].append("the job's render settings differ from the .blend's (%s): the job's are used (the "
                                  "export's copy; export again to take the file's)" % ", ".join(rdiff))
    applied = apply_render(scene, rset)
    spp, spp_from = samples_of(job, rset)
    job = dict(job)
    job["denoise"], denoise_from = denoise_of(job, rset)
    job["device"] = device_of(job, rset)
    dev, dev_names = setup_device(scene, job["device"], report)
    log("light bake settings: %s, %d spp (%s), denoise %s (%s), device %s %s, light paths %s"
        % (job["preset"], spp, spp_from, job["denoise"], denoise_from, dev, dev_names,
           ", ".join("%s=%s" % kv for kv in sorted(applied.items()))))
    directional = directional_of(job)
    unit = scene.unit_settings.scale_length or 1.0

    # ---- 1. prepare ------------------------------------------------------------------------------------------
    progress(1, NPH, "prepare")
    n_local = _make_local(report)
    # the export's particle rule (exporter.particles_to_instancers): particles become collection instances under the
    # same names, an emitter Cycles does not render is hidden. Before, _freeze froze the Pavilion's lotus emitter into
    # a plain opaque plane over the pool, which baked the pool bed under it black (black share 0.60)
    from . import exporter as _ex_p
    _ex_p.particles_to_instancers(scene, vl, None, report)
    _render_visibility(scene, vl)
    n_frozen = _freeze(scene, vl, report)
    phase("prepare")
    progress(2, NPH, "lightmap UVs")
    cache = lmu.load_layout_cache(job.get("uv_cache")) if job.get("uv_cache") else None
    if job.get("uv_cache") and cache is None:
        report["warnings"].append("uv_cache %s not readable: every layout made again" % job["uv_cache"])
    lm = lmu.make_lightmap_uvs(scene, cfg, job["lightmap_mode"], log=None, cache=cache)
    rows = lm["meshes"]
    for name, why in sorted(lm["failed"].items()):
        report["warnings"].append("mesh %s has no clean wsLightmap (%s): not baked" % (name, why))
    phase("uvs")

    # ---- 2. placements ---------------------------------------------------------------------------------------
    progress(3, NPH, "placements")
    import mathutils
    dg = _depsgraph(scene, vl)
    templates = {}             # source object pointer -> (template mesh, source object, base mesh)
    kinds = {}
    from . import exporter as _ex          # the export's role rule (object / instancer property, collection names)
    parents = _ex._collection_parents(scene)
    roles = {}

    def role_of(x):
        k = x.as_pointer()
        if k not in roles:
            roles[k] = _ex._role_of(x, scene, parents)
        return roles[k]
    pls = []
    skipped = {}
    boxes = {}
    for inst in dg.object_instances:
        ob = inst.object
        if ob is None or ob.type != "MESH":
            continue
        o = ob.original
        if o.type != "MESH" or o.hide_render:
            continue
        if inst.is_instance and inst.parent is not None and inst.parent.original.hide_render:
            continue
        base = o.data
        if base is None or not len(base.polygons):
            continue
        mats = [(s.material.original if s.material is not None else None) for s in ob.material_slots] or [None]
        mk = [kinds.setdefault(m.name if m else None, classify_material(m)) for m in mats]
        if not any(k in ("diffuse", "metal") for k in mk) or not o.visible_camera:
            skipped.setdefault(o.name, "camera-invisible" if not o.visible_camera else
                               "no diffuse material (%s)" % ", ".join(sorted({m.name for m in mats if m})))
            # where it stands, so the web export can tell its node apart from a placement the bake missed: a
            # non-receiver gets NO lightmap there (its own glass / emission material), a camera-invisible helper
            # is not drawn at all (cyclesmaps.py match)
            bb = [tuple(c) for c in ob.bound_box]
            report.setdefault("non_receivers", []).append({
                "object": o.name, "mesh": base.name,
                "instancer": inst.parent.original.name if inst.is_instance and inst.parent is not None else None,
                "kind": "camera_invisible" if not o.visible_camera else non_receiver_kind(mk),
                "matrix_world": [round(v, 6) for row in inst.matrix_world for v in row],
                "bbox": [[round(min(c[i] for c in bb), 5) for i in range(3)],
                         [round(max(c[i] for c in bb), 5) for i in range(3)]]})
            continue
        row = rows.get(base.name)
        if row is None:
            skipped.setdefault(o.name, "mesh %s has no wsLightmap" % base.name)
            continue
        key = o.as_pointer()
        if key not in templates:
            tm = bpy.data.meshes.new_from_object(ob, preserve_all_data_layers=True, depsgraph=dg)
            if tm is None or tm.uv_layers.get(lmu.LM_UV) is None or not len(tm.polygons):
                skipped.setdefault(o.name, "the evaluated mesh lost wsLightmap")
                if tm is not None:
                    bpy.data.meshes.remove(tm)
                continue
            tm.name = "_wslb_" + o.name
            templates[key] = (tm, o, base)
        if base.as_pointer() not in boxes:
            co = np.empty(3 * len(base.vertices), np.float64)
            base.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            lo, hi = co.min(axis=0), co.max(axis=0)
            boxes[base.as_pointer()] = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
                                        for z in (lo[2], hi[2])]
        M = inst.matrix_world.copy()
        sx, sy, sz = M.to_scale()
        pts = [M @ mathutils.Vector(c) for c in boxes[base.as_pointer()]]
        size = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)) * unit
        surf = row.get("_surface")
        if surf is None:
            surf = row["_surface"] = sum(p.area for p in base.polygons) * unit * unit
        side = math.sqrt(max(surf * lmu.scale_area(sx, sy, sz), 0.0))
        ip, prim = _predicted_prims(o, inst)
        veg = (inst.is_instance and inst.parent is not None and role_of(inst.parent.original) == "vegetation") or \
            role_of(o) == "vegetation"
        pid = [int(x) for x in inst.persistent_id if x != 0x7fffffff] if inst.is_instance else []
        pls.append({"src": key, "object": o.name, "instancer": inst.parent.original.name if inst.is_instance and
                    inst.parent is not None else None, "persistent_id": pid, "instancer_prim": ip, "prim": prim,
                    "mesh": base.name, "matrix": M, "mats": mats, "side_m": round(side, 4), "size_m": round(size, 4),
                    "res_band": goal_res(row, side, size, cfg, job["atlas_max"], job["density_goal"]),
                    "veg": bool(veg)})
    for name, why in sorted(skipped.items()):
        report.setdefault("skipped", []).append({"object": name, "why": why})
    if not pls:
        return None, ["no receiver to bake in scene %s" % scene.name]
    for i, p in enumerate(sorted(pls, key=lambda p: (p["instancer"] or "", p["object"], p["persistent_id"]))):
        p["key"] = "%s|%s|%s" % (p["instancer"] or "", p["object"], ".".join(str(x) for x in p["persistent_id"]))
    keys = {}
    for p in pls:                              # duplicate keys (two depsgraph instances alike): numbered
        k = p["key"]
        keys[k] = keys.get(k, 0) + 1
        if keys[k] > 1:
            p["key"] = "%s#%d" % (k, keys[k])
    phase("placements")

    # ---- 3. resolution + pack --------------------------------------------------------------------------------
    progress(4, NPH, "pack")
    # tiny placements (job tiny_m) leave the atlas: they are baked into SCRATCH atlases after the real ones (the same
    # Cycles bake, so the same light), fitted to one colour + an L1 direction (fit_tiny) and never written
    for p in pls:
        p["tiny"] = (bool(job["tiny_m"]) and p["size_m"] < job["tiny_m"]) or (p["veg"] and job["vegetation"] == "constant")
    main = [p for p in pls if not p["tiny"]]
    tiny = [p for p in pls if p["tiny"]]
    if not main:
        return None, ["every receiver is under tiny_m %g m: nothing left for an atlas" % job["tiny_m"]]
    scale, res_list = fit_budget([p["res_band"] for p in main], job["texel_budget"], job["atlas_max"],
                                 job["resolution_scale"])
    if scale < job["resolution_scale"]:
        report["warnings"].append("texel budget %d exceeded: every tile scaled by %g (margins may fall under %d "
                                  "texels)" % (job["texel_budget"], scale, lmu.MARGIN_TEXELS))
    density = density_of(job)
    dens = None
    if density == "importance":
        # L3: the band rule's allocation is the budget; the analysis moves its texels (texel_density.py)
        progress(4, NPH, "texel density")
        try:
            res_list, dens = _importance(scene, vl, job, pls, main, res_list, rows, templates, unit, report, log)
        except Exception as e:
            import traceback
            traceback.print_exc()
            report["warnings"].append("texel density (L3) failed, the band rule kept: %s: %s" % (type(e).__name__, e))
            for p in main:
                p.pop("repack", None)
            dens = {"mode": "bands", "failed": "%s: %s" % (type(e).__name__, e)}
        phase("density")
    if job.get("pack_shuffle"):
        import random
        order = list(range(len(main)))
        random.Random(int(job["pack_shuffle"])).shuffle(order)
        main = [main[i] for i in order]
        res_list = [res_list[i] for i in order]
    places, shapes = pack_tiles(res_list, job["atlas_max"])
    n_real = len(shapes)
    tiny_res = [min(scaled_res(p["res_band"], scale, job["atlas_max"]), VEG_SCRATCH_RES) if p["veg"] else
                scaled_res(p["res_band"], scale, job["atlas_max"]) for p in tiny]
    tplaces, tshapes = pack_tiles(tiny_res, job["atlas_max"]) if tiny else ([], [])
    shapes = shapes + tshapes
    for p, r, (a, x, y) in list(zip(main, res_list, places)) + [(p, r, (a + n_real, x, y)) for p, r, (a, x, y) in
                                                                  zip(tiny, tiny_res, tplaces)]:
        W, H = shapes[a]
        sb = scale_bias(x, y, r, W, H)
        p.update(res=r, atlas=a, tile=[x, y, r, r], scale_bias=sb["gltf"], scale_bias_blender=sb["blender"])
    phase("pack")

    # ---- 4. bake geometry + materials + images ---------------------------------------------------------------
    progress(5, NPH, "build")
    images = []
    for a, (W, H) in enumerate(shapes):
        images.append(bpy.data.images.new("WSLM_%d" % a, W, H, alpha=True, float_buffer=True))
    copies = {}
    tex_nodes = {}

    def mat_copy(m, a):
        k = (m.name if m else None, a)
        if k in copies:
            return copies[k]
        if m is None:
            c = bpy.data.materials.new("_wslb_default_%d" % a)
            c.use_nodes = True
        else:
            c = m.copy()
            c.name = "_wslb_%s_%d" % (m.name, a)
        nt = c.node_tree
        if classify_material(m) == "metal":
            outn = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) \
                or nt.nodes.new("ShaderNodeOutputMaterial")
            d = nt.nodes.new("ShaderNodeBsdfDiffuse")
            d.inputs["Color"].default_value = (0.8, 0.8, 0.8, 1.0)
            for l in list(outn.inputs["Surface"].links):
                nt.links.remove(l)
            nt.links.new(d.outputs[0], outn.inputs["Surface"])
        if job["normal_maps"] is False:
            strip_normals(nt)
        tn = nt.nodes.new("ShaderNodeTexImage")
        tn.image = images[a]
        for n in nt.nodes:
            n.select = False
        tn.select = True
        nt.nodes.active = tn
        copies[k] = c
        tex_nodes[k] = tn
        return c

    coll = bpy.data.collections.new("_wslb_bake")
    scene.collection.children.link(coll)
    tmps = []
    seams = {}
    hashes = {}
    sigs = {}                  # mesh -> lightmap_uv.uv_signature of wsLightmap on the mesh data block
    tsigs, tbbs = {}, {}       # source object -> uv_signature / local box of its EVALUATED mesh (C3 compares the
                               # channel and the box Unreal exported: the USD holds the evaluated mesh)
    for p in pls:
        tm, o, base = templates[p["src"]]
        if base.name not in hashes:
            hashes[base.name] = _uv_hash(base)
            sigs[base.name] = lmu.signature_of(base)
        if p["src"] not in tsigs:               # what the USD (and Unreal) gets: the EVALUATED mesh (subdivision...)
            tsigs[p["src"]] = lmu.signature_of(tm)
            co = np.empty(3 * len(tm.vertices), np.float64)
            tm.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            tbbs[p["src"]] = [[round(float(v), 5) for v in co.min(axis=0)], [round(float(v), 5) for v in co.max(axis=0)]]
            if p.get("repack"):
                # L3: the only placement of its object, its charts scaled apart: the template's wsLightmap (a bake-only
                # copy) takes the new layout AFTER the signature above (the web export matches the layout Unreal
                # exported, then applies the same per-chart map to it: cycles_lightmaps.mjs) and BEFORE the seams
                td.apply_repack(tm, lmu.LM_UV, p["repack"]["loops"], p["repack"]["xf"])
        if p["src"] not in seams:
            seams[p["src"]] = _seams(tm)
        p["uv_sig"], p["bbox"] = tsigs[p["src"]], tbbs[p["src"]]
        me = tm.copy()
        set_materials(me, [mat_copy(m, p["atlas"]) for m in p["mats"]])
        lay = me.uv_layers.new(name=UV_ATLAS, do_init=False)
        uv = np.empty(2 * len(me.loops), np.float32)
        me.uv_layers[lmu.LM_UV].data.foreach_get("uv", uv)
        su, sv, bu, bv = p["scale_bias_blender"]
        uv = uv.reshape(-1, 2) * np.array([su, sv], np.float32) + np.array([bu, bv], np.float32)
        lay.data.foreach_set("uv", uv.ravel())
        # the placement's matrix put INTO the copy (the copies are then joined at identity): a mirrored placement
        # (negative determinant: the Classroom's left cork board papers, thumbtacks and door) gets its faces flipped,
        # which Join does not do, so its normals keep facing the room and the irradiance is baked on the lit side
        # (C3 baked those black, from inside the board / the wall)
        me.transform(p["matrix"])
        if p["matrix"].to_3x3().determinant() < 0:
            me.flip_normals()
        t = bpy.data.objects.new("_wslb_" + p["object"], me)
        coll.objects.link(t)
        tmps.append(t)
    vl.update()
    receivers = {templates[k][1] for k in {p["src"] for p in pls}}
    for o in receivers:                         # the copies stand in for them during the bake
        o.hide_render = True
    for x in vl.objects:
        if x.select_get():
            x.select_set(False)
    for t in tmps:
        t.select_set(True)
    vl.objects.active = tmps[0]
    with _ctx(scene, vl, active_object=tmps[0], object=tmps[0], selected_objects=tmps,
              selected_editable_objects=tmps):
        bpy.ops.object.join()
    joined = tmps[0]
    for x in vl.objects:
        if x.select_get() and x != joined:
            x.select_set(False)
    joined.select_set(True)
    vl.objects.active = joined
    n_tris = sum(len(pg.vertices) - 2 for pg in joined.data.polygons)
    phase("build")

    # ---- 5. bake ---------------------------------------------------------------------------------------------
    progress(6, NPH, "bake")
    cy = scene.cycles
    apply_render(scene, rset)              # again: nothing before the bake may have changed them
    cy.samples = spp
    if hasattr(cy, "use_adaptive_sampling"):
        cy.use_adaptive_sampling = False
    bk = scene.render.bake
    bk.use_pass_direct, bk.use_pass_indirect, bk.use_pass_color = True, True, False
    if hasattr(bk, "use_selected_to_active"):
        bk.use_selected_to_active = False
    log("light bake: %d placements, %d atlases %s, %.2f M tile texels, %d triangles, %d spp on %s %s"
        % (len(pls), len(shapes), shapes, sum(r * r for r in res_list) / 1e6, n_tris, spp, dev, dev_names))
    with _ctx(scene, vl, active_object=joined, object=joined, selected_objects=[joined],
              selected_editable_objects=[joined]):
        r = bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, margin=0, use_clear=True,
                                uv_layer=UV_ATLAS, target="IMAGE_TEXTURES")
    if "FINISHED" not in r:
        return None, ["Cycles bake did not finish: %s" % (r,)]
    baked = []
    for a, img in enumerate(images):
        W, H = shapes[a]
        px = np.empty(W * H * 4, np.float32)
        img.pixels.foreach_get(px)
        baked.append(px.reshape(H, W, 4))
    phase("bake")
    # X1: the sun leaves the atlases when this job masks it (sun_mask_of: an exterior with a Sun lamp, by default)
    sun = _pick_sun(scene, vl)
    sunmask = sun_mask_of(job, sun is not None) and n_real > 0
    # C4 (MonoSH): the normals of every texel, then the three tilted bakes (before the buried pass, which changes the
    # scene's lights and world)
    normals = {}
    tilts = None
    if directional or tiny or sunmask:
        progress(6, NPH, "normals")
        normals = _normal_bake(scene, vl, joined, images, tex_nodes,
                               range(len(images)) if directional or sunmask else range(n_real, len(images)), report)
        phase("normals")
    if directional:
        if len(normals) < len(images):
            report["warnings"].append("directional (C4): the normal bake failed, no direction written")
        else:
            progress(6, NPH, "directional bakes")
            tilts = _tilt_bakes(scene, vl, joined, images, tex_nodes, copies, job["dir_tilt"], report)
        phase("tilts")
    # X1: the sun pass (before the buried pass, which changes the lights and world), then its direct share out of the
    # main bake and the three tilted ones of the REAL atlases, so the colour and its MonoSH direction hold everything but
    # the sun. The tiny props and plants (scratch atlases, a >= n_real: one constant each, no mask) keep their sun.
    sun_row, masks = None, None
    if sunmask and any(a not in normals for a in range(n_real)):
        report["warnings"].append("sun mask (X1): the normal bake failed, the sun stays in the lightmaps")
        sunmask = False
    if sunmask:
        progress(6, NPH, "sun mask")
        to_sun = (sun.matrix_world.to_3x3() @ mathutils.Vector((0.0, 0.0, 1.0))).normalized()
        to_sun = [float(v) for v in to_sun]
        E = sun_bake_irradiance(sun.data.energy, sun.data.color)
        ks = job["sun_mask_scale"]
        got = _sun_bake(scene, vl, joined, images, tex_nodes, copies, sun, to_sun, ks, n_real, report)
        phase("sun_bake")
        if got is None:
            sunmask = False
        else:
            masks, clipped, shares, vis = [], [], [], []
            for a in range(n_real):
                S, covk = got[a]
                got[a] = None
                Vk = visibility_from(S, E)
                del S
                V1, _ = downsample_mask(Vk, covk, ks)
                cov1 = baked[a][..., 3] > 0.5
                full = luminance(baked[a][..., :3])
                baked[a][..., :3], cl = remove_sun(baked[a][..., :3], E, V1, normals[a], to_sun, cov1)
                clipped.append((cl, int(cov1.sum())))
                if cov1.any():
                    left = luminance(baked[a][..., :3])[cov1]
                    shares.append(np.clip(1.0 - left / np.maximum(full[cov1], 1e-9), 0.0, 1.0))
                    vis.append(V1[cov1])
                if tilts is not None:
                    tn = tilted_normals(normals[a], job["dir_tilt"])
                    for j, t in enumerate(tilts):
                        t[a][..., :3], _ = remove_sun(t[a][..., :3], E, V1, tn[j + 1].astype(np.float32), to_sun)
                    del tn
                masks.append((Vk, covk, V1))
            sh = np.concatenate(shares) if shares else np.zeros(0)
            vv = np.concatenate(vis) if vis else np.zeros(0)
            n_cov = max(sum(n for _, n in clipped), 1)
            sun_row = {"light": sun.name, "to_sun": [round(v, 6) for v in to_sun], "strength": float(sun.data.energy),
                       "colour": [round(float(c), 6) for c in sun.data.color],
                       "angle_deg": round(math.degrees(float(getattr(sun.data, "angle", 0.0))), 4),
                       "bake_irradiance": [round(v, 6) for v in E], "mask_scale": ks,
                       "sun_share_p50": float(np.median(sh)) if len(sh) else None,
                       "sun_share_mean": float(sh.mean()) if len(sh) else None,
                       "visibility_mean": float(vv.mean()) if len(vv) else None,
                       "clipped_share": float(sum(c * n for c, n in clipped) / n_cov),
                       "normal_inputs": report.get("sun_inputs")}
            phase("sun_split")
    back = [None] * len(images)
    if job["buried"]:
        progress(6, NPH, "buried texels")
        back = _buried_bake(scene, vl, joined, images, tex_nodes, report)
        phase("buried")

    # ---- 6. post: dilate, denoise, stitch, measure, write ----------------------------------------------------
    stitch_pairs = {}
    if job["stitch"]:
        for idx, p in enumerate(pls):
            if p["tiny"]:
                continue
            W, H = shapes[p["atlas"]]
            ia, ib = _seam_texels(seams[p["src"]], p["scale_bias_blender"], W, H, p["res"])
            stitch_pairs.setdefault(p["atlas"], []).append((ia, ib))
    atlas_rows = []
    T["denoise"] = T["dilate"] = T["stitch"] = T["measure"] = T["write"] = T["charts"] = 0.0
    float_rows = [None] * len(pls)
    hq_rows = [None] * len(pls)
    raw_rows = [None] * len(pls)
    denoiser = None
    den_info = None
    n_charts = 0
    prep = []                                   # per atlas: (rgb, covered, valid, tid, idxs)
    for a in range(len(images)):
        W, H = shapes[a]
        px = baked[a]
        rgb = np.maximum(np.nan_to_num(px[..., :3], nan=0.0, posinf=0.0, neginf=0.0), 0.0)
        covered = px[..., 3] > 0.5
        idxs = [i for i, p in enumerate(pls) if p["atlas"] == a]
        tid = np.full((H, W), -1, np.int32)
        for local, i in enumerate(idxs):
            x, y_top, rr, _ = pls[i]["tile"]
            yb = H - y_top - rr
            tid[yb:yb + rr, x:x + rr] = local
        covered &= tid >= 0
        valid = covered if back[a] is None else covered & ~(back[a] > BURIED_SHARE)
        prep.append((rgb, covered, valid, tid, idxs))
    # tiny placements: one colour + an L1 direction each, from the raw bake of their scratch tiles and their normals
    n_tiny_fit = 0
    for a in range(n_real, len(images)):
        rgb, covered, valid, tid, idxs = prep[a]
        nrm = normals.get(a)
        for local, i in enumerate(idxs):
            sel = valid & (tid == local)
            if not sel.any():
                sel = covered & (tid == local)
            E = rgb[sel]
            if nrm is not None:
                N = nrm[sel]
                N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-6)
                if tilts is not None:
                    # C4: the tilted bakes add three more normals per texel (a prop seen from one side still gets
                    # its direction: the tilts span the hemisphere around each normal)
                    tn = tilted_normals(N, job["dir_tilt"])
                    E = np.concatenate([E] + [np.maximum(np.nan_to_num(t[a][..., :3][sel]), 0.0) for t in tilts])
                    N = np.concatenate(tn)
            else:
                N = np.zeros_like(E)
            c, d, err = fit_tiny(E, N)
            pls[i]["tiny_fit"] = {"rgb": c, "dir": d, "texels": int(sel.sum()), "fit_rmse": _r(err)}
            n_tiny_fit += 1
    # one inputScale for the whole bake (OIDN's own auto-exposure would differ per crop: a seam between charts)
    in_scale = None
    if job["denoise"] and n_real:
        den_info = choose_denoiser(job, report)
        if den_info is None:
            report["warnings"].append("denoise skipped: no OpenImageDenoise library next to Blender")
        else:
            allv = np.concatenate([prep[a][0][prep[a][2]] for a in range(n_real)]) if n_real else np.zeros((0, 3))
            in_scale = input_scale_of(allv[None, ...], np.ones((1, len(allv)), bool)) if len(allv) else 1.0
            denoiser = "OpenImageDenoise %s (%s, %s, CPU, inputScale %.4g)%s" % (
                den_info["filter"], "per chart" if job["denoise_scope"] == "chart" else "whole atlas",
                "Blender's library" if den_info["where"] == "blender" else "library in %s" % den_info["dir"],
                in_scale, "" if den_info["filter"] == "RTLightmap" else ", colour only")
    for a in range(n_real):
        img = images[a]
        progress(7, NPH, "post atlas %d/%d" % (a + 1, n_real))
        W, H = shapes[a]
        rgb, covered, valid, tid, idxs = prep[a]
        px = baked[a]
        lab_box = [None]

        def clean(src, what=""):
            """fill, denoise (per chart), fill again, stitch: the same steps for the main bake and C4's tilted ones,
            so the four are denoised alike (one inputScale, the same crops)"""
            t0 = time.time()
            filled_rgb, f2 = dilate(src, valid, tid)
            filled_rgb = fill_tiles(filled_rgb, f2, tid, len(idxs))
            T["dilate"] += time.time() - t0
            den = filled_rgb
            if den_info is not None:
                t0 = time.time()
                try:
                    if job["denoise_scope"] == "chart":
                        # every chart alone, inside its own extension: the denoiser never sees another chart, a
                        # gutter of mixed charts or a tile mean (the blotches C2 left on small props)
                        if lab_box[0] is None:
                            lab_box[0] = label_charts(covered, tid)
                        lab, n_c, boxes = lab_box[0]
                        crops = chart_crops(src, valid, lab, boxes)
                        T["charts"] += time.time() - t0
                        t0 = time.time()
                        outs = oidn_denoise_crops(den_info, [c[3] for c in crops], in_scale, lm_dir)
                        den = filled_rgb.copy()
                        for (c, y0, x0, crop), o in zip(crops, outs):
                            h, w = crop.shape[:2]
                            m = lab[y0:y0 + h, x0:x0 + w] == c
                            den[y0:y0 + h, x0:x0 + w][m] = np.maximum(o[m], 0.0)
                    else:
                        den = np.maximum(oidn_denoise_crops(den_info, [filled_rgb], in_scale, lm_dir)[0], 0.0)
                except Exception as e:
                    den = filled_rgb
                    report["warnings"].append("denoise skipped on atlas %d%s: %s" % (a, what, e))
                T["denoise"] += time.time() - t0
            t0 = time.time()
            o, f3 = dilate(den, valid, tid)          # the denoised valid texels, the fill redone around them
            o = fill_tiles(o, f3, tid, len(idxs))
            T["dilate"] += time.time() - t0
            t0 = time.time()
            if stitch_pairs.get(a):
                o = stitch(o, ia, ib)
            T["stitch"] += time.time() - t0
            return o

        n_pairs = 0
        ia = ib = None
        if stitch_pairs.get(a):
            ia = np.concatenate([q[0] for q in stitch_pairs[a]])
            ib = np.concatenate([q[1] for q in stitch_pairs[a]])
            n_pairs = len(ia)
        out = clean(rgb)
        if lab_box[0] is not None:
            n_charts += lab_box[0][1]
        dir_row = None
        if tilts is not None:
            # C4: the three tilted bakes cleaned alike, then E(n) = A + B . n per texel (solve_monosh), written as
            # WSLM_<n>_dir.exr: rgb = d (Blender's world frame), a = k = 1 + d . n0; the colour EXR stays E(n0)
            t0 = time.time()
            Ls = [luminance(out)] + [luminance(clean(np.maximum(np.nan_to_num(t[a][..., :3], nan=0.0, posinf=0.0,
                                                                              neginf=0.0), 0.0), " (tilt %d)" % j))
                                     for j, t in enumerate(tilts)]
            dvec, kk = solve_monosh(Ls, normals[a], job["dir_tilt"])
            # the gutters (no normal there) take their chart's direction as the colour takes its light (dilate), the
            # rest of a tile none. NOT stitched: the two sides of a seam are often two normals (a box's hard edge), and
            # d only reads right against its own texel's normal (the decode at n0 is E(n0) (1 + d . n0) / k: a
            # neighbour's d there is a dark or bright line along every edge, measured)
            dk = np.concatenate([dvec, kk[..., None]], axis=-1)
            dk[~valid] = 0.0
            dk, fd = dilate(dk, valid, tid)
            dk[~fd] = (0.0, 0.0, 0.0, 1.0)
            dvec, kk = dk[..., :3], dk[..., 3]
            T["directional"] = T.get("directional", 0.0) + time.time() - t0
            dpath = os.path.join(lm_dir, "WSLM_%d_dir.exr" % a)
            write_exr(dpath, np.concatenate([dvec, kk[..., None]], axis=-1).astype(np.float32))
            if job["keep_raw"]:                 # debug: the normals the solve used, and the four raw luminances
                write_exr(os.path.join(lm_dir, "WSLM_%d_nrm.exr" % a), normals[a].astype(np.float32))
                write_exr(os.path.join(lm_dir, "WSLM_%d_tilts.exr" % a), np.stack(Ls, axis=-1).astype(np.float32))
            dm = np.linalg.norm(dvec, axis=-1)[covered]
            dir_row = {"dir_file": "lightmaps/WSLM_%d_dir.exr" % a,
                       "dir_norm_p50": float(np.median(dm)) if len(dm) else None,
                       "dir_norm_p99": float(np.percentile(dm, 99)) if len(dm) else None}
        t0 = time.time()
        if job["keep_raw"]:
            rm = placement_metrics(luminance(rgb), covered, tid, len(idxs))
            for local, i in enumerate(idxs):
                raw_rows[i] = rm[local]
        fm = placement_metrics(luminance(out), covered, tid, len(idxs))
        hm = placement_metrics(hq_luminance(out), covered, tid, len(idxs))
        for local, i in enumerate(idxs):
            float_rows[i], hq_rows[i] = fm[local], hm[local]
        T["measure"] += time.time() - t0
        t0 = time.time()
        stem = "WSLM_%d" % a
        exr = os.path.join(lm_dir, stem + ".exr")
        try:
            nbytes = write_atlas_files(exr, out.astype(np.float32), covered,
                                       os.path.join(lm_dir, stem + "_preview.png") if job["previews"] else None,
                                       os.path.join(lm_dir, stem + "_mask.png"))
        except ImportError:                       # no OpenImageIO: Blender's own writer (float EXR)
            px[..., :3] = out
            px[..., 3] = 1.0
            img.pixels.foreach_set(px.ravel())
            img.filepath_raw = exr
            img.file_format = "OPEN_EXR"
            img.save()
            nbytes = os.path.getsize(exr)
            report["warnings"].append("OpenImageIO missing: EXR written by Blender (no mask / preview)")
        if job["keep_raw"]:
            write_atlas_files(os.path.join(lm_dir, stem + "_raw.exr"), rgb.astype(np.float32), covered)
        T["write"] += time.time() - t0
        L = luminance(out)
        if dir_row is None and os.path.isfile(os.path.join(lm_dir, stem + "_dir.exr")):
            os.remove(os.path.join(lm_dir, stem + "_dir.exr"))      # an older directional bake's: not this one's
        sun_file = None
        if masks is not None:
            # X1: the mask's gutters and the tiles' empty texels take the lightmap-density mask dilated like the
            # colour (same tiles), the covered texels keep the dense bake; 8-bit linear V
            t0 = time.time()
            Vk, covk, V1 = masks[a]
            m3, f1 = dilate(np.repeat(V1[..., None], 3, axis=-1), covered, tid)
            V1f = fill_tiles(m3, f1, tid, len(idxs))[..., 0]
            ks = sun_row["mask_scale"]
            Vout = np.where(covk, Vk, upsample_mask(V1f, ks))
            sun_file = "lightmaps/%s_sun.png" % stem
            sun_bytes = write_mask_png(os.path.join(lm_dir, stem + "_sun.png"), Vout)
            masks[a] = None
            T["sun_write"] = T.get("sun_write", 0.0) + time.time() - t0
        elif os.path.isfile(os.path.join(lm_dir, stem + "_sun.png")):
            os.remove(os.path.join(lm_dir, stem + "_sun.png"))      # an older masked bake's
        atlas_rows.append({**(dir_row or {}), **({"sun_file": sun_file, "sun_scale": sun_row["mask_scale"],
                                                   "sun_bytes": int(sun_bytes)} if sun_file else {}), "index": a, "file": "lightmaps/%s.exr" % stem, "mask": "lightmaps/%s_mask.png" % stem,
                           "preview": ("lightmaps/%s_preview.png" % stem) if job["previews"] else None,
                           "width": W, "height": H, "placements": len(idxs), "bytes": int(nbytes),
                           "allocated_texels": int(sum(pls[i]["res"] ** 2 for i in idxs)),
                           "covered_texels": int(covered.sum()), "seam_pairs": int(n_pairs),
                           "buried_texels": int((covered & ~valid).sum()),
                           "luminance_p50": float(np.median(L[covered])) if covered.any() else None,
                           "luminance_max": float(L[covered].max()) if covered.any() else None})
    for stale in range(n_real, 64):                # an older bake's atlases past the real ones (tiny went scratch)
        for suf in (".exr", "_mask.png", "_preview.png", "_raw.exr", "_dir.exr", "_sun.png"):
            f = os.path.join(lm_dir, "WSLM_%d%s" % (stale, suf))
            if os.path.isfile(f):
                os.remove(f)
    for k in ("denoise", "dilate", "stitch", "measure", "write", "charts", "directional", "sun_write"):
        if k in T:
            T[k] = round(T[k], 2)
    if job["lit_view"]:
        try:
            _lit_view(scene, vl, copies, [os.path.join(out_dir, a["file"]) for a in atlas_rows],
                      os.path.join(out_dir, "lit_view.png"))
        except Exception as e:
            report["warnings"].append("lit view failed: %s" % e)
    tick[0] = time.time()

    # ---- 7. bake.json ----------------------------------------------------------------------------------------
    progress(8, NPH, "bake.json")
    placements = []
    for i, p in enumerate(pls):
        fr, hr = float_rows[i] or {}, hq_rows[i] or {}
        tiny_row = p["tiny"]
        placements.append({
            "key": p["key"], "object": p["object"], "instancer": p["instancer"], "persistent_id": p["persistent_id"],
            "prim": p["prim"], "instancer_prim": p["instancer_prim"], "mesh": p["mesh"],
            "mesh_prim": _safe(p["mesh"]),
            "matrix_world": [round(v, 6) for row in p["matrix"] for v in row],
            "side_m": p["side_m"], "size_m": p["size_m"], "res_band": p["res_band"],
            "res": 0 if tiny_row else p["res"], "res_quest": None if tiny_row else p.get("res_quest"),
            "atlas": None if tiny_row else p["atlas"], "tile": None if tiny_row else p["tile"],
            "scale_bias": None if tiny_row else p["scale_bias"],
            "scale_bias_blender": None if tiny_row else p["scale_bias_blender"],
            "tiny": ({"rgb": [_r(v) for v in p["tiny_fit"]["rgb"]], "dir": [_r(v) for v in p["tiny_fit"]["dir"]],
                      "texels": p["tiny_fit"]["texels"], "fit_rmse": p["tiny_fit"]["fit_rmse"],
                      "scratch_res": p["res"], "why": "vegetation" if p["veg"] else "tiny_m"} if tiny_row else None),
            "covered": fr.get("covered", 0), "black_share": _r(fr.get("black_share")), "noise": _r(fr.get("noise")),
            "lum_p50": _r(fr.get("p50")), "lum_p95": _r(fr.get("p95")),
            "hq_black_share": _r(hr.get("black_share")), "hq_noise": _r(hr.get("noise")),
            "uv_sig": p.get("uv_sig"), "bbox": p.get("bbox"),
            "density": p.get("density"),
            "uv_repack": ({"charts": td.repack_gltf(p["repack"]["boxes"], p["repack"]["xf"]), "tol": p["repack"]["tol"],
                           "k": round(p["repack"]["k"], 6)} if p.get("repack") and not tiny_row else None)})
    meshes = {}
    for p in pls:
        row = rows[p["mesh"]]
        m = meshes.setdefault(p["mesh"], {k: row.get(k) for k in ("res", "res_min", "class", "density", "method",
                                                                    "uv_area", "islands")})
        m["mesh_prim"] = _safe(p["mesh"])
        m["uv_hash"] = hashes.get(p["mesh"])
        m["uv_sig"] = sigs.get(p["mesh"])
        m["placements"] = m.get("placements", 0) + 1
    q_float = summarize([dict(covered=r["covered"], black_share=r["black_share"], noise=r["noise"])
                         for r in placements])
    q_hq = summarize([dict(covered=r["covered"], black_share=r["hq_black_share"], noise=r["hq_noise"])
                      for r in placements])
    T["total"] = round(time.time() - t_all, 2)
    d = {
        "schema": SCHEMA, "kind": KIND, "blender": bpy.app.version_string,
        "blend_file": os.path.basename(bpy.data.filepath) if bpy.data.filepath else None,
        "scene": scene.name, "preset": job["preset"], "samples": spp, "directional": tilts is not None,
        "sun": sun_row,
        "device": {"type": dev, "names": dev_names},
        "denoiser": denoiser, "uv_set": lmu.LM_UV, "uv_atlas": UV_ATLAS,
        "units": "Cycles DIFFUSE direct + indirect with the colour pass off: irradiance in Blender's units (a 1 W/m2 "
                 "sun on a facing surface bakes 1/pi x pi = 1), linear, no exposure",
        "conventions": {
            "scale_bias": "glTF / viewer coordinateScaleBias: uv' = uv * [0:2] + [2:4], v down, v' = 0 at the EXR's "
                          "top row; the UVs 0..1 fill the tile's inner res - 2 texels (one texel of padding a side)",
            "scale_bias_blender": "the same in Blender's UV space (v up, image row 0 at the bottom)",
            "tile": "[x, y, width, height] in texels, y from the EXR's top row",
            "matrix_world": "Blender world matrix, row-major, Z up, metres x the scene's unit scale",
            "uv_sig": "wsLightmap's area and area-weighted centroid (Blender v up; lightmap_uv.uv_signature): order-free, "
                      "so the web export can check the channel Unreal exported (uv_hash is in Blender's loop order). Per "
                      "mesh: on the data block; per placement: on its evaluated mesh, what the USD holds",
            "bbox": "per placement: its evaluated mesh's local bounding box [min, max], Blender units, its own frame",
            "dir_file": "C4 (MonoSH), per atlas when directional: half-float RGBA, rgb = d in Blender's world frame, a = "
                        "k = 1 + d . n0 (n0 = the texel's normal); the irradiance against a normal n is E(n0) (1 + d . n) "
                        "/ k, E(n0) = the colour atlas (light_bake.solve_monosh: three bakes tilted settings.dir_tilt "
                        "degrees, the same denoise)",
            "sun": "X1, or null: the Sun lamp whose DIRECT light is NOT in the atlases (nor in their direction; the tiny props "
                   "and plants keep it). to_sun = toward the sun, Blender world; bake_irradiance = strength x colour / pi, "
                   "the bake's value of that sun on an unshadowed texel facing it; per atlas sun_file = its visibility V "
                   "(8-bit linear PNG, sun_scale x the atlas' size, the same UVs: the tile's scale_bias over the whole "
                   "mask), so the sun's direct share against a normal n is bake_irradiance x V x max(0, n . to_sun)",
            "tiny": "a placement under settings.tiny_m: no tile (atlas / tile / scale_bias null, res 0); its irradiance "
                    "E(n) = rgb x (1 + dir . n), rgb in the atlases' units, dir in Blender's world frame (n = the "
                    "world normal), fitted to a scratch bake of scratch_res texels (light_bake.fit_tiny)",
            "uv_repack": "L3, per placement or null: its lightmap UV charts scaled apart (texel_density.py); per chart "
                         "box = the chart's box in the ORIGINAL layout (glTF convention, v down) and uv' = s uv + o; "
                         "the tile (scale_bias) holds uv'.  The web export finds each glTF chart by its box (within "
                         "tol) and rewrites the node's lightmap UVs (cycles_lightmaps.mjs); uv_sig stays the original "
                         "layout's"},
        "settings": {"atlas_max": job["atlas_max"], "texel_budget": job["texel_budget"],
                     "resolution_scale": job["resolution_scale"], "applied_scale": scale, "padding_texels": PAD,
                     "dilate_steps": DILATE_STEPS, "stitch": bool(job["stitch"]),
                     "normal_maps": bool(job["normal_maps"]), "buried": bool(job["buried"]),
                     "buried_share": BURIED_SHARE, "denoise": bool(job["denoise"]),
                     "denoiser": job["denoiser"], "denoise_scope": job["denoise_scope"],
                     "denoise_filter": den_info["filter"] if den_info else None,
                     "denoise_library": (den_info["where"] if den_info else None), "input_scale": in_scale,
                     "denoise_guard": DENOISE_GUARD, "tiny_m": job["tiny_m"], "tiny_tile": TINY_TILE,
                     "vegetation": job["vegetation"],
                     "sun_mask": sun_row is not None, "sun_mask_scale": sun_row["mask_scale"] if sun_row else None,
                     "dir_tilt": job["dir_tilt"] if tilts is not None else None,
                     "density": (dens or {}).get("mode", density), "density_goal": job["density_goal"],
                     "lightmaps": cfg, "lightmap_mode": job["lightmap_mode"],
                     "cycles": applied,
                     "render": {"source": "scene" if job["preset"] == "scene" else "preset",
                                "samples": spp, "samples_from": spp_from,
                                "adaptive_sampling": {"scene": rset.get("use_adaptive_sampling"),
                                                      "threshold": rset.get("adaptive_threshold"),
                                                      "min_samples": rset.get("adaptive_min_samples"),
                                                      "baked": False, "why": ADAPTIVE_NOTE},
                                "denoise": bool(job["denoise"]), "denoise_from": denoise_from,
                                "scene_denoiser": rset.get("denoiser"),
                                "device": rset.get("device"), "compute_type": rset.get("compute_type"),
                                "device_wanted": job["device"], "differs_from_blend": rdiff}},
        "atlases": atlas_rows, "placements": placements, "meshes": meshes,
        "skipped": report.get("skipped", []),
        "non_receivers": report.get("non_receivers", []),
        "texels": {"allocated": int(sum(p["res"] ** 2 for p in pls if not p["tiny"])),
                   "tiny_scratch": int(sum(p["res"] ** 2 for p in pls if p["tiny"])),
                   "covered": int(sum(r["covered"] for r in placements)),
                   "atlas": int(sum(a["width"] * a["height"] for a in atlas_rows)),
                   "budget": job["texel_budget"]},
        "counts": {"placements": len(pls), "tiny": sum(1 for p in pls if p["tiny"]),
                   "vegetation_constant": sum(1 for p in pls if p["tiny"] and p["veg"]), "charts": n_charts,
                   "meshes": len(meshes), "source_objects": len(templates),
                   "skipped_objects": len(skipped), "made_local": n_local, "frozen": n_frozen,
                   "lightmap_uvs": lm["stats"], "triangles": n_tris, "materials": len(copies)},
        "quality": {"float": q_float, "hq": q_hq,
                    "raw": summarize([dict(covered=(r or {}).get("covered", 0), black_share=(r or {}).get("black_share"),
                                           noise=(r or {}).get("noise")) for r in raw_rows]) if job["keep_raw"] else None,
                    "how": "lightmap_audit.mjs's black share and noise per placement on the texels a triangle covers "
                           "(medians over placements); float = the EXR as written, hq = after C3's HQ encode as the "
                           "audit decodes it (simulated, spike encode_hq.py)"},
        "density": dens,
        "times": T, "warnings": report["warnings"],
    }
    problems = validate_bake(d, out_dir)
    with open(os.path.join(out_dir, BAKE_JSON), "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    progress(9, NPH, "done")
    return d, problems


def _r(v):
    return None if v is None else float("%.5g" % v)


def _safe(name):
    from . import sidecar as sc
    return sc.safe_prim_name(name)


# =============================================================================================== the runner

def run_job_file(job_path, log=print):
    """The headless runner's body: read the job, bake, re-read bake.json from disk and validate it.  Returns
    (exit code, last line)."""
    try:
        with open(job_path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception as e:
        return 1, "%s FAIL cannot read job %s: %s" % (PASS_TAG, job_path, e)
    job, probs = job_from(data)
    if probs:
        return 1, "%s FAIL job: %s" % (PASS_TAG, "; ".join(probs))
    if job.get("blend") and bpy.data.filepath and \
            os.path.normcase(os.path.abspath(job["blend"])) != os.path.normcase(os.path.abspath(bpy.data.filepath)):
        log("light bake: the job names %s, the open file is %s" % (job["blend"], bpy.data.filepath))
    t0 = time.time()
    try:
        d, probs = bake(job, log=log)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return 1, "%s FAIL %s: %s" % (PASS_TAG, type(e).__name__, e)
    if d is None:
        return 1, "%s FAIL %s" % (PASS_TAG, "; ".join(probs))
    path = os.path.join(os.path.abspath(job["out_dir"]), BAKE_JSON)
    try:
        with open(path, encoding="utf-8") as f:
            back = json.load(f)
    except Exception as e:
        return 1, "%s FAIL bake.json not readable: %s" % (PASS_TAG, e)
    probs = validate_bake(back, os.path.dirname(path))
    if probs:
        return 1, "%s FAIL bake.json: %s" % (PASS_TAG, "; ".join(probs[:8]))
    return 0, pass_line(back, os.path.dirname(path), round(time.time() - t0, 1))
