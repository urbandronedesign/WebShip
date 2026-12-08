"""VR (Quest) scene setup. Editor only: needs the WebShipXR plugin compiled into the project (apply_quest_profile).

Creates /Game/WebShip/BP_WebShipXRGameMode (pawn, variant set, visuals: hard references so the Android cook picks
them up) and /Game/WebShip/DA_WebShipVariants, and adds a NavMeshBoundsVolume to the map (the NavMesh itself is built
at load on the device: RuntimeGeneration=Dynamic in Config/Android).

Headless: UnrealEditor-Cmd <uproject> -run=pythonscript -script="<WebShip>/Tools/editor/quest_vr_setup.py"
"""

from __future__ import annotations

import unreal

WEBSHIP_DIR = "/Game/WebShip/VR"        # VR-only assets: never cooked for the web (Templates/Web/NeverCook.txt)
LEGACY_DIR = "/Game/WebShip"            # where projects set up before 2026-11-12 (Vol3) keep them
GAME_MODE_NAME = "BP_WebShipXRGameMode"
VARIANTS_NAME = "DA_WebShipVariants"
XR_PAWN = "/Game/XRFramework/Blueprints/BP_XRPawn.BP_XRPawn_C"

ENGINE_ASSETS = {
    "cylinder": "/Engine/BasicShapes/Cylinder.Cylinder",
    "cube": "/Engine/BasicShapes/Cube.Cube",
    "shape_material": "/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial",
    "text_material": "/Engine/EngineMaterials/DefaultTextMaterialOpaque.DefaultTextMaterialOpaque",
    "text_font": "/Engine/EngineFonts/RobotoDistanceField.RobotoDistanceField",
}


def _log(msg: str) -> None:
    unreal.log(f"WebShip vr: {msg}")


def load_map(map_path: str) -> unreal.World:
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    if not world:
        raise RuntimeError(f"can't load {map_path}")
    return world


def _mesh_components(world: unreal.World):
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            if comp.static_mesh:
                yield actor, comp


def survey_materials(world: unreal.World, top: int = 20, max_extent_cm: float = 5000.0) -> list[dict]:
    """Materials ranked by approximate surface (bounding-box area split over the mesh's slots).

    Skips huge meshes (sky spheres, backdrops: half-size > max_extent_cm) and materials that aren't saved assets
    (dynamic instances made at load), since neither can be a variant target."""
    stats: dict[str, dict] = {}
    for _actor, comp in _mesh_components(world):
        ext = comp.static_mesh.get_bounds().box_extent * comp.get_world_scale()
        if max(abs(ext.x), abs(ext.y), abs(ext.z)) > max_extent_cm:
            continue
        x, y, z = abs(ext.x) * 2, abs(ext.y) * 2, abs(ext.z) * 2
        area_m2 = 2 * (x * y + y * z + x * z) / 10000.0
        mats = comp.get_materials()
        for mat in mats:
            if not mat or ":" in mat.get_path_name():
                continue
            s = stats.setdefault(mat.get_path_name(), {"material": mat.get_path_name(), "slots": 0, "area_m2": 0.0})
            s["slots"] += 1
            s["area_m2"] += area_m2 / max(1, len(mats))
    ranked = sorted(stats.values(), key=lambda s: s["area_m2"], reverse=True)[:top]
    for s in ranked:
        s["area_m2"] = round(s["area_m2"], 1)
    return ranked


def sibling_instances(material_path: str, limit: int = 3) -> list[str]:
    """Other material instances with the same parent (same shader family), same folder first."""
    mat = unreal.load_asset(material_path)
    parent = mat.get_editor_property("parent") if isinstance(mat, unreal.MaterialInstance) else None
    if not parent:
        return []
    folder = material_path.rsplit("/", 1)[0]
    registry = unreal.AssetRegistryHelpers.get_asset_registry()
    found = []
    for path in (folder, "/Game"):
        for data in registry.get_assets_by_path(path, recursive=(path == "/Game")):
            if str(data.asset_class_path.asset_name) != "MaterialInstanceConstant":
                continue
            cand = f"{data.package_name}.{data.asset_name}"
            if cand == material_path or cand in found:
                continue
            mi = unreal.load_asset(cand)
            if mi and mi.get_editor_property("parent") == parent:
                found.append(cand)
            if len(found) >= limit:
                return found
    return found


