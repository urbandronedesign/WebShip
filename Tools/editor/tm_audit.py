"""Headless Twinmotion intake step: bake audit (gate + auto-fix). Runs after lighting, before start/vr/ship/bake.

Audits the EDIT map (intake "map"), not the ship map: the fixes are component overrides and asset-side changes, which
belong to the edit map like the lighting step's; the ship step re-makes <map>_Ship from the edit map, so the fixes
travel with it and a second audit of the ship copy would only repeat the findings.

1. audit(deep=True)  2. every row whose action is implemented is applied (bake_rules.apply_safe; the gate rows are
never actions)  3. a quick re-audit, so the report shows what REMAINS  4. save the map, record intake "steps"."audit"
5. log WEBSHIP_AUDIT PASS, or FAIL when "fail" rows remain: those are DCC-side problems (Fix in the source) and the
owner's rule is that only they stop the run. Any exception is a FAIL with the traceback on one line.
"""

import time
import traceback

import unreal

from webship import bake_audit, bake_rules, intake, vr

try:
    world = vr.load_map(intake.load_intake()["map"])
    first = bake_audit.audit(world, deep=True)
    apply_error = None
    applied = 0
    try:
        applied = bake_rules.apply_safe(world, first["rows"], "WebShip: bake audit fixes")
    except Exception as e:  # noqa: BLE001 - the others were applied: still save and report, then FAIL below
        apply_error = str(e)
    # audited again IN FULL (a quick pass skips the lightmap-UV read, so UV findings would vanish from the report and
    # from the gate); it rewrites bake_audit.md, so the report is the POST-fix one. Nothing applied: the first one is.
    result = bake_audit.audit(world, deep=True) if applied else first
    path = bake_audit.report_path()
    unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
    remaining = result["by_severity"]
    fails = result["fails"]
    data = intake.load_intake()
    data.setdefault("steps", {})["audit"] = {
        "done": time.strftime("%Y-%m-%d %H:%M"), "applied": applied, "remaining_by_severity": remaining,
        "fails": [r["label"] or r["mesh_name"] for r in fails]}
    intake.save_intake(data)
    if apply_error:
        unreal.log_error(f"WEBSHIP_AUDIT FAIL {applied} fixes applied, then: {apply_error}; report {path}")
    elif fails:
        names = ", ".join(str(r["label"] or r["mesh_name"]) for r in fails[:3])
        unreal.log_error(f"WEBSHIP_AUDIT FAIL {len(fails)} source-side problems (Fix in the source): {names}; report {path}")
    else:
        unreal.log(f"WEBSHIP_AUDIT PASS {applied} fixes, {remaining.get('warn', 0)} warn, "
                   f"{remaining.get('info', 0)} info remain; report {path}")
except Exception:
    unreal.log_error("WEBSHIP_AUDIT FAIL " + traceback.format_exc().replace("\n", " | "))
