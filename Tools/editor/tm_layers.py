"""Headless: one lighting layer's map state (tm-step.ps1 -Step bakelayers). Log lines tagged WEBSHIP_LAYERS.

    set WEBSHIP_LAYER=base | <layer id from layers/layers.json>
    UnrealEditor-Cmd <uproject> -run=pythonscript -script="<WebShip>/Tools/editor/tm_layers.py" -unattended -nullrhi

Copies the map the three.js scene is exported from (intake.json "ship_map", else "map": the layers' nodes must be the
scene's nodes) to <Map>_Layer (webship/map_copy.py, the test bake's copy), applies the layer's light state
(webship/light_layers.py set_state: base = sun + sky, lamp groups off; a group = its lamps only, no sun, no sky) and
saves the copy. The real map and its _BuiltData are never written. At the base it also writes the groups to
<Project>/WebShip/three/layers/layers.json, which tm-step.ps1 reads to know the bakes that follow.
"""

import os
import traceback

import unreal

from webship import intake, light_layers
from webship.map_copy import copy_map

try:
    layer = os.environ.get("WEBSHIP_LAYER") or light_layers.BASE
    data = intake.load_intake()
    source = data.get("ship_map") or data.get("map")
    if not source:
        raise RuntimeError('intake.json has no "map": import the scene first')
    copy = copy_map(source, light_layers.SUFFIX)
    world = unreal.EditorLoadingAndSavingUtils.load_map(copy)
    groups = light_layers.groups(world, data)
    path = os.path.join(intake._project_dir(), "WebShip", "three", "layers", "layers.json")
    if layer == light_layers.BASE:
        if not groups:
            raise RuntimeError("no switchable lamps (point / spot / rect lights not named WS_*) in " + source)
        doc = light_layers.layers_doc(groups, light_layers.shade_materials(world, groups), source)
        light_layers.write_layers_json(path, doc)
        on = None
    else:
        # the same plan as the base run wrote (tm-step.ps1 loops over its "layers")
        plan = {p["id"]: p for p in light_layers.layer_plan(groups)}
        if layer not in plan:
            raise RuntimeError(f"no layer {layer!r}; layers: {', '.join(plan)} (the lamps changed since the base run?)")
        on = plan[layer]["groups"]
    # only a Static lamp is wholly in its layer: say so for the others (once, at the base)
    if layer == light_layers.BASE:
        mob = light_layers.lamp_mobility(world, groups)
        unreal.log("WebShip layers: lamp mobility: " + ", ".join(f"{l} {m}" for l, m in sorted(mob.items())))
        for l, m in sorted(mob.items()):
            if m != "static":
                unreal.log_warning(f"WebShip layers: {l} is {m}, not Static: its layer holds only its bounce; its direct "
                                   f"light stays live (lights.json, the viewer's lights.js) and follows the switch there"
                                   + ("" if m == "stationary" else "; a Movable lamp bakes nothing, not even its bounce"))
    report = light_layers.set_state(world, on, groups)
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, copy):
        raise RuntimeError(f"could not save {copy}")
    lit = "sun + sky" if on is None else ", ".join(on)
    unreal.log(f"WEBSHIP_LAYERS PASS {layer}: {copy} ({lit}; {len(groups)} groups): " + "; ".join(report[:12])
              + (f"; +{len(report) - 12} more" if len(report) > 12 else ""))
except Exception:
    unreal.log_error("WEBSHIP_LAYERS FAIL " + traceback.format_exc().replace("\n", " | "))
