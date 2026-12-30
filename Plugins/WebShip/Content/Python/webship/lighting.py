"""Twinmotion intake, step 6: lighting for web + Quest (baked; exterior_mode dynamic keeps an open-air scene unbaked) (ports of the Vol3 / webproject lighting scripts, plus
what an exterior from Twinmotion needs: Twinmotion's sun and sky don't export).

setup(world) — one undo transaction, then saves:
  - post-process (unbound): GI None (lightmaps), reflections Screen Space, Manual exposure (no eye adaptation)
  - exterior (no light in the map): a Static sun (fully baked: nothing moves, cheapest on Quest), the engine sky
    sphere (/Engine/EngineSky/BP_Sky_Sphere) and a Static sky light
  - existing lights (interiors): directional/sky Stationary, point/spot/rect Static (Vol3 rule)
  - Lightmass Importance Volume over the play zone only (zones.py; a volume over backdrops made 2.5 GB of data)
  - a sphere reflection capture over the play zone
  - Lightmass settings (exterior / interior presets) and lightmap resolution on big play-zone meshes
Bake: bake(uproject, map) runs ResavePackages -buildlighting (CPU Lightmass). GPU Lightmass is the other backend
(intake "lighting": {"backend": "gpu"}): webship/gpu_bake.py, which also fixes the 5.9 VoxelizeScene crash (RUNBOOK §12).
capture(world, location, rotation, png): a SceneCapture2D shot to PNG (visual checks; needs rendering).
"""

from __future__ import annotations

import os
import subprocess
import math
import time

import unreal

from webship import intake as _intake
from webship import look as _look
from webship import sun as _sun
from webship import zones as _zones

SKY_SPHERE = "/Engine/EngineSky/BP_Sky_Sphere.BP_Sky_Sphere_C"
DEFAULTS = {
    "sun_pitch": -40.0, "sun_yaw": 135.0, "sun_intensity": 3.14, "sky_intensity": 1.0,
    "exposure_bias": 0.0,
    "exterior_mode": "baked",         # exteriors: "baked" (owner, 2026-12-22) or "dynamic" (Movable sun/sky, no bake)
    "dynamic_shadow_m": 150.0,
    "exterior_lightmass": {"static_lighting_level_scale": 1.0, "indirect_lighting_quality": 2.0,
                           "indirect_lighting_smoothness": 0.9, "num_indirect_lighting_bounces": 3,
                           "num_sky_lighting_bounces": 2, "use_ambient_occlusion": True,
                           "volumetric_lightmap_detail_cell_size": 200.0},
    "interior_lightmass": {"static_lighting_level_scale": 0.5, "indirect_lighting_quality": 3.0,
                           "indirect_lighting_smoothness": 0.8, "num_indirect_lighting_bounces": 4,
                           "num_sky_lighting_bounces": 2, "use_ambient_occlusion": True,
                           "volumetric_lightmap_detail_cell_size": 100.0},
    # "bake": "fast" (Serre_GRP01, 2026-12-09: a 577 x 1045 m site baked as an interior ran > 2 h at Production
    # with 29 cores busy): Twinmotion lamps off (sun + sky only), fast_lightmass, lightmaps in the play zone only
    # (mid/far: volumetric lightmap), no shadows from instanced vegetation, bake_quality Medium (tm-step bake)
    "bake": "full",
    "fast_lightmass": {"static_lighting_level_scale": 2.0, "indirect_lighting_quality": 1.0,
                       "indirect_lighting_smoothness": 1.0, "num_indirect_lighting_bounces": 2,
                       "num_sky_lighting_bounces": 1, "use_ambient_occlusion": True,
                       "volumetric_lightmap_detail_cell_size": 400.0},
    # "bake": "quest" (Serre_GRP01 for Quest 3, 2026-12-09): the fast bake's scene changes (sun + sky only, lightmaps
    # in the play zone only, no vegetation shadows) at Production quality, quest_lightmass, and lightmaps sized by
    # surface: lightmap_density texels per metre of sqrt(surface area), a power of 2 in [lightmap_min, lightmap_max].
    # Plants and objects under volumetric_below_m get no lightmap. The fast bake's 807 MB of _BuiltData was 65 M
    # texels, much of it 1024 x 1024 lightmaps on 10 cm soda cans (Datasmith's per-mesh resolution).
    "quest_lightmass": {"static_lighting_level_scale": 1.0, "indirect_lighting_quality": 2.0,
                        "indirect_lighting_smoothness": 0.8, "num_indirect_lighting_bounces": 3,
                        "num_sky_lighting_bounces": 2, "use_ambient_occlusion": True,
                        "volumetric_lightmap_detail_cell_size": 100.0},
    # "bake": "final" (the delivered bake, Phase 2 A5): the "quest" mode's scene changes (lightmaps sized by the bake
    # rules, instancers expanded for the web, lamps per twinmotion_lights) with the profile's "final_lightmass" (data:
    # Templates/Profiles/<profile>.json "bake"; this is the fallback, = the interior values). The numbers are the
    # Lightmass guidance of Docs/notes/bake-audit-spike-2026-12-11.md: indirect quality up with smoothness ~0.75 (the
    # smoothing hides the noise the extra samples leave), level scale 0.5 for rooms (small details get texels),
    # a few more bounces. tm-step bakes it at Production unless -Quality / bake_quality says otherwise.
    "final_lightmass": {"static_lighting_level_scale": 0.5, "indirect_lighting_quality": 4.0,
                        "indirect_lighting_smoothness": 0.75, "num_indirect_lighting_bounces": 4,
                        "num_sky_lighting_bounces": 3, "use_ambient_occlusion": True,
                        "volumetric_lightmap_detail_cell_size": 50.0},
    # "bake": "reference" (Docs/PLAN_BLENDER_BAKE.md 6b): the CPU Lightmass reference bake, the highest quality this
    # machine affords, to judge every other bake against (never delivered). final_lightmass pushed further: level scale
    # 0.25 (finer photon / irradiance-cache detail; Epic keeps level scale x indirect quality ~1), indirect quality 4
    # with smoothness 0.7 (Epic: lower it a little when raising quality; lower keeps contact detail), 10 bounces and 5
    # sky bounces (cheap after the first, interiors need them), NO ambient occlusion (Cycles has none: the comparison
    # must not add darkening it does not have), lightmaps uncompressed (the web export reads raw ones). The lightmap
    # resolutions are the scene's own (the imported lightmap UVs and sizes: Blender's wsLightmap) x reference_lightmap_x,
    # NOT the bake rules' sizes (the comparison needs the same UVs as the Cycles bake). tm-step testbake also writes
    # the per-project sample scales into Config/DefaultLightmass.ini for that bake (testbake.REFERENCE_LIGHTMASS_INI).
    # Bake it at Production on CPU (intake "lighting" "backend": "cpu"): GPU Lightmass ignores these settings.
    "reference_lightmass": {"static_lighting_level_scale": 0.25, "indirect_lighting_quality": 4.0,
                            "indirect_lighting_smoothness": 0.7, "num_indirect_lighting_bounces": 10,
                            "num_sky_lighting_bounces": 5, "use_ambient_occlusion": False,
                            "compress_lightmaps": False, "volumetric_lightmap_detail_cell_size": 50.0},
    "reference_lightmap_x": 2,
    # Lightmass Portals (hdri.py) are OFF unless "portals": true: the auto-placed ones were wrong on SUITE_1 (the owner
    # deleted them by hand, Docs/HANDOFF_ARCHIVE.md). Turn on for a single building whose windows the sky light must pass.
    "portals": False,
    # "final" only: the sky light's lower hemisphere. A sky light with no floor to see lights from a black lower half
    # (lower_hemisphere_is_black): a room's upward-facing surfaces under open sky lose their ground bounce. A dark
    # warm colour stands in for that ground (about 5 % albedo), not a lit floor: it adds bounce, not light.
    "sky_lower_hemisphere_color": [0.05, 0.045, 0.04],
    "lightmap_density": 10.0, "lightmap_min": 32, "lightmap_max": 1024, "volumetric_below_m": 0.6,
    # detailed objects up to person size (over lightmap_detail_tris_m2 triangles per m2 of surface and under
    # lightmap_detail_below_m: Twinmotion's people, 40-160 k triangles) go on the volumetric lightmap, like UE
    # characters. By surface a person got 32 x 32: blotchy clothes; 256-512 by triangles (tried 2026-12-10) only
    # made the blotches sharper, and their LODs' lightmap UVs don't match LOD0's anyway (web_trim).
    "lightmap_detail_tris_m2": 1500.0, "lightmap_detail_below_m": 3.0, "lightmap_detail_min_tris": 5000,
    "big_mesh_m": 2.0, "big_lightmap_x": 2, "max_lightmap": 2048, "ground_lightmap": 1024,
    # Twinmotion's lamps: "auto" = off for the fast / quest bakes (sun + sky only), on for a full bake; "on" / "off"
    # force it (a night preset needs them on). lighting_presets.remove_twinmotion_lighting deletes them instead.
    "twinmotion_lights": "auto",
    # their exported intensity x this, so that they suit WebShip's sun (lamps.py; None = lamps.LAMP_SCALE, 1 = as exported);
    # a lamp set by hand is never changed
    "lamp_scale": None,
    # the HDRI daylight's sun (WS_Sun) and sky light, applied on every run (lighting presets change them):
    # sun_temperature in K (None: white), sun_intensity 0 = no sun (night)
    "sun_temperature": None,
    # the Twinmotion look (look.py), 0 / None = none: "look_ev" shifts the volume's manual exposure (the first image's
    # EV relative to the scene), "white_temp" is its white balance in Kelvin. settings() fills them from the .tm's
    # inventory unless the intake sets them by hand.
    "look_ev": 0.0, "white_temp": None,
}


