"""Final-quality bake presets (webship/lighting.py DEFAULTS + the profiles' "bake" final_lightmass, lighting_presets.
set_bake_mode), no Unreal. Run with the engine Python:

    python Tests/test_lighting_presets.py

lighting.py and lighting_presets.py import unreal at module level, so DEFAULTS is read with ast (as test_bake_rules
does) and set_bake_mode runs against a stubbed unreal module with intake.json redirected to a temp folder.
"""

import ast
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
PROFILES = ROOT / "Plugins" / "WebShip" / "Templates" / "Profiles"
KEYS = {"static_lighting_level_scale", "indirect_lighting_quality", "indirect_lighting_smoothness",
        "num_indirect_lighting_bounces", "num_sky_lighting_bounces", "use_ambient_occlusion",
        "volumetric_lightmap_detail_cell_size"}


def _defaults() -> dict:
    tree = ast.parse((PY / "webship" / "lighting.py").read_text(encoding="utf-8"))
    for n in tree.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS":
            return ast.literal_eval(n.value)
    raise AssertionError("DEFAULTS not found")


def _profile(name: str) -> dict:
    return json.loads((PROFILES / f"{name}.json").read_text(encoding="utf-8"))


def test_every_profile_has_final_lightmass():
    names = sorted(p.stem for p in PROFILES.glob("*.json"))
    assert len(names) >= 4, names
    for n in names:
        f = _profile(n)["bake"].get("final_lightmass")
        assert f and set(f) == KEYS, (n, f)


def test_interior_final_values():
    f = _profile("interior")["bake"]["final_lightmass"]
    assert f["static_lighting_level_scale"] == 0.5 and f["indirect_lighting_quality"] == 4.0
    assert f["indirect_lighting_smoothness"] == 0.75 and f["volumetric_lightmap_detail_cell_size"] == 50.0
    e = _profile("exterior")["bake"]["final_lightmass"]
    assert e["static_lighting_level_scale"] == 1.0 and e["indirect_lighting_quality"] == 3.0


def test_fallback_is_the_interior_preset():
    d = _defaults()
    assert d["final_lightmass"] == _profile("interior")["bake"]["final_lightmass"]
    assert d["portals"] is False
    assert d["bake"] == "full"


def test_reference_lightmass():
    """6b: the CPU reference preset: final_lightmass pushed further, no AO, uncompressed, lightmaps x2."""
    d = _defaults()
    r = d["reference_lightmass"]
    assert set(r) == KEYS | {"compress_lightmaps"}, r
    assert (r["static_lighting_level_scale"], r["indirect_lighting_quality"], r["indirect_lighting_smoothness"]) == (0.25, 4.0, 0.7)
    assert (r["num_indirect_lighting_bounces"], r["num_sky_lighting_bounces"]) == (10, 5), r
    assert r["use_ambient_occlusion"] is False and r["compress_lightmaps"] is False, r
    assert d["reference_lightmap_x"] == 2


def test_set_bake_mode_writes_the_key():
    sys.modules["unreal"] = mock.MagicMock()
    sys.path.insert(0, str(PY))
    from webship import intake, lighting_presets
    tmp = Path(tempfile.mkdtemp()) / "intake.json"
    tmp.write_text(json.dumps({"map": "M", "lighting": {"hdri": "x.hdr"}}), encoding="utf-8")
    with mock.patch.object(intake, "intake_path", lambda: str(tmp)):
        for mode in ("fast", "quest", "final"):
            desc = lighting_presets.set_bake_mode(mode)
            data = json.loads(tmp.read_text(encoding="utf-8"))
            assert data["lighting"]["bake"] == mode and data["lighting"]["hdri"] == "x.hdr" and data["map"] == "M"
            assert desc and "\n" not in desc
        try:
            lighting_presets.set_bake_mode("nope")
        except ValueError:
            pass
        else:
            raise AssertionError("an unknown mode must raise")


