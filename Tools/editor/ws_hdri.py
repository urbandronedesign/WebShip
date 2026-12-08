"""In the OPEN editor: HDRI daylight for the open map (webship.hdri.apply), report in <Project>/WebShip/reports/hdri.md.

    py "E:/UE5Projects/WebShip/Tools/editor/ws_hdri.py"            exposure +2
    py "E:/UE5Projects/WebShip/Tools/editor/ws_hdri.py" 3          exposure +3
    py "E:/UE5Projects/WebShip/Tools/editor/ws_hdri.py" 3 bake     ... then starts a Production lighting build

Undo: Ctrl+Z (one step). Nothing is saved: save the map when it looks right.
"""
import importlib
import sys
import time
import traceback
from pathlib import Path

import unreal

import webship.start
import webship.hdri
importlib.reload(webship.start)
importlib.reload(webship.hdri)

report_path = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())) / "WebShip" / "reports" / "hdri.md"
report_path.parent.mkdir(parents=True, exist_ok=True)
args = sys.argv[1:]
bias = next((float(a) for a in args if a.replace(".", "", 1).lstrip("+-").isdigit()), 2.0)
t0 = time.time()
try:
    lines = webship.hdri.apply(exposure_bias=bias)
    status = "PASS"
except Exception:  # noqa: BLE001 - written to the report for whoever reads it
    lines = [traceback.format_exc()]
    status = "FAIL"
report_path.write_text(f"# HDRI daylight: {status} ({time.time() - t0:.0f} s)\n\n" + "\n".join(f"- {l}" for l in lines) + "\n",
                       encoding="utf-8")
unreal.log(f"WEBSHIP_HDRI {status}: {report_path}")
if status == "PASS" and "bake" in args:
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).build_light_maps(
        unreal.LightingBuildQuality.QUALITY_PRODUCTION, True)
    unreal.log("WEBSHIP_HDRI: Production lighting build started")
