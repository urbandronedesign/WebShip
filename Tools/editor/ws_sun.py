"""In the OPEN editor: make sure the map has a sun (WS_Sun), aimed like the HDRI's sun, Stationary (its direct light and
shadows show without a bake; the bounce light still needs one). Lists the lights in <Project>/WebShip/reports/sun.md.

    py "E:/UE5Projects/WebShip/Tools/editor/ws_sun.py"          intensity 3.14 lux
    py "E:/UE5Projects/WebShip/Tools/editor/ws_sun.py" 6        intensity 6 lux

One undo step (Ctrl+Z); nothing saved.
"""
import json
import sys
from pathlib import Path

import unreal

HDRI_JSON = Path(__file__).resolve().parents[2] / "Plugins" / "WebShip" / "Templates" / "HDRI" / \
    "kloofendal_48d_partly_cloudy_puresky_2k.json"
intensity = float(sys.argv[1]) if len(sys.argv) > 1 else 3.14
sun_dir = json.loads(HDRI_JSON.read_text(encoding="utf-8"))
world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actors = unreal.GameplayStatics.get_all_actors_of_class
lines = []
with unreal.ScopedEditorTransaction("WebShip: sun"):
    suns = list(actors(world, unreal.DirectionalLight))
    if not suns:
        sun = eas.spawn_actor_from_class(unreal.DirectionalLight, unreal.Vector(0, 0, 1000))
        sun.set_actor_label("WS_Sun")
        suns = [sun]
        lines.append("WS_Sun created (the map had no directional light)")
    for sun in suns:
        sun.modify()
        lc = sun.get_component_by_class(unreal.DirectionalLightComponent)
        sun.root_component.set_editor_property("mobility", unreal.ComponentMobility.STATIONARY)
        lc.set_editor_property("mobility", unreal.ComponentMobility.STATIONARY)
        lc.set_editor_property("intensity", intensity)
        lc.set_editor_property("cast_shadows", True)
        lc.set_editor_property("visible", True)
        sun.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=sun_dir["sun_pitch"], yaw=sun_dir["sun_yaw"]), False)
        lines.append(f"{sun.get_actor_label()}: Stationary, {intensity} lux, pitch {sun_dir['sun_pitch']}, "
                     f"yaw {sun_dir['sun_yaw']} (the HDRI's sun)")
for cls in (unreal.SkyLight, unreal.PointLight, unreal.SpotLight, unreal.RectLight):
    for a in actors(world, cls):
        c = a.get_component_by_class(unreal.SkyLightComponent if cls is unreal.SkyLight else unreal.LightComponent)
        lines.append(f"{cls.__name__} {a.get_actor_label()}: {c.get_editor_property('mobility')}, "
                     f"intensity {round(c.get_editor_property('intensity'), 2)}")
report = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())) / "WebShip" / "reports" / "sun.md"
report.write_text("# Sun\n\n" + "\n".join(f"- {l}" for l in lines) + "\n", encoding="utf-8")
for l in lines:
    unreal.log("WEBSHIP_SUN " + l)
