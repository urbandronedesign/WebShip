"""The automatic HDRI backdrop's decisions, no Unreal (webship/backdrop.py): which preset matches the sun, which box is the
main building (not the terrain, a backdrop mountain, a fence or a far prop), the ground around it, the projection height
from where people stand (a pavilion's eye height, an upper floor's), the dome's radius, the intake overrides, and the
precedence of skies in lighting.settings (owner's choice > Twinmotion HDRI > automatic > engine sky). Run with any
Python 3.11+:

    python Tests/test_backdrop.py
"""

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "Plugins" / "WebShip" / "Content" / "Python"
sys.path.insert(0, str(PY))
sys.modules.setdefault("unreal", mock.MagicMock(name="unreal"))

from webship import backdrop as bd  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def box(label, lo, hi):
    """(label, centre, half extent) from corners in metres -> cm."""
    return (label, tuple((a + b) * 50.0 for a, b in zip(lo, hi)), tuple((b - a) * 50.0 for a, b in zip(lo, hi)))


# ---- the image
check("night: sun below the horizon", bd.match_preset(-5.0)[0] == "night")
check("night: no sun", bd.match_preset(None)[0] == "night")
check("golden hour: low sun", bd.match_preset(8.0)[0] == "golden_hour")
check("day: high sun, no weather known", bd.match_preset(50.0)[0] == "day")
check("overcast: heavy cloud cover", bd.match_preset(50.0, {"mCloudsCoverage": 0.9})[0] == "overcast")
check("overcast: rain", bd.match_preset(50.0, {"mWeather": 1.0})[0] == "overcast")
check("overcast beats golden hour", bd.match_preset(8.0, {"mCloudsCoverage": 0.8})[0] == "overcast")
check("clear: a known clear sky", bd.match_preset(50.0, {"mCloudsCoverage": 0.05})[0] == "clear")
check("a per-image cover: the most common value", bd.match_preset(
    50.0, {"mCloudsCoverage": {"by_media": {"Image1": 0.9, "Image2": 0.9, "Image3": 0.1}}})[0] == "overcast")
el, why = bd.scene_sun({"sun_source": "twinmotion", "sun_elevation": 7.5, "sun_off": False})
check("the .tm's sun elevation", el == 7.5 and "date and site" in why, why)
check("a .tm night has no sun", bd.scene_sun({"sun_source": "twinmotion", "sun_elevation": -3.0, "sun_off": True})[0] is None)
check("a hand-set sun_rotation's elevation", bd.scene_sun({"sun_source": "user", "sun_pitch": -20.0})[0] == 20.0)
check("no site: WebShip's default sun", bd.scene_sun({"sun_source": "default", "sun_pitch": -40.0})[0] == 40.0)
check("a hand-set 0 lux sun = night", bd.scene_sun({"sun_source": "default"}, {"sun_intensity": 0})[0] is None)

# ---- which sky: the precedence
check("wanted: nothing chosen", bd.wanted({}) and bd.wanted(None))
check("not wanted: a preset", not bd.wanted({"preset": "day", "hdri": "x.hdr"}))
check("not wanted: the Twinmotion sky", not bd.wanted({"hdri": "WebShip/hdri/a.hdr", "hdri_source": "twinmotion"}))
check("not wanted: a custom file", not bd.wanted({"hdri": "C:/x.hdr"}))
check("not wanted: the engine sky by name", not bd.wanted({"sky": "engine"}))
check("wanted after a run (its own marker)", bd.wanted({"hdri_source": "auto", "hdri_auto": {"preset": "day"}}))
check("the HDRI's sun with the automatic sky: resolve sees an image", bd.sun_lighting({"sun": "hdri"}).get("hdri") == "auto")
check("other suns: unchanged", bd.sun_lighting({"sun": "twinmotion"}) == {"sun": "twinmotion"})
PRESETS = {"day": {"label": "Day", "hdri": "d.hdr", "hdri_exposure": 1.5, "sun_intensity": 3.14},
           "night": {"label": "Night", "hdri": "n.hdr", "hdri_exposure": 3.0, "sun_intensity": 0.0,
                     "twinmotion_lights": "on"},
           "golden_hour": {"label": "Golden", "hdri": "g.hdr"}, "overcast": {"label": "O", "hdri": "o.hdr"},
           "clear": {"label": "C", "hdri": "c.hdr"}}
