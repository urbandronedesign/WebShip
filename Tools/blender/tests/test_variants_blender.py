"""Blender test of the add-on's Variants section (webship_export/variants.py): the operators build a group from the
selection, options from a picked material and from the selected objects, a default and a grabbable object; the data
survives save and reload (an option material nothing wears included); the export writes the sidecar's `variants`, bakes
the procedural option material through the swatch, writes the swatch to the USD and leaves the scene as it was.

    blender -b -Y --factory-startup --python Tools/blender/tests/test_variants_blender.py --python-exit-code 1
"""
import json
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import webship_export  # noqa: E402
from webship_export import exporter, variants_spec as vs  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def principled(name, color):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = color
    return m


def procedural(name):
    """A noise-driven base colour on UVs: not Principled-with-images, so the material bake turns it into textures."""
    m = principled(name, (1, 1, 1, 1))
    nt = m.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n = nt.nodes.new("ShaderNodeTexNoise")
    nt.links.new(tc.outputs["UV"], n.inputs["Vector"])
    nt.links.new(n.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
    return m


bpy.ops.wm.read_factory_settings(use_empty=True)
webship_export.register()
scene = bpy.context.scene
tmp = tempfile.mkdtemp(prefix="ws_variants_")

floor_m = principled("M_Floor", (0.6, 0.5, 0.4, 1))
wood_m = principled("M_Wood", (0.4, 0.25, 0.1, 1))
marble_m = procedural("M_Marble")                   # worn by nothing: only the group keeps it
bpy.ops.mesh.primitive_plane_add(size=4.0)          # 16 m2 over UV 0..1: 4 m per UV unit
floor = bpy.context.object
floor.name = "SM_Floor"
floor.data.materials.append(floor_m)
bpy.ops.mesh.primitive_cube_add(size=0.3, location=(1, 1, 0.15))
cup = bpy.context.object
cup.name = "SM_Cup"
cup.data.materials.append(wood_m)
bpy.ops.object.light_add(type="SUN", location=(0, 0, 5))

# --- the operators
with bpy.context.temp_override(active_object=floor, object=floor, selected_objects=[floor]):
    bpy.ops.webship.variant_group_add()
v = scene.webship_variants
check(len(v.groups) == 1 and v.groups[0].target == floor_m and v.groups[0].name == "Floor", "group from the active slot")
check([o.name for o in v.groups[0].options] == ["Original"] and v.groups[0].options[0].material is None, "Original first")
with bpy.context.temp_override(active_object=floor, object=floor, selected_objects=[floor]):
    bpy.ops.webship.variant_group_add()
check(len(v.groups) == 1, "the same target twice: one group")
bpy.ops.webship.variant_option_add(material="M_Marble")
with bpy.context.temp_override(active_object=cup, object=cup, selected_objects=[cup, floor]):
    bpy.ops.webship.variant_option_add(material="")
g = v.groups[0]
check([o.name for o in g.options] == ["Original", "Marble", "Wood"], "picked + selected objects' materials (target skipped): %s"
      % [o.name for o in g.options])
g.active_option = 1
bpy.ops.webship.variant_default()
check(g.default == 1, "default = the active option")
bpy.ops.webship.variant_move(what="option", step=1)
check([o.name for o in g.options] == ["Original", "Wood", "Marble"] and g.default == 2, "move: the default follows its option")
g.options[1].name = "Walnut"                        # rename in place (the UI list edits the name)
with bpy.context.temp_override(active_object=cup, object=cup, selected_objects=[cup]):
    bpy.ops.webship.grabbable_toggle()
check([p.name for p in v.grabbable] == ["SM_Cup"], "grabbable on")
with bpy.context.temp_override(active_object=cup, object=cup, selected_objects=[cup]):
    bpy.ops.webship.grabbable_toggle()
check(len(v.grabbable) == 0, "grabbable off")
with bpy.context.temp_override(active_object=cup, object=cup, selected_objects=[cup]):
    bpy.ops.webship.grabbable_toggle()
v.grabbable.add().name = "SM_Orange*"
# a second group, then removed: the list stays consistent
with bpy.context.temp_override(active_object=cup, object=cup, selected_objects=[cup]):
    bpy.ops.webship.variant_group_add()
check(len(v.groups) == 2 and v.active_group == 1, "second group active")
bpy.ops.webship.variant_remove(what="group")
check(len(v.groups) == 1 and v.active_group == 0, "group removed")

# --- save, reload: stored in the .blend, the orphan option material kept alive by the pointer
blend = os.path.join(tmp, "variants.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)
bpy.ops.wm.open_mainfile(filepath=blend)
scene = bpy.context.scene
v = scene.webship_variants
check(len(v.groups) == 1 and v.groups[0].target and v.groups[0].target.name == "M_Floor", "group reloaded")
check([(o.name, o.material.name if o.material else None) for o in v.groups[0].options]
      == [("Original", None), ("Walnut", "M_Wood"), ("Marble", "M_Marble")], "options reloaded")
check(v.groups[0].default == 2 and [p.name for p in v.grabbable] == ["SM_Cup", "SM_Orange*"], "default and grabbable reloaded")
check("M_Marble" in bpy.data.materials, "an option material nothing wears survives the save")

# --- export
objs_before = sorted(o.name for o in bpy.data.objects)
out = os.path.join(tmp, "export")
rep = exporter.export(out, scene, lightmaps=False)
check(rep["ok"], "export ok: %s" % rep["errors"])
with open(os.path.join(out, "webship_blender.json"), encoding="utf-8") as f:
    sc = json.load(f)
va = sc.get("variants") or {}
check(vs.validate_variants(va) == [], "sidecar variants valid")
check([(g["name"], g["target"], g["default"]) for g in va.get("groups", [])] == [("Floor", "M_Floor", 2)], "group in the sidecar")
check([o["material"] for o in va["groups"][0]["options"]] == [None, "M_Wood", "M_Marble"], "options by material name: %s" % va["groups"][0]["options"])
check(va.get("grabbable") == ["SM_Cup", "SM_Orange*"], "grabbable patterns in the sidecar")
lib = va.get("library") or []
check(sorted(r["material"] for r in lib) == ["M_Marble", "M_Wood"] and all(r["object"].startswith(vs.LIBRARY_PREFIX)
      and r["prim"] == "/root/" + r["object"] for r in lib), "a swatch per option material: %s" % lib)
sides = {r["material"]: r["side_m"] for r in (rep.get("variants") or {}).get("swatches", [])}
check(abs(sides.get("M_Marble", 0) - 4.0) < 1e-3, "the swatch has the target's metres per UV unit: %s" % sides)
mrow = sc["materials"].get("M_Marble") or {}
check(mrow.get("kind") == "baked", "the procedural option material went through the material bake: %s" % mrow)
check(not any(p.startswith("/root/" + vs.LIBRARY_PREFIX) for p in sc["objects"]), "swatches are not scene objects in the sidecar")
try:
    from pxr import Usd
    st = Usd.Stage.Open(os.path.join(out, sc["usd"]))
    prims = [str(p.GetPath()) for p in st.Traverse()]
    check(any(p.startswith("/root/" + vs.LIBRARY_PREFIX) for p in prims), "the swatch is in the USD")
    check(any("M_Marble" in p for p in prims if "/_materials/" in p) or any("Marble" in p for p in prims),
          "the option material is in the USD")
except ImportError:
    print("pxr not available: USD not inspected")
check(sorted(o.name for o in bpy.data.objects) == objs_before, "the scene is as it was after the export")
check(not any(o.name.startswith(vs.LIBRARY_PREFIX) for o in bpy.data.objects), "no swatch left behind")
check(scene.webship_variants.groups[0].options[2].material == bpy.data.materials["M_Marble"], "options untouched by the bake's swaps")

# --- the headless export (export_blend.py, --factory-startup: no add-on) still finds the Variants data in the .blend
import subprocess  # noqa: E402
out2 = os.path.join(tmp, "export_headless")
r = subprocess.run([bpy.app.binary_path, "-b", "-Y", "--factory-startup", blend, "--python",
                    os.path.join(HERE, "..", "export_blend.py"), "--", "--out", out2, "--no-lightmap-uvs"],
                   capture_output=True, text=True, timeout=600)
check("WEBSHIP_BLENDER_EXPORT PASS" in r.stdout, "headless export: %s" % r.stdout[-400:])
try:
    with open(os.path.join(out2, "webship_blender.json"), encoding="utf-8") as f:
        sc2 = json.load(f)
    check([g["name"] for g in (sc2.get("variants") or {}).get("groups", [])] == ["Floor"]
          and len(sc2["variants"]["library"]) == 2, "headless export carries the variants")
except OSError as e:
    check(False, "headless sidecar: %s" % e)

print("WEBSHIP_BLENDER_TEST", "FAIL %s" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
