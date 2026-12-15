"""The pure parts of webship/usd_intake.py (the Blender USD intake, Docs/PLAN_BLENDER.md B1), no Unreal. Run with the
engine Python:

    python Tests/test_usd_intake.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.path.insert(0, str(ROOT / "Tools"))

from webship import usd_intake as ui  # noqa: E402


def quad(u0, v0, u1, v1, size_cm=100.0):
    """Two triangles: UV [u0,u1] x [v0,v1], a size_cm square in 3D."""
    s = size_cm
    return ([(u0, v0, u1, v0, u1, v1), (u0, v0, u1, v1, u0, v1)],
            [(0, 0, 0, s, 0, 0, s, s, 0), (0, 0, 0, s, s, 0, 0, s, 0)])


def test_name_and_paths():
    assert ui.name_for(r"C:\x\classroom.usdc") == "Classroom"
    assert ui.name_for("my scene-v2.usd") == "My_scene_v2"
    assert ui.name_for("---.usda") == "Scene"
    assert ui.default_paths("Classroom") == ("/Game/Maps/Classroom", "/Game/Blender/Classroom")


def test_folders():
    assert ui.folder_for([]) == "Blender"
    assert ui.folder_for(["classroom", "furniture", "chair"]) == "Blender/classroom/furniture/chair"
    assert ui.folder_for(["a/b", " "]) == "Blender/a_b/_"     # a slash would make another folder level


def test_unique_labels():
    assert ui.unique_labels(["chair", "desk", "chair", "chair"]) == ["chair", "desk", "chair_2", "chair_3"]
    # a generated name never collides with a real one
    assert ui.unique_labels(["a", "a", "a_2"]) == ["a", "a_3", "a_2"]


def test_actor_role():
    assert ui.actor_role(["PointLightComponent", "LightComponentBase", "SceneComponent"]) == "keep"
    assert ui.actor_role(["CineCameraComponent", "CameraComponent"]) == "keep"
    assert ui.actor_role(["SkeletalMeshComponent", "StaticMeshComponent"]) == "keep"
    assert ui.actor_role(["InstancedStaticMeshComponent", "StaticMeshComponent", "SceneComponent"]) == "flatten"
    assert ui.actor_role(["SceneComponent"]) == "drop"
    assert ui.actor_role([]) == "drop"


def test_uv0_state():
    uvs, pos = quad(0, 0, 1, 1)
    assert ui.uv0_state(uvs, pos) == "ok"
    assert ui.uv0_state([], []) == "none"
    # a Blender mesh with no UV map: every UV at (0, 0)
    z = [(0.0,) * 6] * 2
    assert ui.uv0_state(z, pos) == "collapsed"
    # mostly collapsed (3 of 4 real triangles flat): collapsed; one flat of four: ok
    uvs2, pos2 = quad(0, 0, 1, 1)
    assert ui.uv0_state(uvs2[:1] + z + [(0.5,) * 6], pos2 + pos2) == "collapsed"
    assert ui.uv0_state(uvs2 + uvs2[:1] + [(0.5,) * 6], pos2 + pos2) == "ok"
    # degenerate 3D triangles do not count: a flat UV on a zero-area triangle is not a missing UV map
    deg = (0, 0, 0, 0, 0, 0, 0, 0, 0)
    assert ui.uv0_state(uvs2 + [(0.0,) * 6] * 3, pos2 + [deg] * 3) == "ok"
    assert ui.uv0_state([(float("nan"), 0, 1, 0, 1, 1)], pos[:1]) == "collapsed"


def test_lightmap_res():
    assert ui.lightmap_res(0) == 64
    assert ui.lightmap_res(1) == 64          # 16 texels
    assert ui.lightmap_res(100) == 128       # 160 -> nearest power of 2 (128 * 1.41 = 181 > 160)
    assert ui.lightmap_res(400) == 256       # 320
    assert ui.lightmap_res(1e6) == 1024      # capped
    assert ui.surface_m2(quad(0, 0, 1, 1, size_cm=100)[1]) == 1.0


def test_lightmap_channel():
    assert ui.lightmap_channel(0) == 1
    assert ui.lightmap_channel(1) == 1
    assert ui.lightmap_channel(2) == 2       # never over a second texture UV set


def test_replace_files():
    files = ui.replace_files(os.path.join("P", "Proj"), "/Game/Maps/Classroom", "/Game/Blender/Classroom")
    c = os.path.join("P", "Proj", "Content")
    assert files == [os.path.join(c, "Maps", "Classroom.umap"), os.path.join(c, "Maps", "Classroom_BuiltData.uasset"),
                     os.path.join(c, "Blender", "Classroom")], files
    for bad in (("/Game/Maps/X", "/Game"), ("/Game/Maps/X", "/Game/Blender"), ("/Engine/X", "/Game/Blender/X"),
                ("/Game/Maps/X", "/Game/TM/X")):
        try:
            ui.replace_files("P", *bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_proof_problems():
    saved = {"static_mesh_actors": 192, "lightmap_ready": 94}
    assert ui.proof_problems(saved, {"static_mesh_actors": 192, "lightmap_ready": 94, "mesh_components_left": 0}) == []
    # spike SB1: the map on disk was empty
    p = ui.proof_problems(saved, {"static_mesh_actors": 0, "lightmap_ready": 0})
    assert any("no StaticMeshActor" in x for x in p) and any("lightmap" in x for x in p), p
    assert ui.proof_problems(saved, {"static_mesh_actors": 190, "lightmap_ready": 94})
    assert ui.proof_problems(saved, {"static_mesh_actors": 192, "lightmap_ready": 94, "mesh_components_left": 3})
    assert ui.share(94, 96) == 0.9792 and ui.share(1, 0) == 0.0


def test_cli_blend_hook():
    """The .blend route (step 6): no Blender at the given path is a clear FileNotFoundError, never a silent fallback."""
    import blender_intake
    try:
        blender_intake.export_from_blender("scene.blend", "out", blender_exe="no-such-blender.exe")
    except FileNotFoundError as e:
        assert "Blender" in str(e)
    else:
        raise AssertionError("export_from_blender returned")


# ---------------------------------------------------------------- the sidecar: lights, roles, sounds

import json  # noqa: E402
import math  # noqa: E402
import tempfile  # noqa: E402


def near(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


def test_light_table_scene():
    """LIGHT TABLE, 'scene' units: Blender watts as lumens (glTF-IO COMPAT: W / 4pi candela), W/m2 as lux."""
    p = ui.convert_light({"type": "POINT", "power_w": 60.0, "color": [1.0, 0.88878, 0.755245], "size": 0.08})
    assert p["kind"] == "point" and p["units"] == "lumens" and near(p["intensity"], 60.0)
    assert near(p["peak_cd"], 60 / (4 * math.pi)) and near(p["source_radius_cm"], 8.0)
    assert p["color"] == [255, 242, 225], p["color"]            # the byte values Unreal's own importer wrote for it
    assert 100.0 <= p["attenuation_cm"] <= 10000.0
    s = ui.convert_light({"type": "SUN", "power_w": 3.0, "color": [1, 1, 1], "size": 0.5})
    assert s["kind"] == "sun" and s["units"] == "lux" and near(s["intensity"], 3.0) and near(s["source_angle_deg"], 0.5)
    r = ui.convert_light({"type": "AREA", "power_w": 1963.495361, "color": [1, 1, 1], "size": [0.75, 8.3]})
    assert r["kind"] == "rect" and near(r["intensity"], 1963.495361) and near(r["width_cm"], 75.0) \
        and near(r["height_cm"], 830.0)
    sq = ui.convert_light({"type": "AREA", "power_w": 10, "color": [1, 1, 1], "size": 0.5})
    assert near(sq["width_cm"], 50.0) and near(sq["height_cm"], 50.0), "a square / disk light has one size"


def test_light_table_spec():
    """'spec' = x683 (glTF-IO PBR_WATTS_TO_LUMENS): 1 W/m2 -> 683 lux, a 60 W point -> 40 980 lm = 3 261 cd."""
    assert ui.WATTS_TO_LUMENS == {"scene": 1.0, "spec": 683.0}
    s = ui.convert_light({"type": "SUN", "power_w": 1.0, "color": [1, 1, 1], "size": 0.5}, "spec")
    assert near(s["intensity"], 683.0)
    p = ui.convert_light({"type": "POINT", "power_w": 60.0, "color": [1, 1, 1], "size": 0.08}, "spec")
    assert near(p["intensity"], 60 * 683) and near(p["peak_cd"], 60 * 683 / (4 * math.pi))
    assert p["attenuation_cm"] == 10000.0, "a 3 000 cd lamp's radius is capped"
    try:
        ui.convert_light({"type": "POINT", "power_w": 1, "color": [1, 1, 1]}, "photometric")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown convention was accepted")


def test_light_spot_keeps_the_candela():
    """Unreal spreads a spot's lumens over its cone, Blender does not: the lumens are scaled so the candela matches."""
    row = {"type": "SPOT", "power_w": 100.0, "color": [1, 1, 1], "size": 0.05, "spread_deg": 90.0, "spot_blend": 0.0}
    for units, k in (("scene", 1.0), ("spec", 683.0)):
        c = ui.convert_light(row, units)
        half = 45.0
        ue_cd = c["intensity"] / (2 * math.pi * (1 - math.cos(math.radians(half))))   # Unreal's lumens -> candela
        assert near(ue_cd, 100 * k / (4 * math.pi)), (units, ue_cd)
        assert near(c["outer_cone_deg"], 45.0) and near(c["inner_cone_deg"], 45.0), "no blend = a hard edge"
    soft = ui.convert_light({**row, "spot_blend": 0.5})
    # Blender's smooth edge: cosine of the angle from cos(half) up by (1 - cos(half)) x blend
    assert near(math.cos(math.radians(soft["inner_cone_deg"])), math.cos(math.radians(45)) + (1 - math.cos(math.radians(45))) / 2)
    wide = ui.convert_light({**row, "spread_deg": 179.0})
    assert wide["outer_cone_deg"] == 80.0, "Unreal's outer cone stops at 80 degrees"