DEF = {"sun_pitch": -40.0, "sun_yaw": 135.0}
a = bd.auto_sky({}, None, PRESETS, {"sun_source": "default"}, DEF)
check("auto: day from the default sun, the preset's own values", a and a["preset"] == "day" and a["hdri"] == "d.hdr"
      and a["keys"] == {"hdri_exposure": 1.5, "sun_intensity": 3.14}, a)
a = bd.auto_sky({}, None, PRESETS, {"sun_source": "twinmotion", "sun_elevation": -10.0, "sun_off": True}, DEF)
check("auto: a .tm night", a["preset"] == "night" and a["keys"]["twinmotion_lights"] == "on", a)
check("auto: none for a chosen sky", bd.auto_sky({"preset": "day", "hdri": "d.hdr"}, None, PRESETS, {}, DEF) is None)

# ---- the main building
TERRAIN = box("Gigantic_Sandstone_Terrain_", (-200, -200, -5), (200, 200, 3))         # 400 m, flat: ground
MOUNTAIN = box("Desert_BackgroundMountain01", (-900, 600, 0), (900, 1400, 300))         # > 500 m: a backdrop
ROAD = box("Road", (-150, -4, -0.2), (150, 4, 0.1))                                     # long, flat, named: ground
HOUSE = [box("Wall_N", (0, 9.8, 0), (14, 10, 3)), box("Wall_S", (0, 0, 0), (14, 0.2, 3)),
         box("Wall_E", (13.8, 0, 0), (14, 10, 3)), box("Wall_W", (0, 0, 0), (0.2, 10, 3)),
         box("Slab", (0, 0, -0.3), (14, 10, 0)), box("Roof", (-0.5, -0.5, 3), (14.5, 10.5, 3.4))]
SHED = [box("Shed", (60, 60, 0), (63, 63, 2.5))]                                        # a small outbuilding
FENCE = [box(f"Fence_{i}", (-40 + 10 * i, -30, 0), (-30 + 10 * i, -29.9, 1.2)) for i in range(9)]   # a chain of rails
PROPS = [box("Can", (5, 5, 0), (5.1, 5.1, 0.12)), box("Chair", (40, -50, 0), (40.5, -49.5, 0.9))]
SCENE = [TERRAIN, MOUNTAIN, ROAD, *HOUSE, *SHED, *FENCE, *PROPS]
k = bd.classify(SCENE)
check("classify: terrain, road = ground", {b[0] for b in k["terrain"]} == {"Gigantic_Sandstone_Terrain_", "Road"}, k["terrain"])
check("classify: the mountain is a backdrop", [b[0] for b in k["backdrop"]] == ["Desert_BackgroundMountain01"])
check("classify: a can is a prop", "Can" in {b[0] for b in k["prop"]})
START = (700.0, 500.0, 92.0)                     # standing inside the house (capsule centre 92 cm over the floor)
b = bd.main_building(SCENE, None, [START])
check("main building: the house (a viewpoint stands in it), not the terrain", b and abs(b["lo"][0] + 50) < 1
      and abs(b["hi"][0] - 1450) < 1 and b["count"] == 6, b)
b2 = bd.main_building(SCENE, None, [])
check("main building without viewpoints: still the house (largest filled volume; the fence is long but empty)",
      b2 and abs(b2["hi"][1] - 1050) < 1, b2)
far = [box("FarBarn", (300, 300, 0), (330, 330, 8))]                                    # bigger, but far from everyone
b3 = bd.main_building(SCENE + far, {"min": [-3000, -3000], "max": [3000, 3000]}, [])
check("a bigger barn outside the play zone loses to the house in it", b3 and abs(b3["hi"][0] - 1450) < 1, b3)
check("no structure: None", bd.main_building([TERRAIN, MOUNTAIN]) is None)

