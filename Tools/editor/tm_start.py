"""Twinmotion intake step 7a: start point below a Twinmotion camera + default map. In the open editor
(Output Log > Cmd > py "E:/UE5Projects/WebShip/Tools/editor/tm_start.py") or headless. Pick another camera by
setting "start_camera" in <Project>/WebShip/intake.json and running it again.
"""
import importlib

import unreal

import webship.start as start

importlib.reload(start)
try:
    world = None
    if unreal.SystemLibrary.is_unattended():   # headless: the editor world is the empty startup map
        from webship import intake, vr
        world = vr.load_map(intake.load_intake()["map"])
    r = start.place_start(world)
    msg = (f"Start point placed below camera {r['camera']} (that camera was {r['eye_height_m']} m above the floor).\n"
           f"Default map: {r['map']}.\nOther cameras: {', '.join(r['cameras'])}")
    unreal.log("WEBSHIP_START PASS " + msg.replace("\n", " "))
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: start point", msg, unreal.AppMsgType.OK)
except Exception as e:
    unreal.log_error(f"WEBSHIP_START FAIL {e!r}")
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: start point", f"Failed: {e}", unreal.AppMsgType.OK)
