"""Blender-headless test of the WebShip export.

    blender -b -Y --factory-startup --python Tools/blender/tests/test_export.py

Builds a small scene in code, exports it to a temp folder, checks the sidecar and the stage.
Prints WEBSHIP_BLENDER_TEST PASS|FAIL and exits 0 / 1.
"""
import json
import math
import os
import struct
import sys
import tempfile
import wave

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import exporter, sidecar  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


tmp = tempfile.mkdtemp(prefix="webship_blender_test_")
out = os.path.join(tmp, "out")

scene = bpy.context.scene
scene.name = "TestScene"
for o in list(scene.objects):
    bpy.data.objects.remove(o)


def link(o, coll=None):
    (coll or scene.collection).objects.link(o)
    return o


# 1. one Principled cube, inside a collection named "Vegetation" (role vegetation)
veg = bpy.data.collections.new("Vegetation")
scene.collection.children.link(veg)
bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0.5))
cube = bpy.context.active_object
cube.name = "PrincipledCube"
for c in list(cube.users_collection):
    c.objects.unlink(cube)
veg.objects.link(cube)
mat_p = bpy.data.materials.new("MatPrincipled")
mat_p.use_nodes = True                     # default tree = Principled BSDF -> Material Output
cube.data.materials.append(mat_p)

# 2. a non-Principled material
bpy.ops.mesh.primitive_uv_sphere_add(location=(3, 0, 1))
sphere = bpy.context.active_object
sphere.name = "DiffuseSphere"
mat_o = bpy.data.materials.new("MatDiffuse")
mat_o.use_nodes = True
nt = mat_o.node_tree
for n in list(nt.nodes):
    if n.type != "OUTPUT_MATERIAL":
        nt.nodes.remove(n)
diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
nt.links.new(diff.outputs["BSDF"], nt.nodes["Material Output"].inputs["Surface"])
sphere.data.materials.append(mat_o)

# 3. a mesh without a UV map
bpy.ops.mesh.primitive_cube_add(location=(-3, 0, 0.5))
nouv = bpy.context.active_object
nouv.name = "NoUvCube"
while nouv.data.uv_layers:
    nouv.data.uv_layers.remove(nouv.data.uv_layers[0])
check(len(nouv.data.uv_layers) == 0, "setup: cube has no UV")

# 4. an armature-deformed mesh (bone raised 2 m)
bpy.ops.object.armature_add(location=(6, 0, 0))
arm = bpy.context.active_object
arm.name = "Rig"
bpy.ops.mesh.primitive_cube_add(location=(6, 0, 0.5))
skin = bpy.context.active_object
skin.name = "SkinnedCube"
vg = skin.vertex_groups.new(name="Bone")
vg.add(list(range(len(skin.data.vertices))), 1.0, "REPLACE")
mod = skin.modifiers.new("Armature", "ARMATURE")
mod.object = arm
skin.parent = arm
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="POSE")
arm.pose.bones["Bone"].location = (0, 2.0, 0)   # bone-local Y is world Z for the default bone
bpy.ops.object.mode_set(mode="OBJECT")
bpy.context.view_layer.update()

# 5. a speaker with a generated wav
wav = os.path.join(tmp, "beep.wav")
with wave.open(wav, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
    w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i * 0.1))) for i in range(2205)))
spk_data = bpy.data.speakers.new("Spk")
spk_data.sound = bpy.data.sounds.load(wav)
spk_data.volume = 0.5
spk_data.distance_max = 12.0
spk = link(bpy.data.objects.new("Speaker1", spk_data))
spk.location = (1, 2, 3)

# 6. camera + light
cam_data = bpy.data.cameras.new("Cam")
cam = link(bpy.data.objects.new("MainCam", cam_data))
cam.location = (0, -8, 2)
scene.camera = cam
light_data = bpy.data.lights.new("Lamp", "POINT")
light_data.energy = 250.0
light = link(bpy.data.objects.new("PointLamp", light_data))
light.location = (0, 0, 3)