def settings() -> dict:
    """DEFAULTS over intake "lighting", plus what the .tm decides when the user has not (sun.resolve: sun_source and, for
    "twinmotion", the sun's rotation / colour; look.volume_look: look_ev, white_temp). Nothing here writes intake.json."""
    from webship import backdrop as _backdrop
    data = _intake.load_intake()
    mine = data.get("lighting") or {}
    inventory = (data.get("twinmotion") or {}).get("inventory")
    resolved = _sun.resolve(_backdrop.sun_lighting(mine), inventory)
    cfg = {**DEFAULTS, **mine}
    # no sky in the scene and none chosen: the automatic backdrop (webship/backdrop.py), a preset matched to the sun,
    # whose own values sit under the intake's (a hand-set exposure wins)
    from webship import lighting_presets
    auto = _backdrop.auto_sky(mine, inventory, lighting_presets.PRESETS, resolved, DEFAULTS)
    if auto:
        cfg = {**DEFAULTS, **auto["keys"], **mine, "hdri": auto["hdri"], "hdri_source": "auto",
               "auto_preset": auto["preset"], "auto_why": auto["why"]}
    elif cfg.get("hdri_source") == "auto":           # the last run's marker, while another sky is now chosen
        cfg.pop("hdri_source")
    cfg.update({k: v for k, v in resolved.items() if k != "sun_temperature" or "sun_temperature" not in mine})
    cfg.update({k: v for k, v in _look.volume_look(inventory).items() if k not in mine})
    return cfg


def _actors(world, cls):
    # never an effect's own light or NiagaraActor (effects.is_fx): not a lamp of the scene, never baked or grouped
    from webship import effects
    return [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls) if not effects.is_fx(a)]


def _post_process(world, cfg, report):
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    ppvs = _actors(world, unreal.PostProcessVolume)
    if not ppvs:
        ppv = eas.spawn_actor_from_class(unreal.PostProcessVolume, unreal.Vector(0, 0, 0))
        ppv.set_editor_property("unbound", True)
        ppv.set_actor_label("WS_PostProcess")
        ppvs = [ppv]
        report.append("added unbound post-process volume WS_PostProcess")
    for ppv in ppvs:
        ppv.modify()
        s = ppv.get_editor_property("settings")
        for prop, value in (("dynamic_global_illumination_method", unreal.DynamicGlobalIlluminationMethod.NONE),
                            ("reflection_method", unreal.ReflectionMethod.SCREEN_SPACE),
                            ("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL),
                            ("auto_exposure_apply_physical_camera_exposure", False),
                            ("auto_exposure_bias", cfg["exposure_bias"] + cfg.get("look_ev", 0.0))):
            s.set_editor_property("override_" + prop, True)
            s.set_editor_property(prop, value)
        white = cfg.get("white_temp")
        if white:               # the first Twinmotion image's white balance; not every build exposes it: a note, not a failure
            try:
                s.set_editor_property("override_white_temp", True)
                s.set_editor_property("white_temp", float(white))
            except Exception as e:  # noqa: BLE001
                report.append(f"white balance not set on {ppv.get_actor_label()} ({e})")
                white = None
        ppv.set_editor_property("settings", s)
        report.append(f"{ppv.get_actor_label()}: GI None, SSR, Manual exposure "
                      f"{cfg['exposure_bias'] + cfg.get('look_ev', 0.0):+.1f}"
                      + (f" (Twinmotion look {cfg['look_ev']:+.1f})" if cfg.get("look_ev") else "")
                      + (f", white balance {float(white):.0f} K" if white else ""))


def restore_sky_sphere(world, sun, report, spawn_only: bool = False) -> bool:
    """The engine sky sphere WS_SkySphere, linked to `sun`: spawned unless one is already there (hdri.apply deletes it, so
    hdri.remove calls this to bring the engine sky back). Returns whether one was added."""
    if not spawn_only and any(a.get_actor_label() == "WS_SkySphere" for a in _actors(world, unreal.Actor)):
        return False
    cls = unreal.load_class(None, SKY_SPHERE)
    if not cls:
        return False
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    sphere = eas.spawn_actor_from_class(cls, unreal.Vector(0, 0, 0))
    sphere.set_actor_label("WS_SkySphere")
    try:
        if sun is not None:
            sphere.set_editor_property("directional_light_actor", sun)
        sphere.call_method("RefreshMaterial")
    except Exception as e:  # noqa: BLE001 - the sky still shows its default sun direction
        report.append(f"sky sphere: couldn't link the sun ({e})")
    else:
        report.append("engine sky sphere WS_SkySphere")
    return True


def _add_sun_sky(world, cfg, report) -> None:
    """WS_Sun (Static directional light), the engine sky sphere linked to it, WS_SkyLight (Static, captured)."""
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    sun = eas.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 1000),
                                     unreal.Rotator(roll=0.0, pitch=cfg["sun_pitch"], yaw=cfg["sun_yaw"]))
    sun.set_actor_label("WS_Sun")
    lc = sun.get_component_by_class(unreal.DirectionalLightComponent)
    lc.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
    sun.root_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
    lc.set_editor_property("intensity", cfg["sun_intensity"])
    restore_sky_sphere(world, sun, report, spawn_only=True)
    sky = eas.spawn_actor_from_class(unreal.SkyLight, unreal.Vector(0, 0, 500))
    sky.set_actor_label("WS_SkyLight")
    sc = sky.get_component_by_class(unreal.SkyLightComponent)
    sc.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
    sky.root_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
    sc.set_editor_property("real_time_capture", False)
    sc.set_editor_property("intensity", cfg["sky_intensity"])
    report.append(f"added WS_Sun (Static, pitch {cfg['sun_pitch']}, yaw {cfg['sun_yaw']}, "
                  f"{cfg['sun_intensity']} lux), engine sky sphere, WS_SkyLight (Static)")