def test_light_scale_sun_matched():
    """sun_matched: lumens = W x webship_sun / blender_sun; Blender's sun lands on WebShip's sun, every lamp keeps its ratio."""
    rows = {"sun": {"type": "SUN", "power_w": 1.0}, "lamp": {"type": "POINT", "power_w": 60.0}}
    sc = ui.light_scale("sun_matched", rows, 3.14)
    assert near(sc["per_watt"], 3.14) and sc["blender_sun_w_m2"] == 1.0 and sc["fallback"] is None
    sun = ui.convert_light(rows["sun"] | {"color": [1, 1, 1], "size": 0.5}, "sun_matched", sc["per_watt"])
    assert near(sun["intensity"], 3.14), "Blender's sun is WebShip's sun"
    lamp = ui.convert_light(rows["lamp"] | {"color": [1, 1, 1], "size": 0.1}, "sun_matched", sc["per_watt"])
    assert near(lamp["intensity"], 60 * 3.14)
    # the ratio lamp : sun is the SPEC (683) one, whatever the scale
    spec_sun = ui.convert_light(rows["sun"] | {"color": [1, 1, 1], "size": 0.5}, "spec")["intensity"]
    spec_lamp = ui.convert_light(rows["lamp"] | {"color": [1, 1, 1], "size": 0.1}, "spec")["intensity"]
    assert near(lamp["intensity"] / sun["intensity"], spec_lamp / spec_sun)
    # a brighter Blender sun dims the lamps against it: lumens = W x 3.14 / S
    sc4 = ui.light_scale("sun_matched", {"sun": {"type": "SUN", "power_w": 4.0}}, 3.14)
    assert near(sc4["per_watt"], 3.14 / 4.0)
    assert ui.light_scale("sun_matched", {"a": {"type": "SUN", "power_w": 2.0}, "b": {"type": "SUN", "power_w": 5.0}}, 3.14)["blender_sun_w_m2"] == 5.0
    # no sun in the .blend: the documented reference (3 W/m2), reported
    nos = ui.light_scale("sun_matched", {"lamp": rows["lamp"]}, 3.14)
    assert nos["fallback"] == "no_sun" and nos["blender_sun_w_m2"] == ui.REFERENCE_SUN_W_M2 and near(nos["per_watt"], 3.14 / 3.0)
    # a preset with no sun (night, 0): WebShip's default sun, not a zero that would switch every lamp off
    night = ui.light_scale("sun_matched", rows, 0.0)
    assert near(night["per_watt"], ui.WEBSHIP_SUN_LUX) and night["fallback"] == "no_webship_sun"
    # the explicit options
    assert ui.light_scale("spec", rows, 3.14)["per_watt"] == 683.0 and ui.light_scale("scene", rows, 3.14)["per_watt"] == 1.0
    assert ui.LIGHT_UNITS_DEFAULT == "sun_matched"
    try:
        ui.light_scale("lumens", rows)
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown convention was accepted")
    try:
        ui.convert_light(rows["lamp"] | {"color": [1, 1, 1]}, "sun_matched")
    except ValueError:
        pass
    else:
        raise AssertionError("sun_matched converted without its scale")


