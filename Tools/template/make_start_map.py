"""Runs inside the template project (UnrealEditor-Cmd -run=pythonscript, by build_template.py): builds /Game/Maps/Start,
the map a WebXR (WebShip) project opens on. A 50 m floor so the sky has something to light, a PlayerStart, and the
"day" lighting preset through the same call the panel uses (lighting_presets.apply_preset), so the starter map is lit
exactly like a WebShip project. Prints WEBSHIP_TEMPLATE_MAP PASS|FAIL."""

import unreal

MAP = "/Game/Maps/Start"


def main() -> bool:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if unreal.EditorAssetLibrary.does_asset_exist(MAP):
        unreal.EditorAssetLibrary.delete_asset(MAP)
    if not les.new_level(MAP):
        unreal.log_error(f"WEBSHIP_TEMPLATE_MAP FAIL: new_level({MAP})")
        return False
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    floor = eas.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0))
    floor.set_actor_label("WS_StarterFloor")
    floor.static_mesh_component.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/Plane.Plane"))
    floor.set_actor_scale3d(unreal.Vector(50, 50, 1))                 # the plane is 1 m: 50 m x 50 m
    floor.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)

    start = eas.spawn_actor_from_class(unreal.PlayerStart, unreal.Vector(0, -800, 100))
    start.set_actor_label("WS_PlayerStart")

    from webship import lighting_presets
    r = lighting_presets.apply_preset("day", world)
    unreal.log_warning(f"WebShip template: day preset applied ({len(r.get('report', []) or [])} report lines)")

    if not unreal.EditorLoadingAndSavingUtils.save_current_level():
        unreal.log_error("WEBSHIP_TEMPLATE_MAP FAIL: save")
        return False
    names = sorted(a.get_actor_label() for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))
    unreal.log_warning(f"WebShip template: actors {names}")
    ok = "WS_StarterFloor" in names and "WS_PlayerStart" in names and any("Sun" in n or "Directional" in n for n in names)
    unreal.log_warning(("WEBSHIP_TEMPLATE_MAP PASS" if ok else "WEBSHIP_TEMPLATE_MAP FAIL: missing actors"))
    return ok


try:
    main()
except Exception as e:  # noqa: BLE001 - the build script reads the PASS/FAIL line
    import traceback
    unreal.log_error("WEBSHIP_TEMPLATE_MAP FAIL: " + repr(e) + "\n" + traceback.format_exc())
