"""Headless, READ-ONLY: Unreal reference views for the three.js viewer (webship.refshots). Loads the map the web export
reads (intake.json "map"), renders each view with a SceneCapture2D under the static lighting as built, and saves NOTHING
in the project (the capture actor is spawned in the loaded world and destroyed; no map or asset is saved).
Needs rendering: -AllowCommandletRendering, no -nullrhi.

    .\\Tools\\tm-step.ps1 -Project <Project> -Step refshots

Environment:
  WEBSHIP_REFSHOTS_VIEWS     a JSON list of {name, eye, dir, vfov, aspect} (glTF frame, the viewer camera's eye and
                             direction), or a folder of <view>\\cam.json (the viewer dump); default: the start view
  WEBSHIP_REFSHOTS_OUT       output folder; default <Project>\\WebShip\\three\\shots\\<yyyymmdd-hhmm>-ue
  WEBSHIP_REFSHOTS_EXPOSURE  the viewer exposure for 00_start.png (e.g. 7.1295); default: the viewer's own meter on the
                             first view's UE render
  WEBSHIP_REFSHOTS_FLAGS_OFF show flags to turn off for a diagnosis, comma-separated (e.g. AmbientOcclusion)
  WEBSHIP_REFSHOTS_FLAGS_ON  show flags to turn on, comma-separated (LightingOnlyOverride changes no pixel in a
                             commandlet capture, 5.9: use hdr.f32 / basecolor.f32 for the light instead)
  WEBSHIP_REFSHOTS_NORMAL    1: also normal.f32, the shading normal (normal maps applied; world, UE frame)
  WEBSHIP_REFSHOTS_DUMP_TEX  texture object paths, comma-separated: each one as the GPU samples it -> tex_<name>.f32
                             in the output folder (e.g. a lightmap atlas, to compare with the export's)
  WEBSHIP_REFSHOTS_SETTLE    captures of ue_map.png (the map's own exposure), so an eye adaptation can settle (default 8)
"""

import os
import time
import traceback

import unreal

from webship import intake, refshots, vr

# refshots from THIS checkout (the project's plugin may be a junction to another one): the runner and its module agree
_here = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "Plugins", "WebShip", "Content", "Python", "webship", "refshots.py")
if os.path.isfile(_here):
    import importlib.util
    _spec = importlib.util.spec_from_file_location("webship.refshots", _here)
    refshots = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(refshots)


def log(s):
    unreal.log("WEBSHIP_REFSHOTS " + s)


try:
    project = os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    data = intake.load_intake()
    world = vr.load_map(data["map"])
    log(f"map {data['map']}")
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.DirectionalLight):
        c = a.get_component_by_class(unreal.DirectionalLightComponent)
        log(f"sun {a.get_actor_label()}: {c.get_editor_property('mobility')}, {c.get_editor_property('intensity')} lux, "
            f"colour {c.get_editor_property('light_color')}, temperature {c.get_editor_property('temperature')} "
            f"(used {c.get_editor_property('use_temperature')})")
    for p in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PostProcessVolume):
        s = p.get_editor_property("settings")
        log(f"post-process {p.get_actor_label()}: unbound {p.get_editor_property('unbound')}, exposure method "
            f"{s.get_editor_property('auto_exposure_method')} (override {s.get_editor_property('override_auto_exposure_method')}), "
            f"bias {s.get_editor_property('auto_exposure_bias')} (override {s.get_editor_property('override_auto_exposure_bias')}), "
            f"physical camera {s.get_editor_property('auto_exposure_apply_physical_camera_exposure')} "
            f"(override {s.get_editor_property('override_auto_exposure_apply_physical_camera_exposure')}), "
            f"min/max EV100 {s.get_editor_property('auto_exposure_min_brightness')}/{s.get_editor_property('auto_exposure_max_brightness')}, "
            f"white temp {s.get_editor_property('white_temp')} (override {s.get_editor_property('override_white_temp')}), "
            f"indirect lighting {s.get_editor_property('indirect_lighting_intensity')} x {s.get_editor_property('indirect_lighting_color')} "
            f"(override {s.get_editor_property('override_indirect_lighting_intensity')} / {s.get_editor_property('override_indirect_lighting_color')}), "
            f"AO {s.get_editor_property('ambient_occlusion_intensity')} static fraction {s.get_editor_property('ambient_occlusion_static_fraction')} "
            f"(override {s.get_editor_property('override_ambient_occlusion_intensity')} / {s.get_editor_property('override_ambient_occlusion_static_fraction')})")
    views = refshots.load_views(os.environ.get("WEBSHIP_REFSHOTS_VIEWS") or None, project)
    out = os.environ.get("WEBSHIP_REFSHOTS_OUT") or os.path.join(
        project, "WebShip", "three", "shots", time.strftime("%Y%m%d-%H%M") + "-ue")
    e = os.environ.get("WEBSHIP_REFSHOTS_EXPOSURE")
    result = refshots.run(world, views, out, float(e) if e else None,
                          settle=int(os.environ.get("WEBSHIP_REFSHOTS_SETTLE") or 8),
                          flags_off=[f for f in (os.environ.get("WEBSHIP_REFSHOTS_FLAGS_OFF") or "").split(",") if f], log=log,
                          flags_on=[f for f in (os.environ.get("WEBSHIP_REFSHOTS_FLAGS_ON") or "").split(",") if f],
                          extra_normal=os.environ.get("WEBSHIP_REFSHOTS_NORMAL") == "1")
    dump = [t for t in (os.environ.get("WEBSHIP_REFSHOTS_DUMP_TEX") or "").split(",") if t]
    if dump:
        refshots.dump_textures(world, dump, out, log=log)
    log(f"PASS {len(result['views'])} view(s), exposure {result['exposure']:.4f}, in {out}")
except Exception:
    unreal.log_error("WEBSHIP_REFSHOTS FAIL " + traceback.format_exc().replace("\n", " | "))