def test_preset_settings_keeps_apply_presets_data():
    """apply_preset's intake keys come from preset_settings now (the lighting scenarios use it without intake): the
    same data the old apply_preset wrote, i.e. the preset without its label + "hdri" + "preset"."""
    sys.modules["unreal"] = mock.MagicMock()
    sys.path.insert(0, str(PY))
    from webship import intake, lighting_presets
    # one literal snapshot, so the check doesn't only compare the code to itself
    assert lighting_presets.preset_settings("golden_hour") == {
        "hdri": "qwantani_sunset_puresky_2k.hdr", "hdri_exposure": 1.5, "sun_intensity": 6.0, "sun_temperature": 3200.0,
        "sky_intensity": 1.0, "twinmotion_lights": "auto", "preset": "golden_hour"}
    # a full bake keeps Twinmotion's lamps on with every preset (owner, 2026-12-30), and the menu says so
    for p in lighting_presets.PRESETS.values():
        assert p["twinmotion_lights"] in ("auto", "on")
        assert lighting_presets.LAMPS_TEXT[p["twinmotion_lights"]].startswith("on")
    for name, p in lighting_presets.PRESETS.items():
        old = {k: v for k, v in p.items() if k != "label"}
        old["hdri"] = p["hdri"]
        old["preset"] = name
        assert lighting_presets.preset_settings(name) == old, name
    try:
        lighting_presets.preset_settings("sunset")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown preset must raise")
    # apply_preset still writes them into intake.json "lighting" (and keeps the other keys), then runs lighting.setup
    tmp = Path(tempfile.mkdtemp()) / "intake.json"
    tmp.write_text(json.dumps({"map": "M", "lighting": {"bake": "final", "hdri": "x.hdr"}}), encoding="utf-8")
    fake = mock.MagicMock()
    fake.setup.return_value = {"kind": "interior"}
    with mock.patch.object(intake, "intake_path", lambda: str(tmp)), \
            mock.patch.dict(sys.modules, {"webship.lighting": fake}), \
            mock.patch.object(lighting_presets, "twinmotion_lighting", lambda w: {"lamps": [1]}):
        import webship
        with mock.patch.object(webship, "lighting", fake, create=True):
            r = lighting_presets.apply_preset("golden_hour", world=object())
    cfg = json.loads(tmp.read_text(encoding="utf-8"))["lighting"]
    assert cfg == {"bake": "final", **lighting_presets.preset_settings("golden_hour")}, cfg
    assert fake.setup.called and r["preset"] == lighting_presets.PRESETS["golden_hour"]["label"] and r["warnings"] == []


# ---- the sun from the .tm's date and site, and the camera look (webship/sun.py, look.py through lighting.settings)

# facts as intake.json records them (tmfile.inventory_summary), on a published place: Greenwich, northern solstice, solar noon (13:02 summer time)
TM_FACTS = {"scene_environment": {"mDate": "2020-06-21T13:02:00",
                                  "mCoordinates": {"longitude": 0.0, "latitude": 51.4769, "altitude": 0.0}},
            "sun": {"mSunUseTemperature": True, "mSunTemperature": 5600.0, "mSunIntensity": 50000.0},
            "exposure": {"mAutoExposureToggle": False, "mManualExposureBias": {"by_media": {"Image1": -6.0, "Image2": -4.0, "Image3": -5.0}},
                         "mWhiteTemperature": {"by_media": {"Image1": 5200.0, "Image2": 6500.0, "Image3": 6500.0}}},
            "media": [{"name": n, "has_pose": True} for n in ("Image3", "Image1", "Image2")]}


def _settings(light: dict | None, inventory: dict | None = TM_FACTS) -> dict:
    sys.modules.setdefault("unreal", mock.MagicMock())
    sys.path.insert(0, str(PY))
    from webship import intake
    lighting = lighting_mod()
    tmp = Path(tempfile.mkdtemp()) / "intake.json"
    data = {"map": "M"}
    if light is not None:
        data["lighting"] = light
    if inventory is not None:
        data["twinmotion"] = {"inventory": inventory}
    tmp.write_text(json.dumps(data), encoding="utf-8")
    with mock.patch.object(intake, "intake_path", lambda: str(tmp)):
        return lighting.settings()


