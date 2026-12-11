"""Visual scene for three.js: <Project>/WebShip/three/scene.glb (UE glTF exporter + Lightmass lightmaps).

In the open editor (current map): Output Log > Cmd > py "E:/UE5Projects/WebShip/Tools/editor/ws_gltf.py"
Headless (needs rendering, no -nullrhi):
  UnrealEditor-Cmd <uproject> -run=pythonscript -script="<this file>" -unattended -AllowCommandletRendering -stdout
  map = env WEBSHIP_MAP, else intake.json "map", else the project's GameDefaultMap.
  output folder = env WEBSHIP_THREE_OUT, else <Project>/WebShip/three (the test bake sets both: tm-step.ps1 testbake).
  --lightmaps-only (or env WEBSHIP_GLTF_LIGHTMAPS_ONLY=1): material baking DISABLED, lightmaps + TEXCOORD_1 + the EPIC
  extension kept. For the bake loops that only score lightmaps (testbake); never for a scene shown in the viewer.
  Otherwise materials are baked once each on a quad (webship/gltf_bake.py; env WEBSHIP_GLTF_BAKE=mesh = per mesh, slow).
The map must be baked (Build > Lighting) for lightmaps to be exported.
"""
import importlib
import os
import sys

import unreal

import webship.gltf_bake as gltf_bake
import webship.gltf_scene as gltf_scene

importlib.reload(gltf_bake)
importlib.reload(gltf_scene)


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


if "--lightmaps-only" in sys.argv[1:]:           # the in-editor `py ws_gltf.py --lightmaps-only` form; gltf_scene reads the env
    os.environ["WEBSHIP_GLTF_LIGHTMAPS_ONLY"] = "1"

try:
    if unreal.SystemLibrary.is_unattended():
        from webship import vr
        world = vr.load_map(_map_to_load())
    else:
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    r = gltf_scene.export(world)
    msg = (f"{r['bytes'] / 1e6:.1f} MB, {r['mesh_nodes']} mesh nodes, {r['lightmapped_nodes']} with lightmaps "
           f"({r['lightmaps']}), {r['materials']} materials, {r['images']} images; exporter {r['errors']} errors / "
           f"{r['warnings']} warnings; {r['seconds']} s. {r['glb']}")
    d = r.get("directional_lightmaps") or {}
    msg += (f" Directional lightmaps: {d['with_coef1']} of {d['entries']} entries carry coefficient 1."
            if d.get("available") else f" Directional lightmaps: {d.get('error') or 'WebShipEditor module not loaded'}.")
    if r.get("lightmaps_only"):
        msg = "LIGHTMAPS-ONLY EXPORT (no materials: not a viewer scene). " + msg
    unreal.log("WEBSHIP_GLTF PASS " + msg)
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: scene export", msg, unreal.AppMsgType.OK)
except Exception as e:
    unreal.log_error(f"WEBSHIP_GLTF FAIL {e!r}")
    if not unreal.SystemLibrary.is_unattended():
        unreal.EditorDialog.show_message("WebShip: scene export", f"Failed: {e}", unreal.AppMsgType.OK)
