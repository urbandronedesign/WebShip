"""variants_edit pure logic (no Unreal): python Tests/test_variants_edit.py -> PASS / FAIL."""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "Plugins", "WebShip", "Content", "Python"))
from webship import variants_edit as ve  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        fails.append(name)


# --- grabbable
spec = {"grabbable": ["SM_Orange*", "SM_Cup"], "groups": []}
added = ve.add_grabbable(spec, [{"label": "SM_Orange3", "meshes": ["SM_Orange"]}])
check("already covered by wildcard", added == [], str(added))
added = ve.add_grabbable(spec, [{"label": "SM_Vase_4", "meshes": ["SM_Vase_4"]}])
check("mesh name = label: one pattern", added == ["SM_Vase_4"], str(added))
added = ve.add_grabbable(spec, [{"label": "Kitchen Lamp 2", "meshes": ["SM_Lamp_01"]}])
check("label differs: mesh + sanitized label", added == ["SM_Lamp_01", "Kitchen_Lamp_2"], str(added))
check("three.js finds the label copy", ve.three_matches("Kitchen_Lamp_", "Kitchen_Lamp_2"))
added = ve.add_grabbable(spec, [{"label": "SM_Cup2", "meshes": ["SM_Cup"]}])
check("copy number ignored", added == [], str(added))

removed, kept = ve.remove_grabbable(spec, [{"label": "Kitchen Lamp 2", "meshes": ["SM_Lamp_01"]}])
check("remove exact patterns", sorted(removed) == ["Kitchen_Lamp_2", "SM_Lamp_01"] and not kept, f"{removed} {kept}")
removed, kept = ve.remove_grabbable(spec, [{"label": "SM_Orange3", "meshes": ["SM_Orange"]}])
check("wildcard kept and reported", removed == [] and kept == ["SM_Orange*"], f"{removed} {kept}")

# --- variant groups
floor = "/Game/A/Materials/M_Floor.M_Floor"
oak, marble = "/Game/A/Materials/MI_Oak.MI_Oak", "/Game/A/Materials/M_Marble.M_Marble"
spec = {"groups": []}
r = ve.add_variant_group(spec, floor, [oak])
g = spec["groups"][0]
check("new group", r["created"] and g["name"] == "Floor" and [o["material"] for o in g["options"]] == [None, oak], json.dumps(g))
r = ve.add_variant_group(spec, floor, [oak, marble, floor])
check("extend, no duplicates, target skipped", not r["created"] and r["added"] == [marble] and len(g["options"]) == 3,
      json.dumps(r))
check("short names", ve.short_name(oak) == "Oak" and ve.short_name("/Game/X/MI_Floor_Dark.MI_Floor_Dark") == "Floor Dark")

# --- target picking
one = [{"label": "Floor", "meshes": ["SM_Floor"], "materials": [floor]}]
two = [{"label": "Sofa", "meshes": ["SM_Sofa"], "materials": ["/G/MI_Sofa.MI_Sofa", "/G/M_Legs.M_Legs"]}]
t, opts, p = ve.pick_target(one, [oak, marble])
check("single material = target", t == floor and opts == [oak, marble] and not p)
t, opts, p = ve.pick_target(two, [oak])
check("several materials: asks", t is None and "2 materials" in p, p[:40])
t, opts, p = ve.pick_target(two, ["/G/MI_Sofa.MI_Sofa", oak])
check("several materials + picked target", t == "/G/MI_Sofa.MI_Sofa" and opts == [oak] and not p)

# --- undo (save keeps the previous file; undo swaps, so a second undo redoes)
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "WebShip", "variants.json")
    check("undo with nothing saved", ve.undo_last(p) is False)
    ve.save_spec(p, {"grabbable": ["A"]})
    ve.save_spec(p, {"grabbable": ["A", "B"]})
    check("undo restores previous", ve.undo_last(p) and ve.load_spec(p, None)["grabbable"] == ["A"])
    check("undo again = redo", ve.undo_last(p) and ve.load_spec(p, None)["grabbable"] == ["A", "B"])

# --- merge_groups / merge_grabbable (a Blender scene's Variants section through the USD intake): extend, never clobber
spec = {"grabbable": ["SM_Cup"], "groups": [
    {"name": "Floor", "targets": ["/Game/B/MI_Floor.MI_Floor"],
     "options": [{"name": "Oak", "material": None}, {"name": "Tiles", "material": "/Game/B/MI_Tiles.MI_Tiles"}]}]}