def _lights(world, cfg, report) -> str:
    """Sun/sky + exported lamps. Returns "interior" when the map has lamps (point/spot/rect), else "exterior" (the
    guess used without a scene profile). Twinmotion never exports its sun/sky, only lamps: a sun + sky light are
    added whenever the map has neither (an interior still gets daylight through its windows)."""
    lights = _actors(world, unreal.Light)
    skies = _actors(world, unreal.SkyLight)
    lamp_types = (unreal.PointLight, unreal.SpotLight, unreal.RectLight)
    if any(a.get_actor_label().startswith("WS_") for a in lights + skies):
        report.append("WebShip sun/sky already set up (kept)")
        lamps = [a for a in lights if not a.get_actor_label().startswith("WS_") and isinstance(a, lamp_types)]
        return "interior" if lamps else "exterior"
    has_sun = any(isinstance(a, unreal.DirectionalLight) for a in lights)
    if not has_sun and not skies:
        _add_sun_sky(world, cfg, report)
    if not lights:
        return "exterior"
    for a in lights + skies:
        if isinstance(a, (unreal.DirectionalLight, unreal.SkyLight)):
            mob = unreal.ComponentMobility.STATIONARY
        elif isinstance(a, lamp_types):
            mob = unreal.ComponentMobility.STATIC
        else:
            continue
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight)             else a.get_component_by_class(unreal.LightComponent)
        if isinstance(comp, unreal.SkyLightComponent):
            comp.set_editor_property("real_time_capture", False)
        comp.set_editor_property("mobility", mob)
        a.root_component.set_editor_property("mobility", mob)
    report.append(f"{len(lights) + len(skies)} exported lights set to Stationary (sun/sky) / Static (lamps)")
    return "interior" if any(isinstance(a, lamp_types) for a in lights) else "exterior"


def _play_box(world, zones):
    """Play zone box in 3D: XY from the zones, Z from the play-zone meshes (ground to tops, at most 60 m)."""
    lo, hi = zones["play"]["min"], zones["play"]["max"]
    zmin, zmax = 1e9, -1e9
    for actor in _actors(world, unreal.Actor):
        if not actor.get_components_by_class(unreal.StaticMeshComponent):
            continue
        origin, extent = actor.get_actor_bounds(False)
        if _zones.zone_of(origin, extent, zones) != "play" or extent.z > 3000:
            continue
        zmin, zmax = min(zmin, origin.z - extent.z), max(zmax, origin.z + extent.z)
    if zmin > zmax:
        zmin, zmax = -500.0, 1500.0
    zmax = min(zmax, zmin + 6000.0)
    return unreal.Vector(lo[0], lo[1], zmin - 100), unreal.Vector(hi[0], hi[1], zmax + 300)


def _volumes(world, zones, report):
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    lo, hi = _play_box(world, zones)
    center, size = (lo + hi) * 0.5, hi - lo
    for old in _actors(world, unreal.LightmassImportanceVolume):
        eas.destroy_actor(old)
    liv = eas.spawn_actor_from_class(unreal.LightmassImportanceVolume, center)
    liv.set_actor_scale3d(size / 200.0)         # default brush: 200 cm cube
    liv.set_actor_label("WS_LightmassImportance")
    report.append(f"Lightmass Importance Volume over the play zone: {size.x / 100:.0f} x {size.y / 100:.0f} x "
                  f"{size.z / 100:.0f} m")
    if not _actors(world, unreal.ReflectionCapture):
        rc = eas.spawn_actor_from_class(unreal.SphereReflectionCapture, center)
        rc.set_actor_label("WS_ReflectionCapture")
        rc.get_component_by_class(unreal.SphereReflectionCaptureComponent).set_editor_property(
            "influence_radius", min(max(size.x, size.y) * 0.75, 20000.0))
        report.append("sphere reflection capture over the play zone")


def _final_lightmass(cfg) -> dict:
    """bake "final": the owner's intake "lighting" final_lightmass pins, else the scene profile's "bake" one (data:
    interior / product rooms, exterior / large_site open air), else DEFAULTS' (the interior values). Plus
    compress_lightmaps = the profile's compress_lightmaps_web: the web export needs raw lightmaps (DXT blocks show as
    4 x 4 blockiness, Serre_GRP01 2026-12-11) and the audit's rule turns it off, so setup writes the same value
    instead of fighting it."""
    from webship import profiles
    own = (_intake.load_intake().get("lighting") or {}).get("final_lightmass")
    profile = _intake.load_intake().get("profile")
    pb = (profiles.load(profile).get("bake") or {}) if profile else {}
    preset = dict(own or pb.get("final_lightmass") or DEFAULTS["final_lightmass"])
    preset["compress_lightmaps"] = bool(pb.get("compress_lightmaps_web", False))
    return preset


def _sky_lower_hemisphere(world, cfg, report):
    """bake "final": the sky lights' lower half as a dark warm ground instead of black (see DEFAULTS)."""
    c = unreal.LinearColor(*cfg["sky_lower_hemisphere_color"], 1.0)
    for a in _actors(world, unreal.SkyLight):
        sc = a.get_component_by_class(unreal.SkyLightComponent)
        a.modify()
        sc.set_editor_property("lower_hemisphere_is_black", False)
        sc.set_editor_property("lower_hemisphere_color", c)
        report.append(f"{a.get_actor_label()}: lower hemisphere not black, ground bounce colour "
                      f"{tuple(cfg['sky_lower_hemisphere_color'])} (final bake)")


