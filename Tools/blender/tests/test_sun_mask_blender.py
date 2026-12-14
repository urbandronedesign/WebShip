"""Blender-headless test of X1, the exterior sun as a shadowmask (webship_export/light_bake.py job sun_mask,
Docs/PLAN_BLENDER_BAKE.md "X1 sun").

    blender -b -Y --factory-startup --python Tools/blender/tests/test_sun_mask_blender.py --python-exit-code 1

Builds a small exterior in code (a ground plane, a box, a leaf sheet whose alpha is a checker, a sky colour, a sun 50
degrees up), bakes it twice through the headless runner at 64 spp, the exterior profile: once with the sun masked (scale
2), once without. Checks the units of Cycles' sun bake on a facing texel (strength x colour / pi: what the mask divides
by), the mask (its size, the box's shadow at 0, the open ground at 1, the leaf sheet's checker as a dapple of both), that
the two bakes differ on the open ground by exactly the sun's direct share, that the masked atlas' direction lost the
sun's lean, and that an interior keeps its sun by default. Prints WEBSHIP_SUN_MASK_BLENDER_TEST PASS|FAIL and exits 0 / 1.
"""
import json
import math
import os
import subprocess
import sys
import tempfile

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import light_bake as B  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


tmp = tempfile.mkdtemp(prefix="ws_sunmask_")

