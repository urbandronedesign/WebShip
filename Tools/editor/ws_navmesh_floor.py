"""Headless or in the editor: limit the map's NavMesh bounds to the floor (webship.vr.limit_navmesh_to_floor), save.
Quest teleport then lands on the floor only (not on the ceiling slab or furniture tops). Tag WEBSHIP_NAVFLOOR.

    UnrealEditor-Cmd <uproject> -run=pythonscript -script=".../ws_navmesh_floor.py" -unattended -nullrhi
    env WEBSHIP_MAP=/Game/... (default: the project's GameDefaultMap)
"""
import os
import re
import traceback
from pathlib import Path

import unreal

from webship import vr

try:
    map_path = os.environ.get("WEBSHIP_MAP")
    if not map_path:
        ini = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_config_dir())) / "DefaultEngine.ini"
        map_path = re.search(r"^GameDefaultMap=([^.\s]+)", ini.read_text(encoding="utf-8", errors="replace"), re.M).group(1)
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    changes = vr.limit_navmesh_to_floor(world)
    if not changes:
        raise RuntimeError("no NavMeshBoundsVolume in the map (run the VR setup first)")
    unreal.EditorLoadingAndSavingUtils.save_map(world, map_path)
    for c in changes:
        unreal.log("WEBSHIP_NAVFLOOR " + c)
    unreal.log("WEBSHIP_NAVFLOOR PASS")
except Exception:
    unreal.log_error("WEBSHIP_NAVFLOOR FAIL " + traceback.format_exc().replace("\n", " | "))
