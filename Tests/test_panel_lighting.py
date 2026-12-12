"""The panel's Lighting card, no Unreal: the mapping from the combo choices to the intake "lighting" keys and back
(webship/panel_lighting.py) on recorded intake dicts: the automatic backdrop, engine sky, every preset, the Twinmotion
HDRI, a custom .hdr, a hand-set sun. Run with any Python 3.11+:

    python Tests/test_panel_lighting.py

The card invents no precedence: plan() writes or removes keys and asks sun.resolve (the real one) what the rules make of
them, so every case also checks the resolved sun_source. lighting_presets imports unreal at module level, so a stub
module stands in for it (only PRESETS is read).
"""

import copy
import os
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.modules["unreal"] = mock.MagicMock(name="unreal")

from webship import backdrop as bd  # noqa: E402
from webship import panel_lighting as pl  # noqa: E402
from webship import sun  # noqa: E402
from webship import lighting_presets as lp  # noqa: E402

PRESETS = lp.PRESETS
LABEL = {k: p["label"] for k, p in PRESETS.items()}
failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


SITE = {"scene_environment": {"mDate": "2020-07-15T14:00:00",
                              "mCoordinates": {"longitude": 4.84, "latitude": 45.76, "altitude": 0.0}}, "sun": {}}
TM_REC = {"extracted": "WebShip/hdri/beach_2k.hdr", "kind": "sky_dome", "name": "beach_2k", "intensity": 1.0,
          "angle_deg": 30.0, "sun_matching": True}
INV_SITE_TM = {**SITE, "hdri": TM_REC}          # a scene with a date and site and an extracted sky
INV_TM_ONLY = {"hdri": TM_REC}                  # an extracted sky, no date or site
INV_SITE = dict(SITE)                           # a date and site, no extracted sky
CUSTOM = "C:/skies/studio.hdr"


def run(lighting, inv, sky, sun_choice, exposure="", shown="", rotation="", custom=None):
    return pl.plan(lighting, inv, PRESETS, sky, sun_choice, exposure, shown, rotation, custom)


def source(lighting, inv):
    return sun.resolve(bd.sun_lighting(lighting), inv)["sun_source"]   # as lighting.settings asks it


def back(lighting, inv):
    i = pl.initial(lighting, inv, PRESETS)
    return i["sky"], i["sun"]


# ---- options
opts = pl.sky_options(PRESETS, True)
check("sky options: automatic backdrop first, engine, presets in order, Twinmotion, picker",
      opts == [pl.AUTO, pl.ENGINE, *LABEL.values(), pl.TM, pl.POLYHAVEN_NEW, pl.CUSTOM_NEW], str(opts))
check("sky options: Twinmotion not applicable when absent", pl.sky_options(PRESETS, False)[-3] == pl.TM_NONE)
check("sky options: a known custom file before the gallery and the picker",
      pl.sky_options(PRESETS, True, CUSTOM)[-3:] == ["Custom: studio.hdr", pl.POLYHAVEN_NEW, pl.CUSTOM_NEW])
check("sun options: Hand-set only when the intake holds one", pl.SUN_KEEP not in pl.sun_options(False)
      and pl.sun_options(True)[-1] == pl.SUN_KEEP)
check("sun options: the date's sun only with a date and site", pl.SUN_TM not in pl.sun_options(False, site=False)
      and pl.SUN_TM in pl.sun_options(False) and pl.has_site(INV_SITE) and not pl.has_site(INV_TM_ONLY))
check("Twinmotion sky available only with an extracted record", pl.tm_available(INV_TM_ONLY)
      and not pl.tm_available(INV_SITE) and not pl.tm_available(None)
      and not pl.tm_available({"hdri": {**TM_REC, "extracted": None}})
      and not pl.tm_available({"hdri": {**TM_REC, "reason": "not used by the scene"}}))

