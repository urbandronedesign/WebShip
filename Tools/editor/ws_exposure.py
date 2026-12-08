"""In the OPEN editor: print the map's light setup and, optionally, set the manual exposure of the WebShip post-process.

    py "E:/UE5Projects/WebShip/Tools/editor/ws_exposure.py"        report only
    py "E:/UE5Projects/WebShip/Tools/editor/ws_exposure.py" 5      exposure bias +5 (one undoable change, not saved)

Why: a lamp-less interior lit only by the sun/sky through its windows is ~5-7 stops darker than outdoors; the
lighting step's manual exposure (+0) suits exteriors, so such an interior looks black (SUITE_1, 2026-11-13).
"""
import sys

import unreal

world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
actors = unreal.GameplayStatics.get_all_actors_of_class


def log(s):
    unreal.log("WS_EXPOSURE " + s)


for cls in (unreal.DirectionalLight, unreal.SkyLight, unreal.PointLight, unreal.SpotLight, unreal.RectLight):
    for a in actors(world, cls):
        c = a.get_component_by_class(unreal.SkyLightComponent if cls is unreal.SkyLight else unreal.LightComponent)
        log(f"{cls.__name__} {a.get_actor_label()}: {c.get_editor_property('mobility')}, intensity "
            f"{c.get_editor_property('intensity')}, visible {c.get_editor_property('visible')}")
for p in actors(world, unreal.PostProcessVolume):
    s = p.get_editor_property("settings")
    log(f"PostProcess {p.get_actor_label()}: method {s.get_editor_property('auto_exposure_method')}, bias "
        f"{s.get_editor_property('auto_exposure_bias')}, unbound {p.get_editor_property('unbound')}")
if len(sys.argv) > 1:
    bias = float(sys.argv[1])
    with unreal.ScopedEditorTransaction(f"WebShip: exposure {bias:+.1f}"):
        for p in actors(world, unreal.PostProcessVolume):
            if p.get_actor_label().startswith("WS_"):
                p.modify()
                s = p.get_editor_property("settings")
                s.set_editor_property("override_auto_exposure_bias", True)
                s.set_editor_property("auto_exposure_bias", bias)
                p.set_editor_property("settings", s)
                log(f"{p.get_actor_label()}: exposure bias set to {bias:+.1f} (Ctrl+Z to undo; not saved)")
