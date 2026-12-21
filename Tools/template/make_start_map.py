"""Runs inside the template project (UnrealEditor-Cmd -run=pythonscript, by build_template.py): builds /Game/Maps/Start,
the map a WebXR (WebShip) project opens on, and the scene Tools/install/Test-WebShipMachine.ps1 bakes and exports on
every machine (the self-test: a project from the installed template, nothing else).

The scene is deliberately small and made of engine shapes only (/Engine/BasicShapes, BasicShapeMaterial: nothing to
ship, nothing private), but it exercises what a real scene does:
- WS_StarterFloor, a 50 m ground (the plane is 1 m) the sky and the backdrop meet;
- a PAVILION (WS_Starter_*): a 0.2 m slab, four columns, a back wall and a side wall, a roof: a building backdrop.plan
  recognises (taller than backdrop.STOREY_CM, wider than MIN_SIDE_CM), shade and an inside corner for the bake, and a
  play zone for the Lightmass Importance Volume;
- three props on and beside the slab (a sphere, a cylinder, a cone): curved lightmapped surfaces and contact shadows;
- WS_PlayerStart, 8 m in front, looking at the pavilion;
- the "day" lighting preset through the same call the panel uses (lighting_presets.apply_preset), with intake.json
  "lighting" "backdrop_mode" "on": the sky is the GROUND-PROJECTED HDRI backdrop (webship/backdrop.py, M_WS_HDRIBackdrop),
  so the bake, the three.js export ("sky" "backdrop" in lights.json) and the viewer's GroundedSkybox are all tested.
Prints WEBSHIP_TEMPLATE_MAP PASS|FAIL."""

import unreal

MAP = "/Game/Maps/Start"
CUBE = "/Engine/BasicShapes/Cube.Cube"              # every BasicShape is 1 m, pivot at its centre
SHAPES = {"sphere": "/Engine/BasicShapes/Sphere.Sphere", "cylinder": "/Engine/BasicShapes/Cylinder.Cylinder",
          "cone": "/Engine/BasicShapes/Cone.Cone", "plane": "/Engine/BasicShapes/Plane.Plane"}

# the pavilion, in cm: (label, mesh, centre (x, y, z), size (x, y, z) in m)
SLAB_TOP = 20.0
HEIGHT = 300.0
PAVILION = [
    ("WS_Starter_Slab", CUBE, (0, 0, SLAB_TOP / 2), (6.0, 4.0, 0.2)),
    ("WS_Starter_Column_1", CUBE, (-280, -180, SLAB_TOP + 140), (0.3, 0.3, 2.8)),
    ("WS_Starter_Column_2", CUBE, (280, -180, SLAB_TOP + 140), (0.3, 0.3, 2.8)),
    ("WS_Starter_Column_3", CUBE, (-280, 180, SLAB_TOP + 140), (0.3, 0.3, 2.8)),
    ("WS_Starter_Column_4", CUBE, (280, 180, SLAB_TOP + 140), (0.3, 0.3, 2.8)),
    ("WS_Starter_BackWall", CUBE, (0, 185, SLAB_TOP + 140), (5.3, 0.2, 2.8)),
    ("WS_Starter_SideWall", CUBE, (285, 0, SLAB_TOP + 140), (0.2, 3.3, 2.8)),
    ("WS_Starter_Roof", CUBE, (0, 0, HEIGHT + 10), (6.6, 4.6, 0.2)),
    ("WS_Starter_Sphere", SHAPES["sphere"], (-120, 40, SLAB_TOP + 50), (1.0, 1.0, 1.0)),
    ("WS_Starter_Cylinder", SHAPES["cylinder"], (110, 60, SLAB_TOP + 60), (0.6, 0.6, 1.2)),
    ("WS_Starter_Cone", SHAPES["cone"], (-520, -260, 50), (1.0, 1.0, 1.0)),
]


