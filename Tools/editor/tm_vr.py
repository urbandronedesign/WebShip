"""Twinmotion intake step 7b: VR game mode + variant set (/Game/WebShip/VR) + NavMesh bounds over the play zone.
In the open editor (Output Log > Cmd > py "E:/UE5Projects/WebShip/Tools/editor/tm_vr.py") or headless.
Uses <Project>/WebShip/variants.json if present (variant menu, grabbable meshes), else none.
"""
import importlib
import json
import os

import unreal

import webship.vr as vr

importlib.reload(vr)
try:
    path = vr.variants_path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    spec = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"groups": [], "grabbable": []}
    if unreal.SystemLibrary.is_unattended():   # headless: the editor world is the empty startup map
        from webship import intake
        world = vr.load_map(intake.load_intake()["map"])
    else:
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    r = vr.setup_from_spec(spec, world)
    msg = (f"VR game mode + variant set in {vr.vr_dir()}; NavMesh bounds added: {r['navmesh_bounds_added']}; "
           f"{r['variant_groups']} variant groups, {r['grabbable_patterns']} grabbable patterns.")
    unreal.log("WEBSHIP_VR PASS " + msg)
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: VR setup", msg, unreal.AppMsgType.OK)
except Exception as e:
    unreal.log_error(f"WEBSHIP_VR FAIL {e!r}")
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: VR setup", f"Failed: {e}", unreal.AppMsgType.OK)