# 7. a lamp inside a collection that is instanced twice (the Classroom's ceilingLamp holds a point lamp)
lamp_col = bpy.data.collections.new("LampCol")
inner_data = bpy.data.lights.new("InnerLampData", "POINT")
inner_data.energy = 40.0
inner_data.shadow_soft_size = 0.1
inner = bpy.data.objects.new("InnerLamp", inner_data)
lamp_col.objects.link(inner)
bpy.ops.mesh.primitive_cube_add(size=0.2, location=(0, 0, 0))
shade = bpy.context.active_object
shade.name = "LampShade"
for c in list(shade.users_collection):
    c.objects.unlink(shade)
lamp_col.objects.link(shade)
shade.data.materials.append(mat_p)
for i, x in enumerate((4.0, 6.0)):
    inst = bpy.data.objects.new("LampInst%d" % (i + 1), None)
    inst.instance_type = "COLLECTION"
    inst.instance_collection = lamp_col
    inst.location = (x, 1.0, 2.5)
    link(inst)

# 8. mirrored cubes (negative scale): one unmarked, one marked as intended (custom property)
for nm, x in (("MirrorCube", 9.0), ("MirrorOkCube", 11.0)):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0.5))
    mc = bpy.context.active_object
    mc.name = nm
    mc.scale = (-1.0, 1.0, 1.0)
bpy.data.objects["MirrorOkCube"]["webship_mirror_ok"] = 1

# 9. transparency: a Principled with a constant Alpha 0.3, and a Glass BSDF (baked: a constant opacity too)
mat_a = bpy.data.materials.new("MatAlpha")
mat_a.use_nodes = True
mat_a.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.3
bpy.ops.mesh.primitive_plane_add(location=(13, 0, 1))
bpy.context.active_object.name = "AlphaPlane"
bpy.context.active_object.data.materials.append(mat_a)
mat_t = bpy.data.materials.new("MatTransmission")      # a Principled glass: transmission recorded for the intake
mat_t.use_nodes = True
mat_t.node_tree.nodes["Principled BSDF"].inputs["Transmission Weight"].default_value = 1.0
bpy.ops.mesh.primitive_plane_add(location=(17, 0, 1))
bpy.context.active_object.name = "TransmissionPlane"
bpy.context.active_object.data.materials.append(mat_t)
mat_g = bpy.data.materials.new("MatGlassBsdf")
mat_g.use_nodes = True
for n in list(mat_g.node_tree.nodes):
    if n.type != "OUTPUT_MATERIAL":
        mat_g.node_tree.nodes.remove(n)
gl = mat_g.node_tree.nodes.new("ShaderNodeBsdfGlass")
mat_g.node_tree.links.new(gl.outputs[0], mat_g.node_tree.nodes["Material Output"].inputs["Surface"])
bpy.ops.mesh.primitive_plane_add(location=(15, 0, 1))
bpy.context.active_object.name = "GlassPlane"
bpy.context.active_object.data.materials.append(mat_g)
cam.rotation_euler = (math.radians(80), 0, math.radians(15))

# custom property role on the sphere
sphere["webship_role"] = "glass"

# 10. lightmap UVs (Docs/PLAN_BLENDER_BAKE.md C1): an array modifier would stack copies of one island (frozen first);
#     a big wall (structure band); the lamp shade above is one mesh placed twice (one layout, two placements)
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 6, 0.5))
arr = bpy.context.active_object
arr.name = "ArrayCube"
am = arr.modifiers.new("Array", "ARRAY")
am.count = 3
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, -6, 1.5))
wall = bpy.context.active_object
wall.name = "Wall"
wall.scale = (8.0, 0.2, 3.0)
# 11. a particle emitter Cycles does not render (Show Instancer: Render off) placing a small collection, as the Pavilion's
#     lotus pond: its particles become collection instances, its own plane stays out; and a material-less wall
#     (Cycles' default surface)
protos = bpy.data.collections.new("PondPlants")        # not in the scene: only placed by the particles
bpy.ops.mesh.primitive_cube_add(size=0.2, location=(0, 0, 0))
leaf = bpy.context.active_object
leaf.name = "PondLeaf"
for c in list(leaf.users_collection):
    c.objects.unlink(leaf)
