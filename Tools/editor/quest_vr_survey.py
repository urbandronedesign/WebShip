"""Read-only survey for the Quest VR setup: top materials, their sibling instances, a trial NavMesh volume (not saved).

UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tools/editor/quest_vr_survey.py" -unattended -nullrhi
"""

import json

import unreal

from webship import vr

MAP = "/Game/ArchVizInteriorVol3/Maps/Interior"

world = vr.load_map(MAP)
ranked = vr.survey_materials(world, top=15)
for s in ranked:
    s["siblings"] = vr.sibling_instances(s["material"])
    unreal.log("WEBSHIP_SURVEY " + json.dumps(s))

starts = unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart)
for p in starts:
    unreal.log(f"WEBSHIP_SURVEY start {p.get_name()} tag={p.get_editor_property('player_start_tag')} at {p.get_actor_location()}")

vr.ensure_navmesh_bounds(world)   # trial only: the map is not saved
unreal.log("WEBSHIP_SURVEY done")
