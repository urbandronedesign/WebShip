"""Headless: make the ship map (<map>_Ship) from the edit map: webship.ship.make. Log lines tagged WEBSHIP_SHIP.

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_ship.py" -unattended -nullrhi
"""

import traceback

import unreal

from webship import ship

try:
    result = ship.make()
    for c in result["changes"]:
        unreal.log("WEBSHIP_SHIP change " + c)
    unreal.log("WEBSHIP_SHIP report " + result["report"])
    unreal.log("WEBSHIP_SHIP PASS " + result["ship_map"])
except Exception:
    unreal.log_error("WEBSHIP_SHIP FAIL " + traceback.format_exc().replace("\n", " | "))
