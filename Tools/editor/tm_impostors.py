"""Headless Twinmotion intake step (after materials): vegetation impostors, cards as the last LOD of every heavy plant
(webship.impostors.run). Needs rendering: -AllowCommandletRendering, no -nullrhi.
"""

import traceback

import unreal

from webship import impostors, intake, vr

try:
    world = vr.load_map(intake.load_intake()["map"])
    result = impostors.run(world)
    for line in result["lines"]:
        unreal.log("WEBSHIP_IMPOSTORS " + line)
    if result["failed"] and not result["done"]:
        raise RuntimeError(f"every impostor failed ({len(result['failed'])}): read {result['report']}")
    unreal.log(f"WEBSHIP_IMPOSTORS PASS {len(result['done'])} made, {len(result['failed'])} failed")
except Exception:
    unreal.log_error("WEBSHIP_IMPOSTORS FAIL " + traceback.format_exc().replace("\n", " | "))