protos.objects.link(leaf)
leaf.data.materials.append(mat_p)
bpy.ops.mesh.primitive_plane_add(size=4, location=(0, 12, 0))
pond = bpy.context.active_object
pond.name = "PondEmitter"
pond.modifiers.new("ps", "PARTICLE_SYSTEM")
pst = pond.particle_systems[0].settings
pst.count, pst.frame_start, pst.frame_end = 12, 1, 1
pst.render_type, pst.instance_collection, pst.emit_from = "COLLECTION", protos, "FACE"
pst.display_percentage = 50                  # the viewport shows half: the export must place what a render places
pond.show_instancer_for_render = False
bpy.ops.mesh.primitive_cube_add(size=1, location=(6, 12, 1))
bare = bpy.context.active_object
bare.name = "BareWall"
check(exporter.needs_default_surface(bare) and not exporter.needs_default_surface(cube), "needs_default_surface")
check(exporter.instancer_hidden(pond) and not exporter.instancer_hidden(cube), "instancer_hidden")
check(exporter.plan_particles(12) == "convert" and exporter.plan_particles(20000) == "drop"
      and exporter.plan_particles(0) == "drop", "plan_particles")
uvnames_before = {o.name: [l.name for l in o.data.uv_layers] for o in scene.objects if o.type == "MESH"}

dirty_before = bpy.data.is_dirty
rep = exporter.export(out, scene)
print(json.dumps({k: rep[k] for k in ("ok", "errors", "warnings", "counts", "stage", "uv_skipped", "uv_maps_added", "frozen_objects")}, indent=1, default=str))

check(rep["ok"], "export ok: %s" % rep["errors"])
check(not bpy.data.filepath, "the test file was never saved")

for f in ("webship_blender.json", "export_report.json", "export_report.md", "TestScene.usdc"):
    check(os.path.exists(os.path.join(out, f)), "written: " + f)
check(os.path.exists(os.path.join(out, "audio", "beep.wav")), "speaker wav copied to audio/")

sd = json.load(open(os.path.join(out, "webship_blender.json")))
check(sidecar.validate_sidecar(sd) == [], "sidecar validates: %s" % sidecar.validate_sidecar(sd))
rr = sd.get("render") or {}
check(rr.get("samples") == bpy.context.scene.cycles.samples and rr.get("diffuse_bounces") == bpy.context.scene.cycles.diffuse_bounces
      and "sample_clamp_indirect" in rr and "compute_type" in rr, "the scene's render settings in the sidecar: %s" % rr)
lk = sd.get("look") or {}
check(lk.get("view_transform") == bpy.context.scene.view_settings.view_transform and (lk.get("lut") or {}).get("size") == 65
      and os.path.isfile(os.path.join(out, "look_lut.png")), "look row + its 65^3 LUT written (L1): %s" % {k: lk.get(k) for k in ("view_transform", "lut")})
objs = sd["objects"]
check("/root/PrincipledCube" in objs and objs["/root/PrincipledCube"]["role"] == "vegetation",
      "collection 'Vegetation' gives role vegetation")
check(objs.get("/root/DiffuseSphere", {}).get("role") == "glass", "custom property webship_role wins")
check(objs.get("/root/NoUvCube", {}).get("role") == "none", "default role none")
check(objs.get("/root/SkinnedCube", {}).get("frozen_from_rig") is True, "rigged mesh recorded as frozen_from_rig")
check(any(u["mesh"].startswith("Cube") for u in rep["uv_maps_added"]), "a UV map was added to the UV-less cube")
check(sd["materials"].get("MatPrincipled", {}).get("kind") == "principled", "Principled material detected")
check(sd["materials"].get("MatDiffuse", {}).get("kind") == "baked", "Diffuse material baked (material_bake)")
check(sd["lights"]["PointLamp"]["type"] == "POINT" and sd["lights"]["PointLamp"]["power_w"] == 250.0, "light row")
il = {k: v for k, v in sd["lights"].items() if "instance" in v}
check(set(il) == {"LampInst1/InnerLamp", "LampInst2/InnerLamp"}, "one light row per placement of the instanced lamp: %s" % sorted(il))
check(len({v["prim"] for v in il.values()}) == 2 and all(v["power_w"] == 40.0 and v["type"] == "POINT" for v in il.values()),
      "placements have their own prim path and Blender's power: %s" % il)
