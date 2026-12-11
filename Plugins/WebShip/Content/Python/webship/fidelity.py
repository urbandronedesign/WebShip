"""Twinmotion fidelity: what a Datasmith export carries, and what Twinmotion authored that it loses (plain Python, no
`unreal`). The matrix and the recovery plan are in Docs/TWINMOTION_FIDELITY.md; this module is its measuring half.

    s = fidelity.survey_udatasmith("scene.udatasmith")          # every element / attribute / metadata key, counted
    inv = tmfile.inventory("project.tm")                         # what the .tm holds (weather, sun, media, people...)
    fidelity.lost_issues(s, inv)                                 # [{"code": "tm-lost-<feature>", "count": n, ...}]

check.check() adds lost_issues() to the pre-import issues (info level: nothing here stops an import, the plan's steps
recover them); Tools/tm_survey.py prints and saves both inventories (tm-step.ps1 -Step survey).

The survey never copies the machine's own paths into its output: <ResourcePath> keeps only its last folder name and
<User> (an account hash and the OS build) is reported as present, not shown.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

EXAMPLES = 3
EXAMPLE_LEN = 60
RID = "Twinmotion.ResourceID."
LIGHT_TAGS = {"Light", "PointLight", "SpotLight", "DirectionalLight", "AreaLight", "LightmassPortal", "SkyLight"}
# material parameters whose value says a Twinmotion feature is in use (name -> test on the KeyValueProperty "val")
_ON = lambda v: _num(v) > 0.5            # noqa: E731 - Twinmotion's toggles are floats 0 / 1
MATERIAL_FLAGS = {
    "wind": ("WindToggle", _ON),
    "weather": ("WeatherToggle", _ON),
    "puddles": ("PuddlesToggle", _ON),
    "season_override": ("Foliage_UseSeasonOverride", _ON),
    "auto_seasons": ("ForceAutoSeasons", _ON),
    "dusk_to_dawn": ("PS_DayNightCycleToggle", _ON),
    "blink": ("EmBlinkEnabled", _ON),
    "motion": ("EmMotionEnabled", _ON),
    "uv_scroll": ("UVSpeed", lambda v: any(abs(x) > 1e-6 for x in _color(v))),
    "triplanar": ("UseTriPlanarUVs", _ON),
    "random_uv": ("RandomizeUVs", _ON),
}


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _color(v) -> list:
    """Datasmith colour text "(R=0.1,G=0.2,B=0.3,A=1.0)" -> [0.1, 0.2, 0.3, 1.0]."""
    return [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", v or "")]


def _ex(bucket: dict, value) -> None:
    s = str(value)
    s = s if len(s) <= EXAMPLE_LEN else s[:EXAMPLE_LEN - 1] + "~"
    ex = bucket.setdefault("examples", [])
    if len(ex) < EXAMPLES and s not in ex:
        ex.append(s)


def _key_pattern(key: str) -> str:
    """Hex runs (guids, hashes) -> <hex>, so 'author_tm-meta-9bd3ed8c-75afb0f2' groups with its siblings."""
    return re.sub(r"[0-9A-Fa-f]{8,}(?:-[0-9A-Fa-f]{4,})*", "<hex>", key)


def _master(mi) -> str:
    return (mi.get("PathName") or "?").rsplit("/", 1)[-1].split(".")[0]


def survey_udatasmith(udatasmith: str | Path, root=None) -> dict:
    """Everything a .udatasmith holds, counted: elements (attributes with counts + examples, child elements), material
    parameters per master, metadata keys, tags, layers, mobility, visibility, lights, cameras, instanced vegetation,
    empty tagged actors (Twinmotion anchors) and the Twinmotion feature flags set on materials. root: an already
    parsed XML root (check.py parses the file once)."""
    path = Path(udatasmith)
    root = root if root is not None else ET.parse(path).getroot()
    app = root.find("Application")
    out: dict = {
        "file": path.name, "host": root.findtext("Host") or "?",
        "product": app.get("ProductName") if app is not None else "?",
        "product_version": app.get("ProductVersion") if app is not None else "?",
        "sdk": root.findtext("SDKVersion") or "?", "format_version": root.findtext("Version") or "?",
        "resource_folder": Path((root.findtext("ResourcePath") or "").replace("\\", "/")).name,
        "user_element": root.find("User") is not None,
        "export_seconds": _num((root.find("Export").get("Duration") if root.find("Export") is not None else 0)),
    }
    elements: dict = {}
    for e in root.iter():
        if e is root:
            continue
        b = elements.setdefault(e.tag, {"count": 0, "attrs": {}, "children": {}})
        b["count"] += 1
        for k, v in e.attrib.items():
            if e.tag == "User" or (e.tag == "ResourcePath"):
                continue                                   # private: an account hash, the OS build, a local folder
            a = b["attrs"].setdefault(k, {"count": 0})
            a["count"] += 1
            _ex(a, v)
        for c in e:
            b["children"][c.tag] = b["children"].get(c.tag, 0) + 1
    out["elements"] = dict(sorted(elements.items()))

    # material parameters per Twinmotion master: what Datasmith keeps (all of it, as KeyValueProperty)
    masters: dict = {}
    flags = {k: 0 for k in MATERIAL_FLAGS}
    for mi in root.findall("MaterialInstance"):
        m = masters.setdefault(_master(mi), {"materials": 0, "params": {}})
        m["materials"] += 1
        vals = {}
        for kv in mi.findall("KeyValueProperty"):
            name = kv.get("name") or "?"
            p = m["params"].setdefault(name, {"type": kv.get("type"), "count": 0})
            p["count"] += 1
            _ex(p, kv.get("val"))
            vals[name] = kv.get("val")
        for flag, (param, test) in MATERIAL_FLAGS.items():
            if param in vals and test(vals[param]):
                flags[flag] += 1
    out["material_masters"] = dict(sorted(masters.items(), key=lambda kv: -kv[1]["materials"]))
    out["material_flags"] = flags
    water = [mi for mi in root.findall("MaterialInstance") if _master(mi) == "M_TMWater"]
    out["water_materials"] = len(water)

    meta: dict = {}
    for md in root.findall("MetaData"):
        for kv in md.findall("KeyValueProperty"):
            k = meta.setdefault(_key_pattern(kv.get("name") or "?"), {"type": kv.get("type"), "count": 0})
            k["count"] += 1
            _ex(k, kv.get("val"))
    out["metadata_keys"] = meta
    out["metadata_blocks"] = len(root.findall("MetaData"))

    tags, layers, mobility, visible = {}, {}, {}, {}
    for e in root.iter():
        for t in e.findall("tag"):
            pat = _key_pattern(t.get("value") or "")
            tags[pat] = tags.get(pat, 0) + 1
        if e.get("layer") is not None:
            layers[e.get("layer")] = layers.get(e.get("layer"), 0) + 1
        if e.get("mobility") is not None:
            key = f"{e.tag}:{e.get('mobility')}"
            mobility[key] = mobility.get(key, 0) + 1
        if e.tag == "children":
            v = e.get("visible", "?")
            visible[v] = visible.get(v, 0) + 1
    out.update({"tags": tags, "layers": dict(sorted(layers.items(), key=lambda kv: -kv[1])), "mobility": mobility,
                "children_visible": visible})

    lights: dict = {}
    for lt in root.iter():
        if lt.tag not in LIGHT_TAGS:
            continue
        units = lt.find("IntensityUnits")
        key = f"{lt.get('type') or lt.tag}|{units.get('value') if units is not None else '?'}|" \
              f"{'IES' if lt.find('IESTexture') is not None else 'no IES'}"
        lights[key] = lights.get(key, 0) + 1
    out["lights"] = lights
    # IES profiles: Twinmotion's lights point at its own library (/Game/Library/Lights/_common/IES_10), which the export
    # does not write (Serre_GRP01: 10 IES lights, no IES asset under Content/): the light arrives without its profile
    ies: dict = {}
    for t in root.iter("IESTexture"):
        name = t.get("name") or ""
        rel = name.split(".")[0][len("/Game/"):] if name.startswith("/Game/") else None
        present = bool(rel) and (path.parent / "Content" / (rel + ".uasset")).is_file()
        b = ies.setdefault(name.rsplit("/", 1)[-1].split(".")[0] or "?", {"lights": 0, "in_export": present})
        b["lights"] += 1
    out["ies_profiles"] = ies

    cams = []
    for c in root.iter("Camera"):
        post = c.find("Post")
        cams.append({"label": c.get("label"), "focal_mm": _num(c.find("FocalLength").get("value")) if c.find("FocalLength") is not None else None,
                     "dof": (c.find("DepthOfField").get("enabled") == "1") if c.find("DepthOfField") is not None else None,
                     "post_settings": len(list(post)) if post is not None else 0})
    out["cameras"] = cams
    out["hism"] = [{"label": h.get("label"), "instances": int(_num((h.find("Instances").get("count") if h.find("Instances") is not None else 0)))}
                   for h in root.iter("ActorHierarchicalInstancedStaticMesh")]
    geo = root.find("Geolocation")
    out["geolocation"] = {"present": geo is not None, "values": dict(geo.attrib) if geo is not None else {},
                          "children": len(list(geo)) if geo is not None else 0}

    anchors: dict = {}
    for a in root.iter("Actor"):
        kids = a.find("children")
        if (kids is None or len(kids) == 0) and any((t.get("value") or "").startswith(RID) for t in a.findall("tag")):
            layer = a.get("layer") or "?"
            anchors[layer] = anchors.get(layer, 0) + 1
    out["empty_anchors_by_layer"] = anchors
    return out


def _issue(code: str, count: int, message: str, source: str) -> dict:
    return {"severity": "info", "code": f"tm-lost-{code}", "count": count, "source": source,
            "message": message, "auto": False}


def _fmt(v) -> str:
    if isinstance(v, dict) and "by_media" in v:
        vals = sorted({str(x) for x in v["by_media"].values()})
        return " / ".join(vals[:3]) + " (varies by image)"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def lost_issues(survey: dict, tm: dict | None = None) -> list:
    """One info issue per Twinmotion feature this scene uses that the Datasmith route loses ("tm-lost-<feature>",
    naming the count). tm: tmfile.inventory() of the project's .tm, or None (then only what the XML shows). Features
    with nothing to lose in this scene are not listed. The recovery mechanisms are the plan's steps
    (Docs/TWINMOTION_FIDELITY.md); none is automatic yet, so "auto" is False."""
    out: list = []
    tm = tm or {}
    twinmotion = survey.get("host") == "Twinmotion" or bool(tm)
    flags = survey.get("material_flags", {})

    people = tm.get("people_animated")
    if people:
        names = sorted({p["name"] for p in people})
        out.append(_issue("animated-people", len(people), f"{len(people)} animated people ({', '.join(names[:5])}) export "
                          "as empty actors: nothing is drawn in Unreal or on the web", "tm"))
    elif survey.get("empty_anchors_by_layer", {}).get("Character"):
        n = survey["empty_anchors_by_layer"]["Character"]
        out.append(_issue("animated-people", n, f"{n} empty actors on the Character layer (animated people, probably): "
                          "nothing is drawn; the .tm names them", "udatasmith"))

    if tm.get("weather"):
        w = tm["weather"]
        parts = []
        if w.get("mVCloudsEnabled"):
            parts.append(f"clouds {_fmt(w.get('mCloudsCoverage'))}")
        if w.get("mFogEnabled"):
            parts.append(f"fog density {_fmt(w.get('mFogDensity'))}")
        if w.get("mWindEnabled"):
            parts.append(f"wind {_fmt(w.get('mWindSpeedFactor'))} toward {_fmt(w.get('mWindDirection'))} deg")
        if _num(w.get("mWeather") if not isinstance(w.get("mWeather"), dict) else 1) > 0:
            parts.append(f"rain/snow {_fmt(w.get('mWeather'))}")
        if parts:
            out.append(_issue("weather", 1, "Twinmotion weather is not exported: " + ", ".join(parts)
                              + (f"; {flags.get('weather', 0)} materials react to it" if flags.get("weather") else ""), "tm"))
    elif twinmotion:
        out.append(_issue("weather", 1, "Twinmotion weather (clouds, fog, wind, rain) is not exported; give the .tm to "
                          "read its values", "udatasmith"))

    sun = tm.get("sun") or {}
    scene = tm.get("scene_environment") or {}
    if sun.get("mDate") or sun.get("mCoordinates") or scene:
        # the scene's own values first (what the viewport shows); the images may each override them
        date = scene.get("mDate") or sun.get("mDate")
        c = scene.get("mCoordinates") or sun.get("mCoordinates")
        where = (f"lat {c['latitude']:.3f} lon {c['longitude']:.3f}" if isinstance(c, dict) and "latitude" in c
                 else _fmt(c))
        varies = [k[1:] for k in ("mDate", "mCoordinates", "mSunTemperature") if isinstance(sun.get(k), dict)
                  and "by_media" in sun[k]]
        out.append(_issue("sun-time", 1, f"sun and sky of {_fmt(date)} at {where} are not exported "
                          f"(Datasmith Geolocation {'has values' if survey.get('geolocation', {}).get('values') else 'is empty'}"
                          + (f"; images change {', '.join(varies)}" if varies else "")
                          + "): the lighting step uses a preset instead", "tm"))
    elif twinmotion:
        out.append(_issue("sun-time", 1, "time of day, location and sun are not exported (no .tm read)", "udatasmith"))

    if tm.get("hdri"):
        used = (tm.get("sun") or {}).get("mSkyDomeHDRI") or (tm.get("sun") or {}).get("mBackdropHDRI")
        # used: the intake extracts it (webship/tm_hdri.py) and the lighting step uses it, but the export still lacks
        # it, and a backdrop's ground projection is not reproduced, so the line stays (worded for what happens)
        out.append(_issue("hdri", len(tm["hdri"]), f"{len(tm['hdri'])} HDRI image(s) in the project "
                          f"({', '.join(sorted(set(tm['hdri']))[:3])}), "
                          + ("used as the sky: not exported; the intake extracts it to WebShip/hdri for the lighting step"
                             if used else "imported but not used as the sky: not exported"), "tm"))

    cam = tm.get("camera") or {}
    exp = tm.get("exposure") or {}
    if cam or exp:
        bits = [f"{k[1:]} {_fmt(v)}" for k, v in (("mManualExposureBias", exp.get("mManualExposureBias")),
                                                  ("mVignetteIntensity", cam.get("mVignetteIntensity")),
                                                  ("mConvolutionBloomIntensity", cam.get("mConvolutionBloomIntensity")),
                                                  ("mWhiteTemperature", exp.get("mWhiteTemperature")),
                                                  ("mDofEnabled", cam.get("mDofEnabled"))) if v is not None]
        images = sum(1 for m in tm.get("media", []) if m.get("kind", "image") == "image")
        out.append(_issue("camera-look", images, f"the look of {images} images (exposure, white balance, vignette, bloom, "
                          f"depth of field, LUT) is not exported: {', '.join(bits)}", "tm"))
    elif any(c.get("post_settings", 0) == 0 for c in survey.get("cameras", [])) and twinmotion and survey.get("cameras"):
        n = len(survey["cameras"])
        out.append(_issue("camera-look", n, f"{n} cameras arrive with an empty post-process block (exposure, vignette, "
                          "bloom, DOF are lost)", "udatasmith"))

    ies = {k: v for k, v in survey.get("ies_profiles", {}).items() if not v.get("in_export")}
    if ies:
        n = sum(v["lights"] for v in ies.values())
        out.append(_issue("ies", n, f"{n} lights use Twinmotion IES profiles the export does not contain "
                          f"({', '.join(sorted(ies)[:5])}): they light without their beam shape", "udatasmith"))
    images = [m["name"] for m in tm.get("media", []) if m.get("kind", "image") == "image"]
    exported = {c.get("label") for c in survey.get("cameras", [])}
    missing = [n for n in images if n not in exported]
    if missing:
        out.append(_issue("media", len(missing), f"{len(missing)} Twinmotion images are not cameras in the export "
                          f"({', '.join(missing[:5])}); the .tm has their position", "tm"))

    if flags.get("wind"):
        w = (tm.get("weather") or {}).get("mWindEnabled")
        out.append(_issue("vegetation-wind", flags["wind"], f"{flags['wind']} materials sway in the wind in Twinmotion"
                          + (" (wind on)" if w else "") + "; WebShip's Unreal masters are static, the web viewer sways foliage "
                          "with one default amplitude (wind.js), not Twinmotion's strength and direction", "udatasmith"))
    season = (tm.get("weather") or {}).get("mSeasonForVegetation")
    if flags.get("season_override") or (season is not None and not isinstance(season, dict) and _num(season) != 0):
        n = flags.get("season_override") or flags.get("auto_seasons") or 1
        out.append(_issue("seasons", n, f"vegetation season {_fmt(season)} ({n} foliage materials follow it): the season "
                          "colour maps are dropped", "tm" if season is not None else "udatasmith"))
    anim = flags.get("blink", 0) + flags.get("motion", 0) + flags.get("uv_scroll", 0) + flags.get("dusk_to_dawn", 0)
    if anim:
        out.append(_issue("material-animation", anim, f"{anim} animated materials (blink {flags.get('blink', 0)}, motion "
                          f"{flags.get('motion', 0)}, scrolling UVs {flags.get('uv_scroll', 0)}, lit at dusk "
                          f"{flags.get('dusk_to_dawn', 0)}): exported as still materials", "udatasmith"))
    uv = flags.get("triplanar", 0) + flags.get("random_uv", 0)
    if uv:
        out.append(_issue("uv-projection", uv, f"{uv} materials use triplanar or randomised UVs "
                          f"({flags.get('triplanar', 0)} / {flags.get('random_uv', 0)}): WebShip's masters map plain UVs", "udatasmith"))
    ocean = (tm.get("ocean") or {}).get("mIsEnabled")
    water = survey.get("water_materials", 0) + tm.get("water_volumes", 0) + (1 if ocean is True else 0)
    if water:
        out.append(_issue("water", water, f"water: {survey.get('water_materials', 0)} water materials (waves, caustics), "
                          f"{tm.get('water_volumes', 0)} water volumes, ocean {'on' if ocean is True else 'off'}: "
                          "exported as tinted glass", "tm" if tm else "udatasmith"))
    hidden = {k: v for k, v in (tm.get("hidden") or {}).items() if k not in ("tree_growth", "background")}
    if hidden:
        n = sum(hidden.values())
        out.append(_issue("hidden", n, f"{n} objects hidden in Twinmotion are not exported ("
                          + ", ".join(f"{v} {k}" for k, v in sorted(hidden.items())) + ")", "tm"))
    veh = tm.get("vehicles") or {}
    if veh:
        n = sum(veh.values())
        out.append(_issue("vehicles", n, f"{n} vehicles: exported static (paths and animation are lost)", "tm"))
    return out
