"""Lights for three.js: <Project>/WebShip/three/lights.json (what the lightmaps do not hold: Stationary/Movable direct).
Open editor: py "E:/UE5Projects/WebShip/Tools/editor/ws_lights.py". Headless: -run=pythonscript ... -nullrhi
(map = env WEBSHIP_MAP, else intake.json "map", else GameDefaultMap; output folder = env WEBSHIP_THREE_OUT, else
<Project>/WebShip/three: tm-step.ps1 bakelayers writes a lighting scenario's lights.json + sky.hdr next to its export).
Read-only.
"""
import importlib
import os

import unreal

import webship.lights_export as lights_export

importlib.reload(lights_export)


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
    r = lights_export.export(world, os.environ.get("WEBSHIP_THREE_OUT") or None)
    unreal.log(f"WEBSHIP_LIGHTS PASS {r['count']} lights {r['by_type']}: {r['path']}")
except Exception as e:
    unreal.log_error(f"WEBSHIP_LIGHTS FAIL {e!r}")