check(il.get("LampInst2/InnerLamp", {}).get("position_m") == [6.0, 1.0, 2.5], "placement position in metres: %s" % il.get("LampInst2/InnerLamp"))
check(sd["cameras"] and sd["cameras"][0]["name"] == "MainCam" and sd["cameras"][0]["active"], "camera, active first")
sp = sd["sounds"][0] if sd["sounds"] else {}
check(sp.get("file") == "audio/beep.wav" and abs(sp.get("volume", 0) - 0.5) < 1e-6
      and sp.get("distance_max") == 12.0 and sp.get("position") == [1.0, 2.0, 3.0], "sound row: %s" % sp)
check(sd["units"]["scale_length"] == 1.0, "units recorded")

# --- the additions the source check asked for (fields only: schema stays 1)
cm = sd["cameras"][0]
check(cm.get("position_m") == [0.0, -8.0, 2.0], "camera position_m: %s" % cm.get("position_m"))
check(all(abs(a - b) < 1e-3 for a, b in zip(cm.get("rotation_deg", []), [80.0, 0.0, 15.0])),
      "camera rotation_deg (Euler XYZ degrees): %s" % cm.get("rotation_deg"))
check(objs.get("/root/MirrorCube", {}).get("mirrored") is True and "mirror_ok" not in objs["/root/MirrorCube"],
      "a negative scale is flagged mirrored, not intended: %s" % objs.get("/root/MirrorCube"))
check(objs.get("/root/MirrorOkCube", {}).get("mirrored") is True and objs["/root/MirrorOkCube"].get("mirror_ok") is True,
      "webship_mirror_ok marks a mirrored placement intended: %s" % objs.get("/root/MirrorOkCube"))
check("mirrored" not in objs["/root/PrincipledCube"], "an ordinary object is not mirrored")
st_ = sd.get("stats") or {}
cube_o = objs["/root/PrincipledCube"]
check(cube_o.get("triangles") == 12 and cube_o.get("position_m") == [0.0, 0.0, 0.5] and cube_o.get("bounds_m") == [2.0, 2.0, 2.0],
      "object triangles / position_m / bounds_m: %s" % {k: cube_o.get(k) for k in ("triangles", "position_m", "bounds_m")})
mo = objs["/root/MirrorCube"]
check(mo.get("position_m") == [9.0, 0.0, 0.5] and mo.get("bounds_m") == [2.0, 2.0, 2.0], "mirrored cube box (world, positive size): %s" % mo)
inst_o = [o for o in objs.values() if o.get("instance_of") == "LampCol"]
check(len(inst_o) == 2 and all(o.get("triangles") == 12 for o in inst_o)
      and sorted(o["position_m"][0] for o in inst_o) == [4.0, 6.0] and all(sum(p["triangles"] for p in o["parts"]) == 12 for o in inst_o),
      "each lamp placement carries the collection's triangles, one part per prim written under it: %s" % inst_o)
check(st_.get("placed_copies") == sum(len(o["parts"]) if "parts" in o else 1 for o in objs.values())
      and st_.get("triangles_placed") == sum(o["triangles"] for o in objs.values()),
      "stats: placed copies and triangles (instances multiplied): %s" % {k: v for k, v in st_.items() if k != "blocks"})
check(st_.get("blocks", {}).get("LampCol") == {"kind": "collection", "triangles": 12, "copies": 2},
      "stats.blocks: the instanced collection once, two copies: %s" % st_.get("blocks", {}).get("LampCol"))
check(0 < st_.get("triangles_unique", 0) < st_.get("triangles_placed", 0) + 1 and st_.get("meshes_unique", 0) >= 8,
      "stats: unique triangles and meshes: %s" % {k: v for k, v in st_.items() if k != "blocks"})
mt_ = sd["materials"]
check(mt_["MatAlpha"].get("opacity") == {"constant": 0.3}, "Principled Alpha 0.3 -> opacity constant: %s" % mt_["MatAlpha"])
check(0.0 < mt_["MatGlassBsdf"].get("opacity", {}).get("constant", 1.0) < 0.99, "baked glass -> opacity constant: %s" % mt_["MatGlassBsdf"])
check(mt_["MatTransmission"].get("transmission") == 1.0, "Principled transmission 1 -> transmission 1: %s" % mt_["MatTransmission"])
check(mt_["MatGlassBsdf"].get("transmission") == 1.0, "baked Glass BSDF -> transmission 1: %s" % mt_["MatGlassBsdf"])
check("transmission" not in mt_["MatAlpha"] and "transmission" not in mt_["MatPrincipled"],
      "no transmission on a plain Principled: %s" % mt_["MatAlpha"])
