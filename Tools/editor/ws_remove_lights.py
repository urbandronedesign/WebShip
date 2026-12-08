"""In the OPEN editor: delete every light of the open map (directional, sky, point, spot, rect) and the Lightmass
Portals. One undo step (Ctrl+Z); nothing saved. The HDRI sky dome (WS_HDRISky) and the post-process stay.

    py "E:/UE5Projects/WebShip/Tools/editor/ws_remove_lights.py"
"""
import unreal

world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
removed = []
with unreal.ScopedEditorTransaction("WebShip: remove all lights"):
    for cls in (unreal.Light, unreal.SkyLight, unreal.LightmassPortal):
        for a in list(unreal.GameplayStatics.get_all_actors_of_class(world, cls)):
            removed.append(f"{a.get_class().get_name()} {a.get_actor_label()}")
            eas.destroy_actor(a)
unreal.log(f"WEBSHIP_REMOVE_LIGHTS: {len(removed)} removed: {removed}")
