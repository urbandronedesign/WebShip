"""Headless: copy the map to <map>_TestBake for the test bake (tm-step.ps1 -Step testbake). Log lines tagged WEBSHIP_TESTBAKE_COPY.

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_testbake.py" -unattended -nullrhi

The copy is made the way webship.ship makes the ship map (blank world, delete the old copy and its _BuiltData,
duplicate_asset, load the copy to prove it opens), from the EDIT map ("map", not "ship_map"): the test bake lights the
map the operator is working on, at Preview quality, and the real map and its _BuiltData are never opened for writing.
The copy and its _BuiltData stay on disk; the next test bake overwrites them.
"""

import traceback

import unreal

from webship.map_copy import copy_map as _copy_map

SUFFIX = "_TestBake"


def copy_map(edit_map: str) -> str:
    """The copy itself lives in webship/map_copy.py (shared with tm_layers.py, the lighting layers)."""
    return _copy_map(edit_map, SUFFIX)


try:
    from webship import intake
    edit_map = intake.load_intake().get("map")
    if not edit_map:
        raise RuntimeError('intake.json has no "map": import the scene first')
    unreal.log("WEBSHIP_TESTBAKE_COPY PASS " + copy_map(edit_map))
except Exception:
    unreal.log_error("WEBSHIP_TESTBAKE_COPY FAIL " + traceback.format_exc().replace("\n", " | "))