# ---- ground and projection height: a one-storey pavilion
p = bd.plan(SCENE, START, [("Camera1", (2500.0, 2500.0, 165.0)), ("_work", (0.0, 0.0, 5000.0))],
            {"min": [-3000, -3000], "max": [3000, 3000]})
check("pavilion: ground at the start's floor", abs(p["ground_z"] - 0.0) < 0.01, p)
check("pavilion: projected from a standing eye", 1.5 <= p["projection_height"] <= 1.8, p)
check("pavilion: centred on the house", p["center"] == [7.0, 5.0], p)
check("pavilion: a working camera (_) is not a viewpoint", not any("_work" in w for w in p["why"])
      and bd.viewpoints(None, [("_work", (700.0, 500.0, 165.0))], SCENE)[0] == [])
check("radius: past the farthest mesh (the backdrop mountain, 1.6 km away) with margin", p["radius"] >= 1.15 * 1600, p)
check("radius: at least 1 km", p["radius"] >= 1000)
huge_ground = box("Starting_Ground", (-2000, -2000, -1), (2000, 2000, 0))        # Twinmotion's 4 km default ground
pg = bd.plan([*HOUSE, huge_ground], START)
check("radius: a 4 km flat ground plane does not size the dome (cut at the rim, the projection continues it)",
      pg["radius"] == bd.MIN_RADIUS_M, pg["radius"])
check("the reasoning names building, ground, height and radius", len(p["why"]) >= 4
      and any("main building" in w for w in p["why"]) and any("radius" in w for w in p["why"]), p["why"])

# ---- a multi-storey building whose viewpoints are on the upper floors and the roof terrace
TOWER = [box("Core", (0, 0, 0), (20, 20, 24)), box("Terrace", (-2, -2, 24), (22, 22, 24.3))] + \
        [box(f"Floor{i}", (0, 0, 3 * i), (20, 20, 3 * i + 0.3)) for i in range(8)]
GROUND = box("Ground_plane", (-150, -150, -1), (150, 150, 0))
start_roof = (1000.0, 1000.0, 2430.0 + 92.0)             # the start on the roof terrace (floor 24.3 m)
cams = [("View3F", (500.0, 500.0, 930.0 + 165.0)), ("View6F", (500.0, 1500.0, 1830.0 + 165.0)),
        ("Roof", (1500.0, 1500.0, 2430.0 + 165.0)), ("Street", (-1000.0, 1000.0, 165.0)),
        ("Drone", (1000.0, 1000.0, 15000.0))]           # a drone shot: no floor under it, left out
t = bd.plan(TOWER + [GROUND], start_roof, cams, {"min": [-5000, -5000], "max": [7000, 7000]})
check("tower: ground at the building's base, not the roof", abs(t["ground_z"]) < 0.4, t)
check("tower: projected from the upper floors' eye height (weighted median), not 1.7 m",
      10.0 < t["projection_height"] < 26.5, t)
check("tower: the drone camera is left out (no floor under it)", any("Drone" in w for w in t["why"]), t["why"])
check("tower: the projection height is explained with the viewpoints", any("weighted median" in w for w in t["why"]))
v, _s = bd.viewpoints(None, [("Street", (-1000.0, 1000.0, 165.0))], TOWER + [GROUND], None, None)
check("a street-level camera alone: 1.65 m", abs(bd.projection_height(v, 0.0)[0] - 1.65) < 0.01)
check("no viewpoint: 1.7 m", bd.projection_height([], 0.0)[0] == bd.DEFAULT_PROJECTION_M)
check("never under 1.5 m", bd.projection_height([{"label": "low", "eye_z": 50.0, "weight": 1.0, "x": 0, "y": 0}],
                                                0.0)[0] == bd.MIN_PROJECTION_M)

# ---- overrides: a value the owner edited wins, the rest stays automatic; a second run with no edit changes nothing
used, mine = bd.resolve(p, None)
check("no record: all automatic", mine == [] and used["radius"] == p["radius"])
rec = bd.record(p, used, mine, ["why"])
check("record: values, why, auto", rec["auto"]["radius"] == p["radius"] and rec["why"][0] == "why"
      and set(bd.OVERRIDABLE) <= set(rec))