def test_light_colour_over_one_goes_into_the_intensity():
    c = ui.convert_light({"type": "POINT", "power_w": 10.0, "color": [2.0, 1.0, 0.5], "size": 0.1})
    assert c["color"][0] == 255 and near(c["intensity"], 20.0), c
    assert ui.srgb8(0) == 0 and ui.srgb8(1) == 255 and ui.srgb8(0.5) == 188 and ui.srgb8(7) == 255


def test_prim_candidates_and_light_match():
    """The importer files a light under Blender/<stage>/<ancestor prims> with the DATA prim as its label."""
    parts = ["classroom", "root", "ceilingLamp_005", "Point_001_9"]
    assert ui.match_prim(parts, "Point", {"/root/ceilingLamp_005/Point_001_9/Point"}) == "/root/ceilingLamp_005/Point_001_9/Point"
    # a counter the importer added on a component name ('blackBoard_light_0' is the prim 'blackBoard_light')
    assert ui.match_prim(["classroom", "root", "blackBoard_light_0"], "Area_003", {"/root/blackBoard_light/Area_003"}) \
        == "/root/blackBoard_light/Area_003"
    assert ui.match_prim(["classroom", "root", "x"], "Y", {"/root/other/Y"}) is None
    # the real counter of a prim is not stripped when the raw name matches
    assert ui.match_prim(["s", "root", "lamp_2"], "L", {"/root/lamp_2/L", "/root/lamp/L"}) == "/root/lamp_2/L"
    rows = {f"ceilingLamp{sfx}/Point.001": {"prim": f"/root/ceilingLamp{sfx}/Point_001_9/Point",
                                           "xform": f"/root/ceilingLamp{sfx}/Point_001_9"} for sfx in ("", "_001", "_002")}
    rows["sun"] = {"prim": "/root/sun/sun", "xform": "/root/sun"}
    rows["ghost"] = {"prim": "/root/ghost/ghost", "xform": "/root/ghost"}
    actors = [(f"a{i}", ["classroom", "root", f"ceilingLamp{sfx}", "Point_001_9"], "Point")
              for i, sfx in enumerate(("", "_001", "_002"))]
    actors.append(("sunA", ["classroom", "root", "sun_0"], "sun"))
    actors.append(("stray", ["classroom", "root", "mystery"], "Spot"))
    m = ui.match_lights(actors, rows)
    assert m["pairs"] == {"a0": "ceilingLamp/Point.001", "a1": "ceilingLamp_001/Point.001",
                          "a2": "ceilingLamp_002/Point.001", "sunA": "sun"}, m["pairs"]
    assert m["actors_without_row"] == ["stray"] and m["rows_without_actor"] == ["ghost"], m


