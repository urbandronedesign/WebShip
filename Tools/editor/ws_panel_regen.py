"""Regenerate the WebShip panel asset headless (panel_build.build(force=True), designer changes lost) and say whether it worked.

    UnrealEditor-Cmd.exe <uproject> -run=pythonscript -script="<WebShip>/Tools/editor/ws_panel_regen.py" -unattended -nullrhi
        -nop4 -nosplash -DisablePlugins=Fab -abslog=<log>
Writes Plugins/WebShip/Content/EUW_WebShip.uasset and Content/UI/EUW_WebShip.layout.json (commit both after a layout change).
    WS_PANEL_REGEN PASS <layout mark> / WS_PANEL_REGEN FAIL <why>
PASS only when the asset file was written, the layout JSON was recorded fresh and no widget name of panel_spec.NAMES is missing.
"""

import os
import time
import traceback

import unreal

try:
    from webship import panel_build
    t0 = time.time()
    bp = panel_build.build(force=True)
    miss = panel_build.missing_names(bp) if bp is not None else ["(no asset)"]
    layout = panel_build.layout_json_path()
    fresh = os.path.isfile(layout) and os.path.getmtime(layout) >= t0 - 1
    ok = bp is not None and panel_build.asset_file_exists() and fresh and not miss
    unreal.log(f"WS_PANEL_REGEN written={panel_build.asset_file_exists()} layout_fresh={fresh} missing={miss}")
    unreal.log(f"WS_PANEL_REGEN {'PASS ' + panel_build.LAYOUT_MARK if ok else 'FAIL'}")
except Exception:  # noqa: BLE001
    unreal.log_error("WS_PANEL_REGEN FAIL " + traceback.format_exc().replace("\n", " | "))