used2, mine2 = bd.resolve(p, json.loads(json.dumps(rec)))
check("idempotent: the record written back changes nothing", mine2 == [] and used2 == used, (used2, used))
edited = {**rec, "projection_height": 4.0, "center": [1.0, 2.0]}
used3, mine3 = bd.resolve(p, edited)
check("owner's edits win, key by key", used3["projection_height"] == 4.0 and used3["center"] == [1.0, 2.0]
      and used3["radius"] == p["radius"] and sorted(mine3) == ["center", "projection_height"], (used3, mine3))
rec3 = bd.record(p, used3, mine3)
used4, mine4 = bd.resolve(p, rec3)
check("an edit survives the next run", used4 == used3 and sorted(mine4) == ["center", "projection_height"])
check("typed in by hand (no auto): every value it has wins", bd.resolve(p, {"radius": 2500})[0]["radius"] == 2500.0)
check("a nonsense value is ignored", bd.resolve(p, {"radius": -3, "center": "x"})[1] == [])
pc = bd.projection_center_cm({"center": [1.0, 2.0], "ground_z": 0.5, "projection_height": 1.7})
check("projection centre in cm", max(abs(a - b) for a, b in zip(pc, (100.0, 200.0, 220.0))) < 1e-6, pc)


# ---- lighting.settings: the precedence of skies on recorded intake dicts (unreal stubbed)
def settings(light, inventory=None):
    from webship import intake, lighting
    tmp = Path(tempfile.mkdtemp()) / "intake.json"
    data = {"map": "M", "lighting": light} if light is not None else {"map": "M"}
    if inventory is not None:
        data["twinmotion"] = {"inventory": inventory}
    tmp.write_text(json.dumps(data), encoding="utf-8")
    with mock.patch.object(intake, "intake_path", lambda: str(tmp)):
        return lighting.settings()


from webship import lighting_presets  # noqa: E402

c = settings(None)
check("settings: nothing chosen = the automatic backdrop", c.get("hdri_source") == "auto" and c["auto_preset"] == "day"
      and c["hdri"] == lighting_presets.PRESETS["day"]["hdri"], c.get("hdri"))
check("settings: the automatic sky's exposure is its preset's", c["hdri_exposure"] == lighting_presets.PRESETS["day"]["hdri_exposure"])
check("settings: a hand-set exposure beats the preset's", settings({"hdri_exposure": 0.5})["hdri_exposure"] == 0.5)
c = settings({"sky": "engine"})
check("settings: the engine sky by name = no HDRI", not c.get("hdri") and c.get("hdri_source") is None)
c = settings({"preset": "night", "hdri": lighting_presets.PRESETS["night"]["hdri"]})
check("settings: a preset wins", c.get("hdri_source") is None and c["preset"] == "night")
c = settings({"hdri": "WebShip/hdri/x.hdr", "hdri_source": "twinmotion"})
check("settings: the Twinmotion sky wins over the automatic one", c["hdri_source"] == "twinmotion")
c = settings({"hdri": "C:/mine.hdr", "hdri_source": "auto"})
check("settings: a custom file over a stale auto marker", c.get("hdri_source") is None and c["hdri"] == "C:/mine.hdr")
SITE_DUSK = {"scene_environment": {"mDate": "2020-06-21T21:00:00",
                                   "mCoordinates": {"longitude": 2.35, "latitude": 48.85, "altitude": 0.0}}, "sun": {}}
c = settings({}, SITE_DUSK)
check("settings: the .tm's evening sun picks golden hour", c["auto_preset"] == "golden_hour" and c["sun_source"] == "twinmotion",
      (c.get("auto_preset"), c.get("sun_elevation")))
c = settings({"sun": "hdri"}, SITE_DUSK)
check("settings: Aligned to the HDRI sun with the automatic sky", c["sun_source"] == "hdri" and not c["aim_sun"], c["sun_source"])

