"""Headless Twinmotion intake step 6a (lighting setup): same code as the panel's Lighting step (webship.lighting.setup).
Bake afterwards: UnrealEditor-Cmd <uproject> -run=resavepackages -buildlighting -quality=Production -map=<Map>
-allowcommandletrendering (webship.lighting.bake_command).
"""

import traceback

import unreal

from webship import intake, lighting, vr

try:
    world = vr.load_map(intake.load_intake()["map"])
    result = lighting.setup(world)
    for line in result["lines"]:
        unreal.log("WEBSHIP_LIGHTING " + line)
    unreal.log("WEBSHIP_LIGHTING PASS " + result["kind"])
except Exception:
    unreal.log_error("WEBSHIP_LIGHTING FAIL " + traceback.format_exc().replace("\n", " | "))