# ---- the automatic backdrop: the default when nothing is chosen
check("nothing chosen, no site: starts on the automatic backdrop and Default", back({}, None) == (pl.AUTO, pl.SUN_DEFAULT))
ran = {"hdri_source": "auto", "hdri_auto": {"preset": "golden_hour", "hdri_exposure": 1.5}, "sun_source": "twinmotion",
       "backdrop": {"center": [1.0, 2.0], "radius": 1000.0, "ground_z": 0.0, "projection_height": 1.7}}
lab = f"{pl.AUTO} ({LABEL['golden_hour']})"
check("after a run the label names the preset it matched", back(ran, INV_SITE) == (lab, pl.SUN_TM)
      and pl.initial(ran, INV_SITE, PRESETS)["sky_options"][0] == lab)
check("after a run the exposure box shows the matched preset's", pl.initial(ran, INV_SITE, PRESETS)["exposure"] == "1.5")
new, why = run({}, INV_SITE, pl.AUTO, pl.SUN_TM)
check("auto + date sun: no sky keys, the site's sun", new == {"sun": "twinmotion"} and source(new, INV_SITE) == "twinmotion", (new, why))
new, why = run({}, None, lab, pl.SUN_HDRI)
check("auto + aligned: the automatic image's sun (resolve sees an image)", new == {"sun": "hdri"}
      and source(new, None) == "hdri", (new, why))
new, why = run({"preset": "day", "hdri": PRESETS["day"]["hdri"], "hdri_exposure": 1.5, "sun_intensity": 3.14},
               None, pl.AUTO, pl.SUN_DEFAULT)
check("preset -> auto: the preset and its own keys go", new == {"sun": "default"}, (new, why))
new, why = run({"sky": "engine"}, None, pl.AUTO, pl.SUN_DEFAULT)
check("engine -> auto: the engine marker goes", new == {"sun": "default"}, (new, why))
new, _ = run(ran, INV_SITE, lab, pl.SUN_TM)
check("auto again keeps the run's outputs and the backdrop record", new.get("backdrop") == ran["backdrop"]
      and new.get("hdri_auto") == ran["hdri_auto"], new)
cur = pl.describe(ran, INV_SITE, PRESETS)
check("current row: the automatic backdrop, its preset and projection", "automatic backdrop (Golden hour" in cur
      and "hdri_source auto" in cur and "projected from 1.70 m" in cur and "1000 m radius" in cur, cur)

# ---- engine sky: asked for by name ("sky": "engine"), else the automatic backdrop would take its place
new, why = run({}, INV_SITE, pl.ENGINE, pl.SUN_TM)
check("engine + date sun: no hdri, sun from the site", new == {"sun": "twinmotion", "sky": "engine"}
      and source(new, INV_SITE) == "twinmotion", (new, why))
check("engine by name: starts on Engine sky", back({"sky": "engine"}, None) == (pl.ENGINE, pl.SUN_DEFAULT))
check("engine by name, not the backdrop", not bd.wanted(new))
new, _ = run({"sky": "engine"}, None, LABEL["day"], pl.SUN_HDRI)
check("engine -> preset: the engine marker goes", "sky" not in new and new["preset"] == "day", new)
new, why = run({}, INV_SITE, pl.ENGINE, pl.SUN_HDRI)
check("engine + aligned sun: refused (no HDRI sun)", new is None and "can't go with" in why, why)
new, why = run({}, None, pl.ENGINE, pl.SUN_HDRI)
check("engine + aligned sun, no site: refused, says why", new is None and "no HDRI sun" in why, why)
new, _ = run({}, None, pl.ENGINE, pl.SUN_DEFAULT, exposure="1.5", shown="0")
check("engine exposure writes exposure_bias, not hdri_exposure", new == {"exposure_bias": 1.5, "sun": "default",
                                                                          "sky": "engine"}, new)

# ---- every preset
for key, p in PRESETS.items():
    new, why = run({}, INV_SITE, p["label"], pl.SUN_HDRI)
    want = {k: v for k, v in p.items() if k != "label"} | {"preset": key, "sun": "hdri"}
    check(f"preset {key}: the preset's own keys", new == want, (new, why))
    check(f"preset {key}: resolved sun is the preset's", new is not None and source(new, INV_SITE) == "preset")
    check(f"preset {key}: round trip", new is not None and back(new, INV_SITE) == (p["label"], pl.SUN_HDRI))
