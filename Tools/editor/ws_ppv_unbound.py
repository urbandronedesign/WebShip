"""Headless or in the editor: make the map's post-process volume(s) unbound (apply everywhere), then save.
Vol3 (2026-11-13): its only PostProcessVolume was bounded, with auto exposure clamped to EV100 -0.5..1; the Quest
view was much darker than the PC preview (the VR camera can be outside the box, then engine default exposure
applies). Unbound = the same exposure everywhere, on every platform. Tag WEBSHIP_PPV.

    env WEBSHIP_MAP=/Game/...
"""
import os
import traceback

import unreal

try:
    map_path = os.environ["WEBSHIP_MAP"]
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    done = []
    for p in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PostProcessVolume):
        o, e = p.get_actor_bounds(False)
        was = p.get_editor_property("unbound")
        if not was:
            p.modify()
            p.set_editor_property("unbound", True)
        done.append(f"{p.get_actor_label()}: unbound {was} -> {p.get_editor_property('unbound')} "
                    f"(box was {2*e.x:.0f} x {2*e.y:.0f} x {2*e.z:.0f} cm at {o.x:.0f},{o.y:.0f},{o.z:.0f})")
    if not done:
        raise RuntimeError("no PostProcessVolume")
    unreal.EditorLoadingAndSavingUtils.save_map(world, map_path)
    unreal.log(f"WEBSHIP_PPV {done}")
    unreal.log("WEBSHIP_PPV PASS")
except Exception:
    unreal.log_error("WEBSHIP_PPV FAIL " + traceback.format_exc().replace("\n", " | "))
