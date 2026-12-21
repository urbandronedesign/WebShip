"""Lights for a three.js build: <Project>/WebShip/three/lights.json (glTF frame: metres, (X, Z, Y)_ue / 100).

Only what the lightmaps don't hold matters to the viewer: Static lights are fully baked (direct + bounce);
Stationary lights have their bounce baked but their DIRECT light computed at runtime in UE; Movable lights are not
baked at all. Every light is listed with its mobility so the viewer can add the unbaked direct light.

Per light: type (spot | point | rect | directional | sky), mobility, position, direction (forward, glTF frame),
up (the light's up axis, glTF frame: a rect light's height runs along it), color (linear 0-1), intensity + units as
set in UE (converted in the viewer), range (attenuation radius, m), inner/outer cone (degrees, spot), source radius /
width / height (m), source_angle (degrees, directional), cast_shadows,
ies (texture name if any), use_temperature/temperature. Read-only.

"sky" (when the map has WebShip's HDRI dome, webship/hdri.py): the dome's .hdr is copied next to lights.json as
sky.hdr, with its intensity and the sun's pixel (from the <hdr>.json hdri_sun.py wrote), so the viewer shows the
real sky as its background (the dome itself exports as a flat unlit colour: the glTF exporter can't bake a
view-direction cubemap) and turns it until that pixel lines up with the sun.
"sky" "backdrop" (when the dome is ground-projected: its material M_WS_HDRIBackdrop has the GroundZ / ProjectionCenter
parameters, hdri.build_dome_material): {"projection_center": [x, y, z], "ground_y", "height", "radius" (m, the frame
above), "photo_ground"}, backdrop.viewer_backdrop. The viewer's GroundedSkybox reproduces the projection from those
numbers (Docs/THREE_VIEWER.md); without the key it shows the plain background, as before.
"""

from __future__ import annotations

import json
import math
import os
import shutil

import unreal

from webship import effects as _effects
from webship import intake as _intake
from webship.collision_export import to_gltf


def _vec(v):
    return list(to_gltf(v.x, v.y, v.z))


def _dir(v):
    d = to_gltf(v.x * 100, v.y * 100, v.z * 100)
    n = math.sqrt(sum(c * c for c in d)) or 1.0
    return [c / n for c in d]


def _enum_name(v) -> str:
    """'STATIC' from an unreal enum value (str() gives '<ComponentMobility.STATIC: 0>')."""
    n = getattr(v, "name", None)
    if isinstance(n, str):
        return n
    return str(v).split(".")[-1].split(":")[0].strip("<> ")