def _mesh_actor(eas, label: str, mesh: str, loc, size_m) -> unreal.StaticMeshActor:
    a = eas.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(*loc))
    a.set_actor_label(label)
    a.static_mesh_component.set_static_mesh(unreal.load_asset(mesh))
    a.set_actor_scale3d(unreal.Vector(*size_m))
    a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
    return a


def main() -> bool:
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if unreal.EditorAssetLibrary.does_asset_exist(MAP):
        unreal.EditorAssetLibrary.delete_asset(MAP)
    if not les.new_level(MAP):
        unreal.log_error(f"WEBSHIP_TEMPLATE_MAP FAIL: new_level({MAP})")
        return False
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    _mesh_actor(eas, "WS_StarterFloor", SHAPES["plane"], (0, 0, 0), (50, 50, 1))      # 50 m x 50 m
    for label, mesh, loc, size in PAVILION:
        _mesh_actor(eas, label, mesh, loc, size)

    start = eas.spawn_actor_from_class(unreal.PlayerStart, unreal.Vector(0, -800, 100), unreal.Rotator(0, 0, 90))
    start.set_actor_label("WS_PlayerStart")                                             # yaw 90: looks along +Y

    # the sky as a ground-projected backdrop: apply_preset keeps the intake "lighting" keys it does not set
    from webship import intake as _intake
    from webship import lighting_presets
    data = _intake.load_intake()
    data.setdefault("lighting", {})["backdrop_mode"] = "on"
    # BAKED, though an open pavilion classifies as an exterior: exteriors default to exterior_mode "dynamic" (a
    # Movable sun and sky, nothing to bake), and the machine self-test then baked nothing, exported no lightmap and
    # failed its denoise and audit steps (AN-5090-1, 2026-12-21). The self-test exists to test the bake.
    data["lighting"]["exterior_mode"] = "baked"
    _intake.save_intake(data)
    r = lighting_presets.apply_preset("day", world)
    report = r.get("report", []) or []
    unreal.log_warning(f"WebShip template: day preset applied ({len(report)} report lines)")
    for line in report:
        if "backdrop" in str(line):
            unreal.log_warning(f"WebShip template: {line}")

    if not unreal.EditorLoadingAndSavingUtils.save_current_level():
        unreal.log_error("WEBSHIP_TEMPLATE_MAP FAIL: save")
        return False
    actors = unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor)
    names = sorted(a.get_actor_label() for a in actors)
    unreal.log_warning(f"WebShip template: actors {names}")
    missing = [n for n in ["WS_StarterFloor", "WS_PlayerStart"] + [p[0] for p in PAVILION] if n not in names]
    if not any("Sun" in n or "Directional" in n for n in names):
        missing.append("a sun")
    # a sun the bake ignores (Movable) leaves the self-test nothing to bake: see exterior_mode above
    for a in actors:
        if isinstance(a, unreal.DirectionalLight):
            mob = a.root_component.get_editor_property("mobility")
            if mob == unreal.ComponentMobility.MOVABLE:
                missing.append(f"a baked sun ({a.get_actor_label()} is Movable)")
    dome = [a for a in actors if a.get_actor_label() == "WS_HDRISky"]
    mats = [str(m.get_path_name()) for a in dome for c in a.get_components_by_class(unreal.StaticMeshComponent)
            for m in c.get_materials() if m]
    if not any("HDRIBackdrop" in m for m in mats):
        missing.append(f"the ground-projected backdrop (WS_HDRISky materials: {mats or 'no dome'})")
    if missing:
        unreal.log_warning("WEBSHIP_TEMPLATE_MAP FAIL: missing " + "; ".join(missing))
        return False
    unreal.log_warning("WEBSHIP_TEMPLATE_MAP PASS")
    return True


try:
    main()
except Exception as e:  # noqa: BLE001 - the build script reads the PASS/FAIL line
    import traceback
    unreal.log_error("WEBSHIP_TEMPLATE_MAP FAIL: " + repr(e) + "\n" + traceback.format_exc())
