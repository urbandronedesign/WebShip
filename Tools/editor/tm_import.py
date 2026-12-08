"""Headless Twinmotion intake step 2: import a Datasmith export into a new map of the project.

    set WEBSHIP_UDATASMITH=E:\\...\\Scene.udatasmith   (optional: WEBSHIP_MAP_NAME=Name)
    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_import.py" -unattended -nullrhi

Same code as the panel's Import step (webship.intake.import_datasmith). Log lines tagged WEBSHIP_IMPORT.
"""

import json
import os
import traceback

import unreal

from webship import intake

try:
    result = intake.import_datasmith(os.environ["WEBSHIP_UDATASMITH"], os.environ.get("WEBSHIP_MAP_NAME") or None)
    unreal.log("WEBSHIP_IMPORT " + json.dumps({k: v for k, v in result.items() if k != "stats"}))
    unreal.log("WEBSHIP_IMPORT stats " + json.dumps(result["stats"]))
    unreal.log("WEBSHIP_IMPORT PASS")
except Exception:
    unreal.log_error("WEBSHIP_IMPORT FAIL " + traceback.format_exc().replace("\n", " | "))