def export(world, out_dir: str | None = None) -> dict:
    out_dir = out_dir or os.path.join(_intake._project_dir(), "WebShip", "three")
    os.makedirs(out_dir, exist_ok=True)
    lights = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if _effects.is_fx(actor):
            continue        # an effect's own light (effects.place): the viewer lights its fires itself (particles.js)
        for comp in actor.get_components_by_class(unreal.LightComponentBase):
            if not comp.is_visible():
                continue
            mob = _enum_name(comp.get_editor_property("mobility")).lower()     # static | stationary | movable
            e = {"name": actor.get_actor_label(), "mobility": mob}
            if isinstance(comp, unreal.SkyLightComponent):
                e["type"] = "sky"
                e["intensity"] = comp.get_editor_property("intensity")
                lights.append(e)
                continue
            c = comp.get_editor_property("light_color")
            e["color"] = [round((c.r / 255.0) ** 2.2, 4), round((c.g / 255.0) ** 2.2, 4), round((c.b / 255.0) ** 2.2, 4)]
            e["intensity"] = comp.get_editor_property("intensity")
            e["cast_shadows"] = bool(comp.get_editor_property("cast_shadows"))
            # a preset's night switches WebShip's sun off with affects_world and keeps its intensity (lighting._sun_sky):
            # the viewer reads this to leave such a light out (lighting scenarios, light_layers_plan.js scenarioLights)
            e["affects_world"] = bool(comp.get_editor_property("affects_world"))
            try:
                e["use_temperature"] = bool(comp.get_editor_property("use_temperature"))
                e["temperature"] = comp.get_editor_property("temperature")
            except Exception:
                pass
            e["position"] = _vec(comp.get_world_location())
            e["direction"] = _dir(comp.get_forward_vector())
            # the light's roll: a rect light's height runs along it (Tools/blender/from_webship.py turns a WebShip export
            # back into a Blender scene; the direction alone leaves a ceiling strip's long axis unknown)
            e["up"] = _dir(comp.get_up_vector())
            if isinstance(comp, unreal.DirectionalLightComponent):
                e["type"] = "directional"
                e["source_angle"] = comp.get_editor_property("light_source_angle")     # degrees, the sun disc's width
            elif isinstance(comp, unreal.RectLightComponent):
                e["type"] = "rect"
                e["width"] = comp.get_editor_property("source_width") / 100.0
                e["height"] = comp.get_editor_property("source_height") / 100.0
                e["range"] = comp.get_editor_property("attenuation_radius") / 100.0
                e["units"] = _enum_name(comp.get_editor_property("intensity_units"))
            elif isinstance(comp, unreal.PointLightComponent):      # SpotLightComponent derives from it
                e["type"] = "spot" if isinstance(comp, unreal.SpotLightComponent) else "point"
                e["range"] = comp.get_editor_property("attenuation_radius") / 100.0
                e["source_radius"] = comp.get_editor_property("source_radius") / 100.0
                e["units"] = _enum_name(comp.get_editor_property("intensity_units"))
                if e["type"] == "spot":
                    e["inner_cone"] = comp.get_editor_property("inner_cone_angle")
                    e["outer_cone"] = comp.get_editor_property("outer_cone_angle")
                ies = comp.get_editor_property("ies_texture")
                e["ies"] = ies.get_name() if ies else None
                try:
                    e["use_ies_brightness"] = bool(comp.get_editor_property("use_ies_brightness"))
                except Exception:
                    pass
            else:
                e["type"] = comp.get_class().get_name()
            lights.append(e)
    data = {"frame": "glTF, metres, Y up; (x, y, z) = (X, Z, Y)_ue / 100", "map": world.get_path_name().split(".")[0],
            "lights": lights}
    sky = _sky_dome(world, out_dir)
    if sky:
        data["sky"] = sky
    path = os.path.join(out_dir, "lights.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    summary = {}
    for l in lights:
        k = f"{l['type']}/{l['mobility']}"
        summary[k] = summary.get(k, 0) + 1
    return {"path": path, "count": len(lights), "by_type": summary, "sky": bool(sky)}


def _sky_dome(world, out_dir: str) -> dict | None:
    from webship import hdri
    dome = next((a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor)
                 if a.get_actor_label() == hdri.DOME_LABEL), None)
    if dome is None:
        return None
    mat = dome.static_mesh_component.get_material(0)
    mel = unreal.MaterialEditingLibrary
    try:
        cube = mel.get_material_instance_texture_parameter_value(mat, "HDRI")             if isinstance(mat, unreal.MaterialInstance) else mel.get_material_default_texture_parameter_value(mat, "HDRI")
        inten = mel.get_material_instance_scalar_parameter_value(mat, "Intensity")             if isinstance(mat, unreal.MaterialInstance) else mel.get_material_default_scalar_parameter_value(mat, "Intensity")
    except Exception as e:
        unreal.log_warning(f"WebShip lights: sky dome material unreadable: {e}")
        return None
    src = cube.get_editor_property("asset_import_data").get_first_filename() if cube else ""
    if src and not os.path.isfile(src):
        # the recorded import path is often not on THIS machine: the public template's sky was imported from the
        # substituted drive build_template.py sets (WEBSHIP_HDRI_DIR, so the asset records no build-machine folder:
        # 'Z:/HDRI/...'), and a project moved between machines keeps its first machine's path. The same file name in
        # the project's WebShip/hdri or the plugin's bundled skies (hdri.resolve_hdr) is the same sky. Without this the
        # machine self-test's backdrop was dropped from lights.json on every machine (AN-5090-1, 2026-12-21).
        from webship import hdri
        name = os.path.basename(src.replace("\\", "/"))
        for alt in (hdri.resolve_hdr("WebShip/hdri/" + name), hdri.resolve_hdr(name)):
            if alt and os.path.isfile(alt):
                unreal.log(f"WebShip lights: the sky dome's .hdr {src!r} isn't on disk: using {alt}")
                src = alt
                break
    if not src or not os.path.isfile(src):
        unreal.log_warning(f"WebShip lights: the sky dome's .hdr isn't on disk ({src!r}): no sky for the viewer")
        return None
    shutil.copyfile(src, os.path.join(out_dir, "sky.hdr"))
    sky = {"hdri": "sky.hdr", "source": os.path.basename(src), "intensity": inten or 1.0}
    try:        # the turn hdri.apply gave the dome (degrees): informational, the viewer aligns by sun_uv and the sun's direction
        sky["rotation_deg"] = float(mel.get_material_instance_scalar_parameter_value(mat, "Rotation")
                                    if isinstance(mat, unreal.MaterialInstance)
                                    else mel.get_material_default_scalar_parameter_value(mat, "Rotation"))
    except Exception:
        pass
    try:
        bd = _backdrop_of(dome, mat)
    except Exception as e:  # noqa: BLE001 - the plain background still works
        unreal.log_warning(f"WebShip lights: the sky dome's ground projection is unreadable ({e}): plain background")
        bd = None
    if bd:
        sky["backdrop"] = bd
    meta = os.path.splitext(src)[0] + ".json"
    if os.path.isfile(meta):
        with open(meta, encoding="utf-8") as f:
            m = json.load(f)
        sky["sun_uv"] = [m["u"], m["v"]]
    return sky


def _backdrop_of(dome, mat) -> dict | None:
    """The ground projection the dome's material holds (hdri.build_dome_material with `ground`), for the viewer, or None
    for a view-direction dome. The parameters are read back the way build_dome_material checks them; the radius is the
    actor's scale (hdri.apply: scale = radius_m x 100 / 50, the engine sphere is 50 cm in radius)."""
    from webship import backdrop
    mel = unreal.MaterialEditingLibrary
    names = [str(n) for n in mel.get_scalar_parameter_names(mat)]
    if "GroundZ" not in names:
        return None
    inst = isinstance(mat, unreal.MaterialInstance)
    scalar = mel.get_material_instance_scalar_parameter_value if inst else mel.get_material_default_scalar_parameter_value
    vector = mel.get_material_instance_vector_parameter_value if inst else mel.get_material_default_vector_parameter_value
    gz = float(scalar(mat, "GroundZ"))
    pc = vector(mat, "ProjectionCenter")
    desat = float(scalar(mat, "GroundDesaturation")) if "GroundDesaturation" in names else 1.0
    radius_m = float(dome.get_actor_scale3d().x) * 50.0 / 100.0
    if pc.b - gz <= 0 or radius_m <= 0:
        return None
    return backdrop.viewer_backdrop((pc.r, pc.g, pc.b), gz, radius_m, photo_ground=desat < 0.01)
