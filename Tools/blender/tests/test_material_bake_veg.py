"""Blender test for the material bake's X2 fixes (Docs/PLAN_BLENDER_BAKE.md, "X2 vegetation": MB-foliage, MB-procedural):

    blender -b -Y --factory-startup --python-exit-code 1 --python Tools/blender/tests/test_material_bake_veg.py

- an atlas reads the mesh's OWN UVs (pin_uv): a mesh-mode material sampling a two-colour image through its UV map bakes
  the half its UVs cover, not the image spread over the atlas;
- a long ribbon whose smart project fills a sliver of the square is laid out again (Lightmap Pack) and its procedural
  noise on metric UVs fills the atlas;
- a mesh mixing a mesh-mode slot and a UV-mode cut-out slot: only the first goes into the atlas, the cut-out keeps its
  own material at its image's size and its faces their own UVs;
- view-dependent coordinates (a Camera-space noise mixing the colour) are frozen to their mean: UV mode;
- an Attribute node reading the UV map by name is a UV coordinate: UV mode.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from webship_export import exporter, material_bake  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what, flush=True)


sc = bpy.context.scene
for o in list(sc.objects):
    bpy.data.objects.remove(o)
tmp = tempfile.mkdtemp(prefix="ws_mbveg_")


def image(name, w, h, fill):
    im = bpy.data.images.new(name, w, h, alpha=True)
    px = np.zeros((h, w, 4), np.float32)
    fill(px)
    im.pixels.foreach_set(px.ravel())
    p = os.path.join(tmp, name + ".png")
    im.filepath_raw = p
    im.file_format = "PNG"
    im.save()
    return bpy.data.images.load(p)


def two_colour(px):          # left half red, right half blue, opaque
    w = px.shape[1]
    px[:, : w // 2] = (1.0, 0.0, 0.0, 1.0)
    px[:, w // 2:] = (0.0, 0.0, 1.0, 1.0)


def disc(px):                # a leaf: a disc of alpha 1 on alpha 0, green
    h, w = px.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    inside = (x - w / 2) ** 2 + (y - h / 2) ** 2 < (0.35 * w) ** 2
    px[...] = (0.1, 0.6, 0.1, 0.0)
    px[inside, 3] = 1.0


def plane(name, size, loc):
    bpy.ops.mesh.primitive_plane_add(size=size, location=loc)
    o = bpy.context.active_object
    o.name = name
    return o


def mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    return m, m.node_tree, m.node_tree.nodes["Principled BSDF"]


# 1. pin_uv: a vertex-colour (mesh-mode) material that also reads an image through "the" UV; the plane's UVs cover the
# image's left (red) half only
img2 = image("TwoColour", 64, 64, two_colour)
o1 = plane("PinPlane", 2.0, (0, 0, 0))
uvl = o1.data.uv_layers[0]
for l in o1.data.loops:
    u, v = uvl.data[l.index].uv
    uvl.data[l.index].uv = (u * 0.45, v)
o1.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
m1, nt, b = mat("MatPinUv")
tex = nt.nodes.new("ShaderNodeTexImage")
tex.image = img2
vc = nt.nodes.new("ShaderNodeVertexColor")
mul = nt.nodes.new("ShaderNodeMix")
mul.data_type = "RGBA"
mul.blend_type = "MULTIPLY"
mul.inputs["Factor"].default_value = 0.0             # the vertex colour makes it mesh-mode, the image is the colour
nt.links.new(tex.outputs["Color"], mul.inputs["A"])
nt.links.new(vc.outputs["Color"], mul.inputs["B"])
nt.links.new(mul.outputs["Result"], b.inputs["Base Color"])
o1.data.materials.append(m1)

# 2. the ribbon: 100 m x 2 m, metric UVs past 0..1, a noise on them
bpy.ops.mesh.primitive_grid_add(x_subdivisions=200, y_subdivisions=2, size=1.0, location=(0, 10, 0))
rib = bpy.context.active_object
rib.name = "Ribbon"
rib.scale = (100.0, 2.0, 1.0)
bpy.ops.object.transform_apply(scale=True)
uvl = rib.data.uv_layers[0]
for l in rib.data.loops:
    co = rib.data.vertices[l.vertex_index].co
    uvl.data[l.index].uv = (co.x, co.y)
m2, nt, b = mat("MatRibbon")
tc = nt.nodes.new("ShaderNodeTexCoord")
nz = nt.nodes.new("ShaderNodeTexNoise")
nz.inputs["Scale"].default_value = 4.0
nt.links.new(tc.outputs["UV"], nz.inputs["Vector"])
nt.links.new(nz.outputs["Color"], b.inputs["Base Color"])
rib.data.materials.append(m2)

# 3. mixed slots: a "trunk" (mesh-mode: vertex colour) and a "leaf" cut-out (UV mode) on one mesh
leaf_img = image("Leaf", 512, 512, disc)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -10, 0.5))
tree = bpy.context.active_object
tree.name = "MixedTree"
tree.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
m3, nt, b = mat("MatTrunk")
vc = nt.nodes.new("ShaderNodeVertexColor")
nt.links.new(vc.outputs["Color"], b.inputs["Base Color"])
m4, nt, b = mat("MatLeaf")
t4 = nt.nodes.new("ShaderNodeTexImage")
t4.image = leaf_img
nt.links.new(t4.outputs["Color"], b.inputs["Base Color"])
nt.links.new(t4.outputs["Alpha"], b.inputs["Alpha"])
tr = nt.nodes.new("ShaderNodeBsdfTranslucent")       # Poly Haven's leaf: Add(Principled, Translucent): not Principled-only
add = nt.nodes.new("ShaderNodeAddShader")
nt.links.new(b.outputs[0], add.inputs[0])
nt.links.new(tr.outputs[0], add.inputs[1])
nt.links.new(add.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
tree.data.materials.append(m3)
tree.data.materials.append(m4)
for p in tree.data.polygons:
    p.material_index = 1 if p.index >= 3 else 0

# 4. view-dependent: a Camera-space noise mixing the colour (Poly Haven's jacaranda leaves)
o5 = plane("ViewPlane", 1.0, (6, 0, 0))
m5, nt, b = mat("MatView")
tc = nt.nodes.new("ShaderNodeTexCoord")
nz = nt.nodes.new("ShaderNodeTexNoise")
rp = nt.nodes.new("ShaderNodeValToRGB")
mx = nt.nodes.new("ShaderNodeMix")
mx.data_type = "RGBA"
mx.inputs["A"].default_value = (1.0, 0.0, 0.0, 1.0)
mx.inputs["B"].default_value = (0.0, 0.0, 1.0, 1.0)
nt.links.new(tc.outputs["Camera"], nz.inputs["Vector"])
nt.links.new(nz.outputs["Fac"], rp.inputs["Fac"])
nt.links.new(rp.outputs["Color"], mx.inputs["Factor"])
nt.links.new(mx.outputs["Result"], b.inputs["Base Color"])
o5.data.materials.append(m5)

# 5. an Attribute node reading the UV map by name (Poly Haven's pine sapling)
o6 = plane("AttrPlane", 1.0, (9, 0, 0))
o6.data.uv_layers[0].name = "UVMap"
m6, nt, b = mat("MatAttrUv")
at = nt.nodes.new("ShaderNodeAttribute")
at.attribute_type = "GEOMETRY"
at.attribute_name = "UVMap"
t6 = nt.nodes.new("ShaderNodeTexImage")
t6.image = img2
nt.links.new(at.outputs["Vector"], t6.inputs["Vector"])
nt.links.new(t6.outputs["Color"], b.inputs["Base Color"])
o6.data.materials.append(m6)

cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)

cls = {m.name: material_bake.classify(m) for m in (m1, m2, m3, m4, m5, m6)}
check(cls["MatView"]["view_dep"] == ["Camera"] and not cls["MatView"]["mesh_dep"], "Camera coordinates: view-dependent, not mesh: %s" % cls["MatView"])
check(cls["MatAttrUv"]["geom_attrs"] == ["UVMap"], "attribute UVMap recorded: %s" % cls["MatAttrUv"])
check(cls["MatLeaf"].get("cutout"), "the leaf is a cut-out")

out = os.path.join(tmp, "out")
rep = exporter.export(out, sc, bake={"variants": 1})
check(rep["ok"], "export ok: %s" % rep.get("errors"))
mb = rep.get("material_bake") or {}
M = mb.get("materials") or {}
A = {a["mesh"]: a for a in mb.get("atlases") or []}


def pixels(rel):
    im = bpy.data.images.load(os.path.join(out, rel))
    px = np.empty(im.size[0] * im.size[1] * 4, np.float32)
    im.pixels.foreach_get(px)
    return px.reshape(im.size[1], im.size[0], 4)


# 1
a1 = A.get(o1.data.name) or {}
check(M.get("MatPinUv", {}).get("mode") == "mesh" and (a1.get("textures") or {}).get("base_color"), "pin: an atlas: %s" % a1)
if (a1.get("textures") or {}).get("base_color"):
    px = pixels(a1["textures"]["base_color"])
    cov = px[..., 0] + px[..., 2] > 0.1
    red = float((px[..., 0] > px[..., 2])[cov].mean())
    check(red > 0.97, "pin: the atlas holds the red half its UVs read (red share %.3f)" % red)
# 2
a2 = A.get(rib.data.name) or {}
check(str(a2.get("uv_method", "")).startswith("lightmap_pack") and (a2.get("uv_cover") or 0) > 0.5,
      "ribbon: laid out again, cover > 0.5: %s %s" % (a2.get("uv_method"), a2.get("uv_cover")))
if (a2.get("textures") or {}).get("base_color"):
    px = pixels(a2["textures"]["base_color"])
    g = lambda a: float(np.abs(np.diff(a[..., :3], axis=1)).mean())
    gl, gr = g(px[:, : px.shape[1] // 2]), g(px[:, px.shape[1] // 2:])
    check(gr > 0.5 * gl > 0, "ribbon: the noise fills both halves of the atlas (mean |d/dx| %.4f / %.4f; a strip's margin "
          "fill is constant along x)" % (gl, gr))
# 3
a3 = A.get(tree.data.name) or {}
check(a3.get("slots_in_atlas") == ["MatTrunk"], "mixed: only the trunk in the atlas: %s" % a3.get("slots_in_atlas"))
check(M.get("MatLeaf", {}).get("mode") == "uv" and M.get("MatLeaf", {}).get("resolution") == 512,
      "mixed: the leaf in UV mode at its image's 512: %s" % M.get("MatLeaf"))
# 4
mv = M.get("MatView") or {}
check(mv.get("mode") == "uv" and any("mean" in n for n in (mv.get("notes") or [])), "view-dependent: UV mode, frozen: %s" % mv)
# 5
check(M.get("MatAttrUv", {}).get("mode") == "uv", "attribute UVMap: UV mode: %s" % M.get("MatAttrUv"))

if fails:
    print("WEBSHIP_BAKE_VEG_TEST FAIL (%d) %s" % (len(fails), fails), flush=True)
    sys.exit(1)
print("WEBSHIP_BAKE_VEG_TEST PASS out=%s" % out, flush=True)