def test_role_for_parts():
    objects = {"/root/desk": {"role": "grabbable"}, "/root/trees": {"role": "vegetation"},
               "/root/trees/leaf": {"role": "none"}, "/root/hall": {"role": "none"}}
    assert ui.role_for_parts(["classroom", "root", "desk"], objects) == ("grabbable", "/root/desk")
    # a mesh prim below the object's Xform takes the object's role
    assert ui.role_for_parts(["classroom", "root", "desk", "Cube_001"], objects) == ("grabbable", "/root/desk")
    # the nearest object wins (the longer path)
    assert ui.role_for_parts(["classroom", "root", "trees", "leaf", "m"], objects) == ("none", "/root/trees/leaf")
    assert ui.role_for_parts(["classroom", "root", "trees_0", "m"], objects)[0] == "vegetation", "importer counter"
    assert ui.role_for_parts(["classroom", "root", "desk_0"], objects) == ("grabbable", "/root/desk"), "a mesh named desk_0"
    assert ui.role_for_parts(["classroom", "root", "ceilingLamp", "Circle_006_3"], {"/root/ceilingLamp": {"role": "glass"}}) \
        == ("glass", "/root/ceilingLamp"), "an instance's mesh takes the placement's role"
    assert ui.role_for_parts(["classroom", "root", "unknown"], objects) == (None, None)
    assert set(ui.ROLES) == {"hide", "glass", "vegetation", "people", "grabbable", "backdrop"}


def test_sound_plan():
    sounds = [{"name": "Rain", "file": "audio/rain.wav", "volume": 0.5, "distance_max": 12.0,
               "position": [100, 100, 100], "position_m": [1.0, 2.0, 3.0], "pitch": 1.0},
              {"name": "Rain2", "file": "audio/rain.wav", "volume": 1.0, "distance_max": 3.4e38,
               "position_m": [0, 0, 0]},
              {"name": "Bell", "file": "audio/Rain.WAV.mp3", "volume": 2.0, "distance_max": 2000,
               "position_m": [-1, -2, 0.5]},
              {"name": "Mute", "file": None, "volume": 1.0, "distance_max": 5, "position_m": [0, 0, 0]}]
    rows = ui.sound_plan(sounds)
    assert [r["id"] for r in rows] == ["rain", "rain", "Rain_WAV", None], [r["id"] for r in rows]
    assert rows[0]["file"] == "audio/rain.wav" and rows[1]["file"] == "audio/rain.wav", "one copy for two speakers"
    assert rows[2]["file"] == "audio/Rain_WAV.mp3" and rows[3]["file"] is None
    assert rows[0]["position_cm"] == [100.0, -200.0, 300.0], "metres -> cm, Blender Y flips to Unreal's"
    assert rows[0]["volume"] == 0.5 and rows[0]["radius_m"] == 12.0
    assert rows[1]["radius_m"] == 15.0, "Blender's unset distance_max (3.4e38): the viewer's default radius"
    assert rows[2]["radius_m"] == 15.0, "beyond 1 km is not a radius"
    assert ui.blender_to_ue_cm([2.576, -4.466, 1.094]) == [257.6, 446.6, 109.4]


def test_sound_rows_are_effects_rows():
    """The speaker anchor goes through the same audio_row as Twinmotion's emitters, in the glTF frame the viewer uses."""
    from webship import effects, tmsounds
    row = ui.sound_plan([{"name": "Rain", "file": "audio/rain.wav", "volume": 0.5, "distance_max": 12.0,
                          "position_m": [1.0, 2.0, 3.0]}])[0]
    a = effects.blender_anchor(row)
    assert a["kind"] == "audio" and a["source"] == "blender" and a["loc"] == [100.0, -200.0, 300.0]
    j = tmsounds.audio_row(a, a["sound_row"], effects.to_gltf(*a["loc"]), 0.0)
    assert j["position"] == [1.0, 3.0, -2.0], j["position"]       # (X, Z, Y)/100 of the Unreal point, as every anchor
    assert j["file"] == "audio/rain.wav" and j["volume"] == 0.5 and j["radius_m"] == 12.0 and j["loop"] is True
    assert j["source"] == "blender" and j["name"] == "Rain" and j["sound"] == "rain"
    # attach_sounds leaves a speaker alone: no .tm, no Twinmotion cache
    with tempfile.TemporaryDirectory() as d:
        out = effects.attach_sounds([a], {}, d)
        assert a["sound_row"]["file"] == "audio/rain.wav" and out["no_asset"] == [] and out["missing"] == []
    # write_json keeps it; a speaker with no sound stays in the file with file null
    mute = effects.blender_anchor(ui.sound_plan([{"name": "Mute", "file": None, "position_m": [0, 0, 0]}])[0])
    with tempfile.TemporaryDirectory() as d:
        path = effects.write_json(d, [a, mute], {"entries": {}})
        data = json.load(open(path))
        assert [x["name"] for x in data["audio"]] == ["Rain", "Mute"] and data["audio"][1]["file"] is None


