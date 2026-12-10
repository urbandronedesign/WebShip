"""Headless bake audit (webship.bake_audit): writes <Project>/WebShip/reports/bake_audit.md; changes nothing.
UnrealEditor-Cmd <project> -run=pythonscript -script=Tools/editor/ws_bake_audit.py -nullrhi
"""

import traceback

import unreal

from webship import bake_audit, intake, vr

try:
    world = vr.load_map(intake.load_intake()["map"])
    r = bake_audit.audit(world)
    counts = {}
    for row in r["rows"]:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
    unreal.log_warning(f"WEBSHIP_BAKE_AUDIT PASS {r['summary']} {counts} report: {r['report']}")
except Exception:
    unreal.log_error("WEBSHIP_BAKE_AUDIT FAIL " + traceback.format_exc().replace("\n", " | "))