r = ve.merge_groups(spec, [
    {"name": "floor", "targets": ["/Game/B/MI_Floor.MI_Floor", "/Game/B/MI_Floor_0_TwoSided.MI_Floor_0_TwoSided"],
     "options": [{"name": "Original", "material": None}, {"name": "Tiles again", "material": "/Game/B/MI_Tiles.MI_Tiles"},
                 {"name": "Marble", "material": "/Game/B/MI_Marble.MI_Marble"}]},
    {"name": "Sofa", "targets": ["/Game/B/MI_Sofa.MI_Sofa"], "default": 2,
     "options": [{"name": "Velvet", "material": None}, {"name": "Linen", "material": "/Game/B/MI_Linen.MI_Linen"},
                 {"name": "Leather", "material": "/Game/B/MI_Leather.MI_Leather"}]},
    {"name": "No target", "targets": [], "options": []},
])
fl = spec["groups"][0]
check("same name (any case) extends the group", r["extended"] == {"Floor": 2} and len(spec["groups"]) == 2, str(r))
check("extended: new target added, existing names kept",
      fl["name"] == "Floor" and fl["targets"][1].endswith("MI_Floor_0_TwoSided") and fl["options"][1]["name"] == "Tiles")
check("extended: only the new option material added", [o["name"] for o in fl["options"]] == ["Oak", "Tiles", "Marble"])
sofa = spec["groups"][1]
check("a new group is appended with its options and default", r["added"] == ["Sofa"] and sofa.get("default") == 2
      and [o["name"] for o in sofa["options"]] == ["Velvet", "Linen", "Leather"])
check("no target: ignored", all(g["name"] != "No target" for g in spec["groups"]))
r2 = ve.merge_groups(spec, [{"name": "Couch", "targets": ["/Game/B/MI_Sofa.MI_Sofa"],
                             "options": [{"name": "Linen", "material": "/Game/B/MI_Linen.MI_Linen"}]}])
check("a shared target extends the group even under another name", r2 == {"added": [], "extended": {}}
      and len(spec["groups"]) == 2, str(r2))
check("merge is idempotent", ve.merge_groups(spec, [{"name": "Sofa", "targets": ["/Game/B/MI_Sofa.MI_Sofa"],
                                                    "options": sofa["options"]}]) == {"added": [], "extended": {}})
r3 = ve.merge_groups(spec, [{"name": "Walls", "targets": ["/Game/B/MI_Wall.MI_Wall"],
                             "options": [{"name": "Dark", "material": "/Game/B/MI_Dark.MI_Dark"}]}])
check("a new group gets an Original first when it has none", spec["groups"][2]["options"][0] == {"name": "Original", "material": None}
      and "default" not in spec["groups"][2], str(spec["groups"][2]))
check("grabbable: only the new patterns", ve.merge_grabbable(spec, ["SM_Cup", "SM_Orange*", " ", "SM_Orange*"]) == ["SM_Orange*"]
      and spec["grabbable"] == ["SM_Cup", "SM_Orange*"])
used = {"/Game/B/MI_Floor.MI_Floor", "/Game/B/MI_Tiles.MI_Tiles", "/Game/B/MI_Linen.MI_Linen"}
check("library: the option materials no mesh wears, once each",
      ve.library_materials(spec, used) == ["/Game/B/MI_Marble.MI_Marble", "/Game/B/MI_Leather.MI_Leather",
                                           "/Game/B/MI_Dark.MI_Dark"], str(ve.library_materials(spec, used)))
check("library: none when every option is worn", ve.library_materials({"groups": [{"options": [{"material": None}]}]}) == [])

# --- real file stays valid
vol3 = r"E:\UE5Projects\ArchvizInteriorvol3\WebShip\variants.json"
if os.path.exists(vol3):
    s = ve.load_spec(vol3, None)
    before = copy.deepcopy(s)
    ve.add_grabbable(s, [{"label": "SM_Vase_4", "meshes": ["SM_Vase_4"]}])
    check("Vol3: existing grabbable unchanged", s == before)

print("PASS" if not fails else "FAIL " + ", ".join(fails))
sys.exit(1 if fails else 0)
