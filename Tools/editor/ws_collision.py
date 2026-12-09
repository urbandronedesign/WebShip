"""Collision mesh for a three.js / Gaussian-splat build: <Project>/WebShip/three/collision.glb + collision.json and
reports/collision.md. Read-only for the map and its assets.

In the open editor (current map): Output Log > Cmd > py "E:/UE5Projects/WebShip/Tools/editor/ws_collision.py"
Headless: UnrealEditor-Cmd <uproject> -run=pythonscript -script="<this file>" -unattended -nullrhi -stdout
  map = env WEBSHIP_MAP, else intake.json "map", else the project's GameDefaultMap.
Needs the GeometryScripting plugin in the project.
"""
import importlib
import os

import unreal

import webship.collision_export as collision_export

importlib.reload(collision_export)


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
    env_tol = os.environ.get("WEBSHIP_COLLISION_TOLERANCE_CM")
    tol = float(env_tol) if env_tol else None          # None: intake.json "web" collision_tolerance_cm, else 1 cm
    r = collision_export.export(world, tolerance_cm=tol, name=os.environ.get("WEBSHIP_COLLISION_NAME", "collision"))
    s = r.get("start") or {}
    msg = (f"{r['solid_triangles']:,} solid / {r['walkable_triangles']:,} walkable triangles, {r['bytes'] / 1e6:.1f} MB, "
           f"{r['seconds']} s. Start {s.get('label', 'none')}: floor under it = {s.get('walkable_under_start', '-')}. "
           f"{r['glb']}")
    unreal.log("WEBSHIP_COLLISION PASS " + msg)
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: collision mesh", msg, unreal.AppMsgType.OK)
except Exception as e:
    unreal.log_error(f"WEBSHIP_COLLISION FAIL {e!r}")
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: collision mesh", f"Failed: {e}", unreal.AppMsgType.OK)
