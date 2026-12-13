"""Blender-headless test of the material bake (material_bake.py through exporter.export).

    blender -b -Y --factory-startup --python Tools/blender/tests/test_material_bake.py

Builds a scene in code (a Mix-shader material: two colours by a noise mask, on generated
coordinates and on UV; an emissive material; a diffuse + gloss coat; a Principled one with
an image), saves it to a temp .blend, exports twice (the second run from the cache) and
checks classification, textures, sidecar kinds, the USD preview surfaces, and that the
file and the scene are untouched.  Prints WEBSHIP_BAKE_TEST PASS|FAIL, exits 0 / 1.
"""
import json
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

mat_glass, nt, out = fresh_material("MatGlass")
gl = nt.nodes.new("ShaderNodeBsdfGlass")
nt.links.new(gl.outputs[0], out.inputs["Surface"])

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
add("cube", "PrincipledCube", mat_p, (9, 0, 1))
add("plane", "GlassPane", mat_glass, (12, 0, 1))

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

cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
scene.collection.objects.link(cam)
scene.camera = cam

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

out = os.path.join(tmp, "out")
rep = exporter.export(out, scene, bake={"device": os.environ.get("WEBSHIP_BAKE_DEVICE", "AUTO")})
mb = rep.get("material_bake") or {}
print(json.dumps({k: rep[k] for k in ("ok", "errors", "warnings")}, indent=1))
print(json.dumps({k: mb.get(k) for k in ("counts", "seconds", "device", "bakes", "cache_hits", "warnings")}, indent=1))
check(rep["ok"], "export ok: %s" % rep["errors"])

sd = json.load(open(os.path.join(out, sidecar.SIDECAR_NAME), encoding="utf-8"))
check(sidecar.validate_sidecar(sd) == [], "sidecar validates: %s" % sidecar.validate_sidecar(sd))
M = sd["materials"]
kinds = {k: v["kind"] for k, v in M.items()}
print("KINDS", kinds)
check(kinds.get("MatPrincipled") == "principled", "sidecar: MatPrincipled principled")
for n in ("MatNoiseGenerated", "MatNoiseUV", "MatEmit", "MatCoat"):
    check(kinds.get(n) == "baked", "sidecar: %s baked" % n)
check(M.get("MatNoiseUV", {}).get("mode") == "uv", "MatNoiseUV baked in UV space")
check(M.get("MatNoiseGenerated", {}).get("mode") == "mesh", "MatNoiseGenerated baked per mesh")
atl = sd.get("material_atlases") or []
check(len(atl) == 1 and atl[0].get("objects") == 1 and not atl[0].get("error"),
      "one atlas for the instanced cube (shared by both instances): %s" % atl)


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
emit = M.get("MatEmit", {})
ec = (emit.get("constants") or {}).get("emission")
check(ec is not None and abs(ec[0] - 5.0) < 0.05 and abs(ec[1] - 2.5) < 0.05,
      "emission colour x strength kept: %s" % ec)

glass = M.get("MatGlass", {})
check(glass.get("glass") and "opacity" in (glass.get("textures") or {}),
      "glass: flagged, see-through opacity as a texture (the exporter drops a constant): %s" % glass)

# USD: every material's preview surface has a texture or a constant; baked textures exist
from pxr import Usd, UsdShade  # noqa: E402
st = Usd.Stage.Open(os.path.join(out, "BakeScene.usdc"))
n_surf = 0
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
check(n_surf >= 6, "a preview surface per material (%d)" % n_surf)


def atlas_st(stage):
    """The st of the atlas cube (in the instancing prototype), to compare runs."""
    for pr in stage.GetPrototypes():
        for q in Usd.PrimRange(pr):
            if q.GetTypeName() == "Mesh":
                pv = q.GetAttribute("primvars:st")
                if pv and pv.Get() is not None:
                    return [tuple(round(c, 5) for c in v) for v in pv.Get()]
    return None


st_first = atlas_st(st)
check(st_first, "the atlas cube has st in the prototype")
del st, sh, p          # release the layer: the next export writes the same file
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

# a second export into the same folder comes from the cache
rep2 = exporter.export(out, scene)
mb2 = rep2.get("material_bake") or {}
check(rep2["ok"], "second export ok: %s" % rep2["errors"])
check(mb2.get("bakes") == 0 and mb2.get("cache_hits", 0) >= 4,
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

print("WEBSHIP_BAKE_TEST", "FAIL (%d) %s" % (len(fails), fails[:3]) if fails else "PASS", "out=" + out,
      "bake_seconds=%s" % mb.get("seconds"))
sys.stdout.flush()
os._exit(1 if fails else 0)