new, why = run({}, INV_SITE, LABEL["day"], pl.SUN_TM)
check("preset + date sun: applicable, the site's sun with the preset's sky", new is not None and new["sun"] == "twinmotion"
      and new["preset"] == "day" and sun.resolve(new, INV_SITE)["aim_sun"] is True, (new, why))
check("preset + date sun: round trip", back(new, INV_SITE) == (LABEL["day"], pl.SUN_TM))
new, _ = run({}, INV_SITE, LABEL["day"], pl.SUN_DEFAULT)
check("preset + Default with a site: default", source(new, INV_SITE) == "default" and back(new, INV_SITE)[1] == pl.SUN_DEFAULT)

# a preset replaces a Twinmotion sky and a custom one: their keys go
tm_lighting, _ = run({}, INV_TM_ONLY, pl.TM, pl.SUN_HDRI)
new, _ = run(tm_lighting, INV_TM_ONLY, LABEL["clear"], pl.SUN_HDRI)
check("preset after the Twinmotion sky: its markers are gone", new is not None and not any(
    k in new for k in ("hdri_source", "twinmotion_sky_angle_deg", "hdri_sun_matching", "twinmotion_auto"))
      and new["preset"] == "clear" and new["hdri"] == PRESETS["clear"]["hdri"], new)
# the same preset again keeps a hand-tuned number
tuned = {**{k: v for k, v in PRESETS["day"].items() if k != "label"}, "preset": "day", "sun_intensity": 5.0}
new, _ = run(tuned, None, LABEL["day"], pl.SUN_HDRI)
check("same preset again keeps the hand-tuned sun", new["sun_intensity"] == 5.0)

# ---- the Twinmotion HDRI
new, why = run({}, INV_SITE_TM, pl.TM, pl.SUN_HDRI)
check("Twinmotion + aligned: keys as tm_hdri.lighting_for", new is not None and new["hdri_source"] == "twinmotion" and new["sun"] == "hdri"
      and new["hdri"] == TM_REC["extracted"] and new["twinmotion_sky_angle_deg"] == 30.0
      and new["hdri_sun_matching"] is True and new["twinmotion_auto"]["hdri_exposure"] == new["hdri_exposure"], (new, why))
check("Twinmotion + aligned: twinmotion_hdri sun", source(new, INV_SITE_TM) == "twinmotion_hdri")
check("Twinmotion + aligned: round trip", back(new, INV_SITE_TM) == (pl.TM, pl.SUN_HDRI))
new, _ = run({}, INV_SITE_TM, pl.TM, pl.SUN_TM)
check("Twinmotion + date sun: matching off, the date's sun", new["hdri_sun_matching"] is False and new["sun"] == "twinmotion"
      and source(new, INV_SITE_TM) == "twinmotion" and back(new, INV_SITE_TM) == (pl.TM, pl.SUN_TM))
new, why = run({}, INV_TM_ONLY, pl.TM, pl.SUN_TM)
check("Twinmotion + date sun, no site: refused", new is None and "no Twinmotion date and site" in why, why)
new, why = run({}, INV_SITE, pl.TM, pl.SUN_HDRI)
check("Twinmotion sky absent: refused", new is None and "no extracted Twinmotion HDRI" in why, why)
new, why = run({}, INV_SITE, pl.TM_NONE, pl.SUN_HDRI)
check("the 'none in this scene' option is not applicable", new is None)
# a hand-tuned exposure on the Twinmotion sky survives; the box overrides it
t1, _ = run({}, INV_TM_ONLY, pl.TM, pl.SUN_HDRI)
hand = {**t1, "hdri_exposure": 3.2}
t2, _ = run(hand, INV_TM_ONLY, pl.TM, pl.SUN_HDRI, exposure="3.2", shown="3.2")
check("Twinmotion again: the hand-tuned exposure is kept", t2["hdri_exposure"] == 3.2 and "hdri_exposure" not in t2["twinmotion_auto"])
t3, _ = run(hand, INV_TM_ONLY, pl.TM, pl.SUN_HDRI, exposure="1", shown="3.2")
check("an edited exposure box wins", t3["hdri_exposure"] == 1.0)

