"""Web trim: what the three.js / WebXR export leaves out or draws lighter, applied to the map AS LOADED for a headless
export and never saved (Serre_GRP01, 2026-12-09: the full map exported to 17,878 mesh nodes, 16,932 of them grass
clumps, 392 MB compressed, with every tree at LOD0: 30k-270k triangles each).

trim(world) -> report lines. Settings: intake.json "web" (DEFAULTS below):
  - grass_keep: instanced vegetation (instanced components, M_WS_Foliage, under impostors.min_tris triangles) is kept
    only in the play zone, this fraction of it (evenly thinned, deterministic), drawn at its last LOD;
  - plants with impostor cards (webship.impostors): in the play zone at play_plant_lod (or the LOD before the cards,
    if lower), outside it the cards. UE's glTF exporter exports a component's forced LOD (ForcedLodModel);
    the default export is LOD0 for everything.
Only for headless exports: in the open editor these changes would land in the operator's map.
"""

from __future__ import annotations

import unreal

from webship import impostors as _imp
from webship import intake as _intake
from webship import zones as _zones

DEFAULTS = {"grass_keep": 0.15, "play_plant_lod": 2, "max_tris": 20000}
TEMP = "/Game/WebShip/Temp/Web"          # in-memory LOD meshes for instanced components, never saved


def _lod_mesh(mesh, lod: int, cache: dict):
    """A mesh holding only `lod` of `mesh` (same material slots). The glTF exporter ignores ForcedLodModel on
    instanced components (Serre_GRP01: 2,539 grass clumps exported at LOD0, 2.3 M triangles); swapping in this mesh
    is how they get a low LOD. Created in memory only: the headless export never saves."""
    key = (mesh.get_path_name(), lod)
    if key not in cache:
        read = unreal.GeometryScriptMeshReadLOD()
        read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
        read.set_editor_property("lod_index", lod)
        dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
            mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
        if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
            cache[key] = None
            return None
        opts = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
        opts.set_editor_property("enable_recompute_normals", False)
        opts.set_editor_property("enable_recompute_tangents", False)
        r = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
            dm, f"{TEMP}/{mesh.get_name()}_LOD{lod}", opts)
        low = r[0] if isinstance(r, tuple) else r
        if isinstance(low, unreal.StaticMesh):
            low.set_editor_property("static_materials", mesh.get_editor_property("static_materials"))
        cache[key] = low if isinstance(low, unreal.StaticMesh) else None
    return cache[key]


def _lod_under(mesh, max_tris: int) -> int:
    """First LOD with at most max_tris triangles that is still the object (not impostor cards / a collapsed LOD)."""
    lod0 = mesh.get_num_triangles(0)
    best = 0
    for i in range(1, mesh.get_num_lods()):
        t = mesh.get_num_triangles(i)
        if t < max(_imp.COLLAPSED_TRIS, _imp.COLLAPSED_SHARE * lod0):
            break
        best = i
        if t <= max_tris:
            break
    return best


def settings() -> dict:
    return {**DEFAULTS, **(_intake.load_intake().get("web") or {})}


def _is_foliage(comp) -> bool:
    return _imp.FOLIAGE_MASTER in {_imp._root_name(x) for x in comp.get_materials() if x}


def trim(world) -> list:
    cfg = settings()
    zones = _zones.get(world, save=False)
    report: list = []
    kept = removed = comps = 0
    near = far = 0
    capped = 0
    cache: dict = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if actor.get_class().get_name().startswith("BP_WebShipInstances"):
            continue
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m:
                continue
            if not _is_foliage(c):
                # dense objects (dish racks of 183k triangles: never reduced in the play zone) at a lighter LOD
                if m.get_num_triangles(0) > cfg["max_tris"] and m.get_num_lods() > 1:
                    lod = _lod_under(m, cfg["max_tris"])
                    if lod > 0:
                        if isinstance(c, unreal.InstancedStaticMeshComponent):
                            low = _lod_mesh(m, lod, cache)
                            if low:
                                c.set_static_mesh(low)
                        else:
                            c.set_editor_property("forced_lod_model", lod + 1)
                        capped += 1
                continue
            if isinstance(c, unreal.InstancedStaticMeshComponent) and m.get_num_triangles(0) < _imp.DEFAULTS["min_tris"]:
                comps += 1
                n = c.get_instance_count()
                drop = []
                acc = 0.0
                for i in range(n):
                    t = c.get_instance_transform(i, True)
                    t = t[-1] if isinstance(t, tuple) else t
                    p = t.translation
                    inside = _zones.zone_of(p, unreal.Vector(0, 0, 0), zones) == "play"
                    acc += cfg["grass_keep"]
                    if inside and acc >= 1.0:
                        acc -= 1.0
                    else:
                        drop.append(i)
                if drop:
                    c.remove_instances(drop)
                kept += n - len(drop)
                removed += len(drop)
                low = _lod_mesh(m, _lod_under(m, 0), cache)                     # its lightest real LOD
                if low:
                    c.set_static_mesh(low)
                continue
            cards = _imp._impostor_lod(m, _imp.DEFAULTS["views"])
            if cards <= 0:
                continue
            origin, extent, _r = unreal.SystemLibrary.get_component_bounds(c)
            if _zones.zone_of(origin, extent, zones) == "play":
                c.set_editor_property("forced_lod_model", min(cfg["play_plant_lod"], cards - 1) + 1)
                near += 1
            else:
                c.set_editor_property("forced_lod_model", cards + 1)
                far += 1
    report.append(f"grass: {comps} instanced components, {kept:,} instances kept (play zone, {cfg['grass_keep']:.0%}, "
                  f"last LOD), {removed:,} left out")
    report.append(f"plants with impostors: {near} in the play zone at LOD{cfg['play_plant_lod']}, {far} outside as cards")
    report.append(f"{capped} components over {cfg['max_tris']:,} triangles drawn at their first LOD under it")
    return report
