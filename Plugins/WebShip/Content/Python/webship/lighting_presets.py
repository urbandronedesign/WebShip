"""Lighting presets and Twinmotion lighting removal (menu WebShip > Light baking).

A preset is a set of intake.json "lighting" keys: the sky (a CC0 Poly Haven sky-only HDRI in the plugin's
Templates/HDRI, its sun found by Tools/hdri_sun.py), the sun (intensity, colour temperature, 0 = none), the sky light,
the exposure and whether Twinmotion's lamps light the bake. apply_preset() writes them and re-runs the lighting step
in the open editor (webship.lighting.setup: one undo step, then the map is saved); then bake (bake_now, or
Tools/tm-step.ps1 -Step bake with the editor closed). The keys stay in intake.json, so later headless runs
(tm-step lighting / all) keep the preset; any key can be adjusted there by hand.

Exposure values are starting points (UE manual exposure bias, EV); the three.js viewer measures its own.

preset_settings(name) is a preset's intake keys (pure); apply_settings(world, settings) puts only its LIGHT on a loaded
world without writing intake.json or saving: the lighting scenarios' bakes (light_layers.scenario_state, on the
<Map>_Layer copy).

remove_twinmotion_lighting(): deletes what the Datasmith import brought for lighting (lamps, sun, sky light, fog,
atmosphere, clouds, post-process volumes): everything not made by WebShip (WS_*). One undo step. A Datasmith
reimport would bring them back.
"""

from __future__ import annotations

import os

import unreal

from webship import effects as _effects
from webship import intake as _intake

PRESETS = {
    "day": {
        "label": "Day, partly cloudy",
        "hdri": "kloofendal_48d_partly_cloudy_puresky_2k.hdr", "hdri_exposure": 1.5,
        "sun_intensity": 3.14, "sun_temperature": None, "sky_intensity": 1.0, "twinmotion_lights": "auto",
    },
    "clear": {
        "label": "Day, clear sky",
        "hdri": "qwantani_noon_puresky_2k.hdr", "hdri_exposure": 1.0,
        "sun_intensity": 3.14, "sun_temperature": None, "sky_intensity": 1.0, "twinmotion_lights": "auto",
    },
    "overcast": {
        "label": "Overcast (soft, no hard shadows)",
        "hdri": "kloofendal_overcast_puresky_2k.hdr", "hdri_exposure": 3.0,
        "sun_intensity": 0.5, "sun_temperature": 6500.0, "sky_intensity": 1.0, "twinmotion_lights": "auto",
    },
    "golden_hour": {
        "label": "Golden hour (low warm sun)",
        # tuned on Serre_GRP01 (2026-12-10): at 2 lux and +2.5 EV the 6-degree sun barely reached the interior and the
        # sky burned out; 6 lux and +1.5 EV
        "hdri": "qwantani_sunset_puresky_2k.hdr", "hdri_exposure": 1.5,
        "sun_intensity": 6.0, "sun_temperature": 3200.0, "sky_intensity": 1.0, "twinmotion_lights": "auto",
    },
    "night": {
        "label": "Night (Twinmotion lamps on)",
        "hdri": "qwantani_night_puresky_2k.hdr", "hdri_exposure": 3.0,
        "sun_intensity": 0.0, "sun_temperature": None, "sky_intensity": 1.0, "twinmotion_lights": "on",
    },
}
# "twinmotion_lights" in words, for the menu: what lighting.setup does with each value
LAMPS_TEXT = {"on": "on", "off": "off", "auto": "on (off in a fast, quest or final bake)"}
# intake "lighting" "bake" (lighting.setup reads it): what a bake changes in the scene and how hard Lightmass works.
# The one-line descriptions are for the menu (a later step); tm-step picks the quality from the mode (fast Medium,
# quest and final Production) unless -Quality / bake_quality say otherwise.
BAKE_MODES = {
    "fast": "Fast: sun and sky only, plain lightmaps near the visitor, Medium quality (to try a look in minutes)",
    "quest": "Quest: lightmaps sized by surface, Production quality, lighter settings (a headset build)",
    "final": "Final: the delivered web bake, Production quality, rooms at fine detail with ground bounce in the sky light",
}
LAMP_TYPES = (unreal.PointLight, unreal.SpotLight, unreal.RectLight)
TWINMOTION_ENV = (unreal.DirectionalLight, unreal.SkyLight, unreal.ExponentialHeightFog, unreal.SkyAtmosphere,
                  unreal.VolumetricCloud, unreal.PostProcessVolume)


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def current() -> str | None:
    return (_intake.load_intake().get("lighting") or {}).get("preset")


def set_bake_mode(name: str) -> str:
    """Write intake.json "lighting" "bake" (fast / quest / final) and return its description. It does not re-run the
    lighting step: the menu does that next (apply_preset re-runs it for a sky change too)."""
    if name not in BAKE_MODES:
        raise ValueError(f"unknown bake mode {name!r}: one of {', '.join(BAKE_MODES)}")
    data = _intake.load_intake()
    data.setdefault("lighting", {})["bake"] = name
    _intake.save_intake(data)
    return BAKE_MODES[name]


def twinmotion_lighting(world=None) -> dict:
    """What the import brought for lighting, by kind: {"lamps": [...], "environment": [...]} (actors)."""
    world = world or _world()
    lamps, env = [], []
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if a.get_actor_label().startswith("WS_") or _effects.is_fx(a):
            continue                # WebShip's own, and an effect's light (effects.place; rebuilt by the Effects step)
        if isinstance(a, LAMP_TYPES):
            lamps.append(a)
        elif isinstance(a, TWINMOTION_ENV):
            env.append(a)
    return {"lamps": lamps, "environment": env}


