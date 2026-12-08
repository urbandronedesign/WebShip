"""Quest horizon panorama (exteriors, zones.py): the far zone isn't created on Quest (detail mode High), so its look
comes from a cubemap captured from the play zone, on a big sphere that only Quest's renderer draws.

  capture: SceneCaptureCube at the play-zone centre (eye height), showing only the far-zone actors, the sky sphere
           and the oversized ground/road meshes (so the ground continues into the panorama) -> render target asset
           /Game/WebShip/RT_WS_Horizon -> static cubemap /Game/WebShip/T_WS_Horizon
  material M_WS_Horizon: unlit, two-sided, masked; emissive = the cubemap seen from the camera; opacity mask =
           ShadingPathSwitch (Mobile 1, others 0): Quest (mobile forward) draws it, the web desktop tier doesn't
           (the web keeps the real far meshes)
  sphere   WS_HorizonQuest: engine sphere scaled to sphere_radius_m (beyond the mid zone), no collision/shadow

Editor only (a capture renders on an engine tick: run it in the open editor, not headless):
    py "E:/UE5Projects/WebShip/Tools/editor/tm_horizon.py"
"""

from __future__ import annotations

import unreal

from webship import intake as _intake
from webship import zones as _zones

FOLDER = "/Game/WebShip"
RT_NAME, TEX_NAME, MAT_NAME = "RT_WS_Horizon", "T_WS_Horizon", "M_WS_Horizon"
SPHERE_MESH = "/Engine/BasicShapes/Sphere"      # radius 50 cm
LABEL = "WS_HorizonQuest"
MEL = unreal.MaterialEditingLibrary
_state: dict = {}


def _render_target(size: int) -> unreal.TextureRenderTargetCube:
    path = f"{FOLDER}/{RT_NAME}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        rt = unreal.load_asset(path)
    else:
        rt = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            RT_NAME, FOLDER, unreal.TextureRenderTargetCube, unreal.TextureRenderTargetCubeFactoryNew())
    rt.set_editor_property("size_x", size)
    # 8-bit, not HDR: a 2048 HDR cube was a 75 MB source (tens of MB in the APK, and the web cooks it too since the
    # sphere is in the map); a distant horizon reads fine at 1024 LDR
    rt.set_editor_property("hdr", False)
    return rt


def _show_only(world, zones) -> list:
    """Far-zone actors, the sky sphere and meshes bigger than the mid zone (ground, roads)."""
    out = []
    mid_cm = zones["mid_radius_m"] * 100.0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        label = actor.get_actor_label()
        if label == LABEL or not actor.get_components_by_class(unreal.PrimitiveComponent):
            continue
        origin, extent = actor.get_actor_bounds(False)
        if "SkySphere" in label or "Sky_Sphere" in actor.get_class().get_name() \
                or _zones.zone_of(origin, extent, zones) == "far" or max(extent.x, extent.y) > mid_cm:
            out.append(actor)
    return out


