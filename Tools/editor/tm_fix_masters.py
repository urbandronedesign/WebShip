"""Rebuild the WebShip master materials in place (keeps the instances' parent links), in the OPEN editor or headless:
    py "E:/UE5Projects/WebShip/Tools/editor/tm_fix_masters.py"
Fails loudly if a master doesn't compile.
"""
import importlib

import unreal

import webship.materials as materials

importlib.reload(materials)
try:
    materials.build_masters()
    unreal.log("WEBSHIP_MASTERS PASS")
    unreal.EditorDialog.show_message("WebShip: master materials", "Master materials rebuilt and compiled.", unreal.AppMsgType.OK)
except Exception as e:
    unreal.log_error(f"WEBSHIP_MASTERS FAIL {e}")
    unreal.EditorDialog.show_message("WebShip: master materials", f"Failed: {e}", unreal.AppMsgType.OK)
