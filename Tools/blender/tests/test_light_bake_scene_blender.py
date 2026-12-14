"""Blender-headless test: the light bake takes the scene's render settings, and bounces each face's own material.

    blender -b -Y --factory-startup --python Tools/blender/tests/test_light_bake_scene_blender.py --python-exit-code 1

1. light_bake.set_materials keeps every face's slot (Mesh.materials.clear() resets them all to 0: before the fix the bake
   copies of a multi-material mesh bounced light off their FIRST material; Docs/PLAN_BLENDER_BAKE.md "Vol3 through
   Blender", Vol3's walls +1 to +1.8 stops).
2. A closed room: the walls one mesh with two materials (slot 0 a white plaster no face uses, slot 1 a dark sRGB
   texture on every face), a spot lighting the ceiling, the floor lit by bounces only. Baked through the headless
   runner with the default job (preset "scene"): bake.json must carry the scene's samples, denoise off, its bounces and
   clamps as set in the bake session (one of them overridden by the job's `render`, the export's copy), and the floor's
   lightmap must match a Cycles render of the same scene (Diffuse Direct + Indirect) within 0.1 stop.
Prints WEBSHIP_LIGHT_BAKE_SCENE_TEST PASS|FAIL.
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
    print("ok  " if cond else "FAIL", what)
    if not cond:
        fails.append(what)


# --- 1. set_materials keeps the faces' slots
me = bpy.data.meshes.new("two")
me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, 0, 0), (2, 1, 0)], [], [(0, 1, 2, 3), (1, 4, 5, 2)])
ma, mb = bpy.data.materials.new("a"), bpy.data.materials.new("b")
me.materials.append(ma)
me.materials.append(mb)
me.polygons[1].material_index = 1
cp = me.copy()
B.set_materials(cp, [mb, ma])
check([p.material_index for p in cp.polygons] == [0, 1] and [m.name for m in cp.materials] == ["b", "a"],
      "set_materials keeps each face's slot: %s" % [p.material_index for p in cp.polygons])

# --- 2. the textured room
tmp = tempfile.mkdtemp(prefix="ws_lbscene_")
bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene
S.render.engine = "CYCLES"
cy = S.cycles
cy.device = "GPU"
cy.samples = 96
cy.use_adaptive_sampling = True
cy.use_denoising = False
cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces, cy.transmission_bounces = 12, 4, 2, 5
cy.transparent_max_bounces = 9
cy.sample_clamp_direct, cy.sample_clamp_indirect = 0.0, 7.5
cy.caustics_reflective = cy.caustics_refractive = False
cy.blur_glossy = 0.5
S.world = bpy.data.worlds.new("w")
S.world.use_nodes = True
S.world.node_tree.nodes["Background"].inputs[1].default_value = 0.0


def principled(name, base):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = base
    p.inputs["Roughness"].default_value = 1.0
    return m, p


white, _ = principled("Plaster", (0.8, 0.8, 0.8, 1.0))
floor_m, _ = principled("FloorGrey", (0.5, 0.5, 0.5, 1.0))
dark, dp = principled("DarkWood", (0.8, 0.8, 0.8, 1.0))
img = bpy.data.images.new("dark_src", 8, 8, alpha=False)
img.pixels.foreach_set([0.25, 0.2, 0.15, 1.0] * 64)          # an 8-bit sRGB texture, linear ~0.05 / 0.03 / 0.02
png = os.path.join(tmp, "dark_srgb.png")
img.filepath_raw, img.file_format = png, "PNG"
img.save()
tex = bpy.data.images.load(png)
tex.colorspace_settings.name = "sRGB"
tn = dark.node_tree.nodes.new("ShaderNodeTexImage")
tn.image = tex
uvn = dark.node_tree.nodes.new("ShaderNodeUVMap")
uvn.uv_map = "UVMap"
dark.node_tree.links.new(uvn.outputs[0], tn.inputs["Vector"])
dark.node_tree.links.new(tn.outputs[0], dp.inputs["Base Color"])

# the room 4 x 4 x 3: floor, ceiling and the four walls; the walls + ceiling are ONE mesh, slot 0 the white plaster
# (no face uses it), slot 1 the dark texture (every face)
bpy.ops.mesh.primitive_plane_add(size=4)
floor = bpy.context.object
floor.name = "Floor"
floor.data.materials.append(floor_m)
verts = [(-2, -2, 0), (2, -2, 0), (2, 2, 0), (-2, 2, 0), (-2, -2, 3), (2, -2, 3), (2, 2, 3), (-2, 2, 3)]
faces = [(0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0), (4, 7, 6, 5)]     # inward: walls, ceiling
wm = bpy.data.meshes.new("Shell")
wm.from_pydata(verts, [], faces)
wm.uv_layers.new(name="UVMap")
wm.materials.append(white)
wm.materials.append(dark)
for p in wm.polygons:
    p.material_index = 1
wm.update()
shell = bpy.data.objects.new("Shell", wm)
S.collection.objects.link(shell)
L = bpy.data.lights.new("Spot", "SPOT")
L.energy, L.spot_size, L.shadow_soft_size = 200.0, math.radians(60), 0.0
lo = bpy.data.objects.new("Spot", L)
S.collection.objects.link(lo)
lo.location = (0, 0, 1.0)
lo.rotation_euler = (math.pi, 0, 0)                          # straight up at the ceiling: the floor sees bounces only
blend = os.path.join(tmp, "room.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)

out = os.path.join(tmp, "bake")
job = os.path.join(tmp, "job.json")
with open(job, "w", encoding="utf-8") as f:   # the default preset ("scene"); the export's copy says 3 diffuse bounces
    json.dump({"out_dir": out, "atlas_max": 256, "blend": blend, "lightmaps": "interior", "tiny_m": 0,
               "density": "bands", "directional": False, "buried": False, "render": {"diffuse_bounces": 3}}, f)
runner = os.path.join(HERE, "..", "bake_blend.py")
r = subprocess.run([bpy.app.binary_path, "-b", "-Y", "--factory-startup", blend, "--python", runner, "--", job],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
last = [ln for ln in r.stdout.splitlines() if ln.startswith(B.PASS_TAG)]
print("\n".join(ln for ln in r.stdout.splitlines() if ln.startswith(("light bake", B.PASS_TAG))))
check(r.returncode == 0 and last and " PASS " in last[-1], "the runner passes: %s\n%s" % (last, r.stdout[-3000:]))
bj = os.path.join(out, "bake.json")
if os.path.isfile(bj):
    d = json.load(open(bj, encoding="utf-8"))
    st = d["settings"]
    c, rs = st["cycles"], st["render"]
    check(d["preset"] == "scene" and d["samples"] == 96 and rs["samples_from"] == "scene",
          "the scene's samples: %s %s" % (d["samples"], rs))
    check(rs["adaptive_sampling"]["scene"] is True and rs["adaptive_sampling"]["baked"] is False,
          "adaptive sampling recorded as not baked: %s" % rs["adaptive_sampling"])
    check(st["denoise"] is False and rs["denoise_from"] == "scene", "the scene's denoise (off)")
    check(c["max_bounces"] == 12 and c["glossy_bounces"] == 2 and c["transmission_bounces"] == 5
          and c["transparent_max_bounces"] == 9 and c["sample_clamp_indirect"] == 7.5 and c["sample_clamp_direct"] == 0.0
          and c["caustics_reflective"] is False and abs(c["blur_glossy"] - 0.5) < 1e-6,
          "the scene's light paths, clamps, caustics, filter glossy set in the session: %s" % c)
    check(c["diffuse_bounces"] == 3 and rs["differs_from_blend"] == ["diffuse_bounces"]
          and any("diffuse_bounces" in w for w in d["warnings"]), "the job's render row wins, with a warning: %s" % c)
    check(rs["device"] == "GPU" and d["device"]["type"] in B.GPU_ORDER + ("CPU",), "the device: %s" % d["device"])

    # the floor's lightmap against a Cycles render of the floor (Diffuse Direct + Indirect), the same settings
    import OpenImageIO as oiio
    pl = next(p for p in d["placements"] if p["object"] == "Floor")
    a = d["atlases"][pl["atlas"]]
    inp = oiio.ImageInput.open(os.path.join(out, a["file"]))
    spec = inp.spec()
    px = np.asarray(inp.read_image(oiio.FLOAT)).reshape(spec.height, spec.width, spec.nchannels)[..., :3]
    inp.close()
    x, y, w, h = pl["tile"]
    k = int(w * 0.3)
    bake_lum = float(B.luminance(px[y + k:y + h - k, x + k:x + w - k]).mean())
    cy.diffuse_bounces = 3
    cam = bpy.data.cameras.new("c")
    cam.type, cam.ortho_scale = "ORTHO", 4 * (1 - 2 * 0.3)
    co = bpy.data.objects.new("c", cam)
    S.collection.objects.link(co)
    co.location = (0, 0, 1.5)
    S.camera = co
    S.render.resolution_x = S.render.resolution_y = 48
    vl = S.view_layers[0]
    vl.use_pass_diffuse_direct = vl.use_pass_diffuse_indirect = True
    pref = bpy.context.preferences.addons["cycles"].preferences
    for t in B.GPU_ORDER:
        try:
            pref.compute_device_type = t
            pref.get_devices()
        except TypeError:
            continue
        if any(dv.type == t for dv in pref.devices):
            for dv in pref.devices:
                dv.use = dv.type == t
            break
    else:
        cy.device = "CPU"
    cy.samples = 512
    cy.use_adaptive_sampling = False
    im = S.render.image_settings
    if hasattr(im, "media_type"):
        im.media_type = "MULTI_LAYER_IMAGE"
    try:
        im.file_format = "OPEN_EXR"
    except TypeError:
        im.file_format = "OPEN_EXR_MULTILAYER"
    rf = os.path.join(tmp, "floor.exr")
    S.render.filepath = rf
    bpy.ops.render.render(write_still=True)
    inp = oiio.ImageInput.open(rf)
    v = {}
    n = 0
    while inp.seek_subimage(n, 0):
        s = inp.spec()
        v[s.channelnames[0].split(".")[1]] = np.asarray(inp.read_image(oiio.FLOAT)).reshape(
            s.height, s.width, s.nchannels)[..., :3]
        n += 1
    inp.close()
    ren = float(B.luminance(v["Diffuse Direct"] + v["Diffuse Indirect"]).mean())
    stops = math.log2(max(bake_lum, 1e-9) / max(ren, 1e-9))
    print("ROOM floor: bake %.5f render %.5f stops %+.3f" % (bake_lum, ren, stops))
    check(abs(stops) <= 0.1, "the textured room's floor: bake vs Cycles render within 0.1 stop (%+.3f)" % stops)

import shutil
shutil.rmtree(tmp, ignore_errors=True)
print("WEBSHIP_LIGHT_BAKE_SCENE_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
