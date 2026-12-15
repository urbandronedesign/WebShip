"""Pure-Python tests (no bpy) for Tools/blender/from_webship.py: a WebShip web export back into Blender (the inverse of
usd_intake's LIGHT TABLE, the sky's turn, the ACES exposure, glass and sky-shell rules, the cameras).

    python Tools/blender/tests/test_from_webship.py
"""
import importlib.util
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("from_webship", os.path.join(HERE, "..", "from_webship.py"))
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "Plugins", "WebShip", "Content", "Python"))
try:
    from webship import usd_intake as U        # the forward table; pure at import (unreal imported lazily)
except Exception:                               # pragma: no cover - a checkout without the plugin
    U = None

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def near(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


# --- frames
check(F.gltf_to_blender([1, 2, 3]) == [1.0, -3.0, 2.0], "glTF (x, y up, z) -> Blender (x, -z, y)")

# --- lights: Unreal units -> Blender, k = per_watt
sun = F.light_row({"type": "directional", "intensity": 10.0, "direction": [0, -1, 0], "position": [0, 0, 0],
                   "source_angle": 0.7}, 1.0)
check(sun["type"] == "SUN" and near(sun["energy"], 10.0) and near(sun["angle_deg"], 0.7), "sun: lux = W/m2 at k 1, angle kept")
check(near(F.light_row({"type": "directional", "intensity": 10.0}, 2.0)["energy"], 5.0), "sun: / per_watt")
check(near(F.light_row({"type": "directional", "intensity": 1.0})["angle_deg"], F.SUN_ANGLE_DEFAULT_DEG), "sun: Unreal's default angle")
pt = F.light_row({"type": "point", "intensity": 3.0, "units": "CANDELAS", "source_radius": 0.05}, 1.0)
check(near(pt["energy"], 4 * math.pi * 3.0) and near(pt["shadow_soft_size"], 0.05), "point: W = 4 pi cd")
check(near(F.light_row({"type": "point", "intensity": 4 * math.pi, "units": "LUMENS"})["energy"], 4 * math.pi), "point: lumens -> cd -> W")
sp = F.light_row({"type": "spot", "intensity": 3.0, "units": "CANDELAS", "outer_cone": 80.0, "inner_cone": 0.0}, 1.0)
check(near(sp["energy"], 4 * math.pi * 3.0), "spot: W = 4 pi cd (Blender's spot is a masked point)")
check(near(sp["spot_size_deg"], 160.0) and near(sp["spot_blend"], 1.0), "spot: cone 2 x outer half angle; inner 0 -> blend 1")
sp2 = F.light_row({"type": "spot", "intensity": 1.0, "outer_cone": 40.0, "inner_cone": 40.0})
check(near(sp2["spot_blend"], 0.0), "spot: inner = outer -> a hard edge")
rc = F.light_row({"type": "rect", "intensity": 8.0, "units": "CANDELAS", "width": 1.2, "height": 1.9,
                  "direction": [-1, 0, 0], "up": [0, 1, 0]}, 1.0)
check(near(rc["energy"], math.pi * 8.0) and (rc["size"], rc["size_y"]) == (1.2, 1.9), "rect: W = pi cd, width x height")
check(rc["up"] == [0.0, -0.0, 1.0] or near(rc["up"][2], 1.0), "rect: up through the frame")
strip = F.light_row({"type": "rect", "intensity": 1.0, "width": 0.01, "height": 2.5, "direction": [0, -1, 0]})
check(strip["up"] is not None and strip["notes"], "rect without up: the height axis guessed and reported")
check(F.light_row({"type": "sky", "intensity": 1.0}) is None, "the sky light is the world, not a lamp")
check(F.light_row({"type": "point", "intensity": 1.0, "affects_world": False}) is None, "affects_world false: left out")
check(F.light_row({"type": "rect", "intensity": 1.0, "cast_shadows": False})["use_shadow"] is False, "cast_shadows -> use_shadow")

# --- the round trip against the forward table (usd_intake.convert_light): Blender -> Unreal -> Blender
if U is not None:
    k = 0.314
    for row in ({"type": "POINT", "power_w": 60.0, "color": [1, 1, 1], "size": 0.1},
                {"type": "SPOT", "power_w": 40.0, "color": [1, 1, 1], "size": 0.0, "spread_deg": 90.0, "spot_blend": 0.3},
                {"type": "AREA", "power_w": 25.0, "color": [1, 1, 1], "size": [1.0, 2.0]},
                {"type": "SUN", "power_w": 5.0, "color": [1, 1, 1], "size": 0.5}):
        c = U.convert_light(row, per_watt=k)
        kind = {"point": "point", "spot": "spot", "rect": "rect", "sun": "directional"}[c["kind"]]
        ue = {"type": kind, "intensity": c["intensity"], "units": c["units"].upper(),
              "outer_cone": c.get("outer_cone_deg"), "inner_cone": c.get("inner_cone_deg"),
              "width": (c.get("width_cm") or 0) / 100.0, "height": (c.get("height_cm") or 0) / 100.0, "up": [0, 1, 0]}
        back = F.light_row(ue, k)
        check(near(back["energy"], row["power_w"], 1e-4), "round trip %s: %g W -> %g %s -> %g W" % (
            row["type"], row["power_w"], c["intensity"], c["units"], back["energy"]))
        if row["type"] == "SPOT":
            check(near(back["spot_size_deg"], 90.0, 1e-4) and near(back["spot_blend"], 0.3, 1e-3),
                  "round trip spot cone and blend: %g, %g" % (back["spot_size_deg"], back["spot_blend"]))

# --- sky: the dome's turn back to Blender's, strength
check(near(F.blender_turn(140.0), 50.0), "dome 140 -> Blender 50 (quarter turn)")
if U is not None:
    for t in (-170.0, -45.0, 0.0, 33.3, 179.0):
        check(near(F.blender_turn(U.dome_rotation(t)), t, 1e-9), "turn round trip %g" % t)
s = F.sky_row({"hdri": "sky.hdr", "intensity": 2.0, "rotation_deg": 90.0}, 0.5)
check(s == {"hdri": "sky.hdr", "strength": 4.0, "turn_deg": 0.0}, "sky row: strength / per_watt, turn - 90: %r" % s)
check(F.sky_row(None) is None and F.sky_row({"intensity": 1}) is None, "no sky image: no world image")

# --- look
check(near(F.aces_exposure(0.6), 0.0), "viewer x 1/0.6 = Blender ACES 1.3 at 0")
check(near(F.aces_exposure(3.1643, 1.0), math.log2(3.1643 / 0.6)), "Vol3's viewer exposure")
check(near(F.aces_exposure(1.0, 0.5), math.log2(0.5 / 0.6)), "per_watt scales the exposure")

# --- glass and sky shells (glTF JSON)
gj = {"materials": [
    {"name": "Glass", "alphaMode": "BLEND", "pbrMetallicRoughness": {"baseColorFactor": [0.85, 0.85, 0.85, 0.5],
                                                                    "roughnessFactor": 0.0},
     "extensions": {"KHR_materials_ior": {"ior": 1.0119}}},
    {"name": "Decal", "alphaMode": "BLEND", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}},
    {"name": "Tagged", "extras": {"webship_glass": {"v": 1}}, "pbrMetallicRoughness": {}},
    {"name": "Wall", "pbrMetallicRoughness": {}},
    {"name": "Sky", "extensions": {"KHR_materials_unlit": {}}}]}
