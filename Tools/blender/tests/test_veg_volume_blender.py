"""Blender test for the vegetation irradiance volume (webship_export/veg_volume.py, Docs/PLAN_BLENDER_BAKE.md X2):

    blender -b -Y --factory-startup --python-exit-code 1 --python Tools/blender/tests/test_veg_volume_blender.py

A ground, a sun, a white sky, a "plant" (collection "vegetation"): a closed crown box on a stem, with a leaf material
whose Translucent weight is 0.4.  Checks: the cascades cover the plant, probes under the ground are filled from above,
the sun's unoccluded bake is its strength / pi, a probe in the crown's shadow sees less sun than one in the open, the
open probe's ambient points up (sky) with its colour > 0, the translucency read off the node tree, the RGBA8 volume's
size, and the per-vertex occlusion on a tiny .glb of two facing cards: their facing sides darker than their backs.
"""
import json
import math
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from webship_export import veg_volume as vv, veg_place as vp  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what, flush=True)


sc = bpy.context.scene
for o in list(sc.objects):
    bpy.data.objects.remove(o)
sc.render.engine = "CYCLES"
w = bpy.data.worlds.new("W")
w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.4, 0.5, 0.7, 1.0)
w.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0
sc.world = w
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.data.energy = 3.0
sun.rotation_euler = (math.radians(30.0), 0.0, 0.0)          # toward the sun: (0, -sin 30, cos 30)
sc.collection.objects.link(sun)
bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0, 0, 0))
dark = bpy.data.materials.new("Ground")            # a dark ground: the light comes from the sky above
dark.diffuse_color = (0.03, 0.03, 0.03, 1.0)
dark.use_nodes = True
dark.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.03, 0.03, 0.03, 1.0)
bpy.context.active_object.data.materials.append(dark)
veg = bpy.data.collections.new("vegetation")
sc.collection.children.link(veg)
bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, 3.0))
crown = bpy.context.active_object
crown.name = "Crown"
for c in crown.users_collection:
    c.objects.unlink(crown)
veg.objects.link(crown)
m = bpy.data.materials.new("Leafy.Mat")
m.use_nodes = True
nt = m.node_tree
pb = nt.nodes["Principled BSDF"]
tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
mix = nt.nodes.new("ShaderNodeMixShader")
mix.inputs[0].default_value = 0.4
add = nt.nodes.new("ShaderNodeAddShader")
nt.links.new(tr.outputs[0], mix.inputs[2])
nt.links.new(pb.outputs[0], add.inputs[0])
nt.links.new(mix.outputs[0], add.inputs[1])
nt.links.new(add.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
crown.data.materials.append(m)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
cam.location = (0, -6, 1.6)
sc.collection.objects.link(cam)

check(abs(vv.translucency(m) - 0.4) < 1e-6, "translucency read: %s" % vv.translucency(m))

# a tiny glb for the vertex occlusion: two 1 m cards facing each other 0.2 m apart (normals +y and -y), one material
# MI_Leafy_Mat_0_TwoSided (its stem: Leafy_Mat), no texture
tmp = tempfile.mkdtemp(prefix="ws_vegvol_")
P = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],          # card A at z = 0 (glTF), normal +z
              [0, 0, 0.2], [1, 0, 0.2], [1, 1, 0.2], [0, 1, 0.2]], np.float32)
I = np.array([0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6], np.uint32)         # card B wound the other way: normal -z
binb = P.tobytes() + I.tobytes()
js = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(binb)}],
      "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": P.nbytes}, {"buffer": 0, "byteOffset": P.nbytes, "byteLength": I.nbytes}],
      "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3"},
                    {"bufferView": 1, "componentType": 5125, "count": 12, "type": "SCALAR"}],
      "materials": [{"name": "MI_Leafy_Mat_0_TwoSided"}],
      "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}]}
jb = json.dumps(js).encode()
jb += b" " * ((4 - len(jb) % 4) % 4)
glb = os.path.join(tmp, "scene.glb")
with open(glb, "wb") as f:
    f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(binb)))
    f.write(struct.pack("<II", len(jb), 0x4E4F534A) + jb + struct.pack("<II", len(binb), 0x004E4942) + binb)