# ---- custom .hdr
new, why = run({}, INV_SITE, pl.CUSTOM_NEW, pl.SUN_TM, custom=CUSTOM)
check("custom + date sun", new == {"hdri": CUSTOM, "sun": "twinmotion"} and source(new, INV_SITE) == "twinmotion", (new, why))
check("custom: round trip", back(new, INV_SITE) == ("Custom: studio.hdr", pl.SUN_TM))
new, why = run({}, INV_SITE, pl.CUSTOM_NEW, pl.SUN_HDRI, custom=CUSTOM)
check("custom + aligned, with a site: the HDRI's own sun", new == {"hdri": CUSTOM, "sun": "hdri"}
      and source(new, INV_SITE) == "hdri", (new, why))
new, _ = run({}, None, pl.CUSTOM_NEW, pl.SUN_HDRI, custom=CUSTOM)
check("custom + aligned, no site", new == {"hdri": CUSTOM, "sun": "hdri"} and source(new, None) == "hdri")
new, why = run({}, INV_SITE, pl.CUSTOM_NEW, pl.SUN_TM)
check("custom without a file: refused", new is None and "Choose the .hdr" in why, why)
known = {"hdri": CUSTOM, "hdri_exposure": 1.0}
new, _ = run(known, None, "Custom: studio.hdr", pl.SUN_DEFAULT, exposure="1", shown="1")
check("a known custom file needs no new pick", new == {**known, "sun": "default"}, new)
new, _ = run({**tuned}, None, pl.CUSTOM_NEW, pl.SUN_DEFAULT, custom=CUSTOM)
check("custom after a preset: the preset's keys go, a hand-set sun_intensity stays",
      new == {"hdri": CUSTOM, "sun_intensity": 5.0, "sun": "default"}, new)

# ---- hand-set sun (the combo cannot express it): kept unless another choice is made
hand_sun = {"sun_rotation": [-30.0, 120.0], "hdri": CUSTOM}
check("hand-set sun shows as Hand-set (keep)", back(hand_sun, INV_SITE) == ("Custom: studio.hdr", pl.SUN_KEEP))
new, _ = run(hand_sun, INV_SITE, "Custom: studio.hdr", pl.SUN_KEEP)
check("keep leaves sun_rotation alone", new == hand_sun and source(new, INV_SITE) == "user", new)
new, _ = run(hand_sun, INV_SITE, "Custom: studio.hdr", pl.SUN_TM)
check("picking another sun removes the hand-set one", "sun_rotation" not in new and source(new, INV_SITE) == "twinmotion", new)
check("old hand-edited sun_yaw also reads as Hand-set", back({"sun_yaw": 90.0}, None)[1] == pl.SUN_KEEP)

# ---- leaving a preset takes its own keys, never a hand edit
night = {**{k: v for k, v in PRESETS["night"].items() if k != "label"}, "preset": "night"}
new, _ = run(night, None, pl.ENGINE, pl.SUN_DEFAULT)
check("preset -> engine: the night sun (0 lux) does not stay", new == {"sun": "default", "sky": "engine"}, new)
night_hand = {**night, "sun_intensity": 4.0}
new, _ = run(night_hand, None, pl.ENGINE, pl.SUN_DEFAULT)
check("preset -> engine: a hand-set sun_intensity stays", new == {"sun_intensity": 4.0, "sun": "default", "sky": "engine"}, new)

