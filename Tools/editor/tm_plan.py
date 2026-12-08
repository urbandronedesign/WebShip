"""Headless AutoPrep plan (M7): scene check + scene type + strategy planner, on the map in intake.json. Read-only for
the map and assets; writes <Project>/WebShip/scene_model.json, intake.json ("classification", "profile", "plan") and
reports/check.md + reports/plan.md. The optimize step then applies the plan (prep.settings reads it) and marks it
"applied": from then on this step VERIFIES (the plan's prediction vs the scene measured now, reports/verify.md) and
keeps the plan. Re-plan from scratch with the environment variable WEBSHIP_REPLAN=1 (or delete "plan").

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/tm_plan.py" -unattended -nullrhi

The scene type the user picked (intake.json "profile" with "profile_source": "user") is kept. Log tag WEBSHIP_PLAN.
"""

import json
import os
import time
import traceback

import unreal

from webship import check, classify, intake, planner, profiles, survey, vr, zones as _zones

try:
    t0 = time.time()
    data = intake.load_intake()
    world = vr.load_map(data["map"])
    facts = None
    src = data.get("source")
    if src and os.path.isfile(src):
        facts = check.check(src)
    ceilings = survey.camera_ceilings(world)
    cls = classify.classify(facts or {}, ceilings["ratio"])
    cls["ceilings"] = ceilings
    if data.get("profile_source") == "user" and data.get("profile"):
        profile_name = data["profile"]
    else:
        profile_name = cls["profile"]
    profile = profiles.load(profile_name)
    zones = data.get("zones")
    if not zones:   # proposed with the profile's margin and saved, so optimize uses the same zones
        zones = _zones.propose(world, profile["zones"]["play_margin_m"])
        zones["mid_radius_m"] = profile["zones"]["mid_radius_m"]
        data["zones"] = zones
        intake.save_intake(data)
    center = _zones.center(world, zones)
    stats = survey.survey(world, center=center)
    model = survey.scene_model(world, center, zones, stats["texture_sizes"])
    model_path = os.path.join(intake._project_dir(), "WebShip", "scene_model.json")
    with open(model_path, "w", encoding="utf-8") as f:
        json.dump(model, f, separators=(",", ":"))
    old = data.get("plan") or {}
    if not old.get("applied"):   # keep the scene as it was before optimize, to re-plan offline later
        with open(model_path.replace("scene_model.json", "scene_model_before.json"), "w", encoding="utf-8") as f:
            json.dump(model, f, separators=(",", ":"))
    if old.get("applied") and os.environ.get("WEBSHIP_REPLAN") != "1":
        ap = stats["around_player"]
        rows = []
        for t in ("web", "quest"):
            for k in ("triangles", "draw_calls"):
                pred, meas = old["predicted"][t][k], ap[t][k]
                rows.append(f"| {t} | {k} | {pred:,} | {meas:,} | {(meas - pred) / max(1, pred):+.0%} |")
        text = (f"# Plan check ({profile_name}, plan of {old.get('made')}, applied {old['applied']})\n\n"
                "| Target | Metric | Predicted | Measured now | Error |\n| --- | --- | --- | --- | --- |\n"
                + "\n".join(rows) + "\n\nRe-plan from scratch: set WEBSHIP_REPLAN=1 and run the plan step again.\n")
        report = intake.write_report("verify", text)
        unreal.log("WEBSHIP_PLAN verify " + "; ".join(r.strip("| ").replace(" | ", " ") for r in rows))
        unreal.log(f"WEBSHIP_PLAN report {report}")
        unreal.log("WEBSHIP_PLAN PASS")
        raise SystemExit(0)
    p = planner.plan(model, profile, overrides=data.get("prep"))

    data = intake.load_intake()
    data["classification"] = {k: v for k, v in cls.items() if k != "ceilings"} | {"covered_cameras": ceilings["covered"]}
    data["profile"] = profile_name
    data.setdefault("profile_source", "auto (please confirm)" if cls["ask"] else "auto")
    data["plan"] = {"made": time.strftime("%Y-%m-%d %H:%M"), "profile": profile_name, "settings": p["settings"],
                    "steps": p["steps"], "predicted": p["predicted"], "within_budget": p["within_budget"]}
    intake.save_intake(data)
    if facts:
        intake.write_report("check", check.to_markdown(facts, cls))
    report = intake.write_report("plan", planner.to_markdown(p, cls)
                                 + f"\nMeasured now (current scene, 360 degrees around {model['center']}): "
                                 + "; ".join(f"{t} {stats['around_player'][t]['triangles']:,} triangles, "
                                             f"{stats['around_player'][t]['draw_calls']} draws" for t in ("web", "quest"))
                                 + f". Scene model: {model_path}\n")
    unreal.log(f"WEBSHIP_PLAN type {cls['profile']} ({cls['confidence']:.0%}{', ask' if cls['ask'] else ''}); "
               f"profile used {profile_name}; ceilings {ceilings['ratio']}")
    for s in p["steps"]:
        unreal.log(f"WEBSHIP_PLAN lever {s['lever']} {s['from']} -> {s['to']} ({s['because']})")
    unreal.log("WEBSHIP_PLAN predicted " + json.dumps(p["predicted"]) + f" within_budget={p['within_budget']}")
    unreal.log("WEBSHIP_PLAN measured_now " + json.dumps({t: {k: stats["around_player"][t][k] for k in ("triangles", "draw_calls")}
                                                         for t in ("web", "quest")}))
    unreal.log(f"WEBSHIP_PLAN report {report} ({time.time() - t0:.0f} s)")
    unreal.log("WEBSHIP_PLAN PASS")
except Exception:
    unreal.log_error("WEBSHIP_PLAN FAIL " + traceback.format_exc().replace("\n", " | "))