def lighting_mod():
    from webship import lighting
    return lighting


def test_settings_follow_the_twinmotion_site_unless_the_user_chose():
    cfg = _settings({"bake": "final", "sun_intensity": 6.0})
    assert cfg["sun_source"] == "twinmotion" and cfg["aim_sun"] is True
    assert abs(cfg["sun_elevation"] - 61.96) < 0.5 and abs(cfg["sun_azimuth"] - 180.0) < 0.5
    assert cfg["sun_intensity"] == 6.0 and cfg["bake"] == "final"       # the user's lux beats the .tm's
    assert _settings({})["sun_intensity"] == 1.57                       # 50000 lux of Twinmotion's 100000: half of WebShip's 3.14
    assert cfg["sun_temperature"] == 5600.0                             # the .tm's colour
    # a preset, an explicit rotation, or no .tm facts: the .tm does not decide
    assert _settings({"preset": "clear"})["sun_source"] == "preset"
    assert _settings({"preset": "clear"})["sun_temperature"] is None
    r = _settings({"sun_rotation": [-30.0, 45.0]})
    assert (r["sun_source"], r["sun_pitch"], r["sun_yaw"]) == ("user", -30.0, 45.0)
    assert _settings({"sun_temperature": 3200.0})["sun_temperature"] == 3200.0     # a hand-set colour beats the .tm's
    d = _settings(None, inventory=None)
    assert d["sun_source"] == "default" and d["sun_pitch"] == -40.0 and d["sun_yaw"] == 135.0 and not d["aim_sun"]


def test_settings_carry_the_first_images_look_to_the_volume():
    cfg = _settings({})
    # reference = median(-6, -4, -5) = -5: Image1 (the first, by number) is -1 EV; its white balance 5200 K
    assert cfg["look_ev"] == -1.0 and cfg["white_temp"] == 5200.0, (cfg["look_ev"], cfg["white_temp"])
    cfg = _settings({"look_ev": 0.5, "white_temp": 6500.0})              # by hand: the intake wins
    assert cfg["look_ev"] == 0.5 and cfg["white_temp"] == 6500.0
    cfg = _settings({}, inventory=None)
    assert cfg["look_ev"] == 0.0 and cfg["white_temp"] is None


class _Actor:
    def __init__(self, label):
        self.label, self.rot, self.props, self.mods = label, None, {}, 0

    def get_actor_label(self):
        return self.label

    def modify(self):
        self.mods += 1

    def set_actor_rotation(self, rot, teleport):
        self.rot = rot

    def get_component_by_class(self, cls):
        return self

    def set_editor_property(self, k, v):
        self.props[k] = v