# ---- any HDRI: backdrop_mode and the image (decide), and what the viewer gets (viewer_backdrop)
PH = {"id": "venice_sunset", "name": "Venice Sunset", "res": "2k", "sky_only": False, "hdri": "WebShip/hdri/venice_sunset_2k.hdr"}
PHS = {**PH, "id": "qwantani_dusk_2_puresky", "name": "Qwantani Dusk 2 (Pure Sky)", "sky_only": True,
       "hdri": "WebShip/hdri/qwantani_dusk_2_puresky_2k.hdr"}
check("mode: absent, unknown or a typo is auto", bd.mode({}) == "auto" and bd.mode({"backdrop_mode": "ON"}) == "on"
      and bd.mode({"backdrop_mode": "of"}) == "auto" and bd.mode(None) == "auto")
d = bd.decide({"hdri": PH["hdri"], "hdri_polyhaven": PH}, PH["hdri"])
check("auto: a Poly Haven photograph with a ground is projected as photographed", d["on"] and d["photo_ground"], d)
d = bd.decide({"hdri": PHS["hdri"], "hdri_polyhaven": PHS}, PHS["hdri"])
check("auto: a Poly Haven pure sky stays a plain dome", not d["on"] and "pure sky" in d["why"], d)
d = bd.decide({"hdri": "WebShip/hdri/odd_name_2k.hdr", "hdri_polyhaven": {**PHS, "hdri": "WebShip/hdri/odd_name_2k.hdr"}},
              "E:/P/WebShip/hdri/odd_name_2k.hdr")
check("auto: the Poly Haven record wins over the file name, absolute or relative path", not d["on"], d)
d = bd.decide({"hdri": "C:/skies/studio.hdr"}, "C:/skies/studio.hdr")
check("auto: a custom file is taken as a photograph", d["on"] and d["photo_ground"], d)
d = bd.decide({"hdri": "C:/skies/my_puresky_4k.hdr"}, "C:\\skies\\my_puresky_4k.hdr")
check("auto: puresky in the file name is sky-only", not d["on"], d)
d = bd.decide({"preset": "day"}, "kloofendal_48d_partly_cloudy_puresky_2k.hdr")
check("auto: the bundled presets (pure skies) keep their plain dome", not d["on"], d)
d = bd.decide({}, "kloofendal_48d_partly_cloudy_puresky_2k.hdr", automatic=True)
check("auto: the automatic backdrop is projected, with the synthetic ground", d["on"] and not d["photo_ground"], d)
d = bd.decide({"backdrop_mode": "off"}, "kloofendal_48d_partly_cloudy_puresky_2k.hdr", automatic=True)
check("off: even the automatic backdrop is a plain dome", not d["on"], d)
d = bd.decide({"preset": "day", "backdrop_mode": "on"}, "kloofendal_48d_partly_cloudy_puresky_2k.hdr")
check("on: a pure sky projected anyway, with the synthetic ground", d["on"] and not d["photo_ground"], d)
d = bd.decide({"hdri": "WebShip/hdri/beach_2k.hdr", "hdri_source": "twinmotion"}, "WebShip/hdri/beach_2k.hdr")
check("auto: the Twinmotion sky stays as Twinmotion shows it", not d["on"] and "Twinmotion" in d["why"], d)
d = bd.decide({"hdri": "WebShip/hdri/beach_2k.hdr", "hdri_source": "twinmotion", "backdrop_mode": "on"},
              "WebShip/hdri/beach_2k.hdr")
check("on: the Twinmotion sky projected", d["on"] and d["photo_ground"], d)
d = bd.decide({"sky": "engine", "backdrop_mode": "on"}, None)
check("engine sky: never projected, whatever the mode", not d["on"], d)
vb = bd.viewer_backdrop((1234.0, -500.0, 470.0), 300.0, 1250.0, True)
check("viewer: glTF frame (x, y, z) = (X, Z, Y) / 100, height and radius in m",
      vb == {"projection_center": [12.34, 4.7, -5.0], "ground_y": 3.0, "height": 1.7, "radius": 1250.0,
             "photo_ground": True}, vb)

print(f"\n{len(failures)} failure(s)" if failures else "\nall passed")
sys.exit(1 if failures else 0)