check(mt_["MatPrincipled"].get("opacity") == {"constant": 1.0}, "an opaque Principled says 1.0: %s" % mt_["MatPrincipled"].get("opacity"))

# --- lightmap UVs (C1)
lm = sd.get("lightmaps") or {}
lmm = lm.get("meshes") or {}
check(lm.get("uv_set") == "wsLightmap" and sidecar.validate_lightmaps(lm) == [], "lightmaps block: %s" % sidecar.validate_lightmaps(lm))
cube_prim = objs["/root/PrincipledCube"]["mesh_prim"].rsplit("/", 1)[-1]
row = lmm.get(cube_prim) or {}
check(row.get("res", 0) >= 32 and row.get("res_min", 0) >= 32 and "st" in row.get("uv_sets", []) and row.get("channel") == 1,
      "the cube's lightmap row (res, uv_sets, channel 1 after st): %s" % row)
shade = [r for r in lmm.values() if r.get("mesh") == bpy.data.objects["LampShade"].data.name]
check(len(shade) == 1 and shade[0].get("placements") == 2, "the instanced shade: ONE layout, its two placements: %s" % shade)
wall_row = lmm.get(objs["/root/Wall"]["mesh_prim"].rsplit("/", 1)[-1]) or {}
check(wall_row.get("class") == "structure" and wall_row.get("res", 0) >= 128 and 16 <= wall_row.get("density", 0) <= 40,
      "an 8 x 3 m wall: structure band, 16-40 texels/m: %s" % wall_row)
check(any(f["name"] == "ArrayCube" and f["reason"] == "lightmap" for f in rep["frozen_objects"]),
      "the array object is frozen for its lightmap UVs: %s" % rep["frozen_objects"])
arr_row = lmm.get(objs.get("/root/ArrayCube", {}).get("mesh_prim", "/x").rsplit("/", 1)[-1]) or {}
check(arr_row.get("islands", 0) > 6 and arr_row.get("mesh", "").endswith("_frozen"), "the frozen array: more than one cube's islands, laid out apart: %s" % arr_row)
check(not lm.get("failed"), "no mesh failed its lightmap UVs: %s" % lm.get("failed"))
check(lm.get("stats", {}).get("stage_checked") == len(lmm), "every row read back from the stage: %s" % lm.get("stats"))
uvnames_after = {o.name: [l.name for l in o.data.uv_layers] for o in scene.objects if o.type == "MESH" and o.name in uvnames_before}
check(uvnames_after == uvnames_before, "the open file's UV maps are as they were: %s" % {k: v for k, v in uvnames_after.items() if uvnames_before.get(k) != v})
check(bpy.data.objects["ArrayCube"].modifiers["Array"].show_viewport, "the array modifier is back")

# the stage, independently of the exporter's own check
from pxr import Usd, UsdGeom  # noqa: E402
st = Usd.Stage.Open(os.path.join(out, "TestScene.usdc"))
types = [p.GetTypeName() for p in st.Traverse()]
check("SkelRoot" not in types and "Skeleton" not in types, "no SkelRoot / Skeleton in the stage")
check("Camera" in types and "SphereLight" in types, "camera and light exported")
nost = [str(p.GetPath()) for p in st.Traverse()
        if p.GetTypeName() == "Mesh" and not UsdGeom.PrimvarsAPI(p).GetPrimvar("st").IsDefined()]
check(not nost, "every mesh has primvar st: %s" % nost)
nolm = [str(p.GetPath()) for p in st.Traverse()
        if p.GetTypeName() == "Mesh" and not UsdGeom.PrimvarsAPI(p).GetPrimvar("wsLightmap").IsDefined()]
check(not nolm, "every mesh has primvar wsLightmap: %s" % nolm)