def test_aim_sun_rotates_ws_sun_and_lights_export_reads_it_back():
    import math
    from types import SimpleNamespace
    cfg = _settings({})
    lighting = lighting_mod()
    ws, other, report = _Actor("WS_Sun"), _Actor("Directional Light"), []
    with mock.patch.object(lighting.unreal, "Rotator", lambda roll, pitch, yaw: (roll, pitch, yaw)), \
            mock.patch.object(lighting, "_actors", lambda w, c: [ws, other]):
        lighting._aim_sun(object(), cfg, report)
        assert ws.rot == (0.0, cfg["sun_pitch"], cfg["sun_yaw"]) and other.rot is None     # only WebShip's own sun
        assert ws.props == {"intensity": 1.57, "use_temperature": True, "temperature": 5600.0}    # the day: affects_world untouched
        assert report and "twinmotion" in report[0]
        # a night: switched off, not aimed at the ground
        ws2, night = _Actor("WS_Sun"), _settings({}, {**TM_FACTS, "scene_environment": {**TM_FACTS["scene_environment"], "mDate": "2020-06-21T02:00:00"}})
        with mock.patch.object(lighting, "_actors", lambda w, c: [ws2]):
            lighting._aim_sun(object(), night, [])
        assert ws2.props["affects_world"] is False
        # the preset / default sun is left to hdri.apply
        keep = _Actor("WS_Sun")
        with mock.patch.object(lighting, "_actors", lambda w, c: [keep]):
            lighting._aim_sun(object(), _settings({"preset": "day"}), [])
        assert keep.rot is None
    # lights.json: lights_export reads the forward vector of the component and converts it with _dir / to_gltf; the
    # light must travel AWAY from the sun, so at the noon solstice in Greenwich (sun due south) it goes north and down: UE +X, -Z = glTF +X, -Y
    from webship import lights_export
    p, y = math.radians(cfg["sun_pitch"]), math.radians(cfg["sun_yaw"])
    fwd = SimpleNamespace(x=math.cos(p) * math.cos(y), y=math.cos(p) * math.sin(y), z=math.sin(p))
    d = lights_export._dir(fwd)
    el = math.radians(cfg["sun_elevation"])
    # azimuth 180 = south: the sun is at (-cos el, 0, sin el) in the UE frame (+X north), the light the opposite
    assert abs(d[2]) < 0.02 and abs(d[0] - math.cos(el)) < 0.02 and abs(d[1] + math.sin(el)) < 1e-6, d


def test_post_process_takes_the_look_and_keeps_the_baseline():
    cfg = _settings({"exposure_bias": 0.5})
    lighting = lighting_mod()
    s = _Actor("settings")
    ppv = mock.MagicMock()
    ppv.get_actor_label.return_value = "WS_PostProcess"
    ppv.get_editor_property.return_value = s
    with mock.patch.object(lighting, "_actors", lambda w, c: [ppv]):
        rep = []
        lighting._post_process(object(), cfg, rep)
    assert s.props["auto_exposure_bias"] == -0.5 and s.props["white_temp"] == 5200.0 and s.props["override_white_temp"] is True
    assert "white balance 5200 K" in rep[-1] and "-0.5" in rep[-1], rep
    # a build without the white balance property: reported, not raised
    class NoWhite(_Actor):
        def set_editor_property(self, k, v):
            if "white" in k:
                raise ValueError("no such property")
            super().set_editor_property(k, v)
    s2 = NoWhite("settings")
    ppv.get_editor_property.return_value = s2
    with mock.patch.object(lighting, "_actors", lambda w, c: [ppv]):
        rep = []
        lighting._post_process(object(), cfg, rep)
    assert any("white balance not set" in r for r in rep) and s2.props["auto_exposure_bias"] == -0.5