# ---- exposure and rotation boxes
new, _ = run({}, None, LABEL["day"], pl.SUN_HDRI, exposure="1.5", shown="1.5")
check("untouched exposure box: the new preset's own", new["hdri_exposure"] == PRESETS["day"]["hdri_exposure"])
new, _ = run({}, None, LABEL["day"], pl.SUN_HDRI, exposure="-0.5", shown="2")
check("edited exposure box: written", new["hdri_exposure"] == -0.5)
new, why = run({}, None, LABEL["day"], pl.SUN_HDRI, exposure="bright", shown="2")
check("exposure not a number: refused", new is None and "Exposure must be a number" in why, why)
new, why = run({}, None, LABEL["day"], pl.SUN_HDRI, exposure="40", shown="2")
check("exposure out of range: refused", new is None and "from -10 to 10" in why, why)
new, _ = run({}, None, LABEL["day"], pl.SUN_HDRI, rotation="90")
check("rotation set", new["hdri_rotation_deg"] == 90.0)
new, _ = run({**new, "preset": "day"}, None, LABEL["day"], pl.SUN_HDRI, rotation="")
check("blank rotation = automatic (key removed)", "hdri_rotation_deg" not in new)
new, why = run({}, None, LABEL["day"], pl.SUN_HDRI, rotation="left")
check("rotation not a number: refused", new is None and "Sky rotation must be a number" in why, why)
i = pl.initial({"hdri": CUSTOM, "hdri_exposure": 1.25, "hdri_rotation_deg": 45.0}, None, PRESETS)
check("boxes start from the intake", i["exposure"] == "1.25" and i["rotation"] == "45", str(i))

# ---- the Current row
cur = pl.describe({"preset": "day", "hdri": PRESETS["day"]["hdri"], "hdri_exposure": 1.5, "sun_source": "preset",
                   "hdri_rotation_applied": 12.34}, None, PRESETS)
check("current row: sky, sun source, exposure, turn", "Day, partly cloudy" in cur and "sun preset" in cur
      and "+1.5 EV" in cur and "12.3 deg" in cur and "hdri_source preset" in cur, cur)
cur = pl.describe({**t1, "sun_source": "twinmotion_hdri"}, INV_TM_ONLY, PRESETS)
check("current row: Twinmotion sky by name", "Twinmotion HDRI beach_2k" in cur and "hdri_source twinmotion" in cur, cur)
check("current row: engine sky", "Engine sky" in pl.describe({"sun_source": "default", "sky": "engine"}, None, PRESETS))

# ---- every Sky x Sun pair the owner can pick is applicable (the combo hides the date's sun without a site)
SKIES = [pl.AUTO, pl.ENGINE, *LABEL.values(), pl.TM, pl.CUSTOM_NEW]
INVS = {"site + Twinmotion sky": INV_SITE_TM, "site only": INV_SITE, "Twinmotion sky only": INV_TM_ONLY, "nothing": None}
refused, applied = [], 0
for iname, inv in INVS.items():
    offered = pl.initial({}, inv, PRESETS)["sun_options"]
    for sky_label in SKIES:
        for sun_label in offered:
            if sun_label == pl.SUN_KEEP:
                continue
            new, why = run({}, inv, sky_label, sun_label, custom=CUSTOM)
            impossible = ((sky_label == pl.TM and not pl.tm_available(inv)) or (sun_label == pl.SUN_HDRI and sky_label == pl.ENGINE))
            if new is None:
                refused.append((iname, sky_label, sun_label, why))
                continue
            applied += 1
            got = source(new, inv)
            wanted = pl.SUN_SOURCES[sun_label]
            if got not in wanted:
                refused.append((iname, sky_label, sun_label, f"resolved {got}"))
            if impossible:
                refused.append((iname, sky_label, sun_label, "planned an impossible pair"))
bad = [r for r in refused if not ((r[1] == pl.TM and not pl.tm_available(INVS[r[0]])) or (r[2] == pl.SUN_HDRI and r[1] == pl.ENGINE))]
check("every offered pair plans and resolves to the sun chosen", not bad and applied > 60, f"{applied} planned; unexpected {bad[:3]}")
check("refused only: no Twinmotion HDRI, or the HDRI's sun on the engine sky",
      all((r[1] == pl.TM and not pl.tm_available(INVS[r[0]])) or (r[2] == pl.SUN_HDRI and r[1] == pl.ENGINE) for r in refused),
      str(refused[:3]))