def _lightmass(world, kind, cfg, zones, report):
    ws = world.get_world_settings()
    ws.modify()
    ls = ws.get_editor_property("lightmass_settings")
    preset = _final_lightmass(cfg) if kind == "final" else cfg[f"{kind}_lightmass"]
    for prop, value in preset.items():
        ls.set_editor_property(prop, value)
    ws.set_editor_property("lightmass_settings", ls)
    report.append(f"Lightmass ({kind}): " + ", ".join(f"{k}={v}" for k, v in preset.items()))
    if kind in ("quest", "final"):
        return                                       # lightmap sizes: _lightmap_density
    if kind == "reference":
        _lightmap_scale(world, int(cfg.get("reference_lightmap_x", 2)), report)
        return
    # lightmap resolution: play-zone meshes >= big_mesh_m get x2 (cap max_lightmap); huge ground meshes crossing the
    # play zone get ground_lightmap (they span kilometres: their texels are coarse anyway)
    changed = 0
    for actor in _actors(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m or isinstance(c, unreal.InstancedStaticMeshComponent):
                continue
            origin, extent = actor.get_actor_bounds(False)
            if _zones.zone_of(origin, extent, zones) != "play":
                continue
            size_m = 2 * max(extent.x, extent.y) / 100
            if size_m < cfg["big_mesh_m"]:
                continue
            base = m.get_editor_property("light_map_resolution")   # the mesh's own: running twice gives the same
            target = cfg["ground_lightmap"] if size_m > 500 else min(cfg["max_lightmap"], max(64, base * cfg["big_lightmap_x"]))
            target -= target % 4
            current = c.get_editor_property("overridden_light_map_res") if c.get_editor_property("override_light_map_res") else base
            if target <= base or current == target:
                continue
            c.modify()
            c.set_editor_property("override_light_map_res", True)
            c.set_editor_property("overridden_light_map_res", target)
            changed += 1
    report.append(f"{changed} play-zone components got a higher lightmap resolution")


def _lightmap_scale(world, factor: int, report):
    """bake "reference": every lit static mesh component at factor x its own lightmap resolution (the mesh's, or the
    component's override), as a component override: the mesh assets, shared with the real map, are not touched. Run
    on a COPY (tm-step testbake): from the copy's current value, so a second run on the same copy doubles again."""
    if factor <= 1:
        return
    n = 0
    for actor in _actors(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m or isinstance(c, unreal.InstancedStaticMeshComponent) or \
                    c.get_editor_property("mobility") != unreal.ComponentMobility.STATIC:
                continue
            base = c.get_editor_property("overridden_light_map_res") if c.get_editor_property("override_light_map_res") \
                else m.get_editor_property("light_map_resolution")
            c.modify()
            c.set_editor_property("override_light_map_res", True)
            c.set_editor_property("overridden_light_map_res", int(base) * factor)
            n += 1
    report.append(f"reference bake: {n} static components at {factor} x their own lightmap resolution "
                  f"(the imported lightmap UVs kept)")


def _keep_blender_lights(world, report):
    """keep_blender_sun (Docs/PLAN_BLENDER_BAKE.md 6c, "same lights"): the scene's own sun and sky lights (not WS_*)
    Static like WebShip's, so their direct light is baked into the lightmaps as Cycles bakes it (_lights makes them
    Stationary: direct light at runtime, which the lightmap comparison and the web viewer's lightmaps do not hold)."""
    n = 0
    for a in _actors(world, unreal.DirectionalLight) + _actors(world, unreal.SkyLight):
        if a.get_actor_label().startswith("WS_"):
            continue
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight) \
            else a.get_component_by_class(unreal.LightComponent)
        if comp.get_editor_property("mobility") == unreal.ComponentMobility.STATIC:
            continue
        a.modify()
        comp.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
        a.root_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
        n += 1
    report.append(f"keep_blender_sun: Blender's sun / sky as the artist set them (not re-aimed), Static "
                  f"({n} changed from Stationary): fully baked, like WebShip's")


def dynamic_sky_source(bsky, hdri_ok: bool) -> str:
    """The dynamic (exterior) path's sky: "blender" when keep_blender_sun knows Blender's world (usd_intake.blender_sky,
    not None), as the baked path does; else "hdri" when the settings want one, else "engine". Before 2026-12-14 the
    dynamic path never looked at Blender's world: the Pavilion garden (Cycles lightmaps, exterior profile) got a WebShip
    preset sky in the viewer instead of its own (Docs/PLAN_BLENDER_BAKE.md, exterior baseline). Pure."""
    if bsky is not None:
        return "blender"
    return "hdri" if hdri_ok else "engine"


def blender_sky_dome(bsky) -> bool:
    """A visible sky dome for Blender's world (keep_blender_sun), on the baked and the dynamic path alike: yes when the
    world is an image, which Cycles shows through every window and opening. The baked (interior) path used to make none,
    so lights.json had no sky and the viewer drew black behind the windows (Docs/PLAN_BLENDER_BAKE.md, "Vol3 through
    Blender"); the dynamic path had it since the exterior baseline's fix 7. A colour world stays without one. Pure."""
    return bool(bsky) and bsky.get("kind") == "hdri"


def _apply_blender_sky(world, cfg, sky, report, portals: bool, dome: bool = False):
    """keep_blender_sun with a known Blender world (usd_intake.blender_sky): the sky light is Blender's, not a preset's.
    "none" (black world): no sky light lights the bake, no dome. "color" / "hdri": hdri.apply with that image (a colour is
    written as a constant .hdr in WebShip/hdri), no visible dome (the camera sees Blender's world the way Cycles does,
    not through a WebShip dome), suns kept, the turn from the world itself (Blender's Mapping turn as the dome's
    Rotation: usd_intake.dome_rotation, a quarter turn apart); then every sky light Static at
    sky["intensity"] (strength x per_watt), lower hemisphere from the image (not black: a Blender world has one).
    portals: Lightmass portals on the openings (hdri.wall_openings). Returns nothing; lines go to report."""
    from pathlib import Path
    from webship import hdri, usd_intake
    report.append("Blender sky: " + sky["why"])
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    if sky["kind"] == "none":
        for a in _actors(world, unreal.Actor):
            if a.get_actor_label() in (hdri.DOME_LABEL,):
                eas.destroy_actor(a)
        for a in _actors(world, unreal.SkyLight):
            a.modify()
            a.get_component_by_class(unreal.SkyLightComponent).set_editor_property("intensity", 0.0)
            report.append(f"{a.get_actor_label()}: intensity 0 (Blender's world is black)")
        cfg["sky_intensity"] = 0.0
        return
    if sky["kind"] == "hdri":
        hdr = hdri.resolve_hdr(sky["hdri"])
    else:
        d = Path(_intake._project_dir()) / "WebShip" / "hdri"
        d.mkdir(parents=True, exist_ok=True)
        tag = "".join(f"{min(255, int(round(c * 255))):02x}" for c in sky["color"])
        hdr = str(d / f"blender_world_{tag}.hdr")
        Path(hdr).write_bytes(usd_intake.constant_hdr(sky["color"]))
    boxes = usd_intake.portal_boxes_cm(sky.get("portal_boxes_m")) if portals else []
    report.extend(hdri.apply(world, hdr_path=hdr, exposure_bias=float(cfg.get("hdri_exposure", 2.0)) + cfg.get("look_ev", 0.0),
                             portals=portals and not boxes, backdrop=None, rotation_deg=sky["dome_rotation_deg"], keep_suns=True,
                             dome=dome, dome_intensity=float(sky["intensity"])))
    # the dome (an exterior's visible sky) in Unreal's units like the sky light and the lamps: strength x per_watt. At 1
    # the viewer's sky.hdr (in Blender's units) was x 1/per_watt too bright under the look's exposure (Pavilion: +1 stop)
    if boxes:                                        # Blender's own portal planes: the Lightmass portals go exactly there
        hdri.place_portals(world, boxes, report)
    for a in _actors(world, unreal.SkyLight):
        c = a.get_component_by_class(unreal.SkyLightComponent)
        a.modify()
        c.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
        a.root_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
        c.set_editor_property("intensity", float(sky["intensity"]))
        c.set_editor_property("lower_hemisphere_is_black", False)
        c.recapture_sky()
        report.append(f"{a.get_actor_label()}: Blender's sky, Static, intensity {sky['intensity']:g}, lower hemisphere "
                      f"from the image")
    cfg["sky_intensity"] = float(sky["intensity"])


def _fast_bake(world, zones, report, lamps_off: bool = True):
    """lighting "bake": "fast" (see DEFAULTS). Lamps are switched off (affects_world False), not deleted: setting
    "bake" back to "full" (or "twinmotion_lights": "on") and re-running the step turns them on again."""
    lamp_types = (unreal.PointLight, unreal.SpotLight, unreal.RectLight)
    off = 0
    for a in _actors(world, unreal.Light) if lamps_off else []:
        if isinstance(a, lamp_types) and not a.get_actor_label().startswith("WS_"):
            comp = a.get_component_by_class(unreal.LightComponent)
            if comp.get_editor_property("affects_world"):
                a.modify()
                comp.set_editor_property("affects_world", False)
                off += 1
    vol = shadows = 0
    for actor in _actors(world, unreal.Actor):
        comps = actor.get_components_by_class(unreal.StaticMeshComponent)
        if not comps:
            continue
        origin, extent = actor.get_actor_bounds(False)
        outside = _zones.zone_of(origin, extent, zones) != "play"
        for c in comps:
            inst = isinstance(c, unreal.InstancedStaticMeshComponent)
            if inst and not actor.get_class().get_name().startswith("BP_WebShipInstances")                     and c.get_editor_property("cast_shadow"):
                c.modify()
                c.set_editor_property("cast_shadow", False)
                shadows += 1
            if outside and c.get_editor_property("lightmap_type") != unreal.LightmapType.FORCE_VOLUMETRIC:
                c.modify()
                c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
                vol += 1
    report.append(f"fast bake: {off} Twinmotion lamps off (sun + sky only), {vol} mid/far components lit by the "
                  f"volumetric lightmap (no lightmaps), {shadows} instanced vegetation components without shadows")


def _surface_m2(mesh, cache: dict) -> float:
    """Surface area of a mesh (m2, at scale 1), from its smallest LOD that is still the plant/object (not cards)."""
    key = mesh.get_path_name()
    if key not in cache:
        lod = 0
        for i in range(mesh.get_num_lods()):
            if mesh.get_num_triangles(i) < 0.4 * mesh.get_num_triangles(0) or mesh.get_num_triangles(i) < 64:
                break
            lod = i
        read = unreal.GeometryScriptMeshReadLOD()
        read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
        read.set_editor_property("lod_index", lod)
        dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
            mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
        area = 0.0
        if outcome == unreal.GeometryScriptOutcomePins.SUCCESS:
            r = unreal.GeometryScript_MeshQueries.get_mesh_volume_area(dm)
            area = (r[0] if isinstance(r, tuple) else r) / 1e4
        cache[key] = area
    return cache[key]


def _pow2(x: float) -> int:
    return 2 ** max(0, round(math.log2(max(x, 1.0))))


def _expand_instancers(world, report):
    """bake "quest" (a web build): prep's lightmapped instancers (BP_WebShipInstances, WS_Inst_*) back into one
    StaticMeshActor per copy. UE bakes each instance into its own tile of the atlas, but that tile's position
    (PerInstanceLightmapData) can't be read from Python and the glTF exporter doesn't write it: the props came out
    unlit on the web (Serre_GRP01: 253 tables, benches, counters). As separate actors each copy exports its own
    lightmap entry, and Tools/three/compress.mjs instances them again with that entry per instance."""
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    holders = copies = 0
    for actor in _actors(world, unreal.Actor):
        if not actor.get_class().get_name().startswith("BP_WebShipInstances"):
            continue
        ism = actor.get_component_by_class(unreal.InstancedStaticMeshComponent)
        if not ism or not ism.static_mesh or ism.get_editor_property("mobility") != unreal.ComponentMobility.STATIC:
            continue
        mesh, mats = ism.static_mesh, ism.get_materials()
        base = actor.get_actor_label().removeprefix("WS_Inst_")
        for i in range(ism.get_instance_count()):
            t = ism.get_instance_transform(i, True)
            t = t[-1] if isinstance(t, tuple) else t
            a = eas.spawn_actor_from_class(unreal.StaticMeshActor, t.translation, t.rotation.rotator())
            a.set_actor_scale3d(t.scale3d)
            a.set_actor_label(f"{base}_{i}")
            c = a.static_mesh_component
            c.set_mobility(unreal.ComponentMobility.STATIC)
            c.set_static_mesh(mesh)
            for k, m in enumerate(mats):
                if m:
                    c.set_material(k, m)
            c.set_editor_property("cast_static_shadow", ism.get_editor_property("cast_static_shadow"))
            c.set_collision_enabled(ism.get_collision_enabled())
            copies += 1
        eas.destroy_actor(actor)
        holders += 1
    if holders:
        report.append(f"instancers expanded for the web: {holders} instanced actors -> {copies} actors, each with its own "
                      f"lightmap (the web export instances them again)")


def usd_intake_floor_tag() -> str:
    from webship import usd_intake
    return usd_intake.LM_FLOOR_TAG


def _layout_floor(mesh, cache: dict) -> int:
    """The smallest resolution a mesh's lightmap layout was packed for (Blender's wsLightmap: the USD intake writes
    it as the asset's metadata, Docs/PLAN_BLENDER_BAKE.md C1), 0 for any other mesh. Lit under it, the 2-texel
    margins between its islands shrink under a texel and Lightmass reports overlapping UVs."""
    if mesh is None:
        return 0
    key = mesh.get_path_name()
    if key not in cache:
        try:
            v = unreal.EditorAssetLibrary.get_metadata_tag(mesh, usd_intake_floor_tag())
            cache[key] = int(v) if v else 0
        except Exception:  # noqa: BLE001 - no tag, or not a number: no floor
            cache[key] = 0
    return cache[key]


def _lightmap_density(world, zones, cfg, report):
    """bake "quest": each play-zone component's lightmap from its surface (see DEFAULTS). Plants (M_WS_Foliage) and
    small objects: volumetric lightmap (trees' lightmap UVs overlapped up to 83%; a can doesn't need its own map).
    Which components go volumetric (plants / small / detailed) is bake_rules.volumetric_category, the bake audit's
    decision: the same tests on the same facts as the code it replaced (plant master on the component's materials;
    2 x the largest bounds half-extent under volumetric_below_m; detail: under detail_below_m, >= detail_min_tris
    LOD0 triangles, over detail_tris_m2 per m2 of _surface_m2), with the thresholds from bake_rules.settings(): the
    profile's "bake" under intake "lighting", whose four values equal lighting.DEFAULTS' unless a profile or the
    owner changes them. The size of each lightmap is bake_budget's decision too (target_res: the profile's density
    band for the component's class, the bake audit's density rule; then plan_texel_budget's levers when the "web"
    texel budget is exceeded). Without a scene profile the bands are dropped and target_res is the old formula
    (lightmap_density x sqrt(area), a power of 2 in [lightmap_min, lightmap_max]): such a project sizes as before.
    This function only applies the result."""
    from webship import bake_budget, bake_rules
    bcfg = bake_rules.settings()
    profile = _intake.load_intake().get("profile")
    scfg = {**bcfg, "lightmap_density": cfg["lightmap_density"], "lightmap_min": cfg["lightmap_min"],
            "lightmap_max": cfg["lightmap_max"]}
    if not profile:                                  # bake_settings() falls back to bands even without a profile
        scfg.pop("density_texels_per_m", None)
    cache: dict = {}
    facts: dict = {}                                 # mesh -> bake_rules.MeshFacts (sharing cache for the surface)
    before = after = 0
    vol = sized = detailed = 0
    todo = []                                        # (component, CompFacts, res0) left in the bake, sized below
    for actor in _actors(world, unreal.Actor):
        if actor.get_class().get_name().startswith("BP_WebShipInstances"):
            continue
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m or isinstance(c, unreal.InstancedStaticMeshComponent)                     or c.get_editor_property("mobility") != unreal.ComponentMobility.STATIC                     or c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC:
                continue
            res0 = c.get_editor_property("overridden_light_map_res") if c.get_editor_property("override_light_map_res")                 else m.get_editor_property("light_map_resolution")
            before += res0 * res0
            cf = bake_rules.comp_facts(actor, c, facts, scfg, area_cache=cache)    # scfg: "class" for the band
            detailed += bake_rules.is_detailed(cf, bcfg)     # counted on every component, as before (report line)
            if bake_rules.volumetric_category(cf, bcfg):
                bake_rules.ACTIONS["volumetric"](bake_rules.row(cf, None, "setup", "setup", "info", "both", "",
                                                                "volumetric"))
                vol += 1
                continue
            todo.append((c, cf, res0))
    # cf["scale_area"] is the old s2 and cf["mf"].surface_m2 is _surface_m2(m, cache): the same area as before
    res_by = {i: bake_budget.target_res(cf, scfg) for i, (_c, cf, _r) in enumerate(todo)}
    plan = None
    view = bcfg.get("density_sizing") == "view"      # the density step sized them for the view: kept (bake_budget._sized)
    if view:
        res_by = {i: int(r0) for i, (_c, _cf, r0) in enumerate(todo)}
    if profile and not view:                         # and no class-band levers then                                      # the budget levers act on the bands: none without a profile
        comps = []
        for i, (_c, cf, _r) in enumerate(todo):     # banded ones are sized by the plan; the rest count at their size
            banded = bake_budget.class_band(cf, scfg) and bake_budget.density(cf) is not None
            comps.append(cf if banded else {**cf, "res": res_by[i]})
        plan = bake_budget.plan_texel_budget(bake_rules.Ctx(scfg, components=comps, deep=False), "web")
        res_by.update(plan["final_res"])
    floors: dict = {}
    raised = 0
    for i, (c, _cf, res0) in enumerate(todo):
        res = int(res_by[i])
        floor = _layout_floor(c.static_mesh, floors)
        if res < floor:                              # a Blender wsLightmap packed for `floor`: its margins need it
            res, raised = floor, raised + 1
        after += res * res
        if res != res0 or not c.get_editor_property("override_light_map_res"):
            c.modify()
            c.set_editor_property("override_light_map_res", True)
            c.set_editor_property("overridden_light_map_res", res)
            sized += 1
    how = ("kept as the density step set them (density_sizing view)" if view else
           f"{cfg['lightmap_density']} texels/m" if not profile else "density bands " + ", ".join(
        f"{k} {v[0]:g}-{v[1]:g}" for k, v in (plan or {}).get("bands", {}).items()) + " texels/m")
    if raised:
        report.append(f"{raised} components kept at their Blender lightmap layout's smallest resolution "
                      f"({usd_intake_floor_tag()} metadata: the margins were packed for it)")
    report.append(f"lightmaps by surface ({how}, {cfg['lightmap_min']}-"
                  f"{cfg['lightmap_max']}): {sized} resized ({detailed} detailed objects, e.g. people, volumetric), "
                  f"{vol} plants/small objects on the volumetric lightmap; "
                  f"{before / 1e6:.1f} -> {after / 1e6:.1f} M texels")
    for s in (plan or {}).get("steps", []):
        report.append(f"lightmap texel budget: {s['lever']} {s['from'][0]:g}-{s['from'][1]:g} -> "
                      f"{s['to'][0]:g}-{s['to'][1]:g}: {s['why']} (because {s['because']})")
    if plan and not plan["within"]:
        report.append(f"lightmap texel budget: still {plan['after_m']:.1f} M > {plan['budget_m']:g} M (web) with every "
                      "class at its minimum")


def sky_aim(cfg) -> tuple | None:
    """(pitch, yaw) the HDRI's sun must meet, or None: only when settings() aims the sun (the .tm's site, a user's
    sun_rotation) and the sun is up. hdri.apply turns the dome and the sky light so the sky's sun sits under it
    (intake "lighting" "hdri_rotation_deg" overrides the number)."""
    if cfg.get("aim_sun") and not cfg.get("sun_off"):
        return float(cfg["sun_pitch"]), float(cfg["sun_yaw"])
    return None


TWINMOTION_SKY_KEYS = ("hdri_source", "twinmotion_sky_angle_deg", "hdri_sun_matching", "twinmotion_auto")  # tm_hdri writes them


def sky_turn_args(cfg) -> dict:
    """hdri.apply / hdri.rotation_for's turn arguments from the settings; hdri.rotation_for applies the precedence
    (hand-set hdri_rotation_deg > the Twinmotion sky's own angle > the sun-alignment turn > 0). The Twinmotion angle
    counts only while the sky IS the extracted Twinmotion HDRI ("hdri_source": "twinmotion", webship/tm_hdri.py), and
    not when the user aims the sun by hand (sun_source "user" with an aim): then the sky follows that sun, so the visible
    sun disc and the light agree."""
    tm = cfg.get("twinmotion_sky_angle_deg") if cfg.get("hdri_source") == "twinmotion" else None
    if cfg.get("sun_source") == "user" and sky_aim(cfg) is not None:
        tm = None
    return {"rotation_deg": cfg.get("hdri_rotation_deg"), "aim": sky_aim(cfg),
            "twinmotion_angle": None if tm is None else float(tm)}


def lighting_mode(profile_mode, kind: str, cfg) -> str:
    """"dynamic" (Movable sun and sky, nothing to bake) or "baked". The profile's "lighting" decides (every profile
    bakes since 2026-12-22: owner, exteriors and large sites too); an open-air scene (kind "exterior") stays dynamic when
    intake "lighting" "exterior_mode" is "dynamic", which beats the profile: the default is "baked", so that value can
    only be the user's. Without a profile, the same key decides for an exterior. Pure."""
    if kind == "exterior" and cfg.get("exterior_mode") == "dynamic":
        return "dynamic"
    return "dynamic" if profile_mode == "dynamic" else "baked"


def hdri_applies(cfg, dynamic: bool) -> bool:
    """Whether the lighting step puts an HDRI sky on the map: any configured "hdri" (a preset's, the user's, the
    Twinmotion scene's), baked or dynamic. On the dynamic path (exteriors) the dome, the sky light cubemap, the sun aim and
    the exposure need no bake; only the Lightmass Portals are bake-only (_apply_hdri gets portals=False there), and the
    sky light is made Movable afterwards by _make_dynamic. No "hdri" key = the engine sky (hdri.remove takes an earlier
    HDRI off). The dynamic parameter stays for callers; since the panel's Lighting card (2026-12-11) it no longer
    narrows the answer. sun.resolve's "twinmotion_hdri" (no date aim) relies on this being true whenever "hdri_source"
    is "twinmotion"."""
    return bool(cfg.get("hdri"))


def _backdrop(world, cfg, report) -> dict | None:
    """The sky's ground projection, when backdrop.decide wants one: the automatic sky (cfg "hdri_source" "auto",
    settings()) as before, and since 2026-12-12 any HDRI by intake "backdrop_mode" (auto: an image with a ground; on;
    off). Where the main building is, the ground around it, the eye height people stand at, the dome's radius
    (backdrop.plan on hdri.scene_facts and the play zone), with the owner's values from intake "lighting" "backdrop"
    over them (backdrop.resolve). Every reason goes to the report; the record to write back is kept in
    cfg["backdrop_record"], the decision in cfg["backdrop_on"]. None: a plain dome."""
    from webship import backdrop, hdri
    mine = _intake.load_intake().get("lighting") or {}
    d = backdrop.decide(mine, cfg.get("hdri"), automatic=cfg.get("hdri_source") == "auto")
    report.append("backdrop: " + d["why"])
    cfg["backdrop_on"] = d["on"]
    if not d["on"]:
        return None
    facts = hdri.scene_facts(world)
    play = (_intake.load_intake().get("zones") or {}).get("play")
    auto = backdrop.plan(facts["boxes"], facts["start"], facts["cameras"], play)
    used, mine_bd = backdrop.resolve(auto, mine.get("backdrop"))
    rec = backdrop.record(auto, used, mine_bd, [cfg.get("auto_why", "") or d["why"]])
    for line in rec["why"]:
        report.append("backdrop: " + line)
    report.append(f"backdrop: used centre {used['center']} m, radius {used['radius']:g} m, ground {used['ground_z']:g} m, "
                  f"projected from {used['projection_height']:g} m above it")
    cfg["backdrop_record"] = rec
    return {**used, "photo_ground": d["photo_ground"]}


def _apply_hdri(world, cfg, report, portals: bool):
    """hdri.apply with the settings' sky, turn and exposure, then the sun / sky intensities. Returns the applied turn.
    Lightmass Portals are the only bake-only part of hdri.apply: the dynamic path passes portals=False. The automatic
    sky (hdri_source "auto"), and any sky backdrop.decide projects, is ground-projected: hdri.apply gets its backdrop
    (_backdrop)."""
    from webship import hdri
    hdr = hdri.resolve_hdr(cfg["hdri"]) if isinstance(cfg["hdri"], str) else None
    report.extend(hdri.apply(world, hdr_path=hdr, exposure_bias=float(cfg.get("hdri_exposure", 2.0)) + cfg.get("look_ev", 0.0),
                             portals=portals, backdrop=_backdrop(world, cfg, report),
                             keep_suns=bool(cfg.get("keep_blender_sun")), **sky_turn_args(cfg)))
    _sun_sky(world, cfg, report)
    return hdri.rotation_for(hdr, **sky_turn_args(cfg))[0]


def _engine_sky(world, cfg, report) -> bool:
    """The setup's sky is the engine's (no HDRI wanted): when an earlier run put an HDRI on the map (WS_HDRISky), take it
    off (hdri.remove), the suns back at the settings' pitch / yaw (_aim_sun re-aims them last when the sun is aimed)."""
    from webship import hdri
    return hdri.remove(world, report, sun=(float(cfg["sun_pitch"]), float(cfg["sun_yaw"])))


def _aim_sun(world, cfg, report):
    """Aim WS_Sun where settings() says: sun.resolve's "aim_sun" (a user's sun_rotation, or the .tm's date and site), after
    hdri.apply has pointed every sun at its HDRI's. A night (sun below the horizon) switches the sun off instead of aiming it
    at the ground; the .tm's sun colour (sun_temperature) is set here too, as _sun_sky does for a preset. Static lights keep
    the rotation in the bake and lights_export reads it back from the actor, so the viewer needs no second source."""
    if not cfg.get("aim_sun"):
        return
    for a in _actors(world, unreal.DirectionalLight):
        if not a.get_actor_label().startswith("WS_"):
            continue
        a.modify()
        a.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=cfg["sun_pitch"], yaw=cfg["sun_yaw"]), False)
        c = a.get_component_by_class(unreal.DirectionalLightComponent)
        if cfg.get("sun_off"):
            c.set_editor_property("affects_world", False)
        if cfg.get("sun_source") == "twinmotion" and not cfg.get("sun_off"):
            c.set_editor_property("intensity", float(cfg["sun_intensity"]))      # the .tm's lux by ratio (sun.resolve)
        if cfg.get("sun_source") == "twinmotion" and cfg.get("sun_temperature"):
            c.set_editor_property("use_temperature", True)
            c.set_editor_property("temperature", float(cfg["sun_temperature"]))
        where = (f"azimuth {cfg['sun_azimuth']:.1f}, elevation {cfg['sun_elevation']:.1f}, UTC{cfg['sun_utc_offset_hours']:+g} {cfg['sun_zone']}, {cfg['sun_intensity']:g} lux"
                 if cfg.get("sun_source") == "twinmotion" else "intake sun_rotation")
        report.append(f"{a.get_actor_label()}: aimed by {cfg['sun_source']} ({where}): pitch {cfg['sun_pitch']:.1f}, "
                      f"yaw {cfg['sun_yaw']:.1f}" + ("; below the horizon: sun off" if cfg.get("sun_off") else ""))