def test_the_sky_turns_with_the_sun_dome_and_sky_light_by_the_same_yaw_delta():
    # the same delta, so the sky light's angle is its NEGATIVE: UE's CopyCubemapToCubeFaceColorPS turns the source the
    # other way from the dome's lookup (hdri.apply; Docs/TWINMOTION_FIDELITY.md item 9)
    sys.modules.setdefault("unreal", mock.MagicMock())
    sys.path.insert(0, str(PY))
    from webship import hdri
    lighting = lighting_mod()
    cfg = _settings({})                                       # the .tm's site: the sun is aimed, the sky must follow
    aim = lighting.sky_aim(cfg)
    assert aim == (cfg["sun_pitch"], cfg["sun_yaw"])
    # a recorded sidecar (Tools/hdri_sun.py): the HDRI's sun towards UE yaw 50.7 at 30 degrees up
    tmp = Path(tempfile.mkdtemp())
    hdr = tmp / "sky.hdr"
    hdr.write_bytes(b"")
    (tmp / "sky.json").write_text(json.dumps({"u": 0.3, "v": 0.3, "elevation": 30.0, "azimuth": 50.7, "sun_yaw": 230.7,
                                              "sun_pitch": -30.0}), encoding="utf-8")
    turn, note = hdri.rotation_for(hdr, None, aim)
    expected = (cfg["sun_yaw"] + 180.0 - 50.7 + 180.0) % 360.0 - 180.0
    assert abs(turn - expected) < 1e-2 and "elevations differ" in note, (turn, expected, note)
    assert hdri.rotation_for(hdr, 33.0, aim)[0] == 33.0                       # the hand-set key wins (and item 9's)
    assert hdri.rotation_for(hdr, None, None) == (0.0, "")                    # no aim, no turn
    # hdri.apply on mocked Unreal: the dome material and the sky light get that number, the suns the turned HDRI sun
    dome_args, sky_props, sun = {}, {}, _Actor("WS_Sun")

    class _Sky:
        def get_actor_label(self):
            return "WS_SkyLight"

        def modify(self):
            pass

        def get_component_by_class(self, cls):
            return self

        def set_editor_property(self, k, v):
            sky_props[k] = v

        def get_editor_property(self, k):
            return 0

        def recapture_sky(self):
            pass

    skies = [_Sky()]
    sky_cls, sun_cls = hdri.unreal.SkyLight, hdri.unreal.DirectionalLight
    actors = lambda w, cls: skies if cls is sky_cls else [sun] if cls is sun_cls else []
    with mock.patch.object(hdri, "_actors", actors), mock.patch.object(hdri, "_scene_box", lambda w: ([0, 0, 0], [1000, 1000, 300])), \
            mock.patch.object(hdri, "import_cube", lambda *a, **k: mock.MagicMock()), \
            mock.patch.object(hdri, "build_dome_material", lambda cube, rep, name, rot=0.0, ground=None: dome_args.update(rot=rot)), \
            mock.patch.object(hdri.unreal, "Rotator", lambda roll, pitch, yaw: (roll, pitch, yaw)):
        hdri.apply(object(), hdr_path=hdr, aim=aim)
    assert dome_args["rot"] == -sky_props["source_cubemap_angle"] == turn, (dome_args, sky_props, turn)
    assert abs(sun.rot[2] - (230.7 + turn)) < 1e-9                            # the HDRI's sun, turned with its sky
    # unturned by default
    dome_args.clear(); sky_props.clear()
    with mock.patch.object(hdri, "_actors", actors), mock.patch.object(hdri, "_scene_box", lambda w: ([0, 0, 0], [1000, 1000, 300])), \
            mock.patch.object(hdri, "import_cube", lambda *a, **k: mock.MagicMock()), \
            mock.patch.object(hdri, "build_dome_material", lambda cube, rep, name, rot=0.0, ground=None: dome_args.update(rot=rot)):
        hdri.apply(object(), hdr_path=hdr)
    assert dome_args["rot"] == -sky_props["source_cubemap_angle"] == 0.0
    # a preset keeps the HDRI's own sun: no aim, no turn
    assert lighting.sky_aim(_settings({"preset": "day"})) is None
    assert lighting.sky_aim(_settings({}, {**TM_FACTS, "scene_environment": {**TM_FACTS["scene_environment"], "mDate": "2020-06-21T02:00:00"}})) is None


class _FakeActor:
    def __init__(self, label, comp=None):
        self.label, self.comp, self.modified, self.rot = label, comp, 0, None

    def get_actor_label(self):
        return self.label

    def get_component_by_class(self, _cls):
        return self.comp

    def modify(self):
        self.modified += 1

    def set_actor_rotation(self, r, _teleport):
        self.rot = r


class _FakeComp:
    def __init__(self):
        self.props, self.recaptured = {}, 0

    def set_editor_property(self, k, v):
        self.props[k] = v

    def recapture_sky(self):
        self.recaptured += 1


