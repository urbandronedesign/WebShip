"""Blender-headless test of the material bake (material_bake.py through exporter.export).

    blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake.py

Builds a scene in code (a Mix-shader material: two colours by a noise mask, on generated
coordinates and on UV; an emissive material; a diffuse + gloss coat; a Principled one with
an image; pure-glossy black plastic and chrome; Object Info Random materials on instanced
collections and on direct objects, in UV and atlas mode; an atlas that comes out uniform),
saves it to a temp .blend, exports twice (the second run from the cache) and checks
classification, textures (each one once), sidecar kinds, the USD preview surfaces, the
metallic rule, per-object variants against Cycles' own Random, and that the file and the
scene are untouched; a third export bounds the variants.  Prints WEBSHIP_BAKE_TEST
PASS|FAIL, exits 0 / 1.
"""
import json
import shutil
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import exporter, material_bake, sidecar  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


tmp = tempfile.mkdtemp(prefix="webship_bake_test_")
scene = bpy.context.scene
scene.name = "BakeScene"
for o in list(scene.objects):
    bpy.data.objects.remove(o)


def fresh_material(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    return m, nt, nt.nodes["Material Output"]


def mix_by_noise(name, uv_coords):
    m, nt, out = fresh_material(name)
    a = nt.nodes.new("ShaderNodeBsdfDiffuse")
    a.inputs["Color"].default_value = (0.8, 0.05, 0.05, 1)
    b = nt.nodes.new("ShaderNodeBsdfDiffuse")
    b.inputs["Color"].default_value = (0.05, 0.05, 0.8, 1)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 4.0
    if uv_coords:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nt.links.new(tc.outputs["UV"], noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")          # a hard mask, like a dirt map
    ramp.color_ramp.elements[0].position = 0.45
    ramp.color_ramp.elements[1].position = 0.55
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(ramp.outputs["Color"], mix.inputs[0])
    nt.links.new(a.outputs[0], mix.inputs[1])
    nt.links.new(b.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return m


mat_gen = mix_by_noise("MatNoiseGenerated", uv_coords=False)   # mesh-dependent: atlas
mat_uv = mix_by_noise("MatNoiseUV", uv_coords=True)            # UV-only: one set in UV space

mat_emit, nt, out = fresh_material("MatEmit")
em = nt.nodes.new("ShaderNodeEmission")
em.inputs["Color"].default_value = (1.0, 0.5, 0.1, 1)
em.inputs["Strength"].default_value = 5.0
nt.links.new(em.outputs[0], out.inputs["Surface"])

mat_coat, nt, out = fresh_material("MatCoat")
d = nt.nodes.new("ShaderNodeBsdfDiffuse")
d.inputs["Color"].default_value = (0.1, 0.6, 0.1, 1)
g = nt.nodes.new("ShaderNodeBsdfGlossy")
g.inputs["Roughness"].default_value = 0.3
mx = nt.nodes.new("ShaderNodeMixShader")
mx.inputs[0].default_value = 0.15
nt.links.new(d.outputs[0], mx.inputs[1])
nt.links.new(g.outputs[0], mx.inputs[2])
nt.links.new(mx.outputs[0], out.inputs["Surface"])

# the Pavilion's black_glossy: Mix 0.5 of a black Diffuse and a 0.8 Glossy (40 % reflectance at every angle)
mat_scoat, nt, out = fresh_material("MatStrongCoat")
d = nt.nodes.new("ShaderNodeBsdfDiffuse")
d.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1)
g = nt.nodes.new("ShaderNodeBsdfGlossy")
g.inputs["Color"].default_value = (0.8, 0.8, 0.8, 1)
g.inputs["Roughness"].default_value = 0.447
mx = nt.nodes.new("ShaderNodeMixShader")
mx.inputs[0].default_value = 0.5
nt.links.new(d.outputs[0], mx.inputs[1])
nt.links.new(g.outputs[0], mx.inputs[2])
nt.links.new(mx.outputs[0], out.inputs["Surface"])


def glossy(name, rgb, rough):
    m, nt, out = fresh_material(name)
    g = nt.nodes.new("ShaderNodeBsdfGlossy")
    g.inputs["Color"].default_value = tuple(rgb) + (1,)
    g.inputs["Roughness"].default_value = rough
    nt.links.new(g.outputs[0], out.inputs["Surface"])
    return m


mat_black = glossy("MatBlackGlossy", (0.023, 0.023, 0.023), 0.05)   # schoolDesk_blackPlastic
mat_chrome = glossy("MatChrome", (0.8, 0.8, 0.8), 0.2)               # sc.blade, chrome legs

RED, BLUE = (0.8, 0.05, 0.05), (0.05, 0.05, 0.8)


def random_switch(name, generated_noise):
    """Base colour = red where Object Info Random > 0.5, else blue; with `generated_noise`
    a noise on generated coordinates darkens half of it (mesh-dependent: an atlas)."""
    m, nt, out = fresh_material(name)
    d = nt.nodes.new("ShaderNodeBsdfDiffuse")
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    gt = nt.nodes.new("ShaderNodeMath")
    gt.operation = "GREATER_THAN"
    gt.inputs[1].default_value = 0.5
    nt.links.new(oi.outputs["Random"], gt.inputs[0])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    ins = {x.identifier: x for x in mix.inputs}
    nt.links.new(gt.outputs[0], ins["Factor_Float"])
    ins["A_Color"].default_value = BLUE + (1,)
    ins["B_Color"].default_value = RED + (1,)
    col = {x.identifier: x for x in mix.outputs}["Result_Color"]
    if generated_noise:
        noise = nt.nodes.new("ShaderNodeTexNoise")
        dark = nt.nodes.new("ShaderNodeMix")
        dark.data_type = "RGBA"
        dark.blend_type = "MULTIPLY"
        di = {x.identifier: x for x in dark.inputs}
        nt.links.new(noise.outputs["Fac"], di["Factor_Float"])
        nt.links.new(col, di["A_Color"])
        di["B_Color"].default_value = (0.3, 0.3, 0.3, 1)
        col = {x.identifier: x for x in dark.outputs}["Result_Color"]
    nt.links.new(col, d.inputs["Color"])
    nt.links.new(d.outputs[0], out.inputs["Surface"])
    return m


mat_rand = random_switch("MatRandom", False)        # UV-only: one constant set per variant
mat_rand_gen = random_switch("MatRandomGen", True)  # mesh-dependent: one atlas per variant

# mesh-dependent (generated coordinates) but uniform in the end: the atlas is not used
mat_flat, nt, out = fresh_material("MatUniformGenerated")
d = nt.nodes.new("ShaderNodeBsdfDiffuse")
tc = nt.nodes.new("ShaderNodeTexCoord")
sx = nt.nodes.new("ShaderNodeSeparateXYZ")
mul = nt.nodes.new("ShaderNodeMath")
mul.operation = "MULTIPLY"
mul.inputs[1].default_value = 0.0
mx = nt.nodes.new("ShaderNodeMix")
mx.data_type = "RGBA"
mi = {x.identifier: x for x in mx.inputs}
nt.links.new(tc.outputs["Generated"], sx.inputs[0])
nt.links.new(sx.outputs[0], mul.inputs[0])
nt.links.new(mul.outputs[0], mi["Factor_Float"])
mi["A_Color"].default_value = (0.2, 0.7, 0.3, 1)
mi["B_Color"].default_value = (1, 0, 1, 1)
nt.links.new({x.identifier: x for x in mx.outputs}["Result_Color"], d.inputs["Color"])
tr = nt.nodes.new("ShaderNodeBsdfTransparent")      # half see-through, like the Classroom's portals
ms = nt.nodes.new("ShaderNodeMixShader")
ms.inputs[0].default_value = 0.5
nt.links.new(d.outputs[0], ms.inputs[1])
nt.links.new(tr.outputs[0], ms.inputs[2])
nt.links.new(ms.outputs[0], out.inputs["Surface"])

# a glossy whose colour is a texture: dark (plastic) and bright (metal) checks -> a metallic map
mat_gtex, nt, out = fresh_material("MatGlossyChecker")
g = nt.nodes.new("ShaderNodeBsdfGlossy")
ck = nt.nodes.new("ShaderNodeTexChecker")
ck.inputs["Color1"].default_value = (0.02, 0.02, 0.02, 1)
ck.inputs["Color2"].default_value = (0.9, 0.9, 0.9, 1)
ck.inputs["Scale"].default_value = 4.0
tc = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(tc.outputs["UV"], ck.inputs["Vector"])
nt.links.new(ck.outputs["Color"], g.inputs["Color"])
nt.links.new(g.outputs[0], out.inputs["Surface"])

mat_glass, nt, out = fresh_material("MatGlass")
gl = nt.nodes.new("ShaderNodeBsdfGlass")
nt.links.new(gl.outputs[0], out.inputs["Surface"])

# a cut-out: a checker decides where the surface is there (opacity comes out as a MAP in UV mode)
mat_cut, nt, out = fresh_material("MatCutout")
d = nt.nodes.new("ShaderNodeBsdfDiffuse")
tr = nt.nodes.new("ShaderNodeBsdfTransparent")
ms = nt.nodes.new("ShaderNodeMixShader")
ck = nt.nodes.new("ShaderNodeTexChecker")
ck.inputs["Scale"].default_value = 4.0
tc = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(tc.outputs["UV"], ck.inputs["Vector"])
nt.links.new(ck.outputs["Fac"], ms.inputs[0])
nt.links.new(tr.outputs[0], ms.inputs[1])
nt.links.new(d.outputs[0], ms.inputs[2])
nt.links.new(ms.outputs[0], out.inputs["Surface"])

# a plant the Poly Haven way (their shrub group): Add Shader(Principled with a cut-out Alpha, Mix(nothing, Translucent))
mat_plant, nt, out = fresh_material("MatPlantAdd")
pp = nt.nodes.new("ShaderNodeBsdfPrincipled")
tl = nt.nodes.new("ShaderNodeBsdfTranslucent")
mx = nt.nodes.new("ShaderNodeMixShader")
ad = nt.nodes.new("ShaderNodeAddShader")
ck2 = nt.nodes.new("ShaderNodeTexChecker")
ck2.inputs["Scale"].default_value = 4.0
tc2 = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(tc2.outputs["UV"], ck2.inputs["Vector"])
nt.links.new(ck2.outputs["Fac"], pp.inputs["Alpha"])
nt.links.new(ck2.outputs["Fac"], mx.inputs[0])
nt.links.new(tl.outputs[0], mx.inputs[2])
nt.links.new(pp.outputs[0], ad.inputs[0])
nt.links.new(mx.outputs[0], ad.inputs[1])
nt.links.new(ad.outputs[0], out.inputs["Surface"])

# the Barcelona Pavilion's glass: Mix(Layer Weight Facing, Add(Transparent, Glossy), Glossy) = reflections over a
# see-through pane ("fake glass"): glass, not an opaque glossy panel
mat_fglass, nt, out = fresh_material("MatFakeGlass")
tr2 = nt.nodes.new("ShaderNodeBsdfTransparent")
g1 = nt.nodes.new("ShaderNodeBsdfGlossy")
g2 = nt.nodes.new("ShaderNodeBsdfGlossy")
for _g in (g1, g2):
    _g.inputs["Color"].default_value = (0.011, 0.011, 0.011, 1.0)    # a dielectric's F0, as the pavilion's
ad2 = nt.nodes.new("ShaderNodeAddShader")
mx2 = nt.nodes.new("ShaderNodeMixShader")
lw = nt.nodes.new("ShaderNodeLayerWeight")
nt.links.new(tr2.outputs[0], ad2.inputs[0])
nt.links.new(g1.outputs[0], ad2.inputs[1])
nt.links.new(lw.outputs["Facing"], mx2.inputs[0])
nt.links.new(ad2.outputs[0], mx2.inputs[1])
nt.links.new(g2.outputs[0], mx2.inputs[2])
nt.links.new(mx2.outputs[0], out.inputs["Surface"])

img = bpy.data.images.new("checker_src", 64, 64)
img.generated_type = "COLOR_GRID"
img.filepath_raw = os.path.join(tmp, "checker_src.png")
img.file_format = "PNG"
img.save()
mat_p = bpy.data.materials.new("MatPrincipled")
mat_p.use_nodes = True
tn = mat_p.node_tree.nodes.new("ShaderNodeTexImage")
tn.image = img
mat_p.node_tree.links.new(tn.outputs["Color"], mat_p.node_tree.nodes["Principled BSDF"].inputs["Base Color"])


def add(prim, name, mat, loc, coll=None):
    if prim == "cube":
        bpy.ops.mesh.primitive_cube_add(location=loc)
    elif prim == "plane":
        bpy.ops.mesh.primitive_plane_add(size=2.0, location=loc)
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(location=loc)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(mat)
    if coll is not None:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    return o


add("plane", "UvPlane", mat_uv, (0, 0, 0))
add("sphere", "EmitSphere", mat_emit, (3, 0, 1))
add("sphere", "CoatSphere", mat_coat, (6, 0, 1))
add("sphere", "StrongCoatSphere", mat_scoat, (6, 4, 1))
add("cube", "PrincipledCube", mat_p, (9, 0, 1))
add("plane", "GlassPane", mat_glass, (12, 0, 1))
add("sphere", "BlackGlossyBall", mat_black, (15, 0, 1))
add("sphere", "ChromeBall", mat_chrome, (18, 0, 1))
flat = add("plane", "UniformPlane", mat_flat, (21, 0, 1))
add("plane", "GlossyCheckerPlane", mat_gtex, (24, 0, 1))
add("plane", "CutoutPlane", mat_cut, (30, 0, 1))
add("plane", "PlantAddPlane", mat_plant, (34, 0, 1))
add("plane", "FakeGlassPlane", mat_fglass, (38, 0, 1))
mat_uv2 = mat_uv.copy()                              # the same look under another name: one file
mat_uv2.name = "MatNoiseUV2"
add("plane", "UvPlane2", mat_uv2, (27, 0, 1))
uv_flat0 = [tuple(round(c, 5) for c in d.uv) for d in flat.data.uv_layers[0].data]
for i in range(3):                                   # direct objects with a Random material
    add("plane", "RandPlane%d" % i, mat_rand, (3 * i, 6, 0))

# a collection holding the generated-noise cube, instanced twice (one atlas for both)
props = bpy.data.collections.new("Props")
bpy.context.scene.collection.children.link(props)
add("cube", "NoiseCube", mat_gen, (0, 0, 0), props)
bpy.context.view_layer.layer_collection.children["Props"].exclude = True
for i in range(2):
    e = bpy.data.objects.new("PropsInst%d" % i, None)
    e.instance_type = "COLLECTION"
    e.instance_collection = props
    e.location = (-4 - 3 * i, 0, 1)
    scene.collection.objects.link(e)
# the atlas mesh carries colour attributes it does not need once baked (two, like the
# Classroom's vents: on 4.2 removing them through held references took the atlas UV map too)
nc = props.objects["NoiseCube"].data
nc.color_attributes.new("Col", "BYTE_COLOR", "CORNER")
nc.color_attributes.new("base", "BYTE_COLOR", "CORNER")

# per-instance Random: a UV-mode material (6 instances) and an atlas one (3 instances)
for cname, oname, mat, n, y in (("Papers", "Paper", mat_rand, 6, 10), ("RandProps", "RandCube", mat_rand_gen, 3, 14)):
    c = bpy.data.collections.new(cname)
    bpy.context.scene.collection.children.link(c)
    add("cube" if oname == "RandCube" else "plane", oname, mat, (0, 0, 0), c)
    bpy.context.view_layer.layer_collection.children[cname].exclude = True
    for i in range(n):
        e = bpy.data.objects.new("%sInst%d" % (oname, i), None)
        e.instance_type = "COLLECTION"
        e.instance_collection = c
        e.location = (3 * i, y, 0)
        scene.collection.objects.link(e)

cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
scene.collection.objects.link(cam)
scene.camera = cam

bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
expect_rand = {}                                     # top prim name -> Cycles Object Info Random
for inst in dg.object_instances:
    if inst.is_instance and inst.parent is not None and inst.object.original.name in ("Paper", "RandCube"):
        expect_rand[inst.parent.original.name] = material_bake.cycles_random(random_id=inst.random_id)
for i in range(3):
    expect_rand["RandPlane%d" % i] = material_bake.cycles_random("RandPlane%d" % i)
print("RANDOM", {k: round(v, 3) for k, v in expect_rand.items()})

blend = os.path.join(tmp, "bake_test.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)
mtime0 = os.path.getmtime(blend)
size0 = os.path.getsize(blend)
state0 = {
    "materials": sorted(m.name for m in bpy.data.materials),
    "meshes": sorted(m.name for m in bpy.data.meshes),
    "objects": sorted(o.name for o in bpy.data.objects),
    "collections": sorted(c.name for c in bpy.data.collections),
    "images": sorted(i.name for i in bpy.data.images),
    "scenes": sorted(s.name for s in bpy.data.scenes),
    "slots": {o.name: [(s.link, s.material.name if s.material else None) for s in o.material_slots]
              for o in bpy.data.objects},
    "uvs": {m.name: [l.name for l in m.uv_layers] for m in bpy.data.meshes},
    "inst": {o.name: o.instance_collection.name for o in bpy.data.objects if o.instance_collection},
    "trees": {m.name: json.dumps(material_bake._material_sig(m), sort_keys=True, default=str)
              for m in bpy.data.materials},
}

# --- classification (pure, before any export)
cls = {m.name: material_bake.classify(m) for m in (mat_gen, mat_uv, mat_emit, mat_coat, mat_p)}
check(cls["MatPrincipled"]["kind"] == "principled", "Principled + image is kept: %s" % cls["MatPrincipled"])
check(cls["MatNoiseGenerated"]["kind"] == "bake" and cls["MatNoiseGenerated"]["mesh_dep"],
      "noise on generated coordinates is mesh-dependent: %s" % cls["MatNoiseGenerated"])
check(cls["MatNoiseUV"]["kind"] == "bake" and not cls["MatNoiseUV"]["mesh_dep"],
      "noise on UV is UV-only: %s" % cls["MatNoiseUV"])
check(cls["MatEmit"]["kind"] == "bake" and cls["MatCoat"]["kind"] == "bake", "emission / coat are baked")
cr = material_bake.classify(mat_rand)
check(cr["vary"] == ["random"] and not cr["mesh_dep"], "Object Info Random: a variation input, UV-only: %s" % cr)
crg = material_bake.classify(mat_rand_gen)
check(crg["vary"] == ["random"] and crg["mesh_dep"], "Random + generated noise: varies, mesh-dependent: %s" % crg)

# --- the metallic rule, pure: glossy colour luminance -> metallic (dielectrics F0 0.02-0.08, metals above)
mfc = material_bake.metallic_from_color
for rgb, want in (((0.003,) * 3, 0.0), ((0.023,) * 3, 0.0),   # the Classroom's black plastics
                  ((0.04,) * 3, 0.0), ((0.08,) * 3, 0.0),     # glass / plastic F0, the densest dielectric
                  ((0.1,) * 3, 0.5), ((0.12,) * 3, 1.0),
                  ((0.24,) * 3, 1.0),                         # the Classroom's dirty steels (mean)
                  ((0.5,) * 3, 1.0), ((0.8,) * 3, 1.0),       # chrome, sc.blade
                  ((0.95, 0.64, 0.54), 1.0),                  # copper F0
                  ((0.3, 0.02, 0.02), 0.0)):                  # luminance 0.08: a glossy red plastic
    check(abs(mfc(rgb) - want) < 1e-6, "metallic_from_color(%s) = %s, want %s" % (rgb, mfc(rgb), want))
check(0.0 < mfc((0.09,) * 3) < 0.5 < mfc((0.11,) * 3) < 1.0, "a soft step between 0.08 and 0.12")

# --- the variant grouping, pure
lab, med = material_bake.cluster([[0.1], [0.12], [0.5], [0.52], [0.9], [0.91], [0.3]], 3)
check(len(set(lab)) == 3 and lab[0] == lab[1] and lab[2] == lab[3] and lab[4] == lab[5],
      "cluster: near values grouped, at most k groups: %s" % lab)
check(all(lab[m] == g for g, m in enumerate(med)), "cluster: each medoid is in its own group")
lab, med = material_bake.cluster([[1.0], [2.0], [1.0]], 4)
check(lab == [0, 1, 0] and len(med) == 2, "cluster: identical values share a group, no more groups than values")

VARIANTS = 8               # >= every pool here: each use gets its exact own values
BAKE_OPTS = {"device": os.environ.get("WEBSHIP_BAKE_DEVICE", "AUTO"), "variants": VARIANTS}
out = os.path.join(tmp, "out")
rep = exporter.export(out, scene, bake=dict(BAKE_OPTS))
mb = rep.get("material_bake") or {}
print(json.dumps({k: rep[k] for k in ("ok", "errors", "warnings")}, indent=1))
print(json.dumps({k: mb.get(k) for k in ("counts", "seconds", "device", "bakes", "cache_hits", "warnings")}, indent=1))
check(rep["ok"], "export ok: %s" % rep["errors"])

sd = json.load(open(os.path.join(out, sidecar.SIDECAR_NAME), encoding="utf-8"))
check(sidecar.validate_sidecar(sd) == [], "sidecar validates: %s" % sidecar.validate_sidecar(sd))
M = sd["materials"]


def pixels(rel):
    p = os.path.join(out, *rel.split("/"))
    check(os.path.exists(p), "texture exists: " + rel)
    if not os.path.exists(p):
        return None
    im = bpy.data.images.load(p, check_existing=False)
    im.colorspace_settings.name = "Non-Color"
    import numpy as np
    w, h = im.size
    a = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(a)
    bpy.data.images.remove(im)
    return a.reshape(-1, 4)


kinds = {k: v["kind"] for k, v in M.items()}
print("KINDS", kinds)
check(kinds.get("MatPrincipled") == "principled", "sidecar: MatPrincipled principled")
for n in ("MatNoiseGenerated", "MatNoiseUV", "MatEmit", "MatCoat"):
    check(kinds.get(n) == "baked", "sidecar: %s baked" % n)
check(M.get("MatNoiseUV", {}).get("mode") == "uv", "MatNoiseUV baked in UV space")
check(M.get("MatNoiseGenerated", {}).get("mode") == "mesh", "MatNoiseGenerated baked per mesh")
atl_all = sd.get("material_atlases") or []
atl = [a for a in atl_all if "MatNoiseGenerated" in (a.get("materials") or [])]
check(len(atl) == 1 and atl[0].get("objects") == 1 and not atl[0].get("error"),
      "one atlas for the instanced cube (shared by both instances): %s" % atl)
check(not any(a.get("error") for a in atl_all), "no atlas failed: %s" % [a for a in atl_all if a.get("error")])

# metallic: pure-glossy black plastic is a dielectric, chrome a metal
bk = (M.get("MatBlackGlossy") or {}).get("constants") or {}
ch = (M.get("MatChrome") or {}).get("constants") or {}
print("METALLIC black", bk, "chrome", ch)
check(float(bk.get("metallic", -1)) == 0.0 and abs(bk.get("base_color", [0])[0] - 0.023) < 0.002
      and abs(float(bk.get("roughness", -1)) - 0.05) < 0.01,
      "black glossy: metallic 0, base = its colour, roughness from the glossy: %s" % bk)
check(float(ch.get("metallic", -1)) == 1.0 and abs(ch.get("base_color", [0])[0] - 0.8) < 0.01,
      "chrome glossy: metallic 1, base = its colour: %s" % ch)

# a textured glossy colour: metallic is a map, 0 on the dark checks and 1 on the bright ones
gm = M.get("MatGlossyChecker") or {}
mt = (gm.get("textures") or {}).get("metallic")
mpx = pixels(mt) if mt else None
check(mpx is not None, "textured glossy: a metallic texture: %s" % gm)
if mpx is not None:
    lo_share, hi_share = float((mpx[:, 0] < 0.02).mean()), float((mpx[:, 0] > 0.98).mean())
    print("METALLIC MAP 0: %.2f 1: %.2f" % (lo_share, hi_share))
    check(lo_share > 0.3 and hi_share > 0.3, "textured glossy: both dielectric and metal texels")

# a mesh-dependent material that bakes uniform: constant, the mesh keeps its UVs
ua = [a for a in atl_all if "MatUniformGenerated" in (a.get("materials") or [])]
check(len(ua) == 1 and ua[0].get("constant") and set(ua[0].get("textures") or {}) == {"opacity"},
      "uniform atlas (constant colour, opacity 0.5 as the 8x8 tile) is flagged constant: %s" % ua)
uc = (ua[0].get("constants") or {}).get("base_color") if ua else None
check(uc is not None and abs(uc[1] - 0.7) < 0.02, "uniform atlas: its constant colour: %s" % uc)

# variants: the UV-mode Random material has one set per distinct Random (exact here), the atlas one too
mr = M.get("MatRandom") or {}
check(mr.get("vary") == ["random"] and len(mr.get("variants") or []) == 9,
      "MatRandom: 9 uses (6 instances + 3 objects) -> 9 variants with variants=%d: %s"
      % (VARIANTS, len(mr.get("variants") or [])))
rg = [a for a in atl_all if "MatRandomGen" in (a.get("materials") or [])]
check(len(rg) == 3 and all(a.get("textures") for a in rg), "MatRandomGen: one atlas per instance variant: %d" % len(rg))


# the two-colour mix must come out as two colours, not one muddy average
for label, tex in (("uv", (M.get("MatNoiseUV") or {}).get("textures") or {}),
                   ("atlas", (atl[0].get("textures") if atl else {}) or {})):
    check("base_color" in tex, "%s: a base colour texture: %s" % (label, tex))
    px = pixels(tex["base_color"]) if "base_color" in tex else None
    if px is not None:
        red = ((px[:, 0] > 0.6) & (px[:, 2] < 0.4)).mean()
        blue = ((px[:, 2] > 0.6) & (px[:, 0] < 0.4)).mean()
        print("MIX", label, "red %.2f blue %.2f" % (red, blue))
        check(red > 0.1 and blue > 0.1, "%s: both colours of the mask are there (red %.2f, blue %.2f)"
              % (label, red, blue))

coat = M.get("MatCoat", {})
cb = (coat.get("constants") or {}).get("base_color")
check(cb is not None and abs(cb[1] - 0.6) < 0.02 and cb[0] < 0.15,
      "coat: base colour is the diffuse colour, not darkened by the gloss: %s" % cb)
check(abs(float((coat.get("constants") or {}).get("roughness", -1)) - 0.3) < 0.02, "coat: roughness from the gloss")
check(float((coat.get("constants") or {}).get("metallic", -1)) == 0.0, "coat: metallic 0")
sco = (M.get("MatStrongCoat", {}).get("constants") or {})
check(sco.get("base_color") is not None and abs(sco["base_color"][0] - 0.4) < 0.02 and abs(float(sco.get("metallic", -1)) - 1.0) < 0.01
      and abs(float(sco.get("roughness", -1)) - 0.447) < 0.02,
      "a 40 %% gloss mix over black: base 0.4, metallic 1, the gloss roughness (Pavilion fascia): %s" % sco)
check(material_bake.strong_coat(0.15, (0.1, 0.6, 0.1), (0.8, 0.8, 0.8)) is None, "a 12 % gloss mix stays a coat")
b_, m_ = material_bake.strong_coat(0.5, (0.2, 0.2, 0.2), (0.8, 0.8, 0.8))
check(abs(b_[0] - 0.5) < 1e-6 and abs(m_ - 0.8) < 1e-6, "strong coat keeps albedo and reflectance: %s %s" % (b_, m_))
emit = M.get("MatEmit", {})
ec = (emit.get("constants") or {}).get("emission")
check(ec is not None and abs(ec[0] - 5.0) < 0.05 and abs(ec[1] - 2.5) < 0.05,
      "emission colour x strength kept: %s" % ec)

glass = M.get("MatGlass", {})
check(glass.get("glass") and "opacity" in (glass.get("textures") or {}),
      "glass: flagged, see-through opacity as a texture (the exporter drops a constant): %s" % glass)

# opacity (sidecar.opacity_entry): a constant for a uniform bake, a map's min / mean for a cut-out, in UV and mesh mode
op_glass = glass.get("opacity") or {}
check(0.0 < op_glass.get("constant", 1.0) < 0.99, "glass: opacity constant below 0.99: %s" % op_glass)
cut = (M.get("MatCutout") or {}).get("opacity") or {}
check("texture" in cut and cut.get("min", 1.0) < 0.05 and 0.3 < cut.get("mean", 0.0) < 0.7
      and (cut.get("texture") or "").startswith("textures/"), "cut-out: an opacity map with min ~0 and mean ~0.5: %s" % cut)
pa = (M.get("MatPlantAdd") or {}).get("opacity") or {}
check("texture" in pa and pa.get("min", 1.0) < 0.05 and 0.3 < pa.get("mean", 0.0) < 0.7,
      "Add Shader plant: its cut-outs stay cut (min ~0, not 0.5: transparencies add): %s" % pa)
fg = M.get("MatFakeGlass") or {}
fgo = fg.get("opacity") or {}
fgc = (fg.get("constants") or {}).get("base_color")
check(fgc is None or min(fgc) > 0.9, "the fake glass is clear (white tint), not its glossy reflectance: %s" % fg.get("constants"))
check(fg.get("glass") and (fgo.get("constant", fgo.get("mean", 1.0)) or 0) < 0.5,
      "Add(Transparent, Glossy) under a Facing mix is glass, see-through: %s" % {k: fg.get(k) for k in ("glass", "opacity")})
mo = (M.get("MatUniformGenerated") or {}).get("opacity") or {}
check(M.get("MatUniformGenerated", {}).get("mode") == "mesh" and abs(mo.get("constant", -1) - 0.5) < 0.02,
      "mesh-mode material: opacity from its atlas (uniform 0.5): %s" % M.get("MatUniformGenerated"))
check(M["MatNoiseUV"].get("opacity") == {"constant": 1.0}, "an opaque bake says so: %s" % M["MatNoiseUV"].get("opacity"))
check(all("opacity" in m for m in M.values() if m["kind"] in ("baked", "fallback")), "every baked / fallback row has an opacity")

# USD: every material's preview surface has a texture or a constant; baked textures exist
from pxr import Usd, UsdShade  # noqa: E402
st = Usd.Stage.Open(os.path.join(out, "BakeScene.usdc"))
n_surf = 0
usd_tex = []
for p in st.Traverse():
    if p.GetTypeName() != "Shader":
        continue
    sh = UsdShade.Shader(p)
    if sh.GetIdAttr().Get() == "UsdPreviewSurface":
        n_surf += 1
        dc = sh.GetInput("diffuseColor")
        check(dc is not None and (dc.HasConnectedSource() or dc.Get() is not None),
              "preview surface has a diffuseColor: %s" % p.GetPath())
        if "MatGlass" in str(p.GetPath()):
            check(sh.GetInput("opacity").HasConnectedSource(), "glass opacity reaches the USD")
    elif sh.GetIdAttr().Get() == "UsdUVTexture":
        f = sh.GetInput("file").Get()
        path = f.resolvedPath or os.path.join(out, f.path)
        check(os.path.exists(path), "texture of %s exists: %s" % (p.GetPath(), f.path))
        usd_tex.append(os.path.normcase(os.path.abspath(path)))
check(n_surf >= 6, "a preview surface per material (%d)" % n_surf)

# every texture once: nothing under textures/baked, each sidecar texture is one file, all of
# them referenced by the USD from textures/, and no PNG left unreferenced
files = {}
for d, _, fs in os.walk(out):
    for fn in fs:
        files.setdefault(fn, []).append(os.path.join(d, fn))
check(not os.path.isdir(os.path.join(out, "textures", "baked")), "no textures/baked folder")
side_tex = set()
for e in M.values():
    for t in [e.get("textures") or {}] + [v.get("textures") or {} for v in e.get("variants") or []]:
        side_tex.update(t.values())
for a in atl_all:
    side_tex.update((a.get("textures") or {}).values())
for rel in side_tex:
    fn = rel.split("/")[-1]
    check(rel.startswith("textures/") and rel.count("/") == 1, "sidecar texture in textures/: %s" % rel)
    check(len(files.get(fn, [])) == 1, "baked texture exists exactly once: %s %s" % (fn, files.get(fn)))
tex_dir = os.path.normcase(os.path.abspath(os.path.join(out, "textures")))
check(all(os.path.dirname(t) == tex_dir for t in usd_tex), "every USD texture is in textures/")
pngs = {os.path.normcase(os.path.abspath(os.path.join(out, "textures", f)))
        for f in os.listdir(os.path.join(out, "textures")) if f.endswith(".png")}
check(not (pngs - set(usd_tex)),
      "every PNG in textures/ is referenced by the USD: orphans %s" % sorted(pngs - set(usd_tex))[:5])
check({os.path.basename(t) for t in usd_tex} >= {os.path.normcase(r.split("/")[-1]) for r in side_tex},
      "the USD references every baked texture")
t1 = (M.get("MatNoiseUV") or {}).get("textures") or {}
t2 = (M.get("MatNoiseUV2") or {}).get("textures") or {}
check(t1.get("base_color") and t1.get("base_color") == t2.get("base_color"),
      "two identical bakes share one file: %s / %s" % (t1.get("base_color"), t2.get("base_color")))
import hashlib  # noqa: E402
digests = [hashlib.sha1(open(f, "rb").read()).hexdigest() for f in pngs]
check(len(set(digests)) == len(digests), "no two PNGs with the same bytes (identical bakes stored once)")
print("TEXTURES", len(pngs), "files,", len(set(usd_tex)), "referenced,", len(side_tex), "baked")


def surface_of(stage, top):
    """(material path, diffuseColor value or None) bound to the first mesh under /root/<top>."""
    prim = stage.GetPrimAtPath("/root/" + top)
    if not prim:
        return None, None
    for q in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
        if q.GetTypeName() != "Mesh":
            continue
        mat, _ = UsdShade.MaterialBindingAPI(q).ComputeBoundMaterial()
        if not mat:
            continue
        for sp in Usd.PrimRange(mat.GetPrim()):
            sh2 = UsdShade.Shader(sp)
            if sh2 and sh2.GetIdAttr().Get() == "UsdPreviewSurface":
                dc = sh2.GetInput("diffuseColor")
                return str(mat.GetPath()), (tuple(dc.Get()) if dc and not dc.HasConnectedSource() else None)
        return str(mat.GetPath()), None
    return None, None


def mesh_prim(stage, top):
    prim = stage.GetPrimAtPath("/root/" + top)
    for q in (Usd.PrimRange(prim, Usd.TraverseInstanceProxies()) if prim else []):
        if q.GetTypeName() == "Mesh":
            return q
    return None


# per-instance Random reaches the USD: each use shows the colour Cycles gives it
seen_cols = set()
for top, r in sorted(expect_rand.items()):
    if not (top.startswith("PaperInst") or top.startswith("RandPlane")):
        continue
    mp, col = surface_of(st, top)
    want = RED if r > 0.5 else BLUE
    ok = col is not None and all(abs(col[i] - want[i]) < 0.02 for i in range(3))
    seen_cols.add(want)
    check(ok, "variant of %s (Random %.3f): %s, want %s (%s)" % (top, r, col, want, mp))
print("RANDOM colours seen", sorted(seen_cols))
gen_mats = {}
for top, r in sorted(expect_rand.items()):
    if top.startswith("RandCubeInst"):
        mp, _ = surface_of(st, top)
        gen_mats[top] = mp.split("/")[-1] if mp else None
        rec = [a for a in rg if mp and mp.split("/")[-1] in [x.split("/")[-1] for x in a.get("prims", [])]]
        px = pixels(rec[0]["textures"]["base_color"]) if rec and "base_color" in rec[0].get("textures", {}) else None
        if px is None:
            check(False, "atlas variant of %s found (%s)" % (top, mp))
            continue
        redder = float(px[:, 0].mean()) > float(px[:, 2].mean())
        check(redder == (r > 0.5), "atlas variant of %s (Random %.3f) is %s" % (top, r, "red" if redder else "blue"))
check(len(set(gen_mats.values())) == 3, "three instances, three atlas materials: %s" % gen_mats)

# the atlas mesh drops its colour attribute; the uniform plane keeps its own UVs
q = mesh_prim(st, "PropsInst0")
check(q is not None and not q.GetAttribute("primvars:Col") and not q.GetAttribute("primvars:base"),
      "atlas mesh: no colour-attribute primvars")
check(q is not None and q.GetAttribute("primvars:st") and q.GetAttribute("primvars:st").Get() is not None,
      "atlas mesh: st kept while the colour attributes went")
q = mesh_prim(st, "UniformPlane")
stv = [tuple(round(c, 5) for c in v) for v in q.GetAttribute("primvars:st").Get()] if q else None
check(stv is not None and sorted(stv) == sorted(uv_flat0), "uniform atlas: the original UVs are exported")


def atlas_st(stage):
    """The st of the atlas cube (through the instance: a prototype on 5.x, a copy on 4.2), to compare runs."""
    q = mesh_prim(stage, "PropsInst0")
    pv = q.GetAttribute("primvars:st") if q else None
    if pv and pv.Get() is not None:
        return [tuple(round(c, 5) for c in v) for v in pv.Get()]
    return None


st_first = atlas_st(st)
check(st_first, "the atlas cube has st")
del st, sh, p, q       # release the layer: the next export writes the same file
import gc  # noqa: E402
gc.collect()

# the scene is back, the file untouched
state1 = {
    "materials": sorted(m.name for m in bpy.data.materials),
    "meshes": sorted(m.name for m in bpy.data.meshes),
    "objects": sorted(o.name for o in bpy.data.objects),
    "collections": sorted(c.name for c in bpy.data.collections),
    "images": sorted(i.name for i in bpy.data.images),
    "scenes": sorted(s.name for s in bpy.data.scenes),
    "slots": {o.name: [(s.link, s.material.name if s.material else None) for s in o.material_slots]
              for o in bpy.data.objects},
    "uvs": {m.name: [l.name for l in m.uv_layers] for m in bpy.data.meshes},
    "inst": {o.name: o.instance_collection.name for o in bpy.data.objects if o.instance_collection},
    "trees": {m.name: json.dumps(material_bake._material_sig(m), sort_keys=True, default=str)
              for m in bpy.data.materials},
}
for k in state0:
    check(state0[k] == state1[k], "scene restored: %s differs" % k)
check(os.path.getmtime(blend) == mtime0 and os.path.getsize(blend) == size0, "the .blend was not written")

# stale files an earlier export of a different scene would have left: an image and its bake record
stale_png = os.path.join(out, "textures", "WS_stale_old_basecolor.png")
stale_meta = os.path.join(out, "textures", "WS_stale_old.json")
shutil.copyfile(next(os.path.join(out, "textures", f) for f in os.listdir(os.path.join(out, "textures"))
                     if f.endswith(".png")), stale_png)
with open(stale_meta, "w", encoding="utf-8") as f:
    json.dump({"key": "old", "version": 0, "chans": {"textures": {"base": "textures/WS_stale_old_basecolor.png"}}}, f)

# a second export into the same folder comes from the cache
rep2 = exporter.export(out, scene, bake=dict(BAKE_OPTS))
check(not os.path.exists(stale_png) and not os.path.exists(stale_meta),
      "stale image and bake record removed: %s" % rep2.get("textures_pruned"))
check(set(rep2.get("textures_pruned") or []) == {"WS_stale_old_basecolor.png", "WS_stale_old.json"},
      "only the stale files were pruned: %s" % rep2.get("textures_pruned"))
_refs = material_bake.referenced_assets(os.path.join(out, "BakeScene.usdc"))
check(all(os.path.exists(r) for r in _refs), "every referenced texture still exists after pruning")
mb2 = rep2.get("material_bake") or {}
check(rep2["ok"], "second export ok: %s" % rep2["errors"])
check(mb2.get("bakes") == 0 and mb2.get("cache_hits", 0) >= 20,
      "second export: no bake, all from the cache (bakes %s, hits %s)" % (mb2.get("bakes"), mb2.get("cache_hits")))
sd2 = json.load(open(os.path.join(out, sidecar.SIDECAR_NAME), encoding="utf-8"))
check({k: v["kind"] for k, v in sd2["materials"].items()} == kinds, "same kinds from the cache")
st2 = Usd.Stage.Open(os.path.join(out, "BakeScene.usdc"))
st2.Reload()
check(atlas_st(st2) == st_first, "the cached atlas matches the UV map made again (smart project is repeatable)")
del st2
gc.collect()

# the bake can be turned off
rep3 = exporter.export(os.path.join(tmp, "out_nobake"), scene, bake=False)
sd3 = json.load(open(os.path.join(tmp, "out_nobake", sidecar.SIDECAR_NAME), encoding="utf-8"))
check(rep3["ok"] and sd3["materials"].get("MatCoat", {}).get("kind") == "other", "bake=False leaves kind other")
check(os.path.getmtime(blend) == mtime0, "the .blend was still not written")

# a fresh folder fed from a cache folder (the first export's textures/) bakes nothing
out_c = os.path.join(tmp, "out_cached")
rep4 = exporter.export(out_c, scene, bake=dict(BAKE_OPTS, cache_dir=os.path.join(out, "textures")))
mb4 = rep4.get("material_bake") or {}
check(rep4["ok"] and mb4.get("bakes") == 0 and mb4.get("cache_hits", 0) >= 20,
      "cache_dir: no bake (bakes %s, hits %s)" % (mb4.get("bakes"), mb4.get("cache_hits")))
check(not os.path.isdir(os.path.join(out_c, "textures", "baked")), "cache_dir: still no textures/baked")

# variants are bounded: at most 2 per pool -> at most 2 looks among the 6 paper instances,
# 2 among the 3 direct planes, 2 copies of each instanced collection
out_v = os.path.join(tmp, "out_v2")
rep5 = exporter.export(out_v, scene, bake=dict(BAKE_OPTS, variants=2))
mb5 = rep5.get("material_bake") or {}
check(rep5["ok"], "variants=2 export ok: %s" % rep5["errors"])
print("VARIATION", mb5.get("variation"), "copies", mb5.get("collection_copies"))
check(all(p["variants"] <= 2 for p in mb5.get("variation") or []) and len(mb5.get("variation") or []) == 3,
      "variants=2: three pools, each at most 2 variants: %s" % mb5.get("variation"))
st5 = Usd.Stage.Open(os.path.join(out_v, "BakeScene.usdc"))
paper_mats = {(surface_of(st5, "PaperInst%d" % i)[0] or "").split("/")[-1] for i in range(6)}
plane_mats = {(surface_of(st5, "RandPlane%d" % i)[0] or "").split("/")[-1] for i in range(3)}
check(1 <= len(paper_mats) <= 2 and 1 <= len(plane_mats) <= 2,
      "variants=2: paper instances use %d materials, planes %d" % (len(paper_mats), len(plane_mats)))
check(len((mb5.get("materials") or {}).get("MatRandom", {}).get("variants") or []) <= 4,
      "variants=2: MatRandom has at most 4 sets (2 pools x 2)")
del st5
gc.collect()

# Cycles' own Object Info Random equals cycles_random() for an object and an instance
# (a render of a Random emission; done last: it adds a scene the checks above did not expect)
rs = bpy.data.scenes.new("RandomProbe")
pm, pnt, pout = fresh_material("RandomProbeMat")
poi = pnt.nodes.new("ShaderNodeObjectInfo")
pem = pnt.nodes.new("ShaderNodeEmission")
pnt.links.new(poi.outputs["Random"], pem.inputs["Color"])
pnt.links.new(pem.outputs[0], pout.inputs["Surface"])


def probe_plane(name, x):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x - .5, -.5, 0), (x + .5, -.5, 0), (x + .5, .5, 0), (x - .5, .5, 0)], [], [(0, 1, 2, 3)])
    me.materials.append(pm)
    return bpy.data.objects.new(name, me)