# --- the units of the sun pass: a facing, unshadowed plane bakes strength x colour / pi
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.samples = 16
sc.cycles.device = "CPU"
bpy.ops.mesh.primitive_plane_add(size=2)
pl = bpy.context.object
sd = bpy.data.lights.new("u_sun", "SUN")
sd.energy, sd.color, sd.angle = 2.5, (1.0, 0.9, 0.8), math.radians(0.5)
so = bpy.data.objects.new("u_sun", sd)
sc.collection.objects.link(so)
so.rotation_euler = (math.radians(35), 0, 0)
m = bpy.data.materials.new("u")
m.use_nodes = True
pl.data.materials.append(m)
img = bpy.data.images.new("u", 16, 16, float_buffer=True)
tn = m.node_tree.nodes.new("ShaderNodeTexImage")
tn.image = img
m.node_tree.nodes.active = tn
import mathutils  # noqa: E402
bpy.context.view_layer.update()
to_sun = so.matrix_world.to_3x3() @ mathutils.Vector((0, 0, 1))
g = B._sun_group(list(to_sun))
gn = m.node_tree.nodes.new("ShaderNodeGroup")
gn.node_tree = g
m.node_tree.links.new(gn.outputs["Normal"], next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Normal"])
bpy.context.view_layer.objects.active = pl
pl.select_set(True)
bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT"}, margin=0, use_clear=True, target="IMAGE_TEXTURES")
px = np.array(img.pixels[:], np.float32).reshape(16, 16, 4)[..., :3]
E = B.sun_bake_irradiance(2.5, (1.0, 0.9, 0.8))
got = px.reshape(-1, 3).mean(axis=0)
check(all(abs(got[i] / E[i] - 1) < 0.02 for i in range(3)),
      "the sun pass on a facing plane = strength x colour / pi: %s vs %s" % (got, E))
v = B.visibility_from(px, E)
check(abs(float(v.mean()) - 1.0) < 0.02, "an unshadowed texel's visibility is 1: %s" % v.mean())

# --- the scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = "Garden"
scene.render.engine = "CYCLES"
w = bpy.data.worlds.new("sky")
scene.world = w
w.use_nodes = True
bg = w.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.25, 0.35, 0.6, 1.0)
bg.inputs[1].default_value = 1.0
bpy.ops.mesh.primitive_plane_add(size=12)
ground = bpy.context.object
ground.name = "Ground"
bpy.ops.mesh.primitive_cube_add(size=1.6, location=(-3.0, -1.0, 0.8))
bpy.context.object.name = "Box"
# a leaf sheet: Principled alpha = a checker (a binary cut-out, as Poly Haven's leaves), 1.8 m up
bpy.ops.mesh.primitive_plane_add(size=3, location=(2.5, 1.5, 1.8))
leaf = bpy.context.object
leaf.name = "Leaves"
lm_ = bpy.data.materials.new("LeafCut")
lm_.use_nodes = True
nt = lm_.node_tree
ck = nt.nodes.new("ShaderNodeTexChecker")
ck.inputs["Scale"].default_value = 6.0
ck.inputs["Color1"].default_value = (1, 1, 1, 1)
ck.inputs["Color2"].default_value = (0, 0, 0, 1)
nt.links.new(nt.nodes.new("ShaderNodeTexCoord").outputs["UV"], ck.inputs["Vector"])    # flat: Generated z would sit on a cell edge
pr = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
nt.links.new(ck.outputs["Fac"], pr.inputs["Alpha"])
leaf.data.materials.append(lm_)
sun_d = bpy.data.lights.new("Sun", "SUN")
sun_d.energy, sun_d.angle = 3.0, math.radians(1.0)
sun_o = bpy.data.objects.new("Sun", sun_d)
scene.collection.objects.link(sun_o)
sun_o.rotation_euler = (math.radians(40), 0, math.radians(30))     # 50 degrees up
blend = os.path.join(tmp, "garden.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)

runner = os.path.join(HERE, "..", "bake_blend.py")


def run(name, **kw):
    out = os.path.join(tmp, name)
    job = os.path.join(tmp, name + ".json")
    with open(job, "w", encoding="utf-8") as f:
        json.dump(dict({"out_dir": out, "preset": "production", "samples": 64, "atlas_max": 512, "blend": blend,
                        "lightmaps": "exterior", "directional": True, "density": "bands"}, **kw), f)
    r = subprocess.run([bpy.app.binary_path, "-b", "-Y", "--factory-startup", blend, "--python", runner, "--", job],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    last = [ln for ln in r.stdout.splitlines() if ln.startswith(B.PASS_TAG)]
    check(r.returncode == 0 and last and " PASS " in last[-1], "%s: the runner passes: %s\n%s" % (name, last, r.stdout[-3000:]))
    p = os.path.join(out, B.BAKE_JSON)
    return (json.load(open(p, encoding="utf-8")), out) if os.path.isfile(p) else (None, out)


dm, out_m = run("masked", sun_mask_scale=2)            # sun_mask None: on for the exterior profile
du, out_u = run("full", sun_mask=False)
di, out_i = run("interior", lightmaps="interior")       # an interior keeps its sun by default

import OpenImageIO as oiio  # noqa: E402


def read(path):
    i = oiio.ImageInput.open(path)
    a = i.read_image("float")
    i.close()
    return np.asarray(a)


if dm and du and di:
    check(B.validate_bake(dm, out_m) == [], "masked bake.json valid: %s" % B.validate_bake(dm, out_m))
    s = dm.get("sun") or {}
    check(s.get("light") == "Sun" and s.get("mask_scale") == 2 and dm["settings"]["sun_mask"] is True
          and all(abs(a - b) < 1e-4 for a, b in zip(s.get("bake_irradiance", []), B.sun_bake_irradiance(3.0, (1, 1, 1)))),
          "the sun row: %s" % s)
    check(abs(math.degrees(math.asin(max(-1, min(1, s["to_sun"][2])))) - 50.0) < 0.5, "to_sun 50 degrees up: %s" % s.get("to_sun"))
    check(du.get("sun") is None and di.get("sun") is None and not di["settings"]["sun_mask"],
          "sun_mask false and an interior: no sun row")
    a0 = dm["atlases"][0]
    check(a0.get("sun_file") and a0.get("sun_scale") == 2, "atlas 0 has its mask: %s" % {k: a0.get(k) for k in ("sun_file", "sun_scale")})
    M = read(os.path.join(out_m, a0["sun_file"]))[..., 0]
    check(M.shape == (2 * a0["height"], 2 * a0["width"]), "the mask is twice the atlas: %s vs %s" % (M.shape, (a0["height"], a0["width"])))
    gp = next(p for p in dm["placements"] if p["object"] == "Ground")
    x, y, tw, th = gp["tile"]
    gm = M[2 * y + 4:2 * (y + th) - 4, 2 * x + 4:2 * (x + tw) - 4]
    dark, lit = float((gm < 0.1).mean()), float((gm > 0.9).mean())
    mid = float(((gm > 0.2) & (gm < 0.8)).mean())
    check(0.02 < dark < 0.6 and lit > 0.3 and mid < 0.2,
          "the ground's mask: shadows (box, leaf checker) and open sun, few penumbra texels: dark %.3f lit %.3f mid %.3f" % (dark, lit, mid))
    # the leaf sheet's checker: its shadow alternates. Rows of the mask across the leaves' shadow region change value
    # many times (a box shadow would change twice)
    rows = [(gm[r] < 0.5).astype(np.int8) for r in range(0, gm.shape[0], 4)]
    flips = max(int(np.abs(np.diff(r)).sum()) for r in rows)
    check(flips >= 6, "the cut-out casts a dapple, not a blob: %d transitions on a row" % flips)
    # the two bakes differ on the open ground by the sun's direct share: E x V x cos (the ground's normal is +Z)
    Fm = read(os.path.join(out_m, a0["file"]))
    Fu = read(os.path.join(out_u, du["atlases"][0]["file"]))
    gpu = next(p for p in du["placements"] if p["object"] == "Ground")
    check(gpu["tile"] == gp["tile"], "same layout with and without the mask")
    t = (slice(y + 2, y + th - 2), slice(x + 2, x + tw - 2))
    V1 = gm.reshape(gm.shape[0] // 2, 2, gm.shape[1] // 2, 2).mean(axis=(1, 3))
    fm, fu = B.luminance(Fm[t]), B.luminance(Fu[t])
    h, w_ = min(fm.shape[0], V1.shape[0]), min(fm.shape[1], V1.shape[1])
    fm, fu, V1 = fm[:h, :w_], fu[:h, :w_], V1[:h, :w_]
    open_ = V1 > 0.97
    pred = 3.0 / math.pi * s["to_sun"][2]
    diff = float(np.median((fu - fm)[open_]))
    check(open_.mean() > 0.2 and abs(diff / pred - 1) < 0.08,
          "full - masked on the open ground = the sun's direct share: %.4f vs %.4f" % (diff, pred))
    check(float(np.median(fm[open_])) < 0.5 * float(np.median(fu[open_])),
          "the masked atlas lost most of the open ground's light (the sun): %.4f vs %.4f" % (np.median(fm[open_]), np.median(fu[open_])))
    check(dm["sun"]["clipped_share"] < 0.02, "few texels went negative before the clip: %s" % dm["sun"]["clipped_share"])
    # C4's direction: the full bake leans toward the sun, the masked one (sky only) far less
    Dm = read(os.path.join(out_m, a0["dir_file"]))[t][..., :3][:h, :w_]
    Du = read(os.path.join(out_u, du["atlases"][0]["dir_file"]))[t][..., :3][:h, :w_]
    lm_m, lm_u = float(np.median(np.linalg.norm(Dm, axis=-1)[open_])), float(np.median(np.linalg.norm(Du, axis=-1)[open_]))
    check(lm_m < 0.5 * lm_u and lm_u > 0.2, "the direction lost the sun's lean: |d| %.3f masked vs %.3f full" % (lm_m, lm_u))

import shutil  # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)
print("WEBSHIP_SUN_MASK_BLENDER_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