def test_load_sidecar():
    with tempfile.TemporaryDirectory() as d:
        usd = os.path.join(d, "scene.usdc")
        assert ui.load_sidecar(usd) == (None, None)
        with open(os.path.join(d, ui.SIDECAR_NAME), "w") as f:
            json.dump({"schema": 1, "lights": {}}, f)
        path, data = ui.load_sidecar(usd)
        assert path.endswith(ui.SIDECAR_NAME) and data["schema"] == 1
        with open(os.path.join(d, ui.SIDECAR_NAME), "w") as f:
            json.dump({"schema": 2}, f)
        try:
            ui.load_sidecar(usd)
        except ValueError as e:
            assert "schema" in str(e)
        else:
            raise AssertionError("a newer schema was read")


def test_sidecar_counts():
    import blender_intake
    c = blender_intake.sidecar_counts({})
    assert c["lights"] == 0 and c["roles"] == 0 and c["sounds"] == 0 and c["sidecar"] is None
    c = blender_intake.sidecar_counts({"sidecar": "x", "lights": {"converted": 4, "units": "scene", "actors_without_row": ["a"],
                                                                  "rows_without_actor": []},
                                       "roles": {"by_role": {"glass": 2, "grabbable": 1}, "no_consumer": ["glass"], "destroyed": 1},
                                       "sounds": {"speakers": 2, "missing": ["m"]}})
    assert (c["lights"], c["lights_unmatched"], c["roles"], c["sounds"], c["sounds_missing"], c["hidden_deleted"]) == (4, 1, 3, 2, 1, 1)



def test_blender_sky_same_lights():
    """keep_blender_sun: the sky from Blender's world, converted with the lamps' factor (Docs/PLAN_BLENDER_BAKE.md 6c)."""
    bl = {"per_watt": 3.14, "world": {"kind": "color", "color": [0.05, 0.06, 0.08], "strength": 2.0, "hdri": None}}
    assert ui.blender_sky({}, bl) is None                                   # not keep_blender_sun: WebShip's sky
    s = ui.blender_sky({"keep_blender_sun": True}, bl)
    assert s["kind"] == "color" and abs(s["intensity"] - 6.28) < 1e-9 and s["origin"].startswith("Blender's world"), s
    black = {"per_watt": 3.14, "world": {"kind": "color", "color": [0, 0, 0], "strength": 0.0}}
    s = ui.blender_sky({"keep_blender_sun": True}, black)
    assert s["kind"] == "none" and s["intensity"] == 0.0, s                 # Cycles' black world: no sky light
    own = {"hdri": "WebShip/hdri/portal.hdr", "strength": 1.0, "portals": True}
    s = ui.blender_sky({"keep_blender_sun": True, "blender_sky": own}, black)
    assert s["kind"] == "hdri" and s["hdri"] == own["hdri"] and s["intensity"] == 3.14 and s["portals"] is True, s
    assert "blender_sky" in s["origin"], s
    s = ui.blender_sky({"keep_blender_sun": True, "blender_sky": dict(own, rotation_deg=15)}, black)
    assert s["dome_rotation_deg"] == 15.0, s           # hand-set (portal_sky.py's render): the dome's own number
    assert ui.blender_sky({"keep_blender_sun": True}, {"per_watt": 3.14}) is None        # world unknown (old sidecar)
    assert ui.blender_sky({"keep_blender_sun": True}, {"world": {"kind": "complex", "strength": 1.0}}) is None
    s = ui.blender_sky({"keep_blender_sun": True}, {"world": {"kind": "hdri", "hdri": "C:/a.hdr", "strength": 0.5,
                                                              "rotation_deg": 30}})
    assert s["per_watt"] == 1.0 and s["intensity"] == 0.5 and s["rotation_deg"] == 30.0, s   # no rule recorded: x1
    assert s["dome_rotation_deg"] == 120.0, s                                # Unreal's dome: a quarter turn on


def test_dome_rotation():
    """Blender's world turn -> Unreal's dome Rotation (X3, Docs/PLAN_BLENDER_BAKE.md): every direction samples the same
    texel. Blender: u = 0.5 - atan2(y, x) / 2pi after the Mapping's Z turn; the dome: u = 0.5 + atan2(X, -Y) / 2pi of the
    direction turned by -Rotation, Unreal's axes (x, -y, z)."""
    import math
    assert ui.dome_rotation(0) == 90.0 and ui.dome_rotation(-256.12310791015625) == -166.123108   # the Pavilion garden
    assert ui.dome_rotation(90) == 180.0 and ui.dome_rotation(91) == -179.0
    for turn in (0.0, 30.0, -256.1, 170.0):
        rot = math.radians(ui.dome_rotation(turn))
        for az in range(0, 360, 15):
            x, y = math.cos(math.radians(az)), math.sin(math.radians(az))
            ub = (0.5 - (math.radians(az + turn)) / (2 * math.pi)) % 1.0             # Cycles, POINT mapping
            X, Y = x, -y                                                            # Unreal's axes
            Xr, Yr = X * math.cos(rot) + Y * math.sin(rot), -X * math.sin(rot) + Y * math.cos(rot)   # turned by -Rotation
            ud = (0.5 + math.atan2(Xr, -Yr) / (2 * math.pi)) % 1.0
            assert abs((ub - ud + 0.5) % 1.0 - 0.5) < 1e-9, (turn, az, ub, ud)


