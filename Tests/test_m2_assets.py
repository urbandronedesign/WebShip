"""M2 headless check: the Quest game mode Blueprint and variant set are saved with their references.

UnrealEditor-Cmd <uproject> -run=pythonscript -script="E:/UE5Projects/WebShip/Tests/test_m2_assets.py" -unattended -nullrhi
"""

import unreal

failures = []


def report(name, ok, detail=""):
    unreal.log(f"WEBSHIP_TEST {'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        failures.append(name)


try:
    bp = unreal.load_asset("/Game/WebShip/BP_WebShipXRGameMode")
    cdo = unreal.get_default_object(bp.generated_class())
    pawn = cdo.get_editor_property("default_pawn_class")
    report("pawn class", pawn is not None and "BP_XRPawn" in pawn.get_name(), str(pawn and pawn.get_name()))
    grab = cdo.get_editor_property("grabbable_meshes")
    report("grabbable patterns", len(grab) > 0, f"{len(grab)} patterns")
    vs = cdo.get_editor_property("variant_set")
    report("variant set", vs is not None, str(vs and vs.get_path_name()))
    vis = cdo.get_editor_property("visuals")
    for prop in ("cylinder", "cube", "shape_material", "text_material", "text_font"):
        report(f"visuals.{prop}", vis.get_editor_property(prop) is not None)
    if vs:
        for g in vs.get_editor_property("groups"):
            targets = [t for t in g.get_editor_property("target_materials") if t]
            opts = g.get_editor_property("options")
            report(f"group {g.get_editor_property('name')}", len(targets) > 0 and len(opts) > 1,
                   f"{len(targets)} targets, {len(opts)} options")
except Exception as e:
    report("exception", False, repr(e))

unreal.log(f"WEBSHIP_TEST {'PASS' if not failures else 'FAIL ' + ', '.join(failures)}")
