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
    sev = r.get("by_severity") or {}
    fails = [str(x["label"] or x["mesh_name"]) for x in r.get("fails") or []]
    unreal.log_warning(f"WEBSHIP_BAKE_AUDIT PASS {r['summary']} {counts} by severity {sev} "
                       f"fails ({len(fails)}): {', '.join(fails[:10])} report: {r['report']}")
except Exception:
    unreal.log_error("WEBSHIP_BAKE_AUDIT FAIL " + traceback.format_exc().replace("\n", " | "))
