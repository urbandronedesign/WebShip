"""Web trim: what the three.js / WebXR export leaves out or draws lighter, applied to the map AS LOADED for a headless
export and never saved (Serre_GRP01, 2026-12-09: the full map exported to 17,878 mesh nodes, 16,932 of them grass
clumps, 392 MB compressed, with every tree at LOD0: 30k-270k triangles each).

trim(world) -> report lines. Settings: intake.json "web" (DEFAULTS below):
  - grass_keep: instanced vegetation (instanced components, M_WS_Foliage, under impostors.min_tris triangles) is kept
    only in the play zone, this fraction of it (evenly thinned, deterministic), drawn at its last LOD;
  - plants with impostor cards (webship.impostors): in the play zone at play_plant_lod (or the LOD before the cards,
    if lower), outside it the cards. UE's glTF exporter exports a component's forced LOD (ForcedLodModel);
    the default export is LOD0 for everything.
  - max_tris: other meshes over it are drawn at their first LOD under it. A lightmapped component keeps its lightmap
    only if that LOD's lightmap UVs follow LOD0's (the exporter always uses the LOD0 lightmap: UE generates each
    LOD's lightmap UVs separately, and Twinmotion's people came out a patchwork, 2026-12-10); otherwise it gets an
    in-memory copy of the LOD with no lightmap, lit in the viewer by the sun / sky fill.
Only for headless exports: in the open editor these changes would land in the operator's map.
"""

from __future__ import annotations

import unreal

from webship import impostors as _imp
from webship import intake as _intake
from webship import zones as _zones

DEFAULTS = {"grass_keep": 0.15, "play_plant_lod": 2, "max_tris": 20000}
LM_UV_MATCH = 0.02          # median lightmap-UV distance LODn vs LOD0 at the same points (people: 0.44; a trunk: 0.014)
NO_LIGHTMAP_CHANNEL = 7     # a lightmap coordinate index past the mesh's UV channels: the exporter skips the lightmap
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


def _lm_points(mesh, lod: int, ch: int):
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    read.set_editor_property("lod_index", lod)
    dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        return []
    tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
    pos = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])
    pts = []
    for t, tri in enumerate(tris):
        u1, u2, u3, ok = q.get_triangle_u_vs(dm, ch, t)
        if ok:
            for vi, uv in zip((tri.x, tri.y, tri.z), (u1, u2, u3)):
                p = pos[vi]
                pts.append(((p.x, p.y, p.z), (uv.x, uv.y)))
    return pts


def lightmap_uvs_match(mesh, lod: int, cache: dict) -> bool:
    """Do LOD `lod`'s lightmap UVs follow LOD0's? Median UV distance between a LODn corner and the nearest LOD0
    corner (5 mm grid, ~400 samples) under LM_UV_MATCH."""
    key = ("lmuv", mesh.get_path_name(), lod)
    if key in cache:
        return cache[key]
    ch = mesh.get_editor_property("light_map_coordinate_index")
    p0, pl = _lm_points(mesh, 0, ch), _lm_points(mesh, lod, ch)
    cell = 0.5
    grid: dict = {}
    for p, uv in p0:
        grid.setdefault(tuple(round(c / cell) for c in p), []).append((p, uv))
    ds = []
    for p, uv in pl[::max(1, len(pl) // 400)]:
        k = tuple(round(c / cell) for c in p)
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for q, quv in grid.get((k[0] + dx, k[1] + dy, k[2] + dz), ()):
                        d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2
                        if best is None or d < best[0]:
                            best = (d, quv)
        if best:
            ds.append(((uv[0] - best[1][0]) ** 2 + (uv[1] - best[1][1]) ** 2) ** 0.5)
    ds.sort()
    cache[key] = bool(ds) and ds[len(ds) // 2] < LM_UV_MATCH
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
    capped = unlit = 0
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
                        elif c.get_editor_property("mobility") == unreal.ComponentMobility.STATIC and                                 c.get_editor_property("lightmap_type") != unreal.LightmapType.FORCE_VOLUMETRIC and                                 not lightmap_uvs_match(m, lod, cache):
                            low = _lod_mesh(m, lod, cache)
                            if low:
                                low.set_editor_property("light_map_coordinate_index", NO_LIGHTMAP_CHANNEL)
                                c.set_static_mesh(low)
                                unlit += 1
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
    report.append(f"{capped} components over {cfg['max_tris']:,} triangles drawn at their first LOD under it; "
                  f"{unlit} of them without their lightmap (that LOD's lightmap UVs don't follow LOD0's)")
    return report