def _sun_sky(world, cfg, report):
    """WebShip's sun (WS_Sun) and sky light from the settings: intensity, colour temperature, off at 0 (night)."""
    for a in _actors(world, unreal.DirectionalLight):
        if not a.get_actor_label().startswith("WS_"):
            continue
        c = a.get_component_by_class(unreal.DirectionalLightComponent)
        a.modify()
        on = cfg["sun_intensity"] > 0
        c.set_editor_property("affects_world", on)
        if on:
            c.set_editor_property("intensity", cfg["sun_intensity"])
        t = cfg.get("sun_temperature")
        c.set_editor_property("use_temperature", bool(t))
        if t:
            c.set_editor_property("temperature", float(t))
        report.append(f"{a.get_actor_label()}: " + (f"{cfg['sun_intensity']} lux" + (f", {t:.0f} K" if t else "")
                                                     if on else "off (no sun)"))
    for a in _actors(world, unreal.SkyLight):
        c = a.get_component_by_class(unreal.SkyLightComponent)
        a.modify()
        c.set_editor_property("intensity", cfg["sky_intensity"])
        report.append(f"{a.get_actor_label()}: sky intensity {cfg['sky_intensity']}")


def _lamps_back_on(world, report):
    """"bake": "full" after a fast bake: the Twinmotion lamps _fast_bake switched off light the scene again."""
    lamp_types = (unreal.PointLight, unreal.SpotLight, unreal.RectLight)
    n = 0
    for a in _actors(world, unreal.Light):
        if isinstance(a, lamp_types) and not a.get_actor_label().startswith("WS_"):
            comp = a.get_component_by_class(unreal.LightComponent)
            if not comp.get_editor_property("affects_world"):
                a.modify()
                comp.set_editor_property("affects_world", True)
                n += 1
    if n:
        report.append(f"{n} Twinmotion lamps on again (full bake)")


