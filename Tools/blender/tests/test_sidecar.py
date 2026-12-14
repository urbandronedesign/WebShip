"""Pure-Python tests (no bpy) for the sidecar schema, role mapping and prim naming.

    python Tools/blender/tests/test_sidecar.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "ws_sidecar", os.path.join(HERE, "..", "webship_export", "sidecar.py"))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- roles
check(sc.role_from_names(["Collection", "Vegetation_Trees"]) == "vegetation", "vegetation by name")
check(sc.role_from_names(["Props_Glass", "Hide_me"]) == "glass", "nearest collection wins")
check(sc.role_from_names(["Grabbable and glass"]) == "glass", "ROLES order inside one name (glass before grabbable)")
check(sc.role_from_names(["Furniture"]) == "none", "default none")
check(sc.role_from_names([]) == "none", "no collections -> none")
check(sc.normalize_role(" People ") == "people", "custom property is normalised")
check(sc.normalize_role("nonsense") is None, "unknown custom role ignored")

# --- prim names (Blender 5.x: [^A-Za-z0-9_] -> '_')
check(sc.safe_prim_name("Cube.001") == "Cube_001", "dot")
check(sc.safe_prim_name("my chair-2") == "my_chair_2", "space and dash")
check(sc.safe_prim_name("3dChair") == "_dChair", "leading digit replaced")
check(sc.safe_prim_name("3dChair", "prefix") == "_3dChair", "leading digit prefixed")
check(sc.prim_path("/root", ["A.1", "B"]) == "/root/A_1/B", "chain path")
check(sc.prim_path("/root", ["A"], "Mesh.002") == "/root/A/Mesh_002", "data prim")

# --- lamps inside instanced collections: which prim is which lamp, per placement
cands = [("/root/ceilingLamp_005/Point_001_9", "/root/ceilingLamp_005/Point_001_9/Point"),
         ("/root/ceilingLamp_005/Point_9", "/root/ceilingLamp_005/Point_9/Point")]
claimed = set()
m = sc.match_instance_lights([("Point.001", "Point"), ("Point", "Point")], cands, "/root/ceilingLamp_005", claimed)
check(m[0] == ("/root/ceilingLamp_005/Point_001_9", "/root/ceilingLamp_005/Point_001_9/Point", True),
      "numeric suffix of the USD writer matched: %s" % (m[0],))
check(m[1] == ("/root/ceilingLamp_005/Point_9", "/root/ceilingLamp_005/Point_9/Point", True),
      "a sibling named 'Point' takes the other prim, not Point.001's: %s" % (m[1],))
check(len(claimed) == 2, "each prim given once")
m = sc.match_instance_lights([("Lamp", "LampData")], [], "/root/inst", set())
check(m == [("/root/inst/Lamp", "/root/inst/Lamp/LampData", False)], "no candidate: the predicted path, found False: %s" % m)
m = sc.match_instance_lights([("A", "D")], [("/root/i/Other", "/root/i/Other/D")], "/root/i", set())
check(m[0][2] and m[0][1] == "/root/i/Other/D", "data-name-only match is the last resort")

# --- schema
good = sc.build_sidecar(
    blender="5.3.0", scene="S", units={"system": "METRIC", "scale_length": 1.0},
    exported_at="2026-12-13T00:00:00Z", usd="S.usdc",
    objects={"/root/Cube": {"role": "none", "frozen_from_rig": False}},
    lights={"sun": sc.light_entry("SUN", 3.0, (1, 1, 1), 0.5, None, "/root/sun/sun")},
    materials={"m": {"kind": "other"}},
    cameras=[{"name": "c", "active": True, "prim": "/root/c/c"}, {"name": "d", "active": False, "prim": None}],
    sounds=[{"name": "sp", "file": "audio/a.wav", "volume": 1.0, "distance_max": 10.0, "position": [0, 0, 1]}])
check(sc.validate_sidecar(good) == [], "valid sidecar passes: %s" % sc.validate_sidecar(good))
check(good["schema"] == 1, "schema 1")

bad = dict(good, schema=2)
check(any("schema" in e for e in sc.validate_sidecar(bad)), "wrong schema is caught")
bad = dict(good, objects={"x": {"role": "tree", "frozen_from_rig": 1}})
errs = sc.validate_sidecar(bad)
check(len(errs) >= 3, "bad prim key / role / bool caught: %s" % errs)
bad = dict(good, cameras=[{"name": "d", "active": False}, {"name": "c", "active": True}])
check(any("active camera" in e for e in sc.validate_sidecar(bad)), "active camera must be first")
bad = dict(good, materials={"m": {"kind": "glossy"}})
check(any("kind" in e for e in sc.validate_sidecar(bad)), "unknown material kind caught")

# --- material kinds written by the bake (material_bake.py)
mats = {
    "keep": {"kind": "principled", "prim": "/root/_materials/keep"},
    "wall": {"kind": "baked", "mode": "uv", "prim": "/root/_materials/wall",
             "textures": {"base_color": "textures/wall_0123456789_base_color.png",
                          "normal": "textures/wall_0123456789_normal.png"},
             "constants": {"metallic": 0.0, "roughness": 1.0}},
    "flat": {"kind": "baked", "mode": "uv", "prim": "/root/_materials/flat", "textures": {},
             "constants": {"base_color": [0.5, 0.5, 0.5]}},
    "plastic": {"kind": "baked", "mode": "uv", "prim": "/root/_materials/plastic_i1",
                "variants": [{"pass_index": 1, "textures": {}, "constants": {"base_color": [1, 0, 0]}},
                             {"pass_index": 2, "textures": {}, "constants": {"base_color": [0, 1, 0]}}]},
    "dirt": {"kind": "baked", "mode": "mesh", "prim": None, "atlases": ["Box21"]},
    "smoke": {"kind": "fallback", "prim": "/root/_materials/smoke", "reason": "volume-only or empty surface",
              "constants": {"base_color": [0.8, 0.8, 0.8]}},
    "nobake": {"kind": "other", "prim": "/root/_materials/nobake"},
}
atl = [{"mesh": "Box21", "resolution": 1024, "textures": {"base_color": "textures/Box21_ab_base_color.png"}},
       {"mesh": "Broken", "error": "RuntimeError: x"}]
ok = dict(good, materials=mats, material_atlases=atl)
check(sc.validate_sidecar(ok) == [], "baked / fallback / atlases pass: %s" % sc.validate_sidecar(ok))
for label, m in (("fallback without a reason", {"kind": "fallback"}),
                 ("baked with nothing", {"kind": "baked", "mode": "uv"}),
                 ("absolute texture path", {"kind": "baked", "textures": {"base_color": "C:/x/y.png"}}),
                 ("backslash texture path", {"kind": "baked", "textures": {"base_color": "textures\\baked\\y.png"}}),
                 ("unknown channel", {"kind": "baked", "textures": {"sheen": "textures/y.png"}})):
    errs = sc.validate_sidecar(dict(good, materials={"m": m}))
    check(errs, "%s is caught" % label)
errs = sc.validate_sidecar(dict(good, material_atlases=[{"mesh": "A", "textures": {"base_color": "/abs.png"}}]))
check(errs, "atlas with an absolute path is caught")
check(sc.validate_material("x", {"kind": "baked", "variants": [{"textures": {}}]}) == [],
      "variants alone are a texture set")
# --- optional additions (after schema 1 shipped): stats, per-object numbers, camera pose, material opacity
check(sc.normalize_flag(1) is True and sc.normalize_flag("Yes") is True and sc.normalize_flag("off") is False
      and sc.normalize_flag(None) is None and sc.normalize_flag("maybe") is None, "mirror_ok flag values")
check(sc.mirror_ok_from_names(["Props", "Mirror_OK pairs"]) and not sc.mirror_ok_from_names(["Props"]), "mirror_ok in a collection name")
check(sc.opacity_entry(0.4) == {"constant": 0.4} and sc.opacity_entry() == {"constant": 1.0}
      and sc.opacity_entry(texture="textures/a.png", vmin=0.0, vmean=0.5) == {"texture": "textures/a.png", "min": 0.0, "mean": 0.5},
      "opacity_entry shapes")
check(sc.opacity_value({"constant": 0.2}) == 0.2 and sc.opacity_value({"texture": "t.png", "min": 0, "mean": 0.6}) == 0.6
      and sc.opacity_value(None, {"opacity": 0.5}) == 0.5 and sc.opacity_value(None) == 1.0 and sc.opacity_value("junk") == 1.0,
      "opacity_value: constant, map mean, legacy constants, opaque")
rich = sc.build_sidecar(
    blender="5.3.0", scene="S", units={"system": "METRIC", "scale_length": 1.0},
    exported_at="2026-12-13T00:00:00Z", usd="S.usdc",
    objects={"/root/Cube": {"role": "none", "frozen_from_rig": False, "mirrored": True, "mirror_ok": True,
                            "triangles": 12, "position_m": [1, 2, 3], "bounds_m": [2, 2, 2]}},
    lights={}, materials={"glass": {"kind": "baked", "textures": {}, "opacity": {"constant": 0.3}},
                          "leaf": {"kind": "baked", "textures": {"opacity": "textures/leaf_opacity.png"},
                                   "opacity": {"texture": "textures/leaf_opacity.png", "min": 0.0, "mean": 0.6}}},
    cameras=[{"name": "c", "active": True, "prim": None, "position_m": [0, -8, 2], "rotation_deg": [80, 0, 15]}], sounds=[],
    stats={"meshes_unique": 1, "triangles_unique": 12, "triangles_placed": 12, "placed_copies": 1,
           "blocks": {"Cube": {"kind": "mesh", "triangles": 12, "copies": 1}}})
# --- transmission (optional): a Principled's Transmission Weight, a baked Glass BSDF = 1
check(sc.transmission_entry(0.0) is None and sc.transmission_entry(None) is None, "no transmission -> not written")
check(sc.transmission_entry(0.75) == 0.75 and sc.transmission_entry(3) == 1.0, "transmission clamped to 0..1")
check(sc.transmission_entry(0.0, linked=True) == 1.0, "a linked transmission counts as glass")
rich["materials"]["glass"]["transmission"] = 1.0
check(sc.validate_sidecar(rich) == [], "a sidecar with every new optional field validates: %s" % sc.validate_sidecar(rich))
check(sc.validate_sidecar(good) == [] and "stats" not in good, "an old sidecar (none of them) still validates")
import copy
for label, edit in (("mirrored not a bool", lambda d: d["objects"]["/root/Cube"].update(mirrored="yes")),
                    ("position_m of two numbers", lambda d: d["objects"]["/root/Cube"].update(position_m=[1, 2])),
                    ("negative triangles", lambda d: d["objects"]["/root/Cube"].update(triangles=-1)),
                    ("camera rotation_deg of strings", lambda d: d["cameras"][0].update(rotation_deg=["a", 0, 0])),
                    ("opacity out of range", lambda d: d["materials"]["glass"].update(opacity={"constant": 2})),
                    ("opacity map with an absolute path", lambda d: d["materials"]["leaf"].update(
                        opacity={"texture": "/abs.png", "min": 0, "mean": 0})),
                    ("transmission out of range", lambda d: d["materials"]["glass"].update(transmission=1.5)),
                    ("stats without a count", lambda d: d["stats"].pop("triangles_placed"))):
    d = copy.deepcopy(rich)
    edit(d)
    check(sc.validate_sidecar(d), "%s is caught" % label)

bad = {k: v for k, v in good.items() if k != "units"}
check(any("units" in e for e in sc.validate_sidecar(bad)), "missing key caught")

# --- world (optional): what the scene's world lights with (usd_intake.blender_sky reads it, Docs/PLAN_BLENDER_BAKE.md 6c)
w = sc.world_entry("color", (0.05, 0.06, 0.08, 1.0), 2.0)
check(w == {"kind": "color", "color": [0.05, 0.06, 0.08], "strength": 2.0, "hdri": None, "rotation_deg": 0.0}, "world colour row: %s" % w)
check(sc.validate_sidecar(dict(good, world=w)) == [], "a sidecar with a world validates")
check(sc.validate_sidecar(dict(good, world=sc.world_entry("hdri", (1, 1, 1), 1.0, "C:/sky.hdr", 90))) == [], "an HDRI world validates")
check(sc.validate_sidecar(dict(good, world={"kind": "hdri", "color": [1, 1, 1], "strength": 1})), "an HDRI world without its path is caught")
check(sc.validate_sidecar(dict(good, world={"kind": "sky"})), "an unknown world kind is caught")
try:
    sc.world_entry("nope")
    check(False, "world_entry refuses an unknown kind")
except ValueError:
    pass

# --- lightmaps (optional, Docs/PLAN_BLENDER_BAKE.md C1): the wsLightmap rows the intake uses as lightmap channels
lmrow = {"mesh": "Cube.001", "res": 64, "res_min": 32, "uv_area": 0.41, "uv_sets": ["wsLightmap", "st"], "channel": 1}
lmb = {"uv_set": "wsLightmap", "margin_texels": 2, "meshes": {"Cube_001": lmrow}, "failed": {"Plane": "why"}}
check(sc.validate_sidecar(dict(good, lightmaps=lmb)) == [], "a sidecar with lightmaps validates: %s"
      % sc.validate_sidecar(dict(good, lightmaps=lmb)))
check(sc.validate_sidecar(good) == [], "a sidecar without lightmaps still validates (schema 1 readers)")
for label, bad_row in (("res_min over res", dict(lmrow, res_min=128)), ("res not an int", dict(lmrow, res="64")),
                       ("no area", dict(lmrow, uv_area=0)), ("uv_sets without wsLightmap", dict(lmrow, uv_sets=["st"]))):
    check(sc.validate_lightmaps(dict(lmb, meshes={"Cube_001": bad_row})), "lightmaps: %s is caught" % label)
check(sc.validate_lightmaps({"uv_set": "wsLightmap", "meshes": []}), "lightmaps: meshes must be an object")
check(sc.build_sidecar(blender="5.3", scene="S", units={}, exported_at="t", usd="S.usdc", objects={}, lights={},
                       materials={}, cameras=[], sounds=[], lightmaps=lmb)["lightmaps"] is lmb, "build_sidecar carries it")

# --- render (optional): the scene's Cycles render settings, what the light bake's preset "scene" uses
class _Cy:
    samples, use_adaptive_sampling, adaptive_threshold, adaptive_min_samples = 1024, True, 0.01, 256
    use_denoising, denoiser, device = True, "OPENIMAGEDENOISE", "GPU"
    max_bounces, diffuse_bounces, glossy_bounces, transmission_bounces, volume_bounces = 16, 8, 8, 16, 0
    transparent_max_bounces, sample_clamp_direct, sample_clamp_indirect = 32, 0.0, 10.0
    caustics_reflective, caustics_refractive, blur_glossy = True, True, 1.0


rr = sc.render_row(_Cy(), compute_type="optix")
check(rr["samples"] == 1024 and rr["diffuse_bounces"] == 8 and rr["sample_clamp_indirect"] == 10.0
      and rr["compute_type"] == "OPTIX" and "use_fast_gi" not in rr, "render_row reads what the version has: %s" % rr)
check(sc.render_row(_Cy(), "NONE")["compute_type"] is None, "compute type NONE: none")
check(sc.validate_sidecar(dict(good, render=rr)) == [], "a sidecar with render validates: %s"
      % sc.validate_sidecar(dict(good, render=rr)))
check(any("render.samples" in e for e in sc.validate_sidecar(dict(good, render=dict(rr, samples=0)))),
      "render.samples 0 is refused")
check(set(sc.LIGHT_PATH_KEYS) < set(sc.RENDER_KEYS), "the light paths are render keys")

# --- look (optional, Docs/PLAN_BLENDER_BAKE.md L1): how Blender displays the scene + the display LUT (look.py)
lut = {"file": "look_lut.png", "size": 65, "shaper": {"kind": "log2", "lo": -15.0, "hi": 9.0}, "encoding": "srgb8",
       "layout": "x = r + N b, y = g (top row g = 0)", "includes_exposure": False}
lookrow = {"view_transform": "Standard", "look": "None", "exposure": 0.0, "gamma": 1.0, "display_device": "sRGB",
           "use_curve_mapping": False, "curve": None, "white_balance": None, "film_transparent": True,
           "compositor": {"used": False, "tree": "Compositing Nodetree", "glare": [{"name": "Glare", "type": "Fog Glow"}],
                          "not_reproduced": ["CompositorNodeBlur"]}, "lut": lut}
check(sc.validate_sidecar(dict(good, look=lookrow)) == [], "a sidecar with a look validates: %s"
      % sc.validate_sidecar(dict(good, look=lookrow)))
check(sc.validate_look(dict(lookrow, lut=None)) == [], "a look without its LUT (bake failed) validates")
curve = {"black_level": [0, 0, 0], "white_level": [1, 1, 1], "curves": [[[0, 0], [1, 1]]] * 4}
check(sc.validate_look(dict(lookrow, use_curve_mapping=True, curve=curve)) == [], "a look with curves validates")
check(sc.validate_look(dict(lookrow, white_balance={"temperature": 5000, "tint": 3})) == [], "white balance validates")
for label, bad_look in (("no view transform", dict(lookrow, view_transform="")),
                        ("gamma 0", dict(lookrow, gamma=0)),
                        ("exposure a string", dict(lookrow, exposure="1")),
                        ("curves on without points", dict(lookrow, use_curve_mapping=True, curve=None)),
                        ("three curves", dict(lookrow, use_curve_mapping=True, curve=dict(curve, curves=curve["curves"][:3]))),
                        ("white balance without tint", dict(lookrow, white_balance={"temperature": 5000})),
                        ("compositor missing", dict(lookrow, compositor=None)),
                        ("absolute LUT path", dict(lookrow, lut=dict(lut, file="C:/x.png"))),
                        ("shaper upside down", dict(lookrow, lut=dict(lut, shaper={"kind": "log2", "lo": 9, "hi": -15}))),
                        ("LUT size 1", dict(lookrow, lut=dict(lut, size=1))),
                        ("unknown encoding", dict(lookrow, lut=dict(lut, encoding="f16")))):
    check(sc.validate_look(bad_look), "look: %s is caught" % label)
check(sc.validate_sidecar(dict(good, look=dict(lookrow, gamma=-1))), "validate_sidecar checks the look")
check(sc.build_sidecar(blender="5.3", scene="S", units={}, exported_at="t", usd="S.usdc", objects={}, lights={},
                       materials={}, cameras=[], sounds=[], look=lookrow)["look"] is lookrow, "build_sidecar carries the look")
check("look" not in good, "no look unless given (schema 1 readers)")

print("WEBSHIP_SIDECAR_TEST", "FAIL %d" % len(fails) if fails else "PASS")
sys.exit(1 if fails else 0)
