"""Headless Twinmotion intake step: effect anchors (Twinmotion particles + sounds) -> Niagara actors + WebShip/effects.json.

Runs after the audit, before start/vr/ship. Edits the EDIT map (intake "map"): the ship step copies it, so the FX_ actors
travel with it. Never fails for a missing Niagara system (the library is authored once by the operator; the report
says which ones are missing); fails only on an exception. Idempotent: a second run replaces the FX_ actors.
Logs WEBSHIP_EFFECTS PASS <n particles, m audio, k missing Niagara systems> / FAIL.
"""

import time
import traceback

import unreal

from webship import effects, intake, vr

try:
    world = vr.load_map(intake.load_intake()["map"])
    data = intake.load_intake()
    anchors = effects.find_anchors(world, data)
    report = effects.place(world, anchors)
    path = effects.write_json(intake._project_dir(), anchors)
    if report["placed"] or report["removed"]:
        unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
    s = effects.summary(anchors)
    particles = sum(s["by_type"].values())
    data = intake.load_intake()
    data.setdefault("steps", {})["effects"] = {
        "done": time.strftime("%Y-%m-%d %H:%M"), "particles": particles, "audio": s["audio"], "by_type": s["by_type"],
        "placed": report["placed"], "missing_niagara": report["missing"], "json": path}
    intake.save_intake(data)
    unreal.log(f"WEBSHIP_EFFECTS PASS {particles} particles {s['by_type']}, {s['audio']} audio, "
               f"{len(report['missing'])} missing Niagara systems {report['missing']}: {path}")
except Exception as e:  # noqa: BLE001 - one FAIL line with the traceback
    unreal.log_error(f"WEBSHIP_EFFECTS FAIL {e!r} {traceback.format_exc()!r}")