def _make_static(world, report):
    """Baked mode after a dynamic run (Serre_GRP01, 2026-12-09: set up as an exterior, then baked): undo what
    _make_dynamic did. Lights Movable -> sun/sky Static when WebShip added them (fully baked), else Stationary, lamps
    Static; instanced vegetation casts shadows again; r.AllowStaticLighting back on (lightmaps need it: without it a
    bake is ignored at runtime). A map never set dynamic has nothing Movable and the flag never written: no change."""
    lamp_types = (unreal.PointLight, unreal.SpotLight, unreal.RectLight)
    moved = 0
    for a in _actors(world, unreal.Light) + _actors(world, unreal.SkyLight):
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight)             else a.get_component_by_class(unreal.LightComponent)
        if comp.get_editor_property("mobility") != unreal.ComponentMobility.MOVABLE:
            continue
        if isinstance(a, lamp_types) or a.get_actor_label().startswith("WS_"):
            mob = unreal.ComponentMobility.STATIC
        else:
            mob = unreal.ComponentMobility.STATIONARY
        a.modify()
        comp.set_editor_property("mobility", mob)
        a.root_component.set_editor_property("mobility", mob)
        moved += 1
    from pathlib import Path
    from webship import config as _config
    ini = Path(_intake._project_dir()) / "Config" / "DefaultEngine.ini"
    if ini.exists() and "r.AllowStaticLighting=False" in ini.read_text(encoding="utf-8-sig") and             _config.set_ini_keys(ini, "/Script/Engine.RendererSettings", {"r.AllowStaticLighting": "True"}):
        report.append("Config/DefaultEngine.ini: r.AllowStaticLighting=True (lightmaps; takes effect at the next start)")
    if not moved:
        return
    n = 0
    for actor in _actors(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.InstancedStaticMeshComponent):
            if not comp.get_editor_property("cast_shadow"):
                comp.modify()
                comp.set_editor_property("cast_shadow", True)
                n += 1
    report.append(f"baked after dynamic: {moved} Movable lights back to Static/Stationary, {n} instanced components "
                  f"cast shadows again")


