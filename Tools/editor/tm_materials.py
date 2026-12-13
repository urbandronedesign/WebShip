"""Headless Twinmotion intake step 5 (materials): same code as the panel's Materials step (webship.materials.run).

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_materials.py" -unattended -nullrhi
"""

import traceback

import unreal

from webship import intake, materials, vr

try:
    world = vr.load_map(intake.load_intake()["map"])
    result = materials.run(world)
    for k, v in sorted(result["converted"].items()):
        unreal.log(f"WEBSHIP_MATERIALS {k}: {v}")
    for k, v in sorted(result.get("usd", {}).get("converted", {}).items()):
        unreal.log(f"WEBSHIP_MATERIALS usd {k}: {v}")
    for a in result.get("usd", {}).get("removed", []):
        unreal.log(f"WEBSHIP_MATERIALS usd removed {a}")
    for p in result.get("usd", {}).get("problems", []):
        unreal.log_warning(f"WEBSHIP_MATERIALS usd problem {p}")
    for s in result["skipped"]:
        unreal.log(f"WEBSHIP_MATERIALS skipped {s}")
    unreal.log("WEBSHIP_MATERIALS report " + result["report"])
    unreal.log("WEBSHIP_MATERIALS PASS")
except Exception:
    unreal.log_error("WEBSHIP_MATERIALS FAIL " + traceback.format_exc().replace("\n", " | "))