def vr_dir() -> str:
    """/Game/WebShip/VR, or /Game/WebShip for projects whose VR assets were made there (Vol3)."""
    return LEGACY_DIR if unreal.EditorAssetLibrary.does_asset_exist(f"{LEGACY_DIR}/{GAME_MODE_NAME}") else WEBSHIP_DIR


def ensure_variant_set(groups: list[dict], path: str | None = None) -> unreal.WebShipVariantSet:
    """groups: [{"name": str, "targets": [material paths], "options": [{"name": str, "material": path | None}]}]."""
    path = path or f"{vr_dir()}/{VARIANTS_NAME}"
    asset = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
    if asset is None:
        factory = unreal.DataAssetFactory()
        factory.set_editor_property("data_asset_class", unreal.WebShipVariantSet)
        name = path.rsplit("/", 1)[1]
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, path.rsplit("/", 1)[0],
                                                                         unreal.WebShipVariantSet, factory)
    out = []
    for g in groups:
        group = unreal.WebShipVariantGroup()
        group.set_editor_property("name", g["name"])
        group.set_editor_property("target_materials", [unreal.load_asset(t) for t in g["targets"]])
        options = []
        for o in g["options"]:
            opt = unreal.WebShipVariantOption()
            opt.set_editor_property("name", o["name"])
            opt.set_editor_property("material", unreal.load_asset(o["material"]) if o.get("material") else None)
            options.append(opt)
        group.set_editor_property("options", options)
        out.append(group)
    asset.set_editor_property("groups", out)
    unreal.EditorAssetLibrary.save_loaded_asset(asset, False)
    _log(f"variant set {path}: {len(out)} groups")
    return asset


def ensure_game_mode(variant_set: unreal.WebShipVariantSet | None, grabbable_meshes: list[str] | None = None,
                     path: str | None = None) -> unreal.Blueprint:
    """grabbable_meshes: static mesh asset name wildcards (e.g. "SM_Vase_*") whose components can be picked up."""
    path = path or f"{vr_dir()}/{GAME_MODE_NAME}"
    bp = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
    if bp is None:
        factory = unreal.BlueprintFactory()
        factory.set_editor_property("parent_class", unreal.WebShipXRGameMode)
        bp = unreal.AssetToolsHelpers.get_asset_tools().create_asset(path.rsplit("/", 1)[1], path.rsplit("/", 1)[0],
                                                                      unreal.Blueprint, factory)
    cdo = unreal.get_default_object(bp.generated_class())
    pawn = unreal.load_class(None, XR_PAWN)
    if not pawn:
        raise RuntimeError(f"{XR_PAWN} not found (apply_quest_profile copies the VR template content)")
    cdo.set_editor_property("default_pawn_class", pawn)
    cdo.set_editor_property("variant_set", variant_set)
    cdo.set_editor_property("grabbable_meshes", list(grabbable_meshes or []))
    visuals = unreal.WebShipXRVisuals()
    for prop, asset_path in ENGINE_ASSETS.items():
        visuals.set_editor_property(prop, unreal.load_asset(asset_path))
    cdo.set_editor_property("visuals", visuals)
    unreal.EditorAssetLibrary.save_loaded_asset(bp, False)
    _log(f"game mode {path} (pawn {XR_PAWN})")
    return bp


