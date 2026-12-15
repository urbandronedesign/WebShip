"""Blender test of Tools/blender/from_webship.py end to end: a tiny WebShip-like export (scene.glb with a floor, a pane
and a closed box of BLEND glass, an emissive strip, an engine sky sphere and WebShip's dome, actor empties; lights.json
with a sun, a rect, a spot and the sky; tour.json; collision.json; a 4 x 2 sky.hdr) made in code, converted, checked.

    blender -b -Y --factory-startup --python Tools/blender/tests/test_from_webship_blender.py --python-exit-code 1
"""
import importlib.util
import json
import math
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("from_webship", os.path.join(HERE, "..", "from_webship.py"))
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def mat(name, color=(0.8, 0.8, 0.8, 1.0), alpha=1.0, emit=0.0, unlit=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = color
    p.inputs["Alpha"].default_value = alpha
    if emit:
        p.inputs["Emission Color"].default_value = (1, 1, 1, 1)
        p.inputs["Emission Strength"].default_value = emit
    if alpha < 1 and hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    if unlit:
        nt = m.node_tree
        nt.nodes.remove(p)
        e = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(e.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
    return m


def add(op, name, m, **kw):
    op(**kw)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(m)
    return o


tmp = tempfile.mkdtemp(prefix="ws_from_webship_")
three = os.path.join(tmp, "three")
os.makedirs(three)
bpy.ops.wm.read_factory_settings(use_empty=True)
add(bpy.ops.mesh.primitive_plane_add, "Floor", mat("M_Floor"), size=10)
add(bpy.ops.mesh.primitive_plane_add, "Pane", mat("M_Glass", (0.85, 0.85, 0.85, 0.5), alpha=0.5), size=1,
    location=(0, 2, 1), rotation=(math.pi / 2, 0, 0))
add(bpy.ops.mesh.primitive_cube_add, "Vase", mat("M_Vase_Glass", (0.9, 0.9, 0.9, 0.4), alpha=0.4),
    size=0.3, location=(1, 0, 0.15))
add(bpy.ops.mesh.primitive_cube_add, "Strip", mat("M_Glow", emit=10.0), size=0.1, location=(0, 0, 2.5))
add(bpy.ops.mesh.primitive_uv_sphere_add, "SkySphereMesh", mat("M_Clouds", unlit=True), radius=500)
add(bpy.ops.mesh.primitive_uv_sphere_add, "WS_HDRISky", mat("M_WS_HDRISky", unlit=True), radius=900)
for n in ("CameraActor", "RectLight", "PlayerStart"):
    e = bpy.data.objects.new(n, None)
    bpy.context.scene.collection.objects.link(e)
glb = os.path.join(three, "scene.glb")
bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", export_cameras=False, export_lights=False)
gj = F.read_glb_json(glb)
check(any(m.get("alphaMode") == "BLEND" for m in gj["materials"]), "the fixture has BLEND glass")
# the exporter writes an unlit Emission material as KHR_materials_unlit only in some versions: force the marker
unl = {m["name"] for m in gj["materials"] if "KHR_materials_unlit" in (m.get("extensions") or {})}
lights = {"lights": [
    {"name": "Sun", "type": "directional", "intensity": 10.0, "direction": [0, -0.8, -0.6], "position": [0, 0, 0],
     "up": [0, 0.6, -0.8], "source_angle": 0.7, "cast_shadows": True},
    {"name": "RectLight", "type": "rect", "intensity": 8.0, "units": "CANDELAS", "width": 1.0, "height": 2.0,
     "position": [0, 1.5, 0], "direction": [0, 0, -1], "up": [0, 1, 0], "cast_shadows": False},
    {"name": "Spot", "type": "spot", "intensity": 3.0, "units": "CANDELAS", "outer_cone": 80, "inner_cone": 0,
     "position": [0, 2.6, 0], "direction": [0, -1, 0], "up": [1, 0, 0], "cast_shadows": True},
    {"name": "Off", "type": "point", "intensity": 1.0, "affects_world": False, "position": [0, 1, 0], "direction": [1, 0, 0]},
    {"name": "SkyLight", "type": "sky", "intensity": 1.0}],
    "sky": {"hdri": "sky.hdr", "intensity": 2.0, "rotation_deg": 140.0}}
json.dump(lights, open(os.path.join(three, "lights.json"), "w"))
json.dump({"stops": [{"name": "CameraActor", "position": [0, 1.2, 3], "direction": [0, 0, -1], "fov": 90}]},
          open(os.path.join(three, "tour.json"), "w"))
json.dump({"start": {"floor_gltf": [0, 0, 2], "forward_gltf": [0, 0, -1], "walkable_under_start": True}},
          open(os.path.join(three, "collision.json"), "w"))
with open(os.path.join(three, "sky.hdr"), "wb") as f:
    f.write(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 2 +X 4\n" + bytes((128, 128, 128, 129)) * 8)

out = os.path.join(tmp, "blend", "scene.blend")
# the project's variants.json beside three/ (as WebShip keeps it): a group on the floor, one option the glTF has, one it
# does not (worn by nothing in Unreal), a grabbable pattern
json.dump({"grabbable": ["Vase*"], "groups": [{"name": "Floor", "targets": ["/Game/X/M_Floor.M_Floor"], "default": 1,
           "options": [{"name": "Oak", "material": None}, {"name": "Glowing", "material": "/Game/X/M_Glow.M_Glow"},
                       {"name": "Linen", "material": "/Game/X/M_Linen.M_Linen"}]}]},
          open(os.path.join(tmp, "variants.json"), "w"))
sys.argv = ["blender", "--", "--export", three, "--out", out, "--viewer-exposure", "3.1643", "--per-watt", "0.5"]
bpy.ops.wm.read_factory_settings()
rc = F.main()
check(rc == 0, "main returns 0")
rep = json.load(open(os.path.splitext(out)[0] + "_from_webship.json"))
names = {o.name for o in bpy.data.objects}
check("WS_HDRISky" not in names, "WebShip's dome removed")
if "M_Clouds" in unl:
    check("SkySphereMesh" not in names, "the unlit sky sphere holding everything removed")
check(not any(o.type == "EMPTY" for o in bpy.data.objects), "actor empties removed")
check(rep["glass"]["M_Glass"]["model"].startswith("thin"), "a one-sheet pane is thin glass: %r" % rep["glass"].get("M_Glass"))
check(rep["glass"]["M_Vase_Glass"]["model"].startswith("solid"), "a closed box is solid glass: %r" % rep["glass"].get("M_Vase_Glass"))
pane = bpy.data.materials["M_Glass"].node_tree
check({n.type for n in pane.nodes} >= {"FRESNEL", "BSDF_TRANSPARENT", "BSDF_GLOSSY", "MIX_SHADER"}, "thin glass nodes")
check(abs(rep["emissive"]["M_Glow"]["strength"] - 20.0) < 1e-4, "emission / per_watt: %r" % rep["emissive"].get("M_Glow"))
L = {o.name: o for o in bpy.data.objects if o.type == "LIGHT"}
check(set(L) == {"Sun", "RectLight", "Spot"}, "lights made, the sky and the switched-off one not: %r" % sorted(L))
check(abs(L["Sun"].data.energy - 20.0) < 1e-4 and abs(math.degrees(L["Sun"].data.angle) - 0.7) < 1e-4, "sun / per_watt, angle")
r = L["RectLight"]
check(abs(r.data.energy - math.pi * 8 / 0.5) < 1e-3 and (r.data.size, r.data.size_y) == (1.0, 2.0), "rect W = pi cd / k, size")
z = r.matrix_world.to_3x3().col[2]
check(abs(z.y + 1.0) < 1e-5, "rect: it shines along local -Z = the light's direction (glTF -Z = Blender +Y): %r" % list(z))
y = r.matrix_world.to_3x3().col[1]
check(abs(y.z - 1.0) < 1e-5, "rect: local +Y (size_y, the height) along the light's up (world up): %r" % list(y))
check(r.data.use_shadow is False and getattr(r, "visible_camera", False) is False, "no shadow when Unreal casts none; not seen")
check(abs(math.degrees(L["Spot"].data.spot_size) - 160) < 1e-3 and abs(L["Spot"].data.spot_blend - 1.0) < 1e-6, "spot cone")
w = bpy.context.scene.world.node_tree
mp = [n for n in w.nodes if n.type == "MAPPING"][0]
bg = [n for n in w.nodes if n.type == "BACKGROUND"][0]
check(abs(math.degrees(mp.inputs["Rotation"].default_value[2]) - 50.0) < 1e-4, "world turned dome - 90")
check(abs(bg.inputs["Strength"].default_value - 4.0) < 1e-6, "world strength = intensity / k")
cams = {o.name for o in bpy.data.objects if o.type == "CAMERA"}
check(cams == {"start", "CameraActor"} and bpy.context.scene.camera.name == "start", "cameras, start is the scene camera")
vs = bpy.context.scene.view_settings
check(vs.view_transform == "ACES 1.3" and abs(vs.exposure - math.log2(3.1643 * 0.5 / 0.6)) < 1e-4, "look: ACES 1.3 + exposure")
check(os.path.isfile(out), "the .blend is saved")
# the weld: glTF split the cube at every hard edge (24 vertices); welded back to 8, still flat-shaded (custom normals)
vme = bpy.data.objects["Vase"].data
check(len(vme.vertices) == 8 and rep["weld"]["vertices_after"] < rep["weld"]["vertices_before"],
      "the cube is welded to 8 vertices: %d, %s" % (len(vme.vertices), rep.get("weld")))
flat = all(abs(c.vector.dot(vme.polygons[i].normal) - 1.0) < 1e-3
           for i, p in enumerate(vme.polygons) for c in [vme.corner_normals[j] for j in p.loop_indices])
check(flat, "its hard edges kept: every corner normal is its face's")
check(rep["lightmap_uv"]["source"] == "regen", "lightmap UVs: the add-on's by default")
# variants: the Unreal groups in the add-on's Variants section, stored in the saved .blend
vr = rep.get("variants") or {}
check([m["option"] for m in vr.get("missing_options", [])] == ["Linen"], "the option the glTF lacks is reported: %s" % vr)
bpy.ops.wm.open_mainfile(filepath=out)
from webship_export import variants as WV  # noqa: E402  (main() put Tools/blender on sys.path)
WV.register_props()
v = bpy.context.scene.webship_variants
check(len(v.groups) == 1 and v.groups[0].name == "Floor" and v.groups[0].target.name == "M_Floor", "the group is in the .blend")
check([(o.name, o.material.name if o.material else None) for o in v.groups[0].options] == [("Oak", None), ("Glowing", "M_Glow")],
      "its options, the missing one left out")
check(v.groups[0].default == 1 and [p.name for p in v.grabbable] == ["Vase*"], "default and grabbable patterns")
print("FAIL" if fails else "PASS", "test_from_webship_blender: %d failure(s)" % len(fails))
if fails:
    raise SystemExit(1)