rs.collection.objects.link(probe_plane("ProbeDirect", -1.0))
pcol = bpy.data.collections.new("ProbeCol")
pcol.objects.link(probe_plane("ProbeInner", 0.0))
pe = bpy.data.objects.new("ProbeInst", None)
pe.instance_type = "COLLECTION"
pe.instance_collection = pcol
pe.location = (1.0, 0, 0)
rs.collection.objects.link(pe)
pcam = bpy.data.objects.new("ProbeCam", bpy.data.cameras.new("ProbeCam"))
pcam.data.type = "ORTHO"
pcam.data.ortho_scale = 3.2
pcam.location = (0, 0, 5)
rs.collection.objects.link(pcam)
rs.camera = pcam
rs.render.engine = "CYCLES"
rs.cycles.samples = 1
rs.cycles.use_denoising = False
rs.cycles.device = "CPU"
rs.render.resolution_x, rs.render.resolution_y = 64, 20
rs.view_settings.view_transform = "Standard"
rs.render.image_settings.file_format = "OPEN_EXR"
rs.render.filepath = os.path.join(tmp, "random_probe.exr")
with bpy.context.temp_override(scene=rs):
    bpy.ops.render.render(write_still=True, scene=rs.name)
pim = bpy.data.images.load(rs.render.filepath)
import numpy as np  # noqa: E402
ppx = np.array(pim.pixels[:]).reshape(20, 64, 4)
pdg = rs.view_layers[0].depsgraph
rid = [i.random_id for i in pdg.object_instances if i.is_instance and i.object.original.name == "ProbeInner"]
want_d = material_bake.cycles_random("ProbeDirect")
want_i = material_bake.cycles_random(random_id=rid[0]) if rid else -1
print("PROBE direct %.4f / %.4f  instance %.4f / %.4f" % (ppx[10, 12, 0], want_d, ppx[10, 52, 0], want_i))
check(abs(ppx[10, 12, 0] - want_d) < 1e-3, "Cycles Random of an object = cycles_random(name)")
check(abs(ppx[10, 52, 0] - want_i) < 1e-3, "Cycles Random of an instance = cycles_random(random_id)")

print("WEBSHIP_BAKE_TEST", "FAIL (%d) %s" % (len(fails), fails[:3]) if fails else "PASS", "out=" + out,
      "bake_seconds=%s" % mb.get("seconds"))
sys.stdout.flush()
os._exit(1 if fails else 0)