def ensure_navmesh_bounds(world: unreal.World, margin_cm: float = 100.0, max_extent_cm: float = 5000.0) -> bool:
    """Add a NavMeshBoundsVolume around the level's meshes (ignoring sky spheres and other huge meshes).

    Returns True if the map changed. The caller saves the map.
    """
    if unreal.GameplayStatics.get_all_actors_of_class(world, unreal.NavMeshBoundsVolume):
        _log("NavMeshBoundsVolume already present")
        return False
    lo = unreal.Vector(1e9, 1e9, 1e9)
    hi = unreal.Vector(-1e9, -1e9, -1e9)
    zones = None
    try:
        from webship import intake as _intake
        zones = _intake.load_intake().get("zones")
    except Exception:  # noqa: BLE001 - no intake: whole-scene bounds
        zones = None
    if zones:
        # Twinmotion intake: walking/teleport happens in the play zone; Quest builds the NavMesh at load
        # (RuntimeGeneration=Dynamic), so keep it to that box (Desert: 77 x 82 m instead of ~240 x 280 m)
        from webship import lighting as _lighting
        lo, hi = _lighting._play_box(world, zones)
        margin_cm = 0.0
    for actor, comp in ([] if zones else _mesh_components(world)):
        origin, extent = actor.get_actor_bounds(False)
        if max(extent.x, extent.y, extent.z) > max_extent_cm:
            continue
        lo = unreal.Vector(min(lo.x, origin.x - extent.x), min(lo.y, origin.y - extent.y), min(lo.z, origin.z - extent.z))
        hi = unreal.Vector(max(hi.x, origin.x + extent.x), max(hi.y, origin.y + extent.y), max(hi.z, origin.z + extent.z))
    if lo.x > hi.x:
        raise RuntimeError("no meshes found for the NavMesh bounds")
    center = (lo + hi) * 0.5
    size = (hi - lo) + unreal.Vector(margin_cm, margin_cm, margin_cm) * 2
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    volume = actors.spawn_actor_from_class(unreal.NavMeshBoundsVolume, center)
    # The default volume brush is a 200 cm cube.
    volume.set_actor_scale3d(size / 200.0)
    volume.set_actor_label("WebShip_NavMeshBounds")
    origin, extent = volume.get_actor_bounds(False)
    _log(f"NavMeshBoundsVolume at {center}, size {size}; actor bounds extent {extent}")
    limit_navmesh_to_floor(world)
    return True


NAV_BELOW_FLOOR_CM = 50.0
# Top of the band: below the ceiling (Vol3: 280 cm) so the slab's top isn't walkable, but with room for the agent:
# a 30 cm band gave NO NavMesh at all on the floor (Vol3 headset, 2026-11-13; Recast needs the agent's height of
# clearance inside the bounds). Furniture tops below this stay walkable.
NAV_ABOVE_FLOOR_CM = 220.0


def limit_navmesh_to_floor(world: unreal.World, below_cm: float = NAV_BELOW_FLOOR_CM,
                           above_cm: float = NAV_ABOVE_FLOOR_CM) -> list[str]:
    """Squash every NavMeshBoundsVolume to a band around the floor under the player start (footprint kept).

    The NavMesh covers every walkable surface inside its bounds: Vol3's box went up to 3.9 m, so the Quest could
    teleport onto the ceiling slab (2.8-3.0 m) (user, headset test 2026-11-13). The band must still hold the agent's
    height above the floor (see NAV_ABOVE_FLOOR_CM). One floor only: a multi-storey scene needs one volume per
    storey. The caller saves the map."""
    from webship import start as _start
    starts = list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart))
    vr_starts = [s for s in starts if str(s.get_editor_property("player_start_tag")) == "VR"]
    ref = (vr_starts or starts or [None])[0]
    changes = []
    for vol in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.NavMeshBoundsVolume):
        o, e = vol.get_actor_bounds(False)
        probe = ref.get_actor_location() if ref else unreal.Vector(o.x, o.y, o.z + e.z)
        floor = _start._floor_from_bounds(world, probe + unreal.Vector(0, 0, 50))
        if floor is None:
            raise RuntimeError(f"{vol.get_actor_label()}: no floor found under {probe}")
        lo, hi = floor.z - below_cm, floor.z + above_cm
        scale = vol.get_actor_scale3d()
        # the brush is a 200 cm cube scaled by the actor: height = 200 x scale.z
        vol.modify()
        vol.set_actor_scale3d(unreal.Vector(scale.x, scale.y, (hi - lo) / 200.0))
        loc = vol.get_actor_location()
        vol.set_actor_location(unreal.Vector(loc.x, loc.y, (lo + hi) / 2), False, False)
        no, ne = vol.get_actor_bounds(False)
        if abs((no.z + ne.z) - hi) > 2 or abs((no.z - ne.z) - lo) > 2:
            raise RuntimeError(f"{vol.get_actor_label()}: bounds {no.z - ne.z:.0f}..{no.z + ne.z:.0f}, wanted {lo:.0f}..{hi:.0f}")
        changes.append(f"{vol.get_actor_label()}: z {o.z - e.z:.0f}..{o.z + e.z:.0f} -> {lo:.0f}..{hi:.0f} cm "
                       f"(floor {floor.z:.0f}, footprint {2 * ne.x:.0f} x {2 * ne.y:.0f})")
        _log(changes[-1])
    return changes