g = F.glass_materials(gj)
check(set(g) == {"Glass", "Tagged"}, "glass: constant-alpha BLEND and the export's marker, not a textured decal: %r" % sorted(g))
check(near(g["Glass"]["ior"], F.FRESNEL_IOR) and g["Glass"]["tint"] == [0.85, 0.85, 0.85], "Unreal's 1.01 IOR -> 1.5, tint = base colour")
check(F.unlit_materials(gj) == {"Sky"}, "unlit materials")

# --- cameras
cams = F.tour_cameras({"stops": [{"name": "Camera Actor", "position": [1, 2, 3], "direction": [0, 0, -1], "fov": 75}]},
                      {"floor_gltf": [0, 0.5, 0], "forward_gltf": [1, 0, 0]})
check([c["name"] for c in cams] == ["start", "Camera_Actor"], "start first, names safe: %r" % [c["name"] for c in cams])
check(near(cams[0]["location"][2], 0.5 + F.EYE_M) and cams[0]["direction"] == [1.0, -0.0, 0.0], "start at the eye over the floor")
check(cams[1]["direction"] == [0.0, 1.0, 0.0] and cams[1]["hfov_deg"] == 75.0, "glTF -Z is Blender +Y; fov kept")

# --- variants: an Unreal scene's variants.json into the Variants section (synthetic names)
names = ["M_Floor", "M_Floor_Tiles", "M_Wood", "M_Stone.001", "MI_Couch_SM_Couch", "MI_Couch_Pillow", "M_Wall"]
check(F.match_material("M_Floor", names) == ("M_Floor", []), "an exact name settles it")
check(F.match_material("M_Tile", names + ["M_Tile_A", "M_Tile_B"]) == ("M_Tile_A", ["M_Tile_B"]), "else the prefix matches, the others reported")
check(F.match_material("M_Stone", names) == ("M_Stone.001", []), "Blender's .001 copy")
check(F.match_material("MI_Couch", names) == ("MI_Couch_SM_Couch", ["MI_Couch_Pillow"]), "the exporter's per-mesh name first")
check(F.match_material("M_None", names) == (None, []), "no match")
check(F._base("/Game/A/M_Floor.M_Floor") == "M_Floor" and F._base(None) is None, "base name")
spec = {"grabbable": ["SM_Cup", "SM_Orange*", ""],
        "groups": [
            {"name": "Floor", "targets": ["/Game/A/M_Floor.M_Floor"], "default": 2,
             "options": [{"name": "Oak", "material": None}, {"name": "Linen", "material": "/Game/A/M_Linen.M_Linen"},
                         {"name": "Stone", "material": "/Game/A/M_Stone.M_Stone"},
                         {"name": "Same", "material": "/Game/A/M_Floor.M_Floor"}]},
            {"name": "Couch", "targets": ["/Game/A/MI_Couch.MI_Couch"],
             "options": [{"name": "Original", "material": None}, {"name": "Linen", "material": "/Game/A/M_Linen.M_Linen"}]},
            {"name": "Ghost", "targets": ["/Game/A/M_Ghost.M_Ghost"],
             "options": [{"name": "Original", "material": None}, {"name": "Wood", "material": "/Game/A/M_Wood.M_Wood"}]},
        ]}