def test_portal_boxes_cm():
    """Blender's portal planes (portal_sky.py, Blender m, Z up) -> Lightmass portal boxes in Unreal cm ((x, -y, z) x 100)."""
    b = ui.portal_boxes_cm([{"lo": [3.7844, -4.3955, 0.9327], "hi": [3.7844, 3.4976, 2.7061]}])
    lo, hi, area = b[0]
    assert [round(v, 1) for v in lo] == [378.4, -349.8, 93.3] and [round(v, 1) for v in hi] == [378.4, 439.6, 270.6], b
    assert abs(area - 7.893 * 1.773) < 0.01, area
    assert ui.portal_boxes_cm(None) == []


def test_suns_to_aim():
    labels = ["sun", "WS_Sun", "Sun.001"]
    assert ui.suns_to_aim(labels, False) == labels                          # the old rule: every sun to the HDRI's
    assert ui.suns_to_aim(labels, True) == ["WS_Sun"]                       # keep_blender_sun: only WebShip's


def test_constant_hdr():
    import math
    data = ui.constant_hdr([0.5, 0.25, 2.0], 4, 2)
    head, _, body = data.partition(b"\n\n")
    assert head.startswith(b"#?RADIANCE") and body.startswith(b"-Y 2 +X 4\n"), data[:60]
    px = body.split(b"\n", 1)[1]
    assert len(px) == 4 * 4 * 2 and px[:4] == px[-4:]
    r, g, b, e = px[:4]
    f = math.ldexp(1.0, e - 136)                                            # RGBE decode: c x 2^(e - 128 - 8)
    assert abs(r * f - 0.5) < 0.01 and abs(g * f - 0.25) < 0.01 and abs(b * f - 2.0) < 0.02, (r * f, g * f, b * f)
    assert ui.constant_hdr([0, 0, 0], 1, 1).endswith(bytes(4))