def save_current_map(world: unreal.World) -> None:
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0]):
        raise RuntimeError("map save failed")


# ------------------------------------------------------------------------------------------- variants.json

def variants_path(project_dir: str) -> str:
    """<Project>/WebShip/variants.json: the VR setup spec (variant groups, grabbable meshes, map)."""
    import os
    return os.path.join(project_dir, "WebShip", "variants.json")


def map_path(world: unreal.World) -> str:
    return world.get_path_name().split(".")[0]


def grab_candidates(world: unreal.World, max_size_cm: float = 40.0) -> list[dict]:
    """Small static meshes in the map (largest side <= max_size_cm), grouped by mesh asset name."""
    meshes: dict[str, dict] = {}
    for _actor, comp in _mesh_components(world):
        ext = comp.static_mesh.get_bounds().box_extent * comp.get_world_scale()
        size = max(abs(ext.x), abs(ext.y), abs(ext.z)) * 2
        if size > max_size_cm:
            continue
        name = comp.static_mesh.get_name()
        m = meshes.setdefault(name, {"mesh": name, "count": 0, "size_cm": round(size, 1)})
        m["count"] += 1
    return sorted(meshes.values(), key=lambda m: m["mesh"])


def draft_variants(world: unreal.World, groups: int = 3) -> dict:
    """A starter variants.json for the map: the `groups` largest materials (by surface), each with "Original" plus the
    sibling material instances found (often none: then add options by hand), and every small mesh as grabbable."""
    spec_groups = []
    for s in survey_materials(world, top=groups):
        name = s["material"].rsplit(".", 1)[-1]
        for prefix in ("MI_", "M_"):
            if name.startswith(prefix):
                name = name[len(prefix):]
        options = [{"name": "Original", "material": None}]
        options += [{"name": p.rsplit(".", 1)[-1], "material": p} for p in sibling_instances(s["material"])]
        spec_groups.append({"name": name.replace("_", " "), "targets": [s["material"]], "options": options})
    return {
        "_comment": ("WebShip VR setup for this project. Each group swaps every mesh slot that uses one of its "
                     "targets (use the materials the meshes actually use, not their parents); material null = "
                     "original. grabbable = static mesh name wildcards. Draft made by WebShip: review it, then "
                     "WebShip > Set up VR."),
        "map": map_path(world),
        "grabbable": [m["mesh"] for m in grab_candidates(world)],
        "groups": spec_groups,
    }


def setup_from_spec(spec: dict, world: unreal.World) -> dict:
    """Variant set + game mode Blueprint + NavMesh bounds for `world` (saved if changed). Returns a summary."""
    if not hasattr(unreal, "WebShipVariantSet"):
        raise RuntimeError("the WebShipXR plugin isn't loaded: apply the Quest profile, then restart the editor")
    variant_set = ensure_variant_set(spec.get("groups", []))
    ensure_game_mode(variant_set, spec.get("grabbable", []))
    nav_added = ensure_navmesh_bounds(world)
    if nav_added:
        save_current_map(world)
    return {"variant_groups": len(spec.get("groups", [])), "grabbable_patterns": len(spec.get("grabbable", [])),
            "navmesh_bounds_added": nav_added, "map": map_path(world)}