mv = F.map_variants(spec, names)
check([g["name"] for g in mv["groups"]] == ["Floor"], "Floor kept; Couch left with one option, Ghost without a target")
fl = mv["groups"][0]
check(fl["target"] == "M_Floor" and [o["name"] for o in fl["options"]] == ["Oak", "Stone", "Same"], "options in order, the missing one out")
check(fl["options"][1]["material"] == "M_Stone.001" and fl["options"][2]["material"] is None, "matched; the target as an option = original")
check(fl["default"] == 1, "the default follows its option (Stone) past the missing Linen")
check([m["option"] for m in mv["missing"]] == ["Linen", "Linen"], "missing options reported, not invented")
check([s["group"] for s in mv["skipped"]] == ["Couch", "Ghost"], "skipped groups reported")
check(mv["grabbable"] == ["SM_Cup", "SM_Orange*"], "grabbable patterns copied")
check(mv["ambiguous"] == [], "no ambiguity with exact names: %s" % mv["ambiguous"])
check(F.map_variants(None, names)["groups"] == [], "no spec")
import tempfile  # noqa: E402
tmp = tempfile.mkdtemp(prefix="ws_fw_var_")
three = os.path.join(tmp, "three")
os.makedirs(three)
check(F.variants_source(three) is None, "no variants.json anywhere")
with open(os.path.join(tmp, "variants.json"), "w") as f:
    f.write("{}")
check(F.variants_source(three) == os.path.join(tmp, "variants.json"), "the project's WebShip/variants.json beside three/")
with open(os.path.join(three, "variants.json"), "w") as f:
    f.write("{}")
check(F.variants_source(three) == os.path.join(three, "variants.json"), "the export's own copy first")

print("FAIL" if fails else "PASS", "test_from_webship: %d failure(s)" % len(fails))
sys.exit(1 if fails else 0)
