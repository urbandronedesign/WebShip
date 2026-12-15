"""Pure-Python tests (no bpy) for the add-on's Variants contract (webship_export/variants_spec.py) and its check in the
sidecar validator.

    python Tools/blender/tests/test_variants_spec.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", "webship_export", file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


vs = load("ws_variants_spec", "variants_spec.py")
sc = load("ws_sidecar", "sidecar.py")

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- names
check(vs.short_name("MI_Floor_Oak") == "Floor Oak", "MI_ prefix and underscores")
check(vs.short_name("M_Wall_Marble.001") == "Wall Marble", "Blender's .001 copy")
check(vs.default_group_name(None, "SM_Sofa") == "SM Sofa", "no material: the object's name")
check(vs.unique_name("Floor", ["floor", "Floor 2"]) == "Floor 3", "unique, case-insensitive")
check(vs.unique_name("Walls", ["Floor"]) == "Walls", "free name kept")

# --- the swatch's side: the target's metres per UV unit
check(vs.swatch_side_m(16.0, 4.0) == 2.0, "16 m2 over 4 UV units: 2 m per unit")
check(vs.swatch_side_m(10.0, 0.0) == 1.0, "no UV area: 1 m")
check(vs.swatch_side_m(1e6, 1e-3) == vs.SWATCH_MAX_M and vs.swatch_side_m(1e-9, 1.0) == vs.SWATCH_MIN_M, "clamped")
check(vs.swatch_side_m("x", 1) == 1.0, "garbage: 1 m")

check(vs.swatch_name(3) == "WS_MatLib_3_sw", "a swatch name ends in a letter, never in a number")

# --- the block
groups = [
    {"name": "Floor", "target": "M_Floor", "default": 2,
     "options": [{"name": "Oak", "material": None}, {"name": "Wood", "material": "M_Wood"},
                 {"name": "Wood", "material": "M_Marble"}, {"name": "", "material": "M_Floor"}]},
    {"name": "", "target": "M_Wall", "options": [{"name": "Original", "material": None}, {"name": "", "material": "M_Wood"}]},
    {"name": "No target", "target": None, "options": [{"name": "A", "material": None}, {"name": "B", "material": "M_X"}]},
    {"name": "Lonely", "target": "M_Sofa", "options": [{"name": "Original", "material": None}]},
    {"name": "Bad default", "target": "M_Bed", "default": 7, "options": [{"name": "A", "material": None}, {"name": "B", "material": "M_X"}]},
]
b = vs.sidecar_block(groups, ["SM_Cup", "", "SM_Cup", " SM_Orange* "], [{"material": "M_Wood", "object": "WS_MatLib_0_sw", "prim": "/root/WS_MatLib_0_sw"}])
check([g["name"] for g in b["groups"]] == ["Floor", "Wall", "Bad default"], "names; no-target and one-option groups dropped")
fl = b["groups"][0]
check([o["name"] for o in fl["options"]] == ["Oak", "Wood", "Wood 2", "Original"], "option names unique, blank -> Original")
check(fl["options"][3]["material"] is None, "the target picked as an option is the original")
check(fl["default"] == 2 and b["groups"][2]["default"] == 0, "default kept / clamped")
check(b["groups"][1]["options"][1]["name"] == "Wood", "blank option name -> the material's short name")
check(b["grabbable"] == ["SM_Cup", "SM_Orange*"], "patterns stripped, blank and repeated dropped")
check([s["group"] for s in b["skipped"]] == ["No target", "Lonely"], "skipped reported")
check(vs.library_materials(groups) == ["M_Wood", "M_Marble", "M_Floor", "M_X"], "library: option materials once, targetless groups out")
check(vs.validate_variants(b) == [], "the block is valid: %s" % vs.validate_variants(b))

# --- validation
check(vs.validate_variants([]) == ["variants must be an object"], "not an object")
bad = {"groups": [{"name": "", "target": None, "options": [{"name": "A"}], "default": 3}], "grabbable": [1],
       "library": [{"material": "M", "object": "Swatch"}]}
errs = vs.validate_variants(bad)
check(len(errs) == 6, "six problems: %s" % errs)
side = {"schema": sc.SCHEMA, "blender": "5.3", "scene": "S", "units": {"system": "METRIC", "scale_length": 1.0},
        "exported_at": "x", "objects": {}, "lights": {}, "materials": {}, "cameras": [], "sounds": [], "variants": bad}
check(any(e.startswith("variants.") for e in sc.validate_sidecar(side)), "the sidecar validator checks the block")
side["variants"] = b
check(sc.validate_sidecar(side) == [], "a valid block passes the sidecar validator")

print("FAIL" if fails else "PASS", "test_variants_spec: %d failure(s)" % len(fails))
sys.exit(1 if fails else 0)