# 11: the pond: 12 particle placements as collection instances, no emitter mesh; the bare wall on Cycles' default
prow = next((r for r in rep.get("particles", []) if r["emitter"] == "PondEmitter"), {})
check(prow.get("action") == "convert" and prow.get("placed") == 12 and not prow.get("emitter_rendered"),
      "the pond's 12 particles converted (a render's count, not the viewport's 50 %%): %s" % prow)
pond_paths = [str(p.GetPath()) for p in st.Traverse() if "PondEmitter" in str(p.GetPath())]
check(not any(st.GetPrimAtPath(p).GetTypeName() == "Mesh" and p.rstrip("/").endswith(("PondEmitter", "Plane"))
              and p.count("/") <= 3 for p in pond_paths), "no emitter plane in the stage: %s" % pond_paths[:4])
check(len([p for p in pond_paths if p.count("/") == 2 and "_ps_" in p]) == 12, "12 instancer prims: %s" % pond_paths[:4])
check("BareWall" in rep.get("default_surface", []) and "ws_default_surface" in sd["materials"],
      "the bare wall exported on Cycles' default surface: %s" % rep.get("default_surface"))
check(not any(o.name.startswith("PondEmitter_ps_") for o in bpy.data.objects) and pond.particle_systems
      and pond.modifiers["ps"].show_render and not pond.hide_render and pst.display_percentage == 50
      and not bare.data.materials, "the pond and the bare wall put back after the export")

nouv_layers_after_export = len(nouv.data.uv_layers)

# the panel's button: the layer stays on the open file, and a second export keeps it (mode auto)
from webship_export import lightmap_uv  # noqa: E402
res_btn = lightmap_uv.make_lightmap_uvs(scene, mode="refresh")
check(bpy.data.objects["Wall"].data.uv_layers.get("wsLightmap") is not None and not res_btn["failed"],
      "Make lightmap UVs leaves wsLightmap on the file: %s" % res_btn["failed"])
check(not bpy.data.objects["Wall"].data.uv_layers["wsLightmap"].active_render, "wsLightmap is never the render UV")
rep2 = exporter.export(os.path.join(tmp, "out2"), scene, bake=False)
lm2 = json.load(open(os.path.join(tmp, "out2", "webship_blender.json")))["lightmaps"]
check(rep2["ok"] and any(r.get("method") == "kept" for r in lm2["meshes"].values()), "an export keeps a clean artist layout (method kept)")
check(bpy.data.objects["Wall"].data.uv_layers.get("wsLightmap") is not None, "the export leaves the artist's wsLightmap in place")
for path in list(objs) + [l["prim"] for l in sd["lights"].values()] + [c["prim"] for c in sd["cameras"]]:
    check(st.GetPrimAtPath(path).IsValid(), "sidecar prim exists in stage: " + path)
# the sidecar's numbers are the stage's own: triangles of every object, from the stage read independently
for path, o in objs.items():
    pr = st.GetPrimAtPath(o["mesh_prim"] if o.get("kind") == "mesh" else path)
    if o.get("kind") == "mesh" and pr.IsValid() and "triangles" in o:
        cnt = UsdGeom.Mesh(pr).GetFaceVertexCountsAttr().Get()
        check(sum(c - 2 for c in cnt) == o["triangles"], "triangles match the stage for " + path)
skin_xf = st.GetPrimAtPath("/root/SkinnedCube")
if skin_xf.IsValid():
    box = UsdGeom.Imageable(skin_xf).ComputeWorldBound(Usd.TimeCode.Default(), "default").ComputeAlignedBox()
    check(box.GetMin()[2] > 1.0, "the frozen mesh kept the posed (raised) shape: z min %s" % box.GetMin()[2])

# the open scene was put back
check(bpy.data.objects.get("SkinnedCube") is not None and not bpy.data.objects["SkinnedCube"].hide_render,
      "original rigged mesh is visible again")
check(not any(o.name.endswith("__ws_src") or o.name == "_ws_uv_tmp" for o in bpy.data.objects),
      "no leftover helper objects")
check(nouv_layers_after_export == 0, "UV map added for export was removed again")

print("WEBSHIP_BLENDER_TEST", "FAIL (%d) %s" % (len(fails), fails[:3]) if fails else "PASS", "out=" + out)
sys.stdout.flush()
os._exit(1 if fails else 0)
