"""Headless: one lighting layer's map state (tm-step.ps1 -Step bakelayers). Log lines tagged WEBSHIP_LAYERS.

    set WEBSHIP_LAYER=base | <layer id from layers/layers.json>
    set WEBSHIP_SCENARIO=<lighting preset id>     (with WEBSHIP_LAYER=base: a lighting scenario's base, Phase 2 D2)
    UnrealEditor-Cmd <uproject> -run=pythonscript -script="<WebShip>/Tools/editor/tm_layers.py" -unattended -nullrhi

Copies the map the three.js scene is exported from (intake.json "ship_map", else "map": the layers' nodes must be the
scene's nodes) to <Map>_Layer (webship/map_copy.py, the test bake's copy), applies the layer's light state
(webship/light_layers.py set_state: base = sun + sky, lamp groups off; a group = its lamps only, no sun, no sky) and
saves the copy. The real map and its _BuiltData are never written. At the base it also writes the groups to
<Project>/WebShip/three/layers/layers.json, which tm-step.ps1 reads to know the bakes that follow (the scenarios of
intake "lighting" "scenarios" included). With WEBSHIP_SCENARIO the base is lit by that preset instead
(light_layers.scenario_state: its sky, sun and exposure on the copy; intake.json is not written) and layers.json is
left as the plain base wrote it.
"""

import os
import traceback

import unreal

from webship import intake, light_layers
from webship.map_copy import copy_map

try:
    layer = os.environ.get("WEBSHIP_LAYER") or light_layers.BASE
    scenario = os.environ.get("WEBSHIP_SCENARIO") or None
    if scenario and layer != light_layers.BASE:
        raise RuntimeError(f"WEBSHIP_SCENARIO={scenario} goes with WEBSHIP_LAYER=base, not {layer}")
    data = intake.load_intake()
    # the scenario ids are checked before anything is copied (an unknown preset fails here, not after a bake)
    scenarios = light_layers.scenario_ids(data)
    if scenario and scenario not in scenarios:
        raise RuntimeError(f"{scenario} is not a scenario of intake.json lighting.scenarios ({', '.join(scenarios) or 'none'})")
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
        if not scenario:
            doc = light_layers.layers_doc(groups, light_layers.shade_materials(world, groups), source,
                                          light_layers.scenarios_doc(scenarios), light_layers.base_label(data),
                                          light_layers.base_exposure(data))
            light_layers.write_layers_json(path, doc)
        on = None
    else:
        # the same plan as the base run wrote (tm-step.ps1 loops over its "layers")
        plan = {p["id"]: p for p in light_layers.layer_plan(groups)}
        if layer not in plan:
            raise RuntimeError(f"no layer {layer!r}; layers: {', '.join(plan)} (the lamps changed since the base run?)")
        on = plan[layer]["groups"]
    # only a Static lamp is wholly in its layer: say so for the others (once, at the base)
    if layer == light_layers.BASE and not scenario:
        mob = light_layers.lamp_mobility(world, groups)
        unreal.log("WebShip layers: lamp mobility: " + ", ".join(f"{l} {m}" for l, m in sorted(mob.items())))
        for l, m in sorted(mob.items()):
            if m != "static":
                unreal.log_warning(f"WebShip layers: {l} is {m}, not Static: its layer holds only its bounce; its direct "
                                   f"light stays live (lights.json, the viewer's lights.js) and follows the switch there"
                                   + ("" if m == "stationary" else "; a Movable lamp bakes nothing, not even its bounce"))
    report = light_layers.scenario_state(world, scenario, groups) if scenario else light_layers.set_state(world, on, groups)
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, copy):
        raise RuntimeError(f"could not save {copy}")
    lit = f"scenario {scenario}: its sun + sky" if scenario else "sun + sky" if on is None else ", ".join(on)
    unreal.log(f"WEBSHIP_LAYERS PASS {light_layers.scenario_layer(scenario) if scenario else layer}: {copy} ({lit}; {len(groups)} groups): " + "; ".join(report[:12])
              + (f"; +{len(report) - 12} more" if len(report) > 12 else ""))
except Exception:
    unreal.log_error("WEBSHIP_LAYERS FAIL " + traceback.format_exc().replace("\n", " | "))
