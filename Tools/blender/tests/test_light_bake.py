"""Pure-Python tests (no bpy, no numpy) for the light bake core (webship_export/light_bake.py,
Docs/PLAN_BLENDER_BAKE.md C2): presets, the job, placement resolution, the texel budget, packing, scale / bias, the
device choice, bake.json validation and the PASS line.

    python Tools/blender/tests/test_light_bake.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import light_bake as B  # noqa: E402  (bpy-free: the package guards its bpy imports)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- presets (BC5)
check(B.PRESETS["preview"]["samples"] == 64 and B.PRESETS["production"]["samples"] == 512
      and B.PRESETS["final"]["samples"] == 2048 and B.PRESETS["final"]["directional"]
      and B.PRESETS["production"]["directional"] and not B.PRESETS["preview"]["directional"], "BC5 presets (C4)")

# --- the job
job, probs = B.job_from({"out_dir": "x", "preset": "Production"})
check(not probs and job["preset"] == "production" and job["atlas_max"] == 2048 and B.samples_of(job) == (512, "preset"),
      "a minimal job: %s %s" % (probs, job))
job, probs = B.job_from({"out_dir": "x", "samples": 8})
check(not probs and B.samples_of(job) == (8, "job"), "samples override the preset")

# --- the scene's render settings (preset "scene", the default): samples, denoise, device from the scene; a preset and
# an explicit samples / denoise / device win; the light paths come from the scene (the job's export copy over it)
scene_row = {"samples": 1024, "use_adaptive_sampling": True, "adaptive_min_samples": 256, "use_denoising": False,
             "device": "GPU", "max_bounces": 16, "diffuse_bounces": 8, "sample_clamp_indirect": 10.0,
             "compute_type": None}
job, probs = B.job_from({"out_dir": "x"})
check(not probs and job["preset"] == "scene" and job["denoise"] is None, "the default job takes the scene's: %s" % job)
check(B.samples_of(job, scene_row) == (1024, "scene"), "scene: the scene's samples (adaptive: its maximum)")
check(B.samples_of(job) == (B.FALLBACK_SAMPLES, "fallback"), "scene without a row: Production's samples")
check(B.denoise_of(job, scene_row) == (False, "scene") and B.denoise_of(job, dict(scene_row, use_denoising=True))[0],
      "scene: the scene's denoise on / off")
check(B.device_of(job, scene_row) == "AUTO" and B.device_of(dict(job, compute_type="OPTIX"), scene_row) == "OPTIX"
      and B.device_of(job, dict(scene_row, device="CPU")) == "CPU"
      and B.device_of(job, dict(scene_row, compute_type="CUDA")) == "CUDA", "scene: the scene's device + compute type")
job, probs = B.job_from({"out_dir": "x", "preset": "production", "compute_type": "optix"})
check(not probs and job["compute_type"] == "OPTIX" and B.samples_of(job, scene_row) == (512, "preset")
      and B.denoise_of(job, scene_row) == (True, "preset") and B.device_of(job, dict(scene_row, device="CPU")) == "OPTIX",
      "a preset overrides the scene's samples, denoise and device: %s" % job)
job, probs = B.job_from({"out_dir": "x", "samples": 32, "denoise": True, "device": "CPU"})
check(B.samples_of(job, scene_row) == (32, "job") and B.denoise_of(job, scene_row) == (True, "job")
      and B.device_of(job, scene_row) == "CPU", "explicit samples / denoise / device win over the scene")
check(B.job_from({"out_dir": "x", "compute_type": "none"})[0]["compute_type"] is None, "compute_type NONE = none")
_, probs = B.job_from({"out_dir": "x", "compute_type": "TPU", "denoise": "yes",
                       "render": {"samples": 0, "max_bounces": -1, "device": "FPGA", "bogus": 1}})
for want in ("compute_type", "denoise", "render.samples", "render.max_bounces", "render.device", "unknown key bogus"):
    check(any(want in p for p in probs), "a bad scene job names %s: %s" % (want, probs))
row, diffs = B.scene_settings(scene_row, {"max_bounces": 4, "samples": 1024, "compute_type": "OPTIX"})
check(row["max_bounces"] == 4 and row["diffuse_bounces"] == 8 and row["compute_type"] == "OPTIX" and diffs == ["max_bounces"],
      "the job's render row wins over the scene's, the differences named: %s %s" % (row, diffs))
check(B.scene_settings(scene_row, None) == (scene_row, []), "no job row: the scene's")
check(B.PRESETS["scene"]["directional"] and B.PRESETS["scene"]["density"] == "importance"
      and B.directional_of({"preset": "scene", "directional": None}) and B.density_of({"preset": "scene"}) == "importance",
      "scene: Production's direction and texel density")
_, probs = B.job_from({"preset": "ultra", "atlas_max": 3000, "resolution_scale": 3, "device": "TPU", "bogus": 1,
                       "lightmaps": "nope"})
for want in ("unknown job keys", "preset", "out_dir", "atlas_max", "resolution_scale", "device", "lightmaps"):
    check(any(want in p for p in probs), "a bad job names %s: %s" % (want, probs))
check(B.job_from([])[1] == ["the job is not a JSON object"], "a job that is not an object")
check(B.job_from({"out_dir": "x"})[0]["vegetation"] == "constant", "vegetation off the atlas by default")
check(any("vegetation" in x for x in B.job_from({"out_dir": "x", "vegetation": "probes"})[1]), "vegetation: constant or atlas")
_, probs = B.job_from({"out_dir": "x", "texel_budget": None, "resolution_scale": 0.5, "device": "optix"})
check(not probs, "no budget, half resolution, device case: %s" % probs)

# --- placement resolution: the lighting step's band rule per placement, never under res_min
cfg = B.lmu.settings_from("interior")
row = {"res": 256, "res_min": 64}
check(B.placement_res(row, 10.0, 10.0, cfg) == 256, "the largest placement keeps res")
check(B.placement_res(row, 2.0, 1.0, cfg) == 64, "a small prop placement is lowered to its band (32), floored at "
                                                   "res_min 64: %s" % B.placement_res(row, 2.0, 1.0, cfg))
check(B.placement_res({"res": 32, "res_min": 32}, 0.0, 0.0, cfg) == 32, "no surface: res")
check(B.placement_res({"res": 64, "res_min": 128}, 1.0, 1.0, cfg) == 128, "a raised mesh keeps its floor")
# the density goal: the texels a layout really gives ((res - 2) sqrt(uv_area) / side), structure at the band's upper end
walls = {"res": 1024, "res_min": 64, "uv_area": 0.12}
check(B.goal_res(walls, 17.66, 12.0, cfg, 2048, "band") == B.placement_res(walls, 17.66, 12.0, cfg), "band: as before")
r = B.goal_res(walls, 17.66, 12.0, cfg, 4096)
check(r == 2048 and (r - 2) * 0.12 ** 0.5 / 17.66 >= 40, "Vol3's walls at 12 %% UV use: 40 texels/m needs 2048: %s" % r)
check(B.goal_res(walls, 17.66, 12.0, cfg, 1024) == 1024, "capped at the atlas")
check(B.goal_res(dict(walls, uv_area=0.6), 17.66, 12.0, cfg, 2048) == 1024, "at 60 %% UV use 1024 is enough")
check(B.goal_res({"res": 64, "res_min": 32, "uv_area": 0.5}, 1.0, 1.0, cfg, 2048) == 32,
      "a prop: the band's low end (8/m: 32 is enough), never under the band rule")
check(any("density_goal" in p for p in B.job_from({"out_dir": "x", "density_goal": "max"})[1]), "density_goal checked")

# --- scale + budget
check(B.scaled_res(64, 2, 2048) == 128 and B.scaled_res(64, 0.5, 2048) == 32 and B.scaled_res(4, 0.25, 2048) == 4
      and B.scaled_res(4096, 1, 2048) == 2048, "scaled_res: powers of two, floor 4, atlas cap")
s, rs = B.fit_budget([256, 256, 64], 2 * 256 * 256, 2048)
check(s == 0.5 and rs == [128, 128, 32], "over budget: halved once: %s %s" % (s, rs))
s, rs = B.fit_budget([256, 64], None, 2048, 2.0)
check(s == 2.0 and rs == [512, 128], "no budget: the job's scale: %s %s" % (s, rs))
s, rs = B.fit_budget([8, 8], 1, 2048)
check(rs == [4, 4], "the budget cannot go under the 4-texel floor: %s" % rs)

# --- Z-order packing
check([B.morton_xy(i) for i in range(6)] == [(0, 0), (1, 0), (0, 1), (1, 1), (2, 0), (3, 0)], "morton order")
check(B.atlas_shape(1) == (1, 1) and B.atlas_shape(2) == (2, 1) and B.atlas_shape(3) == (2, 2)
      and B.atlas_shape(5) == (4, 2) and B.atlas_shape(64 * 64) == (64, 64) and B.atlas_shape(64 * 64 + 1) == (128, 64),
      "atlas shapes: squares and 2:1")
places, shapes = B.pack_tiles([64, 256, 64, 128, 32], 512)
check(shapes == [(512, 256)], "one atlas, 2:1: %s" % (shapes,))
check(places[1] == (0, 0, 0) and places[3] == (0, 256, 0) and places[0] == (0, 384, 0) and places[2] == (0, 448, 0)
      and places[4] == (0, 384, 64), "largest first along the Z curve: %s" % places)
places, shapes = B.pack_tiles([512, 512, 256, 32], 512)
check(shapes == [(512, 512), (512, 512), (512, 256)] and places[2] == (2, 0, 0) and places[3] == (2, 256, 0),
      "a full atlas opens the next: %s %s" % (places, shapes))
import random  # noqa: E402
rnd = random.Random(7)
sizes = [2 ** rnd.randint(2, 8) for _ in range(300)]
places, shapes = B.pack_tiles(sizes, 512)
occ = {}
bad = 0
for (a, x, y), s in zip(places, sizes):
    W, H = shapes[a]
    if x + s > W or y + s > H:
        bad += 1
    for yy in range(y, y + s, 4):
        for xx in range(x, x + s, 4):
            if (a, xx, yy) in occ:
                bad += 1
            occ[(a, xx, yy)] = 1
check(bad == 0, "300 random tiles: inside their atlas, no overlap (%d bad)" % bad)
check(sum(s * s for s in sizes) <= sum(w * h for w, h in shapes) < sum(s * s for s in sizes) + 2 * 512 * 512,
      "no gaps but the last atlas' rounding")
try:
    B.pack_tiles([48], 512)
    check(False, "a size that is not a power of two is refused")
except ValueError:
    pass

# --- scale / bias: UVs 0..1 on the inner res - 2 texels, glTF (v down) and Blender (v up)
sb = B.scale_bias(64, 128, 32, 512, 256)
check(sb["gltf"] == [30 / 512, 30 / 256, 65 / 512, 129 / 256], "glTF scale/bias: %s" % sb["gltf"])
check(sb["blender"] == [30 / 512, 30 / 256, 65 / 512, (256 - 128 - 32 + 1) / 256], "Blender scale/bias: %s" % sb["blender"])
for v in (0.0, 0.3, 1.0):                    # the two conventions are the same point: v_gltf = 1 - v_blender
    vg = (1 - v) * sb["gltf"][1] + sb["gltf"][3]
    vb = v * sb["blender"][1] + sb["blender"][3]
    check(abs(vg - (1 - vb)) < 1e-12, "conventions agree at v=%s" % v)
check(abs((0 * sb["gltf"][0] + sb["gltf"][2]) * 512 - 65) < 1e-9 and abs((1 * sb["gltf"][0] + sb["gltf"][2]) * 512 - 95) < 1e-9,
      "u 0..1 spans texels 65..95 of the tile 64..96")

# --- device choice
check(B.pick_device({"OPTIX": ["RTX"], "CUDA": ["RTX"], "CPU": ["Ryzen"]}) == ("OPTIX", ["RTX"]), "OptiX first")
check(B.pick_device({"CUDA": ["GTX"], "CPU": ["Ryzen"]}) == ("CUDA", ["GTX"]), "CUDA without OptiX")
check(B.pick_device({"CPU": ["Ryzen"]}) == ("CPU", ["Ryzen"]), "CPU without a GPU")
check(B.pick_device({"OPTIX": ["RTX"], "CPU": ["Ryzen"]}, "CPU") == ("CPU", ["Ryzen"]), "CPU asked")
check(B.pick_device({"CUDA": ["GTX"]}, "OPTIX") == ("CPU", ["CPU"]), "a named type missing: CPU")
check(B.pick_device({"HIP": ["RX"]}, "GPU") == ("HIP", ["RX"]), "GPU = any GPU type")


# --- bake.json validation
def bake_doc():
    sizes = [256, 64, 64]
    places, shapes = B.pack_tiles(sizes, 512)
    pl = []
    for i, ((a, x, y), r) in enumerate(zip(places, sizes)):
        sbx = B.scale_bias(x, y, r, *shapes[a])
        pl.append({"key": "|obj%d|" % i, "object": "obj%d" % i, "mesh": "Mesh", "atlas": a, "tile": [x, y, r, r],
                   "res": r, "scale_bias": sbx["gltf"], "scale_bias_blender": sbx["blender"], "covered": 100,
                   "black_share": 0.01 * i, "noise": 0.001, "hq_black_share": 0.0, "hq_noise": 0.002})
    return {"schema": B.SCHEMA, "kind": B.KIND, "preset": "preview", "samples": 64, "device": {"type": "OPTIX"},
            "uv_set": "wsLightmap", "settings": {"atlas_max": 512},
            "atlases": [{"index": a, "file": "lightmaps/WSLM_%d.exr" % a, "width": w, "height": h}
                        for a, (w, h) in enumerate(shapes)],
            "placements": pl, "meshes": {"Mesh": {"res": 256}}, "times": {"bake": 1.5, "total": 3.0},
            "texels": {"allocated": sum(r * r for r in sizes), "covered": 300}, "warnings": [],
            "quality": {"hq": B.summarize([{"covered": 1, "black_share": 0.0, "noise": 0.002}])}}


d = bake_doc()
check(B.validate_bake(d) == [], "a valid bake.json: %s" % B.validate_bake(d))
d = bake_doc()
d["placements"][2]["tile"] = list(d["placements"][1]["tile"])
d["placements"][2]["scale_bias"] = list(d["placements"][1]["scale_bias"])
d["placements"][2]["scale_bias_blender"] = list(d["placements"][1]["scale_bias_blender"])
check(any("overlap" in p for p in B.validate_bake(d)), "overlapping tiles: %s" % B.validate_bake(d))
d = bake_doc()
d["placements"][0]["scale_bias"][2] += 0.01
check(any("scale_bias (gltf)" in p for p in B.validate_bake(d)), "a scale/bias off its tile")
d = bake_doc()
d["placements"][1]["atlas"] = 5
check(any("atlas 5" in p for p in B.validate_bake(d)), "an atlas that does not exist")
d = bake_doc()
d["placements"][0]["tile"][0] = 400
check(any("outside atlas" in p for p in B.validate_bake(d)), "a tile outside its atlas")
d = bake_doc()
d["placements"][0]["key"] = d["placements"][1]["key"]
check(any("twice" in p for p in B.validate_bake(d)), "duplicate placement keys")
d = bake_doc()
d["texels"]["allocated"] = 1
check(any("texels.allocated" in p for p in B.validate_bake(d)), "texel totals must add up")
d = bake_doc()
d["atlases"][0]["width"] = 1024
check(any("size" in p for p in B.validate_bake(d)), "an atlas over the cap")
d = bake_doc()
del d["times"]
check(any(p.startswith("times") for p in B.validate_bake(d)), "missing times")
d = bake_doc()
d["placements"][0]["mesh"] = "Other"
check(any("not in meshes" in p for p in B.validate_bake(d)), "a placement's mesh must be listed")
check(any("not written" in p for p in B.validate_bake(bake_doc(), out_dir=HERE)), "missing atlas files")
d = bake_doc()
d["placements"] = []
check(any("no placement" in p for p in B.validate_bake(d)), "an empty bake fails")

# --- medians as the audit takes them, and the PASS line
check(B.median([3, 1, 2]) == 2 and B.median([1, 2, 3, 4]) == 3 and B.median([]) is None, "audit median")
line = B.pass_line(bake_doc(), "out", 12.5)
check(line.startswith("WEBSHIP_BLENDER_LIGHTBAKE PASS preset=preview spp=64 device=OPTIX placements=3 atlases=1")
      and "noise=0.002" in line and "seconds=12.5" in line, "PASS line: %s" % line)

# --- uv_cache (C3): a path or null
check(not B.job_from({"out_dir": "x", "uv_cache": "c/wsLightmap_cache.json"})[1], "uv_cache: a path")
check(any("uv_cache" in p for p in B.job_from({"out_dir": "x", "uv_cache": 3})[1]), "uv_cache: not a number")

# C3b: why a placement is not a receiver (bake.json non_receivers: the web export drops its lightmap)
check(B.non_receiver_kind(["glass"]) == "glass" and B.non_receiver_kind(["skip", "glass"]) == "glass", "glass")
check(B.non_receiver_kind(["skip"]) == "emission", "emission-only / transparent-only")
check(B.classify_material(None) == "diffuse", "no material: diffuse")
# W + G: "fake glass" (Transparent under reflections, no diffuse) is glass, not a metal baked as white diffuse (as a
# metal, every pane's bake copy became an opaque white sheet that boxed the Pavilion's interior in)
from types import SimpleNamespace as _NS  # noqa: E402


def _mat(*types):
    nodes = [_NS(type=t, name=t, inputs={}, node_tree=None) for t in types]
    return _NS(name="m", node_tree=_NS(name="nt_" + "_".join(types), nodes=nodes))


check(B.classify_material(_mat("BSDF_TRANSPARENT", "BSDF_GLOSSY", "ADD_SHADER", "MIX_SHADER", "LAYER_WEIGHT",
                               "OUTPUT_MATERIAL")) == "glass", "fake glass (Transparent + Glossy) is glass")
check(B.classify_material(_mat("BSDF_GLOSSY", "OUTPUT_MATERIAL")) == "metal", "a Glossy alone stays a metal")
check(B.classify_material(_mat("BSDF_TRANSPARENT", "BSDF_DIFFUSE", "MIX_SHADER", "OUTPUT_MATERIAL")) == "diffuse",
      "a cut-out (Transparent + Diffuse) stays a receiver")
check(B.classify_material(_mat("BSDF_TRANSPARENT", "BSDF_GLOSSY", "MIX_SHADER", "TEX_IMAGE", "OUTPUT_MATERIAL")) == "metal",
      "a metal cut-out (its mask an image: the Classroom's dustBin_wireframe) stays a metal")
check(B.classify_material(_mat("BSDF_TRANSPARENT", "EMISSION", "MIX_SHADER", "OUTPUT_MATERIAL")) == "skip",
      "a light portal (Transparent + Emission) stays skipped")

# --- L2 (6e items 1, 3): the denoiser keys, tiny placements in bake.json, where an RTLightmap library is looked for
job, probs = B.job_from({"out_dir": "x"})
check(not probs and job["denoiser"] == "RT" and job["denoise_scope"] == "chart" and job["tiny_m"] == 0.1,
      "L2 defaults: %s" % probs)
check(any("denoiser" in p for p in B.job_from({"out_dir": "x", "denoiser": "NLM"})[1]), "denoiser: a known filter")
check(any("denoise_scope" in p for p in B.job_from({"out_dir": "x", "denoise_scope": "tile"})[1]), "scope: chart|atlas")
check(any("tiny_m" in p for p in B.job_from({"out_dir": "x", "tiny_m": -1})[1]), "tiny_m >= 0")
check(B.job_from({"out_dir": "x", "tiny_m": 0})[0]["tiny_m"] == 0.0, "tiny_m 0 = off")
d = bake_doc()
d["placements"].append({"key": "|Tack|", "object": "Tack", "mesh": d["placements"][0]["mesh"], "atlas": None,
                        "tile": None, "scale_bias": None, "scale_bias_blender": None, "res": 0,
                        "tiny": {"rgb": [0.1, 0.1, 0.1], "dir": [0, 0, 0.5], "texels": 30}})
check(B.validate_bake(d) == [], "a tiny placement is valid without a tile: %s" % B.validate_bake(d))
d["placements"][-1]["tiny"]["dir"] = [0, 0]
check(any("tiny needs" in p for p in B.validate_bake(d)), "a tiny placement needs rgb + dir")
d["placements"][-1]["tiny"]["dir"] = [0, 0, 0]
d["placements"][-1]["atlas"] = 0
check(any("tiny, yet" in p for p in B.validate_bake(d)), "a tiny placement has no tile")
# --- C4 (MonoSH): the job keys, the preset default, the tilt basis, the caps
import math  # noqa: E402
job, probs = B.job_from({"out_dir": "x", "preset": "production"})
check(not probs and B.directional_of(job) and job["dir_tilt"] == B.DIR_TILT_DEG, "production bakes the direction")
job, probs = B.job_from({"out_dir": "x", "preset": "preview"})
check(not probs and not B.directional_of(job), "preview does not")
job, probs = B.job_from({"out_dir": "x", "preset": "preview", "directional": True})
check(not probs and B.directional_of(job), "the job's own choice wins")
_, probs = B.job_from({"out_dir": "x", "directional": "yes", "dir_tilt": 5})
check(any("directional must" in p for p in probs) and any("dir_tilt" in p for p in probs), "directional / dir_tilt checked")
tn = B.tilt_normals_local(45.0)
check(len(tn) == 4 and tn[0] == (0.0, 0.0, 1.0) and all(abs(math.hypot(*v) - 1) < 1e-12 for v in tn)
      and all(abs(v[2] - math.cos(math.radians(45))) < 1e-12 for v in tn[1:])
      and abs(sum(v[0] for v in tn[1:])) < 1e-12 and abs(sum(v[1] for v in tn[1:])) < 1e-12,
      "four unit bake normals, three at 45 degrees around n0, balanced")
d_, k_ = B.monosh_from_u(0.3, -0.2, 0.0)
check(d_ == (0.3, -0.2, 0.0) and k_ == 1.0, "u_n 0: d = u, k = 1 (the colour does not depend on d)")
d_, k_ = B.monosh_from_u(3.0, 4.0, 0.8)
check(abs(math.hypot(d_[0], d_[1]) - B.DIR_UT_MAX * k_) < 1e-9 and
      abs(k_ - 1.0 / (1.0 - B.DIR_UN_RANGE[1])) < 1e-12, "the tangential and normal caps: %s %s" % (d_, k_))
check(abs((1 + d_[2]) - k_) < 1e-12, "k = 1 + d . n0")

# --- X1: the sun as a mask (job keys and the default rule; the numpy part runs in test_sun_mask_blender.py)
job, probs = B.job_from({"out_dir": "x", "lightmaps": "exterior"})
check(not probs and job["sun_mask"] is None and job["sun_mask_scale"] == 2 and B.sun_mask_of(job, True)
      and not B.sun_mask_of(job, False), "an exterior with a sun masks it by default, without a sun nothing")
job, probs = B.job_from({"out_dir": "x", "lightmaps": "interior"})
check(not probs and not B.sun_mask_of(job, True), "an interior keeps its window sun in the lightmap")
job, probs = B.job_from({"out_dir": "x", "lightmaps": "interior", "sun_mask": True, "sun_mask_scale": 4})
check(not probs and B.sun_mask_of(job, True) and job["sun_mask_scale"] == 4, "the job's own choice wins")
job, probs = B.job_from({"out_dir": "x", "lightmaps": "exterior", "sun_mask": False})
check(not probs and not B.sun_mask_of(job, True), "sun_mask false keeps the sun baked")
_, probs = B.job_from({"out_dir": "x", "sun_mask": "yes", "sun_mask_scale": 3})
check(any("sun_mask must" in p for p in probs) and any("sun_mask_scale 3" in p for p in probs), "sun_mask keys checked: %s" % probs)
E = B.sun_bake_irradiance(3.0, (1.0, 0.5, 0.25))
check(all(abs(a - b) < 1e-12 for a, b in zip(E, (3 / math.pi, 1.5 / math.pi, 0.75 / math.pi))),
      "the bake's sun on a facing texel: strength x colour / pi")
d = {"schema": B.SCHEMA, "kind": B.KIND, "preset": "production", "samples": 8, "device": {"type": "CPU"},
     "atlases": [{"index": 0, "file": "lightmaps/WSLM_0.exr", "sun_file": "lightmaps/WSLM_0_sun.png"}],
     "placements": [], "meshes": {}, "times": {}, "texels": {}, "warnings": [], "settings": {}, "uv_set": B.lmu.LM_UV}
check(any("sun_file without the bake's sun row" in p for p in B.validate_bake(d)), "a mask needs the sun row")

pf = os.path.join(HERE, "_pf")
os.makedirs(os.path.join(pf, "Epic Games", "UE_5.7", "Engine", "Binaries", "Win64"), exist_ok=True)
os.makedirs(os.path.join(pf, "Epic Games", "UE_5.10", "Engine", "Binaries", "Win64"), exist_ok=True)
c = B.oidn_candidates("J", env={"WEBSHIP_OIDN_DIR": "E"}, program_files=pf)
check(c[:2] == ["J", "E"] and "UE_5.10" in c[2] and "UE_5.7" in c[3], "OIDN candidates: job, env, newest UE: %s" % c)
import shutil
shutil.rmtree(pf, ignore_errors=True)

print("WEBSHIP_LIGHT_BAKE_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
