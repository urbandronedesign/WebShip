"""Quest VR setup for the open project: variant set, game mode Blueprint, NavMesh bounds. Writes assets and the map.

Reads <ProjectDir>/WebShip/variants.json ({"map": ..., "groups": [...]}, see webship.vr.ensure_variant_set).
Same as the editor menu WebShip > Set up VR for this map. Headless, with the project's editor closed:
    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/quest_vr_setup.py" -unattended -nullrhi
"""

import json
import os

import unreal

from webship import vr

project_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
with open(os.path.join(project_dir, "WebShip", "variants.json"), encoding="utf-8") as f:
    spec = json.load(f)

try:
    summary = vr.setup_from_spec(spec, vr.load_map(spec["map"]))   # same code as WebShip > Set up VR
    unreal.log(f"WEBSHIP_SETUP {summary}")
    unreal.log("WEBSHIP_SETUP PASS")
except Exception as e:  # report instead of crashing the commandlet
    unreal.log_error(f"WEBSHIP_SETUP FAIL {e!r}")
