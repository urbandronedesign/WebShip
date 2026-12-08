"""Headless Twinmotion intake step 4 (optimize): same code as the panel's Optimize step (webship.prep.optimize).

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_prep.py" -unattended -nullrhi

Works on the map recorded in <Project>/WebShip/intake.json. Log lines tagged WEBSHIP_PREP.
"""

import traceback

import unreal

from webship import intake, prep, vr

try:
    data = intake.load_intake()
    world = vr.load_map(data["map"])
    # "edit" (intake "prep_stage"): keep the map editable, merging/instancing go to the ship map (tm-step ship)
    result = prep.optimize(world, stage=data.get("prep_stage", "all"))
    for c in result["changes"]:
        unreal.log("WEBSHIP_PREP change " + c)
    unreal.log("WEBSHIP_PREP report " + result["report"])
    unreal.log("WEBSHIP_PREP PASS")
except Exception:
    unreal.log_error("WEBSHIP_PREP FAIL " + traceback.format_exc().replace("\n", " | "))
