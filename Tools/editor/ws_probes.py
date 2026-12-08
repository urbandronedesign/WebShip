"""Reflection probes for three.js: <Project>/WebShip/three/probes.json from the map's reflection captures.
Open editor: py "E:/UE5Projects/WebShip/Tools/editor/ws_probes.py". Headless: -run=pythonscript ... -nullrhi
(map = env WEBSHIP_MAP, else intake.json "map", else GameDefaultMap). Read-only.
"""
import importlib
import os

import unreal

import webship.probes_export as probes_export

importlib.reload(probes_export)


def _map_to_load():
    m = os.environ.get("WEBSHIP_MAP")
    if m:
        return m
    from webship import intake
    m = intake.load_intake().get("map")
    if m:
        return m
    settings = unreal.get_default_object(unreal.GameMapsSettings)
    return str(settings.get_editor_property("game_default_map").export_text()).split(".")[0]


try:
    if unreal.SystemLibrary.is_unattended():
        from webship import vr
        world = vr.load_map(_map_to_load())
    else:
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    r = probes_export.export(world)
    unreal.log(f"WEBSHIP_PROBES PASS {r['probes']} probes ({r['box']} box, {r['sphere']} sphere), "
               f"{r['planar']} planar reflections: {r['path']}")
except Exception as e:
    unreal.log_error(f"WEBSHIP_PROBES FAIL {e!r}")
