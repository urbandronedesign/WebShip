"""Twinmotion intake, step 6: lighting for web + Quest (exteriors dynamic, interiors baked) (ports of the Vol3 / webproject lighting scripts, plus
what an exterior from Twinmotion needs: Twinmotion's sun and sky don't export).

setup(world) — one undo transaction, then saves:
  - post-process (unbound): GI None (lightmaps), reflections Screen Space, Manual exposure (no eye adaptation)
  - exterior (no light in the map): a Static sun (fully baked: nothing moves, cheapest on Quest), the engine sky
    sphere (/Engine/EngineSky/BP_Sky_Sphere) and a Static sky light
  - existing lights (interiors): directional/sky Stationary, point/spot/rect Static (Vol3 rule)
  - Lightmass Importance Volume over the play zone only (zones.py; a volume over backdrops made 2.5 GB of data)
  - a sphere reflection capture over the play zone
  - Lightmass settings (exterior / interior presets) and lightmap resolution on big play-zone meshes
Bake: bake(uproject, map) runs ResavePackages -buildlighting (CPU Lightmass; GPU Lightmass crashes, RUNBOOK §12).
capture(world, location, rotation, png): a SceneCapture2D shot to PNG (visual checks; needs rendering).
"""

from __future__ import annotations

import os
import subprocess
import time

import unreal

from webship import intake as _intake
from webship import zones as _zones

SKY_SPHERE = "/Engine/EngineSky/BP_Sky_Sphere.BP_Sky_Sphere_C"
DEFAULTS = {
    "sun_pitch": -40.0, "sun_yaw": 135.0, "sun_intensity": 3.14, "sky_intensity": 1.0,
    "exposure_bias": 0.0,
    "exterior_mode": "dynamic",       # exteriors: "dynamic" (Movable sun/sky, no bake) or "baked"
    "dynamic_shadow_m": 150.0,
    "exterior_lightmass": {"static_lighting_level_scale": 1.0, "indirect_lighting_quality": 2.0,
                           "indirect_lighting_smoothness": 0.9, "num_indirect_lighting_bounces": 3,
                           "num_sky_lighting_bounces": 2, "use_ambient_occlusion": True,
                           "volumetric_lightmap_detail_cell_size": 200.0},
    "interior_lightmass": {"static_lighting_level_scale": 0.5, "indirect_lighting_quality": 3.0,
                           "indirect_lighting_smoothness": 0.8, "num_indirect_lighting_bounces": 4,
                           "num_sky_lighting_bounces": 2, "use_ambient_occlusion": True,
                           "volumetric_lightmap_detail_cell_size": 100.0},
    "big_mesh_m": 2.0, "big_lightmap_x": 2, "max_lightmap": 2048, "ground_lightmap": 1024,
}


def settings() -> dict:
    return {**DEFAULTS, **(_intake.load_intake().get("lighting") or {})}


def _actors(world, cls):
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, cls))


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
                            ("auto_exposure_bias", cfg["exposure_bias"])):
            s.set_editor_property("override_" + prop, True)
            s.set_editor_property(prop, value)
        ppv.set_editor_property("settings", s)
        report.append(f"{ppv.get_actor_label()}: GI None, SSR, Manual exposure {cfg['exposure_bias']:+.1f}")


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
    cls = unreal.load_class(None, SKY_SPHERE)
    if cls:
        sphere = eas.spawn_actor_from_class(cls, unreal.Vector(0, 0, 0))
        sphere.set_actor_label("WS_SkySphere")
        try:
            sphere.set_editor_property("directional_light_actor", sun)
            sphere.call_method("RefreshMaterial")
        except Exception as e:  # noqa: BLE001 - the sky still shows its default sun direction
            report.append(f"sky sphere: couldn't link the sun ({e})")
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


def _lightmass(world, kind, cfg, zones, report):
    ws = world.get_world_settings()
    ws.modify()
    ls = ws.get_editor_property("lightmass_settings")
    preset = cfg[f"{kind}_lightmass"]
    for prop, value in preset.items():
        ls.set_editor_property(prop, value)
    ws.set_editor_property("lightmass_settings", ls)
    report.append(f"Lightmass ({kind}): " + ", ".join(f"{k}={v}" for k, v in preset.items()))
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


def _vegetation_volumetric(world, report):
    """Instanced vegetation is lit by the volumetric lightmap, not by lightmaps: one lightmap per instance made
    Desert's _BuiltData 809 MB with 8192x8192 atlases ("total lightmap size ... too big" for each HISM)."""
    n = 0
    for actor in _actors(world, unreal.Actor):
        if actor.get_class().get_name().startswith("BP_WebShipInstances"):
            continue   # merged rocks etc. (few, big instances): keep lightmaps
        for comp in actor.get_components_by_class(unreal.InstancedStaticMeshComponent):
            if comp.get_editor_property("lightmap_type") != unreal.LightmapType.FORCE_VOLUMETRIC:
                comp.modify()
                comp.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
                n += 1
    report.append(f"{n} instanced vegetation components lit by the volumetric lightmap (no per-instance lightmaps)")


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
    with unreal.ScopedEditorTransaction("WebShip: lighting setup"):
        _post_process(world, cfg, report)
        kind = _lights(world, cfg, report)
        # the scene profile (AutoPrep, intake.json "profile") decides; without one, the old guess from the lights
        profile = _intake.load_intake().get("profile")
        mode = None
        if profile:
            from webship import profiles
            p = profiles.load(profile)
            mode = p.get("lighting")
            kind = "interior" if profile in ("interior", "product") else "exterior"
            report.append(f"scene profile {profile}: lighting {mode}")
        if (mode == "dynamic") or (mode is None and kind == "exterior" and cfg["exterior_mode"] == "dynamic"):
            _make_dynamic(world, cfg, report)
            kind = "exterior-dynamic"
        else:
            _volumes(world, zones, report)
            _lightmass(world, kind, cfg, zones, report)
            _vegetation_volumetric(world, report)
    unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
    data = _intake.load_intake()
    data.setdefault("steps", {})["lighting_setup"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "kind": kind}
    _intake.save_intake(data)
    path = _intake.write_report("lighting", "# Lighting setup\n\n" + "\n".join(f"- {r}" for r in report) + "\n")
    return {"kind": kind, "report": path, "lines": report}


def bake_command(uproject: str, map_name: str, quality: str = "Production") -> list[str]:
    """Headless bake: ResavePackages -buildlighting on one map (CPU Lightmass), saves the map + its _BuiltData."""
    engine = os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.engine_dir())) \
        if hasattr(unreal, "Paths") else r"C:\Program Files\Epic Games\UE_5.9\Engine"
    exe = os.path.join(engine, "Binaries", "Win64", "UnrealEditor-Cmd.exe")
    return [exe, uproject, "-run=resavepackages", "-buildlighting", f"-quality={quality}", f"-map={map_name}",
            "-allowcommandletrendering", "-unattended", "-nop4", "-nosplash", "-AutoCheckOutPackages"]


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