def _make_dynamic(world, cfg, report):
    """Exterior, dynamic mode (decided with the user 2026-11-12: no bake for exteriors): sun and sky light Movable,
    dynamic sun shadows to dynamic_shadow_m (Quest scales it down: r.Shadow.DistanceScale in its device profile),
    no shadows from instanced vegetation, no importance volume, baked data of the map deleted."""
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for a in _actors(world, unreal.Light) + _actors(world, unreal.SkyLight):
        comp = a.get_component_by_class(unreal.SkyLightComponent) if isinstance(a, unreal.SkyLight) \
            else a.get_component_by_class(unreal.LightComponent)
        comp.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        a.root_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        if isinstance(comp, unreal.DirectionalLightComponent):
            comp.set_editor_property("dynamic_shadow_distance_movable_light", cfg["dynamic_shadow_m"] * 100.0)
            comp.set_editor_property("dynamic_shadow_cascades", 3)
    n = 0
    for actor in _actors(world, unreal.Actor):
        if actor.get_class().get_name().startswith("BP_WebShipInstances"):
            continue
        for comp in actor.get_components_by_class(unreal.InstancedStaticMeshComponent):
            if comp.get_editor_property("cast_shadow"):
                comp.set_editor_property("cast_shadow", False)
                n += 1
    for liv in _actors(world, unreal.LightmassImportanceVolume):
        eas.destroy_actor(liv)
    report.append(f"dynamic: sun + sky light Movable, sun shadows to {cfg['dynamic_shadow_m']} m (3 cascades), "
                  f"{n} vegetation components without shadows, no importance volume")
    built = world.get_path_name().split(".")[0] + "_BuiltData"
    if unreal.EditorAssetLibrary.does_asset_exist(built):
        unreal.EditorAssetLibrary.delete_asset(built)
        report.append(f"deleted the baked lighting data {built}")
    # r.AllowStaticLighting=False: no lightmap permutations in the shaders (smaller download) and no "lighting needs
    # to be rebuilt" (takes effect at the next editor start / cook)
    from pathlib import Path
    from webship import config as _config
    ini = Path(_intake._project_dir()) / "Config" / "DefaultEngine.ini"
    if _config.set_ini_keys(ini, "/Script/Engine.RendererSettings", {"r.AllowStaticLighting": "False"}):
        report.append("Config/DefaultEngine.ini: r.AllowStaticLighting=False (dynamic lighting only)")