def _material(cube) -> unreal.Material:
    path = f"{FOLDER}/Materials/{MAT_NAME}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        unreal.EditorAssetLibrary.delete_asset(path)
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(MAT_NAME, f"{FOLDER}/Materials", unreal.Material,
                                                                  unreal.MaterialFactoryNew())
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    mat.set_editor_property("two_sided", True)
    cam = MEL.create_material_expression(mat, unreal.MaterialExpressionCameraVectorWS, -800, 0)
    neg = MEL.create_material_expression(mat, unreal.MaterialExpressionMultiply, -650, 0)
    minus1 = MEL.create_material_expression(mat, unreal.MaterialExpressionConstant, -800, 120)
    minus1.set_editor_property("r", -1.0)
    MEL.connect_material_expressions(cam, "", neg, "A")
    MEL.connect_material_expressions(minus1, "", neg, "B")
    tex = MEL.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameterCube, -450, 0)
    tex.set_editor_property("parameter_name", "Horizon")
    tex.set_editor_property("texture", cube)
    MEL.connect_material_expressions(neg, "", tex, "UVs")
    MEL.connect_material_property(tex, "RGB", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    switch = MEL.create_material_expression(mat, unreal.MaterialExpressionShadingPathSwitch, -450, 250)
    zero = MEL.create_material_expression(mat, unreal.MaterialExpressionConstant, -650, 250)
    one = MEL.create_material_expression(mat, unreal.MaterialExpressionConstant, -650, 350)
    one.set_editor_property("r", 1.0)
    if not MEL.connect_material_expressions(zero, "", switch, "Default") or \
            not MEL.connect_material_expressions(one, "", switch, "Mobile"):
        raise RuntimeError("ShadingPathSwitch inputs not found (expected 'Default' and 'Mobile')")
    MEL.connect_material_property(switch, "", unreal.MaterialProperty.MP_OPACITY_MASK)
    MEL.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    return mat


def _finish(_delta):
    _state["ticks"] = _state.get("ticks", 0) + 1
    if _state["ticks"] < 30:            # let the capture render (and its shaders compile)
        return
    unreal.unregister_slate_post_tick_callback(_state.pop("handle"))
    try:
        world, rt, cap, center, radius = _state["world"], _state["rt"], _state["cap"], _state["center"], _state["radius"]
        eas0 = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        for old in [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor)
                    if a.get_actor_label() == LABEL]:
            eas0.destroy_actor(old)          # release the old texture/material before replacing them
        for old in (f"{FOLDER}/Materials/{MAT_NAME}", f"{FOLDER}/{TEX_NAME}"):
            if unreal.EditorAssetLibrary.does_asset_exist(old):
                unreal.EditorAssetLibrary.delete_asset(old)   # else a re-run makes T_WS_Horizon_1
        cube = unreal.RenderingLibrary.render_target_create_static_texture_cube_editor_only(
            rt, TEX_NAME, unreal.TextureCompressionSettings.TC_DEFAULT)
        if cube is None:
            raise RuntimeError("could not create the static cubemap")
        unreal.EditorAssetLibrary.save_loaded_asset(cube, False)
        mat = _material(cube)
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        eas.destroy_actor(cap)
        for old in [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor)
                    if a.get_actor_label() == LABEL]:
            eas.destroy_actor(old)
        sphere = eas.spawn_actor_from_class(unreal.StaticMeshActor, center)
        sphere.set_actor_label(LABEL)
        smc = sphere.static_mesh_component
        smc.set_static_mesh(unreal.load_asset(SPHERE_MESH))
        smc.set_material(0, mat)
        # NoCollision profile, not just set_collision_enabled (which didn't persist on this actor): a 600 m sphere
        # with its simple (solid) collision on encloses the player
        smc.set_collision_profile_name("NoCollision")
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        smc.set_editor_property("cast_shadow", False)
        sphere.set_actor_scale3d(unreal.Vector(1, 1, 1) * (radius * 100.0 / 50.0))
        unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])
        data = _intake.load_intake()
        data.setdefault("steps", {})["horizon"] = {"texture": cube.get_path_name(), "radius_m": radius}
        _intake.save_intake(data)
        unreal.log(f"WebShip horizon: {cube.get_path_name()} on {LABEL} (radius {radius} m, Quest only)")
        unreal.EditorDialog.show_message("WebShip: Quest horizon", f"Captured {cube.get_name()} and placed {LABEL} "
                                         f"(radius {radius} m). It's drawn on Quest only.", unreal.AppMsgType.OK)
    except Exception as e:  # noqa: BLE001 - shown to the user
        unreal.log_error(f"WebShip horizon: {e!r}")
        unreal.EditorDialog.show_message("WebShip: Quest horizon", f"Failed: {e}", unreal.AppMsgType.OK)


def capture(size: int = 1024, radius_m: float | None = None) -> None:
    """Start the capture in the open editor; the rest runs a few frames later (_finish)."""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    zones = _zones.get(world)
    center = _zones.center(world, zones)
    radius = radius_m or zones["mid_radius_m"] * 1.5
    rt = _render_target(size)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for old in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SceneCaptureCube):
        eas.destroy_actor(old)     # leftovers of an interrupted run
    cap = eas.spawn_actor_from_class(unreal.SceneCaptureCube, center)
    comp = cap.get_component_by_class(unreal.SceneCaptureComponentCube)
    comp.set_editor_property("texture_target", rt)
    comp.set_editor_property("primitive_render_mode", unreal.SceneCapturePrimitiveRenderMode.PRM_USE_SHOW_ONLY_LIST)
    shown = _show_only(world, zones)
    # the ShowOnlyActors property "cannot be edited on templates" from Python in the editor: use the function
    for actor in shown:
        comp.show_only_actor_components(actor, False)
    comp.set_editor_property("capture_every_frame", False)
    comp.capture_scene()
    unreal.log(f"WebShip horizon: capturing {len(shown)} actors from {center} ...")
    _state.update(world=world, rt=rt, cap=cap, center=center, radius=radius, ticks=0)
    _state["handle"] = unreal.register_slate_post_tick_callback(_finish)