def _lightmap_uv():
    """The add-on's lightmap_uv.py, loaded by path (it imports bpy only inside Blender)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ws_lightmap_uv", ROOT / "Tools" / "blender" / "webship_export" /
                                                  "lightmap_uv.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_lightmap_sizing_matches_the_lighting_step():
    """The add-on sizes wsLightmap with bake_budget's band rule, mirrored (it cannot import the plugin): the two must
    give the same resolution, or the lighting step resizes the lightmap and the margin planned for it is wrong."""
    from webship import bake_budget
    L = _lightmap_uv()
    cfg = {"lightmap_min": 32, "lightmap_max": 1024}
    for band in ((16, 40), (8, 20), (2, 6), (1, 2), (0.5, 1), (32, 80)):
        for side in (0.05, 0.3, 1.0, 2.7, 6.0, 10.0, 33.0, 120.0):
            for res in (16, 32, 64, 128, 256, 512, 1024):
                a = L.band_res(res, side, band, 32, 1024)
                b = bake_budget.band_res(res, side, band, cfg)
                assert a == b, (band, side, res, a, b)
    assert L.pow2s(32, 1024) == bake_budget._pow2s(cfg)
    lt = L.DEFAULT_SETTINGS
    assert (lt["lightmap_density"], lt["lightmap_min"], lt["lightmap_max"]) == \
        (bake_budget.LIGHTMAP_DENSITY, bake_budget.LIGHTMAP_MIN, bake_budget.LIGHTMAP_MAX)


def test_lightmap_profile_bands_match_the_profiles():
    import json
    L = _lightmap_uv()
    for name, bands in L.PROFILE_BANDS.items():
        prof = json.loads((ROOT / "Plugins" / "WebShip" / "Templates" / "Profiles" / f"{name}.json").read_text(
            encoding="utf-8-sig"))
        want = {k: v for k, v in prof["bake"]["density_texels_per_m"].items() if v is not None}
        assert bands == want, (name, bands, want)
        assert L.settings_from(prof)["lightmap_min"] == prof["bake"]["min_lightmap_resolution"]


def test_blender_lightmap_rows():
    row = {"res": 64, "res_min": 32, "uv_area": 0.4, "channel": 1, "uv_sets": ["wsLightmap", "st"]}
    side = {"lightmaps": {"uv_set": "wsLightmap", "meshes": {"Cube_001": row, "bad": {"uv_area": 0.1}}}}
    assert ui.blender_lightmap_rows(side) == {"Cube_001": row}
    assert ui.blender_lightmap_rows(side, enabled=False) == {}          # intake lighting blender_lightmap_uvs false
    assert ui.blender_lightmap_rows({}) == {} and ui.blender_lightmap_rows(None) == {}
    assert ui.blender_lightmap_rows({"lightmaps": {"uv_set": "Other", "meshes": {"a": row}}}) == {}
    rows = {"Cube_001": row, "chair": dict(row)}
    assert ui.lightmap_row_for(["/root/desk/Cube_001"], "SM_x", rows) == ("Cube_001", row, None)
    assert ui.lightmap_row_for([], "SM_chair", rows)[0] == "chair"       # no user data: the importer's asset name
    assert ui.lightmap_row_for([], "chair", rows)[0] == "chair"
    assert ui.lightmap_row_for(["/root/a/b"], "SM_table", rows) == (None, None, None)
    # the importer names the asset after the Xform it collapsed the mesh into: found through the rows' prim paths
    rows = {"Cylinder_043_frozen": dict(row, prims=["/root/Cylinder_043", "/root/Cylinder_043/Cylinder_043_frozen"]),
            "seat": dict(row, prims=["/root/chair_003/seat_2", "/root/chair_003/seat_2/seat"]),
            "leg": dict(row, prims=["/root/chair_003/leg_1", "/root/chair_003/leg_1/leg"])}
    idx = ui.lightmap_path_index(rows)
    assert ui.lightmap_row_for(["/root/Cylinder_043"], "SM_Cylinder_043", rows, idx)[0] == "Cylinder_043_frozen"
    assert ui.lightmap_row_for(["/root/chair_003/seat_2"], "SM_seat", rows, idx)[0] == "seat"
    # one asset from two Blender meshes (the importer merged a collection): their layouts overlap, no row
    rows["leg"]["uv_area"] = 0.3
    k, r, why = ui.lightmap_row_for(["/root/chair_003/seat_2", "/root/chair_003/leg_1"], "SM_chair", rows, idx)
    assert k is None and r is None and "2 Blender meshes" in why, why
    # ... but identical meshes the importer shares as one asset (same layout): one row, largest res, smallest res_min
    rows["leg"].update(uv_area=0.4, res=128, res_min=16)
    k, r, why = ui.lightmap_row_for(["/root/chair_003/seat_2", "/root/chair_003/leg_1"], "SM_x", rows, idx)
    assert k == "leg" and r["res"] == 128 and r["res_min"] == 16 and why is None, (k, r, why)


def test_pick_lightmap_channel():
    row = {"uv_area": 0.40, "channel": 1}
    st = ui.uv_stats([(0.1, 0.1, 0.9, 0.1, 0.9, 0.9)])                  # area 0.32
    assert abs(st["area"] - 0.32) < 1e-9 and st["lo"] == [0.1, 0.1] and st["hi"] == [0.9, 0.9]
    tex = {"area": 3.5, "lo": [-1.0, 0.0], "hi": [4.0, 2.0]}             # a tiled texture UV
    lm = {"area": 0.401, "lo": [0.01, 0.01], "hi": [0.99, 0.99]}
    assert ui.pick_lightmap_channel([tex, lm], row) == (1, None)
    # the prediction is checked, not trusted: wsLightmap came in as channel 2
    ch, why = ui.pick_lightmap_channel([tex, {"area": 0.2, "lo": [0, 0], "hi": [1, 1]}, lm], row)
    assert ch == 2 and "not the predicted 1" in why, (ch, why)
    # never channel 0 (the texture UVs), even when it has the area
    assert ui.pick_lightmap_channel([lm], row)[0] is None
    # outside 0..1, or another area: no channel (the mesh is generated as before)
    ch, why = ui.pick_lightmap_channel([tex, dict(lm, hi=[1.2, 0.9])], row)
    assert ch is None and "0.4" in why
    assert ui.pick_lightmap_channel([tex, dict(lm, area=0.3)], row)[0] is None
    assert ui.uv_matches({"area": 0.0, "lo": [0, 0], "hi": [0, 0]}, {"uv_area": 0}) is False


def test_stage_areas():
    # C3b: the sidecar's area is the written stage's, and a mesh shared by a subdivided thumbtack and plain ones holds
    # two geometries under one prim name: a channel matching EITHER is the layout
    row = {"uv_area": 0.2994, "uv_areas": [0.2797, 0.2994], "channel": 1}
    tex = {"area": 3.5, "lo": [-1.0, 0.0], "hi": [4.0, 2.0]}
    sub = {"area": 0.2797, "lo": [0.01, 0.01], "hi": [0.99, 0.99]}
    assert ui.row_areas(row) == [0.2797, 0.2994]
    assert ui.pick_lightmap_channel([tex, sub], row) == (1, None)
    assert ui.pick_lightmap_channel([tex, sub], {"uv_area": 0.2994, "channel": 1})[0] is None   # 6.6 % off one area
    assert ui.row_areas({"uv_area": 0.5}) == [0.5] and ui.row_areas({}) == []
    assert ui.area_gap(0.28, row) < 0.001


def test_seed_lighting_before_the_import():
    """blender_intake --keep-blender-sun / --baker: the keys the import reads are in intake.json before it runs (a new
    project had none, so the import removed Blender's sun: Docs/PLAN_BLENDER_BAKE.md "Vol3 through Blender")."""
    import json
    import tempfile
    import blender_intake as bi
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "WebShip" / "intake.json"
        assert bi.seed_lighting(f) is None and not f.exists()            # nothing asked: nothing written
        lt = bi.seed_lighting(f, keep_sun=True, baker="cycles")
        assert lt == {"keep_blender_sun": True, "baker": "cycles", "cycles": {"preset": "scene"}}
        assert json.loads(f.read_text(encoding="utf-8"))["lighting"] == lt
        f.write_text(json.dumps({"map": "/Game/Maps/X", "lighting": {"cycles": {"preset": "final"}, "hdri": "a.hdr"}}),
                     encoding="utf-8")
        bi.seed_lighting(f, baker="cycles")
        got = json.loads(f.read_text(encoding="utf-8"))
        assert got["map"] == "/Game/Maps/X" and got["lighting"]["hdri"] == "a.hdr"          # the rest is kept
        assert got["lighting"]["cycles"]["preset"] == "final" and "keep_blender_sun" not in got["lighting"]


def test_variants_library_actors():
    """The add-on's swatches (sidecar variants.library) are found by prim (with the importer's counters) or by name."""
    lib = [{"material": "Marble", "object": "WS_MatLib_0_sw", "prim": "/root/WS_MatLib_0_sw"},
           {"material": "Linen.001", "object": "WS_MatLib_1_sw", "prim": "/root/WS_MatLib_1_sw"}]
    assert ui.library_material_of(["Blender", "Scene", "root", "WS_MatLib_0_sw", "WS_MatLib_0_sw"], lib) == "Marble"
    assert ui.library_material_of(["root", "WS_MatLib_1_sw_0", "WS_MatLib_1_sw"], lib) == "Linen.001"
    assert ui.library_material_of(["WS_MatLib_1_sw_3"], [dict(lib[1], prim=None)]) == "Linen.001"
    assert ui.library_material_of(["root", "Sofa", "Sofa"], lib) is None
    assert ui.library_material_of(["root", "WS_MatLib_0_sw"], []) is None
    assert ui.is_swatch(["root", "WS_MatLib_7_sw_2"]) and not ui.is_swatch(["root", "SM_Sofa"])
    # the names end in a letter so the importer's counters cannot pass for a swatch number (Vol3, 2026-12-15:
    # MI_M_Kitchen_wood__WS_MatLib_1_TwoSided was a per-mesh bake of swatch 0, read back as swatch 1's)
    from webship import usd_glass
    assert usd_glass.mi_leaf("MI_M_Kitchen_wood__WS_MatLib_0_sw_1_TwoSided") == "M_Kitchen_wood__WS_MatLib_0_sw"
    index = {"MI_Sofa": ("MI_Sofa", {}), "M_Floor": ("M_Floor", {})}
    assert ui.material_of_instance("MI_Sofa_0_TwoSided", index)[0] == "MI_Sofa", "a prim already named MI_ is not prefixed"
    assert ui.material_of_instance("MI_M_Floor_0_TwoSided", index)[0] == "M_Floor"
    assert ui.material_of_instance("MI_M_Floor", index)[0] == "M_Floor"
    assert ui.material_of_instance("MI_Other", index) is None


def test_blender_variants_resolved_to_unreal():
    """Blender names -> Unreal paths: every MI the level wears for the target, an option from its swatch first, missing
    options dropped and reported, a group whose target nothing wears skipped, the default followed."""
    side = {"groups": [
        {"name": "Floor", "target": "M_Floor", "default": 3,
         "options": [{"name": "Oak", "material": None}, {"name": "Kitchen wood", "material": "M_Kitchen_wood"},
                     {"name": "Gone", "material": "M_Gone"}, {"name": "Marble", "material": "M_Marble"}]},
        {"name": "Ghost", "target": "M_Nothing", "options": [{"name": "A", "material": None}, {"name": "B", "material": "M_Marble"}]},
        {"name": "Lonely", "target": "M_Wall", "options": [{"name": "A", "material": None}, {"name": "B", "material": "M_Gone"}]},
    ]}
    worn = {"M_Floor": ["/Game/V/MI_M_Floor_0_TwoSided.MI_M_Floor_0_TwoSided", "/Game/V/MI_M_Floor.MI_M_Floor"],
            "M_Kitchen_wood": ["/Game/V/MI_M_Kitchen_wood__SM_Kitchen.MI_M_Kitchen_wood__SM_Kitchen"],
            "M_Wall": ["/Game/V/MI_M_Wall.MI_M_Wall"]}
    swatch = {"M_Kitchen_wood": "/Game/V/MI_M_Kitchen_wood__WS_MatLib_0_sw.MI_M_Kitchen_wood__WS_MatLib_0_sw",
              "M_Marble": "/Game/V/MI_M_Marble.MI_M_Marble"}
    groups, problems = ui.blender_variants(side, worn, swatch)
    assert [g["name"] for g in groups] == ["Floor"]
    f = groups[0]
    assert f["targets"] == sorted(worn["M_Floor"])
    assert [o["name"] for o in f["options"]] == ["Oak", "Kitchen wood", "Marble"]
    assert f["options"][0]["material"] is None
    assert f["options"][1]["material"].endswith("__WS_MatLib_0_sw"), "an option is what its swatch wore (its own bake)"
    assert f["default"] == 2, "the default follows its option past the dropped one"
    assert any("Gone" in p for p in problems) and any("Ghost" in p for p in problems) and any("Lonely" in p for p in problems)
    # worn without a swatch: the level's own instance
    g2, _ = ui.blender_variants({"groups": [{"name": "W", "target": "M_Wall", "options": [
        {"name": "A", "material": None}, {"name": "K", "material": "M_Kitchen_wood"}]}]}, worn, {})
    assert g2[0]["options"][1]["material"] == worn["M_Kitchen_wood"][0] and "default" not in g2[0]
    assert ui.blender_variants(None, worn, swatch) == ([], [])
    md = ui.variants_markdown({"groups_in_sidecar": 3, "groups_added": ["Floor"], "groups_extended": {}, "grabbable_added": ["SM_Cup"],
                               "swatches": 2, "problems": problems})
    assert md[0].startswith("- variants: 3 groups") and len(md) == 1 + len(problems)
    assert ui.variants_markdown(None) == []


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