def test_engine_sky_takes_the_hdri_off_the_map():
    """hdri.remove (called by lighting.setup when no HDRI is wanted): the dome goes, the sky light captures the scene again
    with no cubemap and no turn, the WS_ suns go back to the settings' aim, the engine sky sphere comes back; a map that never
    had a dome is left alone."""
    sys.modules.setdefault("unreal", mock.MagicMock())
    sys.path.insert(0, str(PY))
    from webship import hdri, lighting
    unreal = hdri.unreal                  # whatever stub hdri was imported against
    dome, sky_comp, sun_comp = _FakeActor(hdri.DOME_LABEL), _FakeComp(), _FakeComp()
    sky, sun_actor, lamp = _FakeActor("WS_SkyLight", sky_comp), _FakeActor("WS_Sun", sun_comp), _FakeActor("Lamp_1", _FakeComp())
    world = {"actors": [dome, sky, sun_actor, lamp]}
    destroyed, spawned = [], []
    eas = mock.MagicMock()
    eas.destroy_actor.side_effect = lambda a: (destroyed.append(a), world["actors"].remove(a))

    def actors(_world, cls):
        return {unreal.Actor: world["actors"], unreal.SkyLight: [sky], unreal.DirectionalLight: [sun_actor, lamp]}[cls]

    unreal.get_editor_subsystem.return_value = eas
    with mock.patch.object(unreal, "Rotator", lambda **k: k, create=True), mock.patch.object(hdri, "_actors", actors), \
            mock.patch.object(lighting, "restore_sky_sphere", lambda w, s, r, spawn_only=False: spawned.append(s) or True):
        report = []
        assert hdri.remove(world, report, sun=(-40.0, 135.0)) is True
        assert destroyed == [dome] and not any(a.get_actor_label() == hdri.DOME_LABEL for a in world["actors"])
        assert sky_comp.props["source_type"] == unreal.SkyLightSourceType.SLS_CAPTURED_SCENE
        assert sky_comp.props["cubemap"] is None and sky_comp.props["source_cubemap_angle"] == 0.0 and sky_comp.recaptured == 1
        assert sun_actor.rot == {"roll": 0.0, "pitch": -40.0, "yaw": 135.0} and lamp.rot is None   # only WS_ suns
        assert spawned == [sun_actor], "the sky sphere is brought back, linked to WS_Sun"
        assert any("removed the sky dome" in r for r in report)
        # no dome left: nothing to do, nothing touched
        destroyed.clear(), spawned.clear()
        sky_comp.recaptured = 0
        assert hdri.remove(world, [], sun=(-40.0, 135.0)) is False
        assert not destroyed and not spawned and sky_comp.recaptured == 0


def test_setup_asks_for_the_engine_sky_only_when_no_hdri_applies():
    """lighting.setup's two branches call _engine_sky exactly where hdri_applies is False (static source check, as the
    verify scripts read source)."""
    src = (PY / "webship" / "lighting.py").read_text(encoding="utf-8")
    assert src.count("if hdri_applies(cfg, dynamic=") == 1 and "dynamic_sky_source(bsky, hdri_applies(cfg, dynamic=True))" in src \
        and src.count("else:\n                _engine_sky(world, cfg, report)") == 2


