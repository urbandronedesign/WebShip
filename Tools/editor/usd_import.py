"""Headless USD intake (Docs/PLAN_BLENDER.md B1): a USD stage into a new map, flattened, lightmap UVs, saved; or, in a
second fresh process, the saved map proven from disk. Driven by Tools/blender_intake.py.

    set WEBSHIP_USD=E:\\...\\scene.usdc  WEBSHIP_USD_MAP=/Game/Maps/Name  WEBSHIP_USD_CONTENT=/Game/Blender/Name
        (an existing map is refused: blender_intake.py --replace deletes it on disk first, the editor closed)
    set WEBSHIP_USD_MODE=import   (default) or  prove  (then WEBSHIP_USD_EXPECT = the import line's "counts" JSON)
    UnrealEditor-Cmd <uproject> -run=pythonscript -script=".../Tools/editor/usd_import.py" -unattended
        -AllowCommandletRendering

Same code as webship.usd_intake. Log lines tagged WEBSHIP_USD_IMPORT (import) and WEBSHIP_USD_PROVE (prove): one JSON
line, then PASS or FAIL.
"""

import json
import os
import traceback

import unreal

from webship import usd_intake

mode = os.environ.get("WEBSHIP_USD_MODE", "import")
tag = "WEBSHIP_USD_PROVE" if mode == "prove" else "WEBSHIP_USD_IMPORT"
try:
    if mode == "prove":
        expect = json.loads(os.environ.get("WEBSHIP_USD_EXPECT") or "{}")
        result = usd_intake.prove(os.environ["WEBSHIP_USD_MAP"], expect)
        unreal.log(f"{tag} " + json.dumps(result))
        if result["problems"]:
            unreal.log_error(f"{tag} FAIL " + "; ".join(result["problems"]))
        else:
            unreal.log(f"{tag} PASS")
    else:
        result = usd_intake.run(os.environ["WEBSHIP_USD"], os.environ["WEBSHIP_USD_MAP"],
                                os.environ["WEBSHIP_USD_CONTENT"])
        unreal.log(f"{tag} " + json.dumps(result))
        unreal.log(f"{tag} PASS")
except Exception:
    unreal.log_error(f"{tag} FAIL " + traceback.format_exc().replace("\n", " | "))