def preset_settings(name: str) -> dict:
    """The intake "lighting" keys a preset sets (its PRESETS entry without the label, + "preset": name). Pure."""
    if name not in PRESETS:
        raise ValueError(f"unknown lighting preset {name!r}: one of {', '.join(PRESETS)}")
    return {**{k: v for k, v in PRESETS[name].items() if k != "label"}, "preset": name}


def _hdr_path(hdr):
    """intake "hdri" -> a file, as lighting.setup resolves it (hdri.resolve_hdr: the project's own file, else a preset's
    file name in Templates/HDRI; a path stays)."""
    from webship import hdri
    return hdri.resolve_hdr(hdr) if isinstance(hdr, str) else hdr


def apply_settings(world, settings: dict, dome_material: str = "M_WS_HDRISky") -> list[str]:
    """The LIGHT of a preset on a loaded world, without intake.json and without saving (the lighting scenarios,
    light_layers.scenario_state, on the <Map>_Layer copy): the HDRI (dome, sky light cubemap, the sun aimed at the HDRI's
    sun, manual exposure: hdri.apply) and the sun / sky light intensities (lighting._sun_sky), over the project's
    lighting settings. Not lighting.setup: that also redoes the lightmap sizes, the instancers and the importance volume,
    which would give the copy another lightmap layout than the layers it is summed with. Twinmotion lamps
    ("twinmotion_lights") are not touched: in a layer bake the light state decides them. dome_material: the dome's
    own material asset (a copy must not rebuild the real map's M_WS_HDRISky with its sky). Returns report lines."""
    from webship import hdri, lighting
    cfg = {**lighting.settings(), **settings}
    if "hdri" in settings:          # another sky: the Twinmotion sky's own angle (tm_hdri) belongs to that sky only
        for k in lighting.TWINMOTION_SKY_KEYS:
            cfg.pop(k, None)
    report = list(hdri.apply(world, hdr_path=_hdr_path(cfg.get("hdri")), exposure_bias=float(cfg.get("hdri_exposure", 2.0)) + cfg.get("look_ev", 0.0),
                             portals=bool(cfg.get("portals", False)), dome_material=dome_material, reuse_cube=True,
                             keep_suns=bool(cfg.get("keep_blender_sun")), **lighting.sky_turn_args(cfg)))
    lighting._sun_sky(world, cfg, report)
    # the real map's sun direction (a user's sun_rotation or the .tm's site), from the PROJECT's settings, not the
    # scenario's preset: the layers are summed with a base baked under that sun
    lighting._aim_sun(world, lighting.settings(), report)
    if cfg.get("bake") == "final":       # as lighting.setup does after hdri.apply: the real bake has it, the copy must match
        lighting._sky_lower_hemisphere(world, cfg, report)
    # Lightmass world settings (quality, bounces, level scale) are NOT set here on purpose: the copy inherits the real
    # map's, so every base and every layer is baked like the real one
    return report


def apply_lighting(new: dict, world=None, warn: list | None = None, label: str = "") -> dict:
    """Make `new` the intake.json "lighting" and re-run the lighting step (one undo step, saves the map): the one save-
    and-run path of the menu's presets (apply_preset) and the panel's Lighting card (panel_lighting.plan builds `new`)."""
    from webship import lighting
    world = world or _world()
    data = _intake.load_intake()
    data["lighting"] = new
    _intake.save_intake(data)
    r = lighting.setup(world)
    r["warnings"] = warn or []
    r["preset"] = label
    return r


def apply_preset(name: str, world=None) -> dict:
    """Write the preset into intake.json "lighting" and re-run the lighting step (one undo step, saves the map)."""
    p = PRESETS[name]
    world = world or _world()
    cfg = dict(_intake.load_intake().get("lighting") or {})
    # a preset replaces a Twinmotion sky (tm_hdri): its angle and marker go with it, or the preset's sky would be turned
    # by the Twinmotion angle and a later intake would think the sky is still its own to replace
    for k in ("hdri_source", "twinmotion_sky_angle_deg", "hdri_sun_matching", "twinmotion_auto"):
        cfg.pop(k, None)
    cfg.update(preset_settings(name))
    warn = []
    if p["twinmotion_lights"] == "on" and not twinmotion_lighting(world)["lamps"]:
        warn.append("this preset expects the Twinmotion lamps, but the map has none (removed?): only the night sky "
                    "lights it")
    return apply_lighting(cfg, world, warn, p["label"])


def remove_twinmotion_lighting(world=None) -> list[str]:
    """Delete the imported lighting (not WS_*). One undo step. Returns what was removed."""
    world = world or _world()
    found = twinmotion_lighting(world)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    out = []
    with unreal.ScopedEditorTransaction("WebShip: remove Twinmotion lighting"):
        for a in found["lamps"] + found["environment"]:
            out.append(f"{a.get_class().get_name()} {a.get_actor_label()}")
            eas.destroy_actor(a)
    data = _intake.load_intake()
    data.setdefault("lighting", {})["twinmotion_lights"] = "off"
    data["lighting"]["twinmotion_removed"] = len(out)
    _intake.save_intake(data)
    return out


def bake_now(quality: str = "Production") -> None:
    """Build the lighting in the open editor (Build > Build Lighting Only). A GPU-only quality (gpu_bake "PathTraced")
    builds at its CPU equivalent (gpu_bake.cpu_quality)."""
    from webship import gpu_bake
    quality = gpu_bake.cpu_quality(quality)
    q = {"Preview": unreal.LightingBuildQuality.QUALITY_PREVIEW, "Medium": unreal.LightingBuildQuality.QUALITY_MEDIUM,
         "High": unreal.LightingBuildQuality.QUALITY_HIGH,
         "Production": unreal.LightingBuildQuality.QUALITY_PRODUCTION}[quality]
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).build_light_maps(q, True)
