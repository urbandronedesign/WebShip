"""Headless or in the editor: make every light of a map Static (fully baked: nothing lit at runtime), then save.
Needs a bake afterwards (tm-step bake / Build Lighting). Lists what changed with tag WEBSHIP_STATIC.

    UnrealEditor-Cmd <uproject> -run=pythonscript -script=".../ws_static_lights.py" -unattended -nullrhi
    env WEBSHIP_MAP=/Game/... (default: the project's GameDefaultMap)

Why (user, Vol3 on Quest 2026-11-13): light patches blinked on the headset; the Stationary sun / sky light add
direct light and cascaded shadows at runtime. Fully Static = lightmaps only.
"""
import os
import re
import traceback
from pathlib import Path

import unreal

try:
    map_path = os.environ.get("WEBSHIP_MAP")
    if not map_path:
        ini = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_config_dir())) / "DefaultEngine.ini"
        m = re.search(r"^GameDefaultMap=([^.\s]+)", ini.read_text(encoding="utf-8", errors="replace"), re.M)
        map_path = m.group(1)
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    changed, kept = [], []
    for cls in (unreal.Light, unreal.SkyLight):
        for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls):
            comp = a.get_component_by_class(unreal.SkyLightComponent if cls is unreal.SkyLight else unreal.LightComponent)
            mob = comp.get_editor_property("mobility")
            if mob != unreal.ComponentMobility.STATIC:
                a.modify()
                a.root_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
                comp.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
                if comp.get_editor_property("mobility") != unreal.ComponentMobility.STATIC:
                    raise RuntimeError(f"{a.get_actor_label()}: mobility didn't change")
                changed.append(f"{a.get_class().get_name()} {a.get_actor_label()} ({mob.name} -> STATIC)")
            else:
                kept.append(a.get_actor_label())
    if changed:
        unreal.EditorLoadingAndSavingUtils.save_map(world, map_path)
    unreal.log(f"WEBSHIP_STATIC map {map_path}: changed {changed}; already static: {len(kept)}")
    unreal.log("WEBSHIP_STATIC PASS")
except Exception:
    unreal.log_error("WEBSHIP_STATIC FAIL " + traceback.format_exc().replace("\n", " | "))
