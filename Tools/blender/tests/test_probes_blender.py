"""Blender test of the reflection probes (webship_export/probes.py, Docs/PLAN_BLENDER_BAKE.md L5): builds two rooms in
code, checks the auto-placer finds them, that an authored light probe wins, and that a Cycles panorama lands in
three.js' equirect layout (coloured markers) at the job's gain.

    blender -b -Y --factory-startup --python Tools/blender/tests/test_probes_blender.py
"""
import json
import math
import os
import shutil
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import probes as pr  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def box(name, lo, hi, mat=None):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.object
    o.name = name
    o.scale = [(h - l) for l, h in zip(lo, hi)]
    o.location = [(h + l) / 2 for l, h in zip(lo, hi)]
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if mat:
        o.data.materials.append(mat)
    return o


def emission(name, rgb, strength=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    e = nt.nodes.new("ShaderNodeEmission")
    e.inputs[0].default_value = (*rgb, 1)
    e.inputs[1].default_value = strength
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(e.outputs[0], out.inputs[0])
    return m


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
# two 6 x 5 m rooms side by side (x 0..6 and 6.2..12.2), a 0.2 m wall between them, 3 m ceilings, a closed shell
box("floor", (0, 0, -0.2), (12.2, 5, 0))
box("ceiling", (0, 0, 3), (12.2, 5, 3.2))
box("wall_mid", (6, 0, 0), (6.2, 5, 3))
for n, lo, hi in (("w_s", (0, -0.2, 0), (12.2, 0, 3)), ("w_n", (0, 5, 0), (12.2, 5.2, 3)),
                  ("w_w", (-0.2, 0, 0), (0, 5, 3)), ("w_e", (12.2, 0, 0), (12.4, 5, 3))):
    box(n, lo, hi)
tmp = tempfile.mkdtemp(prefix="ws_probes_")
try:
    rows, info = pr.scene_probes(scene)
    check(info["placement"] == "auto" and info["rooms"] == 2, "two rooms found: %s" % info)
    check(len(rows) == 2, "one probe per 6 x 5 m room: %d" % len(rows))
    xs = sorted(r["position"][0] for r in rows)
    check(len(xs) == 2 and 1 < xs[0] < 5.5 and 6.5 < xs[1] < 11.5, "one probe in each room: %s" % xs)
    check(all(abs(r["position"][2] - 1.5) < 0.05 for r in rows), "at eye height")
    for r in rows:
        par = r["parallax"]
        check(par["max"][2] >= 2.9 and par["max"][2] <= 3.05, "parallax top = the ceiling: %s" % par["max"][2])
        check(par["max"][0] - par["min"][0] < 7, "the parallax box stops at the wall: %s" % par)

    # an authored probe wins over the placer
    bpy.ops.object.lightprobe_add(type="SPHERE", location=(3, 2.5, 1.6))
    lp = bpy.context.object
    lp.data.influence_type = "BOX"
    lp.data.influence_distance = 2.0
    rows, info = pr.scene_probes(scene)
    check(info["placement"] == "authored" and len(rows) == 1, "the scene's light probe is used: %s" % info)
    check(rows and abs(rows[0]["influence"]["max"][0] - 5.0) < 1e-4, "its influence box: %s" % (rows and rows[0]["influence"]))
    bpy.data.objects.remove(lp)

    # the panorama: markers in +X (red), Blender +Y (green), up (blue), seen from the room's centre; gain 2
    for name, loc, col in (("m_px", (5.5, 2.5, 1.5), (1, 0, 0)), ("m_py", (3, 4.5, 1.5), (0, 1, 0)), ("m_pz", (3, 2.5, 2.8), (0, 0, 1))):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=loc)
        bpy.context.object.name = name
        bpy.context.object.data.materials.append(emission(name, col, 1.0))
    # a wall mirror (metallic 1, roughness 0.1, 1 x 1.2 m, facing +Y) and a chrome ball (not flat): one planar entry
    mir = bpy.data.materials.new("MirrorMat")
    mir.use_nodes = True
    bsdf = mir.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Metallic"].default_value, bsdf.inputs["Roughness"].default_value = 1.0, 0.1
    bpy.ops.mesh.primitive_plane_add(size=1, location=(2, 0.05, 1.5), rotation=(-1.5708, 0, 0))
    bpy.context.object.name = "WallMirror"
    bpy.context.object.scale = (1.0, 1.2, 1.0)
    bpy.context.object.data.materials.append(mir)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=(4, 2, 0.5))
    bpy.context.object.name = "ChromeBall"
    bpy.context.object.data.materials.append(mir)
    job = {"out_dir": tmp, "bake": True, "gain": 2.0, "samples": 8, "size": [64, 32], "size_quest": [32, 16],
           "place": {"max_probes": 2}}
    with open(os.path.join(tmp, "job.json"), "w") as f:
        json.dump(job, f)
    ok, summary = pr.run_job(job)
    check(ok, "run_job: %s" % summary)
    d = json.load(open(os.path.join(tmp, pr.PROBE_JSON)))
    check(d["frame"].startswith("glTF") and len(d["probes"]) == 2, "probes_blender.json: two probes")
    pl = d.get("planar") or []
    check(len(pl) == 1 and pl[0]["name"] == "WallMirror" and abs(pl[0]["area_m2"] - 1.2) < 0.01
          and abs(pl[0]["normal"][2] + 1.0) < 1e-3 and abs(pl[0]["position"][1] - 1.5) < 1e-3,
          "the wall mirror is one planar entry, facing Blender +Y = glTF -Z: %s %s" % (pl, d.get("planar_error")))
    p0 = min(d["probes"], key=lambda p: p["position"][0])
    check(abs(p0["position"][1] - 1.5) < 0.05, "glTF frame: eye height on y")
    check(p0["parallax"]["max"][1] <= 3.05 and p0["min"][2] <= p0["max"][2], "glTF boxes ordered")
    f = os.path.join(tmp, p0["baked"]["hdr"])
    check(os.path.isfile(f) and os.path.isfile(os.path.join(tmp, p0["baked"]["hdr_quest"])), "both panoramas written")
    im = bpy.data.images.load(f)
    import numpy as np
    px = np.empty(im.size[0] * im.size[1] * 4, np.float32)
    im.pixels.foreach_get(px)
    a = px.reshape(im.size[1], im.size[0], 4)[::-1]       # row 0 = the top
    W, H = im.size
    # the probe sits at x ~ 3, y ~ 2.5 (room 0's centre): red at +X -> u 0.5, green at Blender +Y -> u 0.25, blue up -> top

    def where(ch):
        other = [c for c in range(3) if c != ch]
        s = a[..., ch] - a[..., other].max(-1)
        y, x = np.unravel_index(np.argmax(s), s.shape)
        return (x + 0.5) / W, (y + 0.5) / H, float(a[y, x, ch])
    ur, vr, red = where(0)
    ug, vg, _ = where(1)
    ub, vb, _ = where(2)
    check(abs(ur - 0.5) < 0.08 and abs(vr - 0.5) < 0.15, "+X in the middle: u %.2f v %.2f" % (ur, vr))
    check(abs(ug - 0.25) < 0.08, "Blender +Y (glTF -Z) a quarter in: u %.2f" % ug)
    check(vb < 0.2, "up at the top: v %.2f" % vb)
    check(1.4 < red < 2.6, "gain: an emission of 1 reads ~2: %.2f" % red)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("WEBSHIP_PROBES_TEST %s" % ("PASS" if not fails else "FAIL %d" % len(fails)))
sys.stdout.flush()
os._exit(1 if fails else 0)