check("the date's sun is not offered without a site", all(pl.SUN_TM not in pl.initial({}, INVS[n], PRESETS)["sun_options"]
                                                       for n in ("Twinmotion sky only", "nothing")))
new, why = run({}, None, pl.ENGINE, pl.SUN_TM)
check("the date's sun without a site (typed in by hand) is refused with the reason", new is None and "no Twinmotion date and site" in why)

# ---- the sun file of a custom .hdr is made when missing (Tools/hdri_sun.py's analysis), or the reason is given
import json, tempfile  # noqa: E402
from webship import hdri  # noqa: E402
tmp = Path(tempfile.mkdtemp())
w, h = 32, 16
rows = bytearray()
for y in range(h):
    for x in range(w):
        rows += bytes((255, 255, 255, 136)) if (x, y) == (8, 3) else bytes((20, 20, 20, 128))
(tmp / "sky.hdr").write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n" % (h, w) + bytes(rows))
info = hdri.ensure_sidecar(tmp / "sky.hdr")
check("sidecar made for a custom .hdr", (tmp / "sky.json").is_file() and info["size"] == [w, h]
      and abs(info["u"] - 8.5 / w) < 1e-3 and info["elevation"] > 0 and {"sun_yaw", "sun_pitch", "azimuth"} <= set(info), str(info))
(tmp / "bad.hdr").write_bytes(b"not an image")
try:
    hdri.ensure_sidecar(tmp / "bad.hdr")
    check("a file that is not an HDR says why", False)
except RuntimeError as e:
    check("a file that is not an HDR says why", "cannot find the sun" in str(e), str(e))

# ---- Poly Haven: the gallery's file and record (webship/polyhaven.py), and the Backdrop combo
PH_REL = "WebShip/hdri/venice_sunset_2k.hdr"
PH_REC = {"id": "venice_sunset", "name": "Venice Sunset", "res": "2k", "sky_only": False,
          "url": "https://polyhaven.com/a/venice_sunset", "hdri": PH_REL}
check("Poly Haven... without a pick: refused, says the gallery", run({}, None, pl.POLYHAVEN_NEW, pl.SUN_DEFAULT)[0] is None
      and "Poly Haven gallery" in run({}, None, pl.POLYHAVEN_NEW, pl.SUN_DEFAULT)[1])
new, why = pl.plan({"preset": "day", **{k: PRESETS["day"][k] for k in pl.PRESET_OWNED}}, INV_SITE, PRESETS,
                   pl.POLYHAVEN_NEW, pl.SUN_HDRI, "", "", "", PH_REL, polyhaven=PH_REC)
check("Poly Haven pick: hdri + its record, the preset gone", new == {"hdri": PH_REL, "hdri_polyhaven": PH_REC, "sun": "hdri"},
      (new, why))
check("Poly Haven pick: the HDRI's own sun", source(new, INV_SITE) == "hdri")
i = pl.initial(new, INV_SITE, PRESETS)
check("Poly Haven pick: shown by name and resolution", i["sky"] == "Poly Haven: Venice Sunset (2k)"
      and i["sky_options"][-3:] == ["Poly Haven: Venice Sunset (2k)", pl.POLYHAVEN_NEW, pl.CUSTOM_NEW], i["sky_options"])