out = os.path.join(tmp, "three")
ok, summary = vv.run_job({"out_dir": out, "samples": 64, "sun_samples": 16, "gain": 2.0, "glb": glb,
                          "work_dir": os.path.join(tmp, "work"), "ao_samples": 64,
                          "place": {"cell_m": 0.5, "pad_m": 2.5, "top_pad_m": 1.0}, "fine_box": None, "fine_pad_m": 0.0})
check(ok, "run_job: %s" % summary)
d = json.load(open(os.path.join(out, vv.OUT_JSON)))
vol = d["volume"]
W, H, D = vol["size"]
check(os.path.getsize(os.path.join(out, vol["file"])) == W * H * D * 4, "volume.bin = W x H x D x 4")
check(len(vol["cascades"]) == 1, "one cascade (the camera's box, unpadded, holds no plant): %d" % len(vol["cascades"]))
check(abs(d["sun"]["rgb"][0] - 2.0 * 3.0 / math.pi) < 0.05, "unoccluded sun = gain x strength / pi: %s" % d["sun"]["rgb"])
ts = d["sun"]["to_sun"]
check(abs(ts[1] - math.cos(math.radians(30))) < 1e-3, "to_sun in the glTF frame (y up): %s" % ts)
check(d["materials"].get("Leafy_Mat", {}).get("translucency") == 0.4, "materials: %s" % d["materials"])
check(d["stats"]["invalid"] > 0 and d["stats"]["filled"] == d["stats"]["invalid"], "under-ground probes filled: %s" % d["stats"])

# decode two probes of the coarse cascade: in the open, and under the crown in its shadow
tex = np.fromfile(os.path.join(out, vol["file"]), np.uint8).reshape(D, H, W, 4)
c = vol["cascades"][-1]


def probe_at(pg):
    g = [int(round((pg[a] - c["origin"][a]) / c["cell"][a])) for a in range(3)]
    g = [min(max(g[a], 0), c["dims"][a] - 1) for a in range(3)]
    s0 = tex[c["slice"] + g[1], g[2], g[0]]
    s1 = tex[c["slice"] + c["dims"][1] + g[1], g[2], g[0]]
    return vp.decode_probe(list(s0), list(s1), vol["scale"])


# the crown at Blender (0, 0, 2..4); the sun from (0, -sin30, cos30): its shadow on the ground leans toward +y_blender
# = -z glTF; probes 1 m up
rgb_o, d_o, v_o = probe_at((c["origin"][0] + c["cell"][0] * (c["dims"][0] - 2), 1.0, c["origin"][2] + c["cell"][2]))
rgb_s, d_s, v_s = probe_at((0.0, 1.0, -0.8))
check(v_o > 0.9, "an open probe sees the sun: V %.2f" % v_o)
check(v_s < 0.3, "a probe in the crown's shadow does not: V %.2f" % v_s)
check(min(rgb_o) > 0 and d_o[1] > 0.1, "the open probe's ambient comes from above: rgb %s d %s" % (rgb_o, d_o))

vx = d.get("vertex") or {}
check(vx.get("attribute") == vv.AO_ATTR and vx.get("primitives") == 1 and vx.get("vertices") == 8, "vertex block: %s" % vx)
ao = np.fromfile(os.path.join(tmp, "work", vv.AO_BIN), np.uint8).reshape(-1, 2) / 255.0
# card A's front (+z) faces card B; its back is open: front < back. Card B (normal -z) faces A: front < back too
check(ao[:4, 0].mean() < ao[:4, 1].mean() - 0.1 and ao[4:, 0].mean() < ao[4:, 1].mean() - 0.1,
      "facing sides darker than the open backs: %s" % ao.round(2).tolist())
check(ao[:, 1].min() > 0.8, "an unoccluded side sees the whole sky: %s" % ao[:, 1].round(2).tolist())

if fails:
    print("WEBSHIP_VEGVOLUME_TEST FAIL (%d) %s" % (len(fails), fails), flush=True)
    sys.exit(1)
print("WEBSHIP_VEGVOLUME_TEST PASS %s" % summary, flush=True)
