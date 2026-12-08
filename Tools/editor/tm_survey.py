"""Headless Twinmotion intake survey (read-only): the map in intake.json against the web/Quest budgets, around a
player at the play-zone centre. Report: <Project>/WebShip/reports/survey.md.
"""
import traceback

import unreal

from webship import intake, survey, vr, zones

try:
    world = vr.load_map(intake.load_intake()["map"])
    z = zones.get(world, save=False)
    stats = survey.survey(world, center=zones.center(world, z))
    path = intake.write_report("survey", survey.to_markdown(stats, "Survey"))
    for target, metric, value, status in survey.budget_rows(stats):
        unreal.log(f"WEBSHIP_SURVEY {target} {metric} {value} {status}")
    unreal.log("WEBSHIP_SURVEY PASS " + path)
except Exception:
    unreal.log_error("WEBSHIP_SURVEY FAIL " + traceback.format_exc().replace("\n", " | "))