def test_a_preset_sky_reaches_a_dynamic_exterior():
    """lighting.setup on a dynamic exterior (stub world): a preset's HDRI is applied (the dome, WS_HDRISky), with no
    portals, BEFORE _make_dynamic (which makes the sky light Movable); no hdri key = the engine sky, hdri.remove."""
    sys.modules.setdefault("unreal", mock.MagicMock())
    sys.path.insert(0, str(PY))
    from webship import hdri, intake, lighting
    calls = []
    world = {"actors": []}

    def fake_apply(w, hdr_path=None, exposure_bias=2.0, portals=None, **kw):
        calls.append(("apply", Path(hdr_path).name, portals))
        world["actors"].append("WS_HDRISky")
        return ["sky dome WS_HDRISky"]

    def run(light, blender_lights=None):
        calls.clear(), world["actors"].clear()
        cfg = {**lighting.DEFAULTS, **light, "sun_source": "preset", "aim_sun": False}
        data = {"profile": "exterior", "lighting": light, **({"blender_lights": blender_lights} if blender_lights else {})}
        with mock.patch.object(lighting, "settings", lambda: cfg), mock.patch.object(lighting._zones, "get", lambda w: {}), \
                mock.patch.object(lighting, "_post_process", lambda *a: None), \
                mock.patch.object(lighting, "_lights", lambda *a: "exterior"), \
                mock.patch.object(lighting, "_sun_sky", lambda *a: None), mock.patch.object(lighting, "_aim_sun", lambda *a: None), \
                mock.patch.object(lighting, "_make_dynamic", lambda *a: calls.append(("dynamic", "WS_HDRISky" in world["actors"]))), \
                mock.patch.object(hdri, "apply", fake_apply), mock.patch.object(hdri, "rotation_for", lambda *a, **k: (0.0, "")), \
                mock.patch.object(hdri, "remove", lambda *a, **k: calls.append(("remove",)) or False), \
                mock.patch.object(hdri, "resolve_hdr", lambda p: p), mock.patch.object(lighting, "_keep_blender_lights", lambda *a: None), \
                mock.patch.object(intake, "load_intake", lambda: data), mock.patch.object(intake, "save_intake", lambda d: None), \
                mock.patch.object(intake, "write_report", lambda *a: "r.md"), mock.patch("webship.profiles.load", lambda n: {"lighting": "dynamic"}):
            lighting.setup(mock.MagicMock())
        return list(calls)

    day = lp_mod().PRESETS["day"]
    got = run({"preset": "day", "hdri": day["hdri"]})
    assert got == [("apply", day["hdri"], False), ("dynamic", True)], got       # dome first, no portals, then Movable lights
    got = run({})
    assert got == [("remove",), ("dynamic", False)], got                       # no hdri key: the engine sky
    # keep_blender_sun with Blender's world (a Cycles-lit exterior, Pavilion garden): Blender's own HDRI, not the preset,
    # still before _make_dynamic, no portals
    bl = {"per_watt": 0.5, "world": {"kind": "hdri", "hdri": "garden_nosun.hdr", "strength": 1.0, "rotation_deg": -256.0}}
    got = run({"preset": "day", "hdri": day["hdri"], "keep_blender_sun": True}, bl)
    assert got[0] == ("apply", "garden_nosun.hdr", False) and got[-1][0] == "dynamic", got
    # the mode (owner 2026-12-22: every profile bakes, exterior_mode dynamic is the way out for an open-air scene)
    base = dict(lighting.DEFAULTS)
    assert base["exterior_mode"] == "baked"
    assert lighting.lighting_mode("baked", "exterior", base) == "baked"
    assert lighting.lighting_mode(None, "exterior", base) == "baked"                  # no profile: an exterior bakes
    assert lighting.lighting_mode("baked", "exterior", {**base, "exterior_mode": "dynamic"}) == "dynamic"
    assert lighting.lighting_mode("baked", "interior", {**base, "exterior_mode": "dynamic"}) == "baked"
    assert lighting.lighting_mode("dynamic", "exterior", base) == "dynamic"          # a profile of one's own still can
    for name in ("interior", "product", "exterior", "large_site"):
        prof = json.loads((PY.parents[1] / "Templates" / "Profiles" / f"{name}.json").read_text(encoding="utf-8-sig"))
        assert prof["lighting"] == "baked", name
    assert lighting.dynamic_sky_source(None, True) == "hdri" and lighting.dynamic_sky_source(None, False) == "engine"
    assert lighting.dynamic_sky_source({"kind": "hdri"}, False) == "blender"
    # the visible dome for Blender's world: an image yes (seen through the windows), a colour or black no; BOTH paths
    # ask the same helper (the baked one made none: Vol3 through Blender showed black behind its windows)
    assert lighting.blender_sky_dome({"kind": "hdri"}) and not lighting.blender_sky_dome({"kind": "color"})
    assert not lighting.blender_sky_dome({"kind": "none"}) and not lighting.blender_sky_dome(None)
    src = (PY / "webship" / "lighting.py").read_text(encoding="utf-8")
    assert src.count("dome=blender_sky_dome(bsky)") == 2


def lp_mod():
    from webship import lighting_presets
    return lighting_presets


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} passed")
