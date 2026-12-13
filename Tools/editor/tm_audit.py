"""Headless Twinmotion intake step: bake audit (gate + auto-fix). Runs after lighting, before start/vr/ship/bake.

Audits the EDIT map (intake "map"), not the ship map: the fixes are component overrides and asset-side changes, which
belong to the edit map like the lighting step's; the ship step re-makes <map>_Ship from the edit map, so the fixes
travel with it and a second audit of the ship copy would only repeat the findings.

1. audit(deep=True)  2. every row whose action is implemented is applied (bake_rules.apply_safe; the gate rows are
never actions); a mesh regen_uvs cannot lay out goes volumetric instead (bake_rules.fallback_rows: no error)
3. a quick re-audit, so the report shows what REMAINS, with the fallback rows of step 2 carried into it
(bake_rules.with_carried: a re-audit cannot see them)  4. save the map, record intake "steps"."audit" (with
uv_handled: the meshes a UV fix or fallback ran on, which the bake report holds the engine's warnings against)
With intake lighting.baker "cycles", the actions that take a lightmap slot away or rewrite lightmap UVs are reported,
not applied (bake_rules.for_baker).
5. log WEBSHIP_AUDIT PASS / FAIL by bake_rules.audit_outcome: FAIL only on "fail" rows (DCC-side problems, Fix in
the source: "N source-side problems", among them the meshes regen_uvs could not fix, carried from step 2 because the
re-audit sees them as plain warns) or a real action error ("N fixes applied, then: ...", N from ApplyError.applied),
the owner's rule being that only they stop the run (Serre_GRP01 2026-12-11 stopped on three meshes the volumetric
lightmap handles). Any exception is a FAIL with the traceback on one line.
"""

import time
import traceback

import unreal

from webship import bake_audit, bake_rules, intake, vr

try:
    data0 = intake.load_intake()
    world = vr.load_map(data0["map"])
    first = bake_audit.audit(world, deep=True)
    # a Cycles-baked scene keeps every lightmap slot and its wsLightmap layout (bake_rules.for_baker)
    first["rows"] = bake_rules.for_baker(first["rows"], (data0.get("lighting") or {}).get("baker"))
    apply_error = None
    applied = 0
    try:
        applied = bake_rules.apply_safe(world, first["rows"], "WebShip: bake audit fixes")
    except Exception as e:  # noqa: BLE001 - the others were applied: still save and report, then FAIL below
        apply_error = str(e)
        # dispatch's ApplyError carries the changes that WERE made (the FAIL line said "0 fixes applied" before)
        applied = int(getattr(e, "applied", 0) or 0)
    # fallbacks are part of `applied` either way; the rows say which ran
    fallbacks = bake_rules.fallback_count(first["rows"])
    # audited again IN FULL (a quick pass skips the lightmap-UV read, so UV findings would vanish from the report and
    # from the gate); it rewrites bake_audit.md, so the report is the POST-fix one. Nothing applied: the first one is.
    # an instancer-only fallback changes nothing (applied and fallbacks 0) but its rows were rewritten (warn, why):
    # the report must say so too
    carried = bake_rules.carried_rows(first["rows"])
    changed = applied or fallbacks or bool(carried)
    result = bake_audit.audit(world, deep=True) if changed else first
    path = bake_audit.report_path()
    if carried:
        result = bake_rules.with_carried(result, first["rows"])
        bake_rules.write_report(world.get_path_name().split(".")[0], result, path)
    unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
    remaining = result["by_severity"]
    fails = result["fails"]
    data = intake.load_intake()
    data.setdefault("steps", {})["audit"] = {
        "done": time.strftime("%Y-%m-%d %H:%M"), "applied": applied, "fallbacks": fallbacks,
        "remaining_by_severity": remaining, "fails": [r["label"] or r["mesh_name"] for r in fails],
        "error": apply_error,
        # meshes whose UV / resolution / volumetric fix or fallback ran: bakereport lists the engine's overlap
        # warnings on any OTHER mesh ("oracle: N overlap warnings left", bake_log.oracle_left)
        "uv_handled": bake_rules.uv_handled(first["rows"])}
    intake.save_intake(data)
    passed, line = bake_rules.audit_outcome(applied, fallbacks, apply_error, result, path)
    (unreal.log if passed else unreal.log_error)(line)
except Exception:
    unreal.log_error("WEBSHIP_AUDIT FAIL " + traceback.format_exc().replace("\n", " | "))