again, _w = run(new, INV_SITE, "Poly Haven: Venice Sunset (2k)", pl.SUN_HDRI)
check("Poly Haven label again: the same file and record, no new pick", again == new, again)
check("Poly Haven: the current row names it", "Sky Poly Haven Venice Sunset" in pl.describe(new, INV_SITE, PRESETS))
other, _w = run(new, INV_SITE, pl.CUSTOM_NEW, pl.SUN_HDRI, custom=CUSTOM)
check("a hand-picked file after it: the Poly Haven record goes", other == {"hdri": CUSTOM, "sun": "hdri"}, other)
pre, _w = run(new, INV_SITE, LABEL["clear"], pl.SUN_HDRI)
check("a preset after it: the Poly Haven record goes", "hdri_polyhaven" not in pre and pre["preset"] == "clear", pre)
check("backdrop options: Auto says what it gives, then the two forced ones",
      pl.initial(new, INV_SITE, PRESETS)["backdrop_options"] == ["Auto (ground-projected)", pl.BACKDROP_ON, pl.BACKDROP_OFF]
      and pl.initial({"preset": "day"}, None, PRESETS)["backdrop"] == "Auto (plain dome)"
      and pl.initial({}, None, PRESETS)["backdrop"] == "Auto (ground-projected)"
      and pl.initial({"sky": "engine"}, None, PRESETS)["backdrop"] == "Auto (no HDRI)")
sky_ph = {**new, "hdri_polyhaven": {**PH_REC, "sky_only": True}}
check("backdrop Auto follows the Poly Haven record", pl.initial(sky_ph, None, PRESETS)["backdrop"] == "Auto (plain dome)")
on, _w = pl.plan(new, INV_SITE, PRESETS, "Poly Haven: Venice Sunset (2k)", pl.SUN_HDRI, "", "", "", backdrop=pl.BACKDROP_OFF)
check("Plain dome writes backdrop_mode off, and reads back", on["backdrop_mode"] == "off"
      and pl.initial(on, INV_SITE, PRESETS)["backdrop"] == pl.BACKDROP_OFF, on)
on2, _w = pl.plan(on, INV_SITE, PRESETS, LABEL["day"], pl.SUN_HDRI, "", "", "", backdrop=pl.BACKDROP_ON)
check("Ground-projected writes on, kept across a sky change", on2["backdrop_mode"] == "on"
      and pl.initial(on2, INV_SITE, PRESETS)["backdrop"] == pl.BACKDROP_ON, on2)
au, _w = pl.plan(on2, INV_SITE, PRESETS, LABEL["day"], pl.SUN_HDRI, "", "", "", backdrop="Auto (plain dome)")
check("Auto removes the key", "backdrop_mode" not in au, au)
keep, _w = pl.plan(on2, INV_SITE, PRESETS, LABEL["day"], pl.SUN_HDRI, "", "", "", backdrop=None)
check("no Backdrop combo (panel not rebuilt): the key stays", keep["backdrop_mode"] == "on", keep)
check("an unknown backdrop is refused", pl.plan({}, None, PRESETS, pl.AUTO, pl.SUN_DEFAULT, "", "", "",
                                                  backdrop="Sideways")[0] is None)
rec = {"center": [0, 0], "radius": 1200.0, "ground_z": 0.0, "projection_height": 1.7}
cur = pl.describe({**new, "backdrop": rec, "backdrop_applied": True, "sun_source": "hdri"}, INV_SITE, PRESETS)
check("current row: a ground-projected Poly Haven sky says so", "ground-projected from 1.70 m" in cur, cur)
cur = pl.describe({**new, "backdrop": rec, "backdrop_applied": False}, INV_SITE, PRESETS)
check("current row: a plain dome does not", "ground-projected" not in cur, cur)

# ---- the plan never edits what it was given
before = copy.deepcopy(hand_sun)
run(hand_sun, INV_SITE, pl.ENGINE, pl.SUN_TM)
check("plan leaves its input alone", hand_sun == before)

# ---- the file dialog's structure (an OPENFILENAMEW is 152 bytes on 64-bit Windows, 76 on 32-bit)
import ctypes  # noqa: E402
if os.name == "nt":
    size = ctypes.sizeof(pl._ofn_class())
    check("OPENFILENAMEW size", size == (152 if ctypes.sizeof(ctypes.c_void_p) == 8 else 76), str(size))

print("PASS" if not failures else "FAIL " + ", ".join(failures))
sys.exit(1 if failures else 0)
