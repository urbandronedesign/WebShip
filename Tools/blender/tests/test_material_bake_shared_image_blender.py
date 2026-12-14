"""Blender-headless test: the material bake never writes into a source texture.

    blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake_shared_image_blender.py --python-exit-code 1

Vol3 (Docs/PLAN_BLENDER_BAKE.md "Vol3 with the owner's render settings", 3.): a mesh baked into an atlas (mesh mode)
also carried a Principled slot that stays out of the atlas; Cycles cleared that slot's active image (a texture other
materials use too) and the USD export wrote the cleared pixels over the texture file: the living room's side table came
out lavender on the web page.  Builds that case in code: a cube with a noise material on generated coordinates (mesh
mode) and a Principled with an image texture (its image node active, as the glTF importer leaves it), a plane with the
same Principled; exports; the texture written next to the USD must be the source's, the image unchanged in memory and
no image reported touched.  Prints WEBSHIP_MB_SHARED_IMAGE_TEST PASS|FAIL.
"""
import os
import shutil
import sys
import tempfile

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import exporter  # noqa: E402

fails = []


def check(cond, what):
    print("ok  " if cond else "FAIL", what)
    if not cond:
        fails.append(what)


tmp = tempfile.mkdtemp(prefix="ws_mbshared_")
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"

src = bpy.data.images.new("wood_dark", 16, 16, alpha=False)
src.pixels.foreach_set([0.25, 0.2, 0.15, 1.0] * 256)
png = os.path.join(tmp, "wood_dark.png")
src.filepath_raw, src.file_format = png, "PNG"
src.save()
bpy.data.images.remove(src)
img = bpy.data.images.load(png)
mean0 = np.array(img.pixels[:]).reshape(-1, 4).mean(0)

wood = bpy.data.materials.new("Wood")
wood.use_nodes = True
p = wood.node_tree.nodes["Principled BSDF"]
tn = wood.node_tree.nodes.new("ShaderNodeTexImage")
tn.image = img
wood.node_tree.links.new(tn.outputs[0], p.inputs["Base Color"])
wood.node_tree.nodes.active = tn                     # what Cycles takes as the bake target of this slot

noise = bpy.data.materials.new("Noise")             # generated coordinates: mesh-dependent, baked in an atlas
noise.use_nodes = True
nt = noise.node_tree
for n in list(nt.nodes):
    if n.type != "OUTPUT_MATERIAL":
        nt.nodes.remove(n)
a, b = nt.nodes.new("ShaderNodeBsdfDiffuse"), nt.nodes.new("ShaderNodeBsdfDiffuse")
a.inputs["Color"].default_value = (0.8, 0.1, 0.1, 1)
b.inputs["Color"].default_value = (0.1, 0.1, 0.8, 1)
nz, mx = nt.nodes.new("ShaderNodeTexNoise"), nt.nodes.new("ShaderNodeMixShader")
nt.links.new(nz.outputs["Fac"], mx.inputs[0])
nt.links.new(a.outputs[0], mx.inputs[1])
nt.links.new(b.outputs[0], mx.inputs[2])
nt.links.new(mx.outputs[0], nt.nodes["Material Output"].inputs["Surface"])

bpy.ops.mesh.primitive_cube_add(size=1)
cube = bpy.context.object
cube.name = "Cube"
cube.data.materials.append(noise)
cube.data.materials.append(wood)
for i, poly in enumerate(cube.data.polygons):
    poly.material_index = 1 if i < 2 else 0
bpy.ops.mesh.primitive_plane_add(size=2, location=(3, 0, 0))
plane = bpy.context.object
plane.name = "Table"
plane.data.materials.append(wood)

out = os.path.join(tmp, "out")
rep = exporter.export(out, scene)
check(rep["ok"], "export ok: %s" % rep.get("errors"))
ab = rep.get("material_bake") or {}
check(any("Cube" in (x.get("mesh") or "") for x in ab.get("atlases", [])), "the cube is baked in an atlas: %s"
      % [x.get("mesh") for x in ab.get("atlases", [])])
check(not rep.get("material_bake_touched_images"), "the bake touched no source image: %s"
      % rep.get("material_bake_touched_images"))
check(not img.is_dirty and np.allclose(np.array(img.pixels[:]).reshape(-1, 4).mean(0), mean0, atol=1e-3),
      "the texture is unchanged in memory")
written = [os.path.join(dp, f) for dp, _, fs in os.walk(out) for f in fs if f.startswith("wood_dark")]
check(bool(written), "the texture is written next to the USD: %s" % written)
for w in written:
    im2 = bpy.data.images.load(w, check_existing=False)
    m2 = np.array(im2.pixels[:]).reshape(-1, 4).mean(0)
    check(np.allclose(m2[:3], mean0[:3], atol=0.01), "%s holds the source's pixels: %s vs %s"
          % (os.path.basename(w), m2[:3].round(3), mean0[:3].round(3)))

shutil.rmtree(tmp, ignore_errors=True)
print("WEBSHIP_MB_SHARED_IMAGE_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