def setup(world=None) -> dict:
    cfg = settings()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    zones = _zones.get(world)
    report: list[str] = []
    sky_turn = None
    with unreal.ScopedEditorTransaction("WebShip: lighting setup"):
        _post_process(world, cfg, report)
        kind = _lights(world, cfg, report)
        from webship import lamps as _lamps
        _lamps.apply(world, cfg, _intake.load_intake().get("source"), report)
        from webship import usd_intake
        bsky = usd_intake.blender_sky(cfg, _intake.load_intake().get("blender_lights"))
        if cfg.get("keep_blender_sun"):
            _keep_blender_lights(world, report)
            if bsky is None:
                report.append("keep_blender_sun: Blender's world is not known (no sidecar \"world\" at import, no "
                              "lighting.blender_sky): WebShip's sky lights the bake")
        # the scene profile (AutoPrep, intake.json "profile") decides; without one, the old guess from the lights
        profile = _intake.load_intake().get("profile")
        mode = None
        if profile:
            from webship import profiles
            p = profiles.load(profile)
            mode = p.get("lighting")
            kind = "interior" if profile in ("interior", "product") else "exterior"
            report.append(f"scene profile {profile}: lighting {mode}")
        if lighting_mode(mode, kind, cfg) == "dynamic":
            if mode != "dynamic":
                report.append("intake lighting exterior_mode dynamic: no bake (Movable sun and sky)")
            src = dynamic_sky_source(bsky, hdri_applies(cfg, dynamic=True))
            if src == "blender":                       # keep_blender_sun + Blender's world: its sky, as on the baked path
                # with its dome: an exterior SEES its sky (lights_export copies the dome's .hdr as the viewer's sky.hdr;
                # without one the viewer's sky was black); an interior's baked path keeps none
                _apply_blender_sky(world, cfg, bsky, report, portals=False, dome=blender_sky_dome(bsky))
            elif src == "hdri":                        # before _make_dynamic: a sky light it adds is made Movable too
                sky_turn = _apply_hdri(world, cfg, report, portals=False)
            else:
                _engine_sky(world, cfg, report)
            _make_dynamic(world, cfg, report)
            kind = "exterior-dynamic"
        else:
            _make_static(world, report)
            _volumes(world, zones, report)
            bake = cfg.get("bake")
            fast = bake in ("fast", "quest", "final")
            _lightmass(world, bake if (fast or bake == "reference") else kind, cfg, zones, report)
            # instanced vegetation Movable, lit by the volumetric lightmap: decided by bake_rules.rule_vegetation
            # (the bake audit's rule; evidence there: Desert 809 MB, Serre_GRP01's 8192 x 8192 grass atlases). Same
            # components as the old _vegetation_volumetric (ISMs outside BP_WebShipInstances not already Force
            # volumetric + Movable), same change, now re-read after; same report line.
            from webship import bake_rules
            n_veg, veg_failed = bake_rules.apply_safe_for_setup(world)
            report.append(f"{n_veg} instanced vegetation components Movable, lit by the volumetric lightmap "
                          f"(no per-instance lightmaps)")
            if veg_failed:                           # reported, not raised: the rest of the setup still runs
                warn = (f"WARNING: {len(veg_failed)} components could not be changed: "
                        + bake_rules.describe_failures(veg_failed))
                report.append(warn)
                unreal.log_warning("WebShip lighting: " + warn)
            lamps = cfg.get("twinmotion_lights", "auto")
            lamps_on = lamps == "on" or (lamps == "auto" and not fast)
            if fast:
                _fast_bake(world, zones, report, lamps_off=not lamps_on)
            if bake in ("quest", "final"):
                _expand_instancers(world, report)
                _lightmap_density(world, zones, cfg, report)
            if lamps_on:
                _lamps_back_on(world, report)
            if bsky is not None:                         # keep_blender_sun + Blender's world: its sky, not a preset's
                _apply_blender_sky(world, cfg, bsky, report, portals=bool(
                    cfg.get("portals", False) if bsky.get("portals") is None else bsky["portals"]),
                    dome=blender_sky_dome(bsky))
            elif hdri_applies(cfg, dynamic=False):
                sky_turn = _apply_hdri(world, cfg, report, portals=bool(cfg.get("portals", False)))
            else:
                _engine_sky(world, cfg, report)
            if bake == "final":                          # after hdri.apply: it may have added the sky light
                _sky_lower_hemisphere(world, cfg, report)
        _aim_sun(world, cfg, report)                     # last: hdri.apply aimed every sun at its HDRI's
    unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
    data = _intake.load_intake()
    data.setdefault("steps", {})["lighting_setup"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "kind": kind}
    data.setdefault("lighting", {})["sun_source"] = cfg["sun_source"]       # output only: settings() recomputes it
    if sky_turn is not None:                         # output only too; "hdri_rotation_deg" is the key to SET by hand
        data["lighting"]["hdri_rotation_applied"] = sky_turn
    lt = data["lighting"]
    if cfg.get("hdri_source") == "auto":             # output only: which preset, why, and the backdrop's numbers
        lt["hdri_source"] = "auto"
        lt["hdri_auto"] = {"preset": cfg["auto_preset"], "hdri": cfg["hdri"],
                           "hdri_exposure": float(cfg.get("hdri_exposure", 2.0)), "why": cfg.get("auto_why", "")}
    else:                                            # another sky now: the automatic one's outputs go
        if lt.get("hdri_source") == "auto":
            lt.pop("hdri_source")
        lt.pop("hdri_auto", None)
    if cfg.get("backdrop_record"):                   # any ground-projected sky: its values, hand-edited, override the
        lt["backdrop"] = cfg["backdrop_record"]      # next run (backdrop.resolve)
    lt["backdrop_applied"] = bool(cfg.get("backdrop_on")) and hdri_applies(cfg, dynamic=False)  # output: Current row
    _intake.save_intake(data)
    path = _intake.write_report("lighting", "# Lighting setup\n\n" + "\n".join(f"- {r}" for r in report) + "\n")
    return {"kind": kind, "report": path, "lines": report}


def bake_command(uproject: str, map_name: str, quality: str = "Production") -> list[str]:
    """Headless bake: ResavePackages -buildlighting on one map (CPU Lightmass), saves the map + its _BuiltData."""
    engine = os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir())) \
        if hasattr(unreal, "Paths") else r"C:\Program Files\Epic Games\UE_5.9\Engine"
    exe = os.path.join(engine, "Binaries", "Win64", "UnrealEditor-Cmd.exe")
    return [exe, uproject, "-run=resavepackages", "-buildlighting", f"-quality={quality}", f"-map={map_name}",
            "-allowcommandletrendering", "-unattended", "-nop4", "-nosplash", "-AutoCheckOutPackages",
            "-DisablePlugins=Fab"]   # the launcher broke the Fab plugin DLLs (2026-12-11): see tm-step.ps1


def capture(world, location: unreal.Vector, rotation: unreal.Rotator, png: str, width: int = 1600, height: int = 900,
            fov: float = 90.0) -> str:
    """Render the scene from a point to a PNG with a SceneCapture2D (visual checks). Needs rendering."""
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    cap = eas.spawn_actor_from_class(unreal.SceneCapture2D, location, rotation)
    try:
        comp = cap.get_component_by_class(unreal.SceneCaptureComponent2D)
        rt = unreal.RenderingLibrary.create_render_target2d(world, width, height,
                                                            unreal.TextureRenderTargetFormat.RTF_RGBA8)
        comp.set_editor_property("texture_target", rt)
        comp.set_editor_property("fov_angle", fov)
        comp.set_editor_property("capture_source", unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR)
        comp.capture_scene()
        folder, name = os.path.split(png)
        os.makedirs(folder, exist_ok=True)
        unreal.RenderingLibrary.export_render_target(world, rt, folder, name)
        return png
    finally:
        eas.destroy_actor(cap)
