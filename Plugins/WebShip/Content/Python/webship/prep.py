"""Twinmotion intake, step 4: optimize the imported scene by zone (webship/zones.py) for the web and Quest budgets.

Per static mesh (by the nearest zone it's used in; a mesh used in the play zone is never reduced):
  far   LOD0 reduced to far_max_tris (mesh build setting: percent_triangles back to 1.0 undoes it)
  mid   LOD0 reduced to mid_max_tris
  any   LOD chain (lod_percents) if it has none and is above lod_min_tris; Quest renders from LOD1 (vegetation always) above
        quest_min_lod_tris (StaticMesh.set_minimum_lod_for_platform)
Per placed component (by its actor's zone):
  far   web only (detail mode High; Quest runs r.DetailMode=1), no collision, no static shadow, lightmap 16
  mid   no collision, lightmap at most 32
Instanced vegetation (instanced components):
  no collision; cull distance veg_cull_start_m..veg_cull_end_m (web). Quest caps it at 80 m through its device
  profile (foliage.MaxEndCullDistance, Templates/Android/AndroidTextureCaps.ini). Thinning by instance count isn't
  possible headless: density scaling isn't exposed to Python and duplicate_actor crashes in a commandlet.
Settings: DEFAULTS, overridable in <Project>/WebShip/intake.json "prep". Report: reports/prep.md.
"""

from __future__ import annotations

import time

import unreal

from webship import intake as _intake
from webship import survey as _survey
from webship import zones as _zones

DEFAULTS = {
    "far_max_tris": 10_000,            # far scenery (Nanite fallback or LOD0): ~0.1% of a Twinmotion mountain
    "far_on_quest": True,              # far zone drawn on Quest too, at its coarsest (no panorama)
    "mid_max_tris": 60_000,
    "nanite_above_tris": 200_000,      # above: reduce through the Nanite fallback (fast), below: Quadric LOD0
    "instance_min": 4,                 # repeated meshes with at least this many copies become one instanced actor
    "collision_min_m": 1.0,            # play-zone meshes this big get complex-as-simple collision; smaller: none
    "lod_min_tris": 5_000,
    "lod_percents": [1.0, 0.5, 0.25, 0.12],
    "quest_min_lod_tris": 10_000,
    "quest_min_lod": 1,                # LOD Quest draws those meshes from (the planner may take 2)
    "dedupe_materials": 0,             # 1: identical materials merged first (matdedupe; nothing changes on screen)
    "play_max_tris": 0,                # > 0: play-zone meshes above this are reduced (interiors with dense props)
    "merge_cell_m": 0,                 # > 0: small play-zone objects merged per cell of this size (interiors)
    "merge_max_m": 2.5,                # objects bigger than this (walls, floors) stay separate
    "far_share": 0.75,                 # a mesh with at least this share of its copies in the far zone gets the far budget
    "quest_platform": "Android",
    "far_lightmap": 16,
    "mid_lightmap_max": 32,
    "veg_cull_start_m": 120.0,
    "veg_cull_end_m": 200.0,
    # device-profile values (config.apply_plan_device_settings), chosen per project by the AutoPrep planner
    "quest_veg_cull_m": 80.0,          # foliage.MaxEndCullDistance on Quest
    "quest_texture_cap": 2048,
    "web_texture_cap": 2048,
}
ZONE_RANK = {"play": 0, "mid": 1, "far": 2}


def _mesh_lib():
    """StaticMeshEditorSubsystem. Headless (commandlet) its module isn't loaded, so the subsystem is None and the
    deprecated EditorStaticMeshLibrary, which forwards to it, fails silently (set_lods returns -1, reductions do
    nothing): load the module first."""
    # synchronous mesh builds: a changed mesh (collision, LODs) is rebuilt asynchronously and reports 0 LODs meanwhile,
    # which broke the survey that follows (no Python API to wait for asset compilation)
    unreal.SystemLibrary.execute_console_command(None, "Editor.AsyncStaticMeshCompilation 0")
    sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    if sub is None:
        unreal.load_module("StaticMeshEditor")
        sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    if sub is None:
        raise RuntimeError("StaticMeshEditorSubsystem unavailable: mesh reduction can't run")
    return sub


def settings() -> dict:
    """DEFAULTS, then the scene profile's settings (intake.json "profile", AutoPrep), then the plan's values
    ("plan" -> "settings", written by planner), then the user's own overrides ("prep")."""
    data = _intake.load_intake()
    cfg = dict(DEFAULTS)
    if data.get("profile"):
        from webship import profiles
        cfg.update(profiles.settings_for(profiles.load(data["profile"])))
    cfg.update((data.get("plan") or {}).get("settings") or {})
    cfg.update(data.get("prep") or {})
    return cfg


def reduce_lod0(mesh: unreal.StaticMesh, max_tris: int, nanite_above: int = 200_000) -> tuple[int, int, str]:
    """Reduce what non-Nanite platforms draw to about max_tris triangles. Returns (before, after, method).

    Huge meshes (> nanite_above): Nanite on + fallback at max_tris. The web and Quest have no Nanite and draw the
    fallback; building it takes ~1 min where the Quadric LOD0 reduction of an 8.4 M-triangle mesh ran > 21 min
    with 20 GB of RAM (Desert, 2026-11-12). Nanite data kept is trimmed to ~10x the fallback (download size).
    Smaller meshes: Quadric LOD0 reduction (a build setting)."""
    before = mesh.get_num_triangles(0)
    ns = mesh.get_editor_property("nanite_settings")
    if ns.get_editor_property("enabled"):
        # Nanite data may already be trimmed: the source size is the kept triangles / keep percent
        source = mesh.get_num_nanite_triangles() / max(ns.get_editor_property("keep_percent_triangles"), 1e-6)
    else:
        source = before
    if source > nanite_above:
        lib = _mesh_lib()
        # keep ~10x the fallback of the source; the fallback percent applies to the KEPT data (measured: 0.7% of
        # an 8.4 M mesh with keep 7% gave 4,305 triangles, not 60,000)
        keep = min(1.0, 10 * max_tris / source)
        fallback = max(0.0001, min(1.0, max_tris / (source * keep)))
        ns.set_editor_property("enabled", True)
        ns.set_editor_property("fallback_target", unreal.NaniteFallbackTarget.PERCENT_TRIANGLES)
        ns.set_editor_property("keep_percent_triangles", keep)
        ns.set_editor_property("fallback_percent_triangles", fallback)
        lib.set_nanite_settings(mesh, ns, True)
        after = mesh.get_num_triangles(0)
        if after > max_tris * 1.5:
            raise RuntimeError(f"Nanite fallback build had no effect on {mesh.get_name()} ({after:,} triangles)")
        return before, after, "Nanite fallback"
    lib = _mesh_lib()
    rs = lib.get_lod_reduction_settings(mesh, 0)
    source_tris = before / max(rs.get_editor_property("percent_triangles"), 1e-6)   # if already reduced
    rs.set_editor_property("percent_triangles", max(0.0005, min(1.0, max_tris / max(1.0, source_tris))))
    lib.set_lod_reduction_settings(mesh, 0, rs)
    after = mesh.get_num_triangles(0)
    if after > max_tris * 1.5 and after >= before:
        raise RuntimeError(f"LOD0 reduction had no effect on {mesh.get_name()} ({before:,} triangles)")
    return before, after, "LOD0 reduction"


def add_lods(mesh: unreal.StaticMesh, percents: list[float]) -> int:
    opts = unreal.StaticMeshReductionOptions()
    opts.set_editor_property("auto_compute_lod_screen_size", True)
    rows = []
    for p in percents:
        r = unreal.StaticMeshReductionSettings()
        r.set_editor_property("percent_triangles", float(p))
        rows.append(r)
    opts.set_editor_property("reduction_settings", rows)
    n = _mesh_lib().set_lods(mesh, opts)
    if n < 2 or mesh.get_num_lods() < 2:
        raise RuntimeError(f"LOD generation failed on {mesh.get_name()} (set_lods returned {n})")
    return mesh.get_num_lods()


INSTANCER_BP = "/Game/WebShip/BP_WebShipInstances"
MERGED_LIGHTMAP_RES = 1024       # a merged cell holds dozens of objects: more texels than one object's 64-512
MAX_LIGHTMAP_OVERLAP = 0.10     # merged cell: fail above this (measured 0-3% after the repack on SUITE_1)
ISM_LIGHTMAP_TOTAL = 1024       # instanced actor: instances x lightmap res^2 kept under about 1024^2


def ensure_instancer_bp() -> unreal.Blueprint:
    """A Blueprint (Actor + one InstancedStaticMeshComponent) used to hold merged repeated meshes. Made
    through SubobjectDataSubsystem: adding components to placed actors / duplicating actors crashes headless."""
    if unreal.EditorAssetLibrary.does_asset_exist(INSTANCER_BP):
        return unreal.load_asset(INSTANCER_BP)
    folder, name = INSTANCER_BP.rsplit("/", 1)
    f = unreal.BlueprintFactory()
    f.set_editor_property("parent_class", unreal.Actor)
    bp = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, unreal.Blueprint, f)
    sds = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
    handles = sds.k2_gather_subobject_data_for_blueprint(bp)
    # Plain ISM, not HISM: foliage.MaxEndCullDistance (the Quest vegetation cap, 80 m) applies to every HISM and would
    # hide big rocks beyond 80 m on Quest.
    params = unreal.AddNewSubobjectParams(parent_handle=handles[0], new_class=unreal.InstancedStaticMeshComponent,
                                          blueprint_context=bp)
    _handle, fail = sds.add_new_subobject(params)
    if str(fail):
        raise RuntimeError(f"could not add the instanced component to {INSTANCER_BP}: {fail}")
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    unreal.EditorAssetLibrary.save_loaded_asset(bp, False)
    return bp


def instance_repeated(world, zones: dict, cfg: dict) -> list[str]:
    """Repeated meshes (>= instance_min copies with the same materials, in the play or mid zone, each alone on its
    actor) become one instanced actor per mesh and zone: one draw per mesh section instead of one per copy, plus
    per-instance culling. Datasmith places Twinmotion library objects (rocks...) as separate actors: on Desert,
    4 rock types = 1,032 of 1,240 Quest draw calls."""
    groups: dict[tuple, list] = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        comps = list(actor.get_components_by_class(unreal.StaticMeshComponent))
        if len(comps) != 1 or isinstance(comps[0], unreal.InstancedStaticMeshComponent) or not comps[0].static_mesh:
            continue
        if actor.get_components_by_class(unreal.LightComponent) or str(actor.get_class().get_name()).startswith("BP_WebShip"):
            continue
        zone = _zones.actor_zone(actor, zones)
        if zone == "far":
            continue
        comp = comps[0]
        mats = tuple(m.get_path_name() if m else "" for m in comp.get_materials())
        groups.setdefault((comp.static_mesh.get_path_name(), mats, zone), []).append((actor, comp))
    groups = {k: v for k, v in groups.items() if len(v) >= cfg["instance_min"]}
    if not groups:
        return []
    bp = ensure_instancer_bp()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    out = []
    for (mesh_path, _mats, zone), items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        first = items[0][1]
        holder = eas.spawn_actor_from_class(bp.generated_class(), items[0][0].get_actor_location())
        holder.set_actor_label(f"WS_Inst_{first.static_mesh.get_name()}_{zone}")
        # Blueprint components default to Movable, which the light bake skips: Static, set before the instances
        holder.root_component.set_mobility(unreal.ComponentMobility.STATIC)
        hism = holder.get_component_by_class(unreal.InstancedStaticMeshComponent)
        hism.set_mobility(unreal.ComponentMobility.STATIC)
        hism.set_static_mesh(first.static_mesh)
        for i, m in enumerate(first.get_materials()):
            if m:
                hism.set_material(i, m)
        for prop in ("cast_static_shadow", "override_light_map_res", "overridden_light_map_res", "detail_mode"):
            hism.set_editor_property(prop, first.get_editor_property(prop))
        hism.set_collision_enabled(first.get_collision_enabled())
        # baked lightmaps: one lightmap per instance. The engine warns ("total lightmap size ... is large",
        # InstancedStaticMesh.cpp GetStaticLightingInfo) when instances > (P / res) * (P / 2 / res), P = the world's
        # PackedLightAndShadowMapTextureSize (1024 by default): keep under that. (First version used P^2: 4 of SUITE_1's
        # instancers still warned in the bake.)
        res = hism.get_editor_property("overridden_light_map_res") if hism.get_editor_property("override_light_map_res") \
            else first.static_mesh.get_editor_property("light_map_resolution")
        cap = 4
        while cap * 2 <= res and len(items) <= (ISM_LIGHTMAP_TOTAL // (cap * 2)) * (ISM_LIGHTMAP_TOTAL // 2 // (cap * 2)):
            cap *= 2
        if cap < res:
            hism.set_editor_property("override_light_map_res", True)
            hism.set_editor_property("overridden_light_map_res", cap)
        transforms = [c.get_world_transform() for _a, c in items]
        hism.add_instances(transforms, False, True)
        hism = holder.get_component_by_class(unreal.InstancedStaticMeshComponent)
        if hism.get_instance_count() == 0:   # seen once with a Blueprint created in the same session: retry
            hism.add_instances(transforms, False, True)
        if hism.get_instance_count() != len(items):
            raise RuntimeError(f"instancing {first.static_mesh.get_name()}: {hism.get_instance_count()} of {len(items)}")
        for actor, _c in items:
            eas.destroy_actor(actor)
        out.append(f"instanced {first.static_mesh.get_name()} ({zone}): {len(items)} actors -> 1 instanced actor")
    return out


def reduce_dense(world, zones: dict, cfg: dict) -> list[str]:
    """Play-zone meshes above play_max_tris reduced to it (before merging, so merged cells are built from the reduced
    meshes). Off (0) by default; the AutoPrep planner turns it on for dense interiors."""
    pmax = cfg.get("play_max_tris") or 0
    if pmax <= 0:
        return []
    seen, out = set(), []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
        comp = actor.static_mesh_component
        mesh = comp.static_mesh if comp else None
        if not mesh or mesh.get_path_name() in seen or _zones.actor_zone(actor, zones) != "play"                 or actor.get_actor_label().startswith("WS_"):   # WebShip's merged cells: never capped
            continue
        seen.add(mesh.get_path_name())
        if mesh.get_num_triangles(0) > pmax * 1.2:
            b, a, how = reduce_lod0(mesh, pmax, cfg["nanite_above_tris"])
            unreal.EditorAssetLibrary.save_asset(mesh.get_path_name().split(".")[0], only_if_is_dirty=False)
            out.append((mesh.get_name(), b, a, how))
    if not out:
        return []
    return [f"dense play-zone meshes capped at {pmax:,} triangles: {len(out)} meshes, "
            f"{sum(b for _n, b, _a, _h in out):,} -> {sum(a for _n, _b, a, _h in out):,} triangles "
            f"(e.g. {', '.join(f'{n} {b:,}->{a:,}' for n, b, a, _h in out[:4])})"]


def uv_overlap(dmesh, uv_set: int, n_tris: int, grid: int = 256) -> float:
    """Share of covered cells (grid x grid, sampled at cell centres) covered by 2+ triangles of a DynamicMesh's UV set:
    close to the engine's map-check "Lightmap UV are overlapping by N%". About 1-3 s per 300k triangles. SUITE_1 merged
    cells: 0-3% after the repack (63-99% with UV0-generated lightmap UVs). Triangle IDs 0..n_tris-1 (compact after
    append); invalid ones are skipped."""
    q = unreal.GeometryScript_MeshQueries
    cover: dict[int, int] = {}
    for tid in range(n_tris):
        u1, u2, u3, ok = q.get_triangle_u_vs(dmesh, uv_set, tid)
        if not ok:
            continue
        ax, ay, bx, by, cx, cy = u1.x * grid, u1.y * grid, u2.x * grid, u2.y * grid, u3.x * grid, u3.y * grid
        d = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if d == 0:
            continue
        for gx in range(max(0, int(min(ax, bx, cx))), min(grid - 1, int(max(ax, bx, cx))) + 1):
            px = gx + 0.5
            for gy in range(max(0, int(min(ay, by, cy))), min(grid - 1, int(max(ay, by, cy))) + 1):
                py = gy + 0.5
                w1 = ((bx - px) * (cy - py) - (by - py) * (cx - px)) / d
                w2 = ((cx - px) * (ay - py) - (cy - py) * (ax - px)) / d
                if w1 >= 0 and w2 >= 0 and w1 + w2 <= 1:
                    k = gx * grid + gy
                    cover[k] = cover.get(k, 0) + 1
    return sum(1 for v in cover.values() if v > 1) / max(1, len(cover))


class MergeRefused(RuntimeError):
    """A cell whose merged mesh would bake badly (lightmap UVs that still overlap, a material lost): merge_cells keeps
    that cell's objects as they are and goes on; the other cells are merged."""


def _merge_geometry_script(actors: list, asset_path: str) -> tuple:
    """Combine the actors' meshes (world space) into a new static mesh with Geometry Script, keeping every material.
    UE 5.9's MergeStaticMeshActors dropped all materials on SUITE_1 (23 materials in, 1 WorldGridMaterial slot out,
    with every settings variant and startup mode tried, 2026-11-13), so WebShip merges itself: each part's material IDs
    are remapped onto the cell's material list, the new mesh gets those materials by slot and fresh lightmap UVs (the
    parts' own overlap). Needs the GeometryScripting plugin (editor-only). Returns (mesh, source triangles)."""
    gs_asset, gs_edit, gs_mat = unreal.GeometryScript_AssetUtils, unreal.GeometryScript_MeshEdits, unreal.GeometryScript_Materials
    read_lod = unreal.GeometryScriptMeshReadLOD()
    read_lod.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)   # reduced LOD0 (reduce_dense)
    read_lod.set_editor_property("lod_index", 0)
    copy_opts = unreal.GeometryScriptCopyMeshFromAssetOptions()
    target = unreal.DynamicMesh()
    cell_mats: list = []
    tris_in = 0
    for actor in actors:
        comp = actor.static_mesh_component
        src = comp.static_mesh
        part = unreal.DynamicMesh()
        part, outcome = gs_asset.copy_mesh_from_static_mesh(src, part, copy_opts, read_lod)
        if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
            raise RuntimeError(f"Geometry Script could not read {src.get_name()} ({outcome})")
        mats, slot_of_section, _names, outcome = gs_asset.get_section_material_list_from_static_mesh(src, read_lod)
        comp_mats = comp.get_materials()
        # material ID i of the copied mesh = section i; its material = the component's material for that section's slot
        remap = {}
        for i, mat in enumerate(mats):
            slot = slot_of_section[i] if i < len(slot_of_section) else i
            if 0 <= slot < len(comp_mats) and comp_mats[slot] is not None:
                mat = comp_mats[slot]
            if mat not in cell_mats:
                cell_mats.append(mat)
            remap[i] = cell_mats.index(mat)
        for i in remap:                       # two passes so a new ID never collides with an old one
            gs_mat.remap_material_i_ds(part, i, 100000 + i)
        for i, g in remap.items():
            gs_mat.remap_material_i_ds(part, 100000 + i, g)
        tris_in += src.get_num_triangles(0)
        if unreal.GeometryScript_MeshQueries.get_num_uv_sets(part) < 2:   # no lightmap UVs: start from UV0
            unreal.GeometryScript_UVs.set_num_uv_sets(part, 2)
            unreal.GeometryScript_UVs.copy_uv_set(part, 0, 1)
        gs_edit.append_mesh(target, part, comp.get_world_transform())
    # Slots = sections, one to one, each with a material. GPU Lightmass builds one ray-tracing command per section and
    # asserts (GeometrySegmentIndex == RayTracingMeshCommand.GeometrySegmentIndex, FullyCachedRayTracingMeshCommand-
    # Context) on a merged mesh with an EMPTY slot or a slot no triangle uses (Serre as an interior, 2026-12-13: most
    # cells had both). An empty source slot drew the engine's default material: it gets it explicitly; then the IDs are
    # compacted (unused ones dropped, the rest renumbered 0..N-1).
    n_empty = sum(m is None for m in cell_mats)
    if n_empty:
        default_mat = unreal.load_asset("/Engine/EngineMaterials/DefaultMaterial.DefaultMaterial")
        cell_mats = [m if m is not None else default_mat for m in cell_mats]
    target, compacted = gs_mat.compact_material_i_ds(target, cell_mats)
    cell_mats = list(compacted)
    # Lightmap UVs: each part brings its own (channel 1, made by the Datasmith import), all in 0-1, so they overlap
    # once appended. Regenerating them from UV0 at build (first version) gave 63-99% overlap on SUITE_1: SketchUp's UV0
    # is a tiled texture layout. Repack the parts' channel-1 islands into one atlas instead (no overlap by design).
    unreal.GeometryScript_UVs.set_num_uv_sets(target, 2)
    repack = unreal.GeometryScriptRepackUVsOptions()
    repack.set_editor_property("target_image_width", MERGED_LIGHTMAP_RES)
    repack.set_editor_property("optimize_island_rotation", True)
    unreal.GeometryScript_UVs.repack_mesh_u_vs(target, 1, repack)
    overlap = uv_overlap(target, 1, tris_in)
    if overlap > MAX_LIGHTMAP_OVERLAP:
        raise MergeRefused(f"{asset_path}: lightmap UVs still overlap by {overlap:.0%} after the repack")
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        # left over by an interrupted run (its map wasn't saved, so nothing uses it): replace it
        unreal.EditorAssetLibrary.delete_asset(asset_path)
    create = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
    create.set_editor_property("enable_recompute_normals", False)
    create.set_editor_property("enable_recompute_tangents", False)
    create.set_editor_property("enable_nanite", False)
    create.set_editor_property("enable_collision", False)   # walkable_collision decides (complex-as-simple if >= 1 m)
    mesh, outcome = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(target, asset_path, create)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS or mesh is None:
        raise RuntimeError(f"Geometry Script could not create {asset_path} ({outcome})")
    # slot i = material ID i (array elements can't be edited in place from Python: build a new list)
    n_slots = len(cell_mats)                          # compacted: exactly one slot per section
    slots = [unreal.StaticMaterial(material_interface=cell_mats[i] if i < len(cell_mats) else None,
                                   material_slot_name=(cell_mats[i].get_name() if i < len(cell_mats) and cell_mats[i]
                                                       else f"Slot{i}") + f"_{i}")
             for i in range(n_slots)]
    mesh.set_editor_property("static_materials", slots)
    lib = _mesh_lib()
    lib.set_generate_lightmap_uv(mesh, False)         # keep the repacked channel 1 (a rebuild would overwrite it)
    mesh.set_editor_property("light_map_coordinate_index", 1)
    mesh.set_editor_property("light_map_resolution", MERGED_LIGHTMAP_RES)
    got = [s_.get_editor_property("material_interface") for s_ in mesh.get_editor_property("static_materials")]
    # A slot the SOURCE left empty (no material on the mesh section nor on the component: it drew the default material
    # in the edit map too) stays empty: that is kept, not lost. Lost = a slot that had a material and came back without
    # one (or as WorldGridMaterial). The first end-to-end batch (Serre, 2026-12-13) failed on such a source slot.
    lost = [i for i, want in enumerate(cell_mats)
            if want is not None and (i >= len(got) or got[i] is None or got[i].get_name() == "WorldGridMaterial")]
    if lost:
        unreal.EditorAssetLibrary.delete_asset(asset_path)     # nothing uses it yet: the cell stays unmerged
        raise MergeRefused(f"{asset_path}: materials not kept ({len(cell_mats)} expected, slots {[g.get_name() if g else None for g in got]})")
    if n_empty:
        unreal.log_warning(f"WebShip prep: {asset_path}: {n_empty} slot(s) had no material in the source scene: given "
                           "the engine's default material (what they showed before the merge)")
    return mesh, tris_in


def merge_cells(world, zones: dict, cfg: dict) -> tuple[list[str], list]:
    """Small static play-zone objects (<= merge_max_m, one mesh each, not instanced, not WebShip's) merged per
    merge_cell_m cell into one mesh per cell (sections kept per material: one draw per material). SketchUp scenes give
    one mesh per component (SUITE_1: 1,508 meshes, 2,649 draw calls after instancing). Merged objects can't be
    grabbed in VR and cull together. Returns (changes, merged meshes)."""
    cell_m = cfg.get("merge_cell_m") or 0
    if cell_m <= 0:
        return [], []
    lib = _mesh_lib()
    content = _intake.load_intake().get("content", "/Game/TM")
    max_cm = cfg["merge_max_m"] * 100
    cells: dict[tuple, list] = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor):
        label = actor.get_actor_label()
        if label.startswith("WS_"):
            continue
        comps = list(actor.get_components_by_class(unreal.StaticMeshComponent))
        if len(comps) != 1 or not comps[0].static_mesh or _zones.actor_zone(actor, zones) != "play":
            continue
        origin, extent = actor.get_actor_bounds(False)
        if 2 * max(extent.x, extent.y, extent.z) > max_cm:
            continue
        p = comps[0].get_world_location()
        cells.setdefault((int(p.x // (cell_m * 100)), int(p.y // (cell_m * 100))), []).append(actor)
    changes, merged, refused = [], [], []
    n_before = 0
    for (ix, iy), actors in sorted(cells.items()):
        if len(actors) < 2:
            continue
        n_before += len(actors)
        name = f"WS_Merged_{ix}_{iy}".replace("-", "m")
        try:
            mesh, tris_in = _merge_geometry_script(actors, f"{content}/Merged/SM_{name}")
        except MergeRefused as e:
            # one cell that would bake badly must not stop the whole step (Serre as an interior, 2026-12-13: one cell
            # of plants kept 12% lightmap overlap after the repack): its objects stay as they are
            n_before -= len(actors)
            refused.append(f"{name} ({len(actors)} objects) kept unmerged: {e}")
            unreal.log_warning(f"WebShip prep: {refused[-1]}")
            continue
        eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        # spawn_actor_from_object returns None in a commandlet: spawn the class, then set the mesh
        merged_actor = eas.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0))
        merged_actor.static_mesh_component.set_static_mesh(mesh)
        if merged_actor.static_mesh_component.static_mesh != mesh:
            raise RuntimeError(f"{name}: could not place the merged mesh")
        merged_actor.set_actor_label(name)
        # merged cells hold small props only (<= merge_max_m), which get no collision anyway; complex-as-simple on
        # an 800k-triangle merged mesh made a background worker crash while saving (SUITE_1, 2026-11-13)
        merged_actor.static_mesh_component.set_collision_profile_name("NoCollision")
        merged_actor.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        merged_actor.root_component.set_mobility(unreal.ComponentMobility.STATIC)
        for a in actors:
            eas.destroy_actor(a)
        # LOD chain right away (set_lods builds the mesh; an unbuilt new mesh reports 0 triangles in this session)
        add_lods(mesh, cfg["lod_percents"])
        if abs(mesh.get_num_triangles(0) - tris_in) > 0.05 * tris_in + 10:
            raise RuntimeError(f"{name}: {mesh.get_num_triangles(0):,} triangles after merging {tris_in:,}")
        unreal.EditorAssetLibrary.save_asset(mesh.get_path_name().split(".")[0], only_if_is_dirty=False)
        merged.append(mesh)
    if merged:
        changes.append(f"merged {n_before} small objects into {len(merged)} meshes ({cell_m} m cells, objects up to "
                       f"{cfg['merge_max_m']} m)")
    changes += [f"cell {r}" for r in refused]
    return changes, merged


def walkable_collision(world, zones: dict, cfg: dict) -> list[str]:
    """Play-zone collision for walking (web first-person) and the Quest NavMesh. Datasmith meshes come with no simple
    collision shapes and the default trace flag, so a character (which only sweeps simple collision) fell through
    Desert's ground in the web build ("spawned under the floor"); line traces still hit them (complex), which hid it.
    Meshes >= collision_min_m get complex-as-simple; smaller play-zone props get no collision (no snagging)."""
    lib = _mesh_lib()
    complex_meshes, small_comps = {}, 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if _zones.actor_zone(actor, zones) != "play":
            continue
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if not mesh or comp.get_collision_enabled() == unreal.CollisionEnabled.NO_COLLISION:
                continue
            if isinstance(comp, unreal.HierarchicalInstancedStaticMeshComponent) and \
                    not actor.get_class().get_name().startswith("BP_WebShipInstances"):
                continue   # vegetation: already no collision
            if lib.get_simple_collision_count(mesh) > 0:
                continue
            ext = mesh.get_bounds().box_extent * comp.get_world_scale()
            if 2 * max(abs(ext.x), abs(ext.y), abs(ext.z)) >= cfg["collision_min_m"] * 100:
                complex_meshes[mesh.get_path_name()] = mesh
            else:
                comp.modify()
                comp.set_collision_profile_name("NoCollision")
                comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                small_comps += 1
    meshes = [m for m in complex_meshes.values()
              if m.get_editor_property("body_setup").get_editor_property("collision_trace_flag")
              != unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE]
    if meshes:
        unreal.DataprepOperationsLibrary.set_collision_complexity(meshes, unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        bad = [m.get_name() for m in meshes if m.get_editor_property("body_setup").get_editor_property("collision_trace_flag")
               != unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE]
        if bad:
            raise RuntimeError(f"complex-as-simple collision not applied to {bad[:5]}")
        for m in meshes:
            unreal.EditorAssetLibrary.save_asset(m.get_path_name().split(".")[0], only_if_is_dirty=False)
    return [f"walkable collision: {len(complex_meshes)} play-zone meshes complex-as-simple ({len(meshes)} changed), "
            f"{small_comps} small props without collision"]


def optimize(world: unreal.World | None = None, stage: str = "all") -> dict:
    """Apply the zone rules to the open (or given) map. Returns {"changes", "report", "zones", "before", "after"}.

    stage (user, SUITE_1 2026-11-13: merged areas made the model "impossible to edit"):
      "edit": what keeps the map editable: mesh-asset settings (LODs, triangle caps, Quest min LOD, collision),
              per-component zone settings, identical materials merged; no instancing, no merging (actor changes).
      "ship": everything, run on the generated ship map (webship.ship) that builds and bakes use.
      "all":  everything on the given map (the old single-map flow)."""
    cfg = settings()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    zones = _zones.get(world, margin_m=cfg.get("play_margin_m"))
    if cfg.get("mid_radius_m") and zones.get("mid_radius_m") != cfg["mid_radius_m"]:
        zones["mid_radius_m"] = cfg["mid_radius_m"]
        data = _intake.load_intake()
        data["zones"] = zones
        _intake.save_intake(data)
    if cfg["veg_cull_start_m"] >= cfg["veg_cull_end_m"]:
        cfg["veg_cull_start_m"] = round(cfg["veg_cull_end_m"] * 0.6, 1)
    t0 = time.time()
    center = _zones.center(world, zones)
    before = _survey.survey(world, center=center)
    changes: list[str] = [f"zones: {_zones.describe(zones)}"]
    from webship import config as _config
    changes += _config.apply_plan_device_settings(_intake._project_dir(), cfg.get("quest_texture_cap"),
                                                  cfg.get("web_texture_cap"), cfg.get("quest_veg_cull_m"))
    touched: set[str] = set()

    meshes: dict[str, dict] = {}
    placed = {"play": 0, "mid": 0, "far": 0}
    with unreal.ScopedEditorTransaction("WebShip: optimize by zone"):
        for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
            if actor.get_class().get_name().startswith("BP_WebShipInstances"):
                # merged repeated meshes (instance_repeated): already set up, not vegetation; their mesh still
                # gets the per-mesh rules, zone from the label (WS_Inst_<mesh>_<zone>)
                comp = actor.get_component_by_class(unreal.InstancedStaticMeshComponent)
                if comp and comp.static_mesh:
                    zone = actor.get_actor_label().rsplit("_", 1)[-1]
                    zone = zone if zone in ZONE_RANK else "play"
                    m = meshes.setdefault(comp.static_mesh.get_path_name(), {"mesh": comp.static_mesh, "zone": zone})
                    if ZONE_RANK[zone] < ZONE_RANK[m["zone"]]:
                        m["zone"] = zone
                    m.setdefault("uses", {"play": 0, "mid": 0, "far": 0})[zone] += comp.get_instance_count()
                continue
            veg = list(actor.get_components_by_class(unreal.InstancedStaticMeshComponent))
            for comp in veg:
                comp.modify()
                comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                comp.set_cull_distances(int(cfg["veg_cull_start_m"] * 100), int(cfg["veg_cull_end_m"] * 100))
                if comp.static_mesh:
                    mv = meshes.setdefault(comp.static_mesh.get_path_name(), {"mesh": comp.static_mesh, "zone": "play"})
                    mv["veg"] = True
            if veg:
                continue
            comps = [c for c in actor.get_components_by_class(unreal.StaticMeshComponent) if c.static_mesh]
            if not comps:
                continue
            zone = _zones.actor_zone(actor, zones)
            placed[zone] += 1
            for comp in comps:
                m = meshes.setdefault(comp.static_mesh.get_path_name(), {"mesh": comp.static_mesh, "zone": zone})
                if ZONE_RANK[zone] < ZONE_RANK[m["zone"]]:
                    m["zone"] = zone
                m.setdefault("uses", {"play": 0, "mid": 0, "far": 0})[zone] += 1
                if zone == "play":
                    continue
                comp.modify()
                comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
                if zone == "far":
                    # user, 2026-11-12: far mountains visible on Quest too, at their coarsest (no panorama sphere)
                    comp.set_editor_property("detail_mode", unreal.DetailMode.DM_LOW if cfg["far_on_quest"]
                                             else unreal.DetailMode.DM_HIGH)
                    comp.set_editor_property("cast_static_shadow", False)
                    comp.set_editor_property("override_light_map_res", True)
                    comp.set_editor_property("overridden_light_map_res", cfg["far_lightmap"])
                else:
                    current = comp.get_editor_property("overridden_light_map_res")
                    comp.set_editor_property("override_light_map_res", True)
                    comp.set_editor_property("overridden_light_map_res", min(cfg["mid_lightmap_max"], current or 64))
    changes.append(f"placed meshes by zone: {placed} (mid/far: no collision, small lightmaps; far: coarsest on Quest, "
                   "no static shadow)")
    if cfg.get("dedupe_materials"):
        from webship import matdedupe
        changes += matdedupe.apply(world)
    changes += reduce_dense(world, zones, cfg)
    merged_meshes = []
    if stage == "edit":
        changes.append("edit map: no instancing, no merging (they happen on the ship map: webship.ship)")
    else:
        changes += instance_repeated(world, zones, cfg)
        merge_changes, merged_meshes = merge_cells(world, zones, cfg)
        changes += merge_changes
    for mesh in merged_meshes:
        meshes[mesh.get_path_name()] = {"mesh": mesh, "zone": "play", "uses": {"play": 1, "mid": 0, "far": 0}}
    changes += walkable_collision(world, zones, cfg)

    for path, m in sorted(meshes.items(), key=lambda kv: -kv[1]["mesh"].get_num_triangles(0)):
        mesh, zone = m["mesh"], m["zone"]
        uses = m.get("uses") or {}
        if zone == "mid" and uses.get("far", 0) >= cfg["far_share"] * max(1, sum(uses.values())):
            zone = "far"   # e.g. Desert's mountain: 1 copy in the mid zone, 13 far
        limit = {"far": cfg["far_max_tris"], "mid": cfg["mid_max_tris"]}.get(zone)
        is_nanite_now = mesh.get_editor_property("nanite_settings").get_editor_property("enabled")
        cur = mesh.get_num_triangles(0)
        if limit and (cur > limit * 1.2 or (is_nanite_now and cur < limit * 0.5)):   # Nanite: also fix under-reduction
            b, a, how = reduce_lod0(mesh, limit, cfg["nanite_above_tris"])
            changes.append(f"{zone} mesh {mesh.get_name()}: {b:,} -> {a:,} triangles ({how})")
            touched.add(path)
        tris = mesh.get_num_triangles(0)
        is_nanite = mesh.get_editor_property("nanite_settings").get_editor_property("enabled")
        if mesh.get_num_lods() <= 1 and tris > cfg["lod_min_tris"] and not is_nanite:   # Nanite meshes: fallback only
            n = add_lods(mesh, cfg["lod_percents"])
            changes.append(f"LODs {mesh.get_name()}: {n} LODs "
                           f"({', '.join(f'{mesh.get_num_triangles(i):,}' for i in range(n))} triangles)")
            touched.add(path)
        quest_lod = min(int(cfg["quest_min_lod"]), max(1, mesh.get_num_lods() - 1))
        if zone == "far" and cfg["far_on_quest"]:
            quest_lod = mesh.get_num_lods() - 1          # far scenery on Quest: its coarsest LOD
        if (tris > cfg["quest_min_lod_tris"] or m.get("veg") or zone == "far") and mesh.get_num_lods() > 1 \
                and mesh.get_minimum_lod_for_platform(cfg["quest_platform"]) < quest_lod:
            mesh.set_minimum_lod_for_platform(cfg["quest_platform"], quest_lod)
            changes.append(f"Quest min LOD {quest_lod} {mesh.get_name()} "
                           f"({mesh.get_num_triangles(quest_lod):,} triangles there)")
            touched.add(path)

    for path in touched:
        unreal.EditorAssetLibrary.save_asset(path.split(".")[0], only_if_is_dirty=False)
    unreal.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split(".")[0])

    after = _survey.survey(world, center=center)
    seconds = round(time.time() - t0, 1)
    rows = []
    for key, label in (("triangles_placed", "Triangles placed (LOD0, web)"), ("triangles_quest", "Triangles on Quest (min LOD)"),
                       ("draw_calls", "Draw calls"), ("texture_mpix", "Textures (Mpix, 2048 cap)"),
                       ("meshes_with_lods", "Meshes with LODs")):
        b, a = before.get(key, "-"), after.get(key, "-")
        rows.append(f"| {label} | {b:,} | {a:,} |" if isinstance(a, int) and isinstance(b, int) else f"| {label} | {b} | {a} |")
    title = {"ship": "Ship map", "edit": "Optimize (edit map)"}.get(stage, "Optimize")
    text = (f"# {title} report ({seconds} s)\n\nMap: `{world.get_path_name().split('.')[0]}`\n\nSettings: `{cfg}`\n\n"
            "| | Before | After |\n| --- | --- | --- |\n"
            + "\n".join(rows) + "\n\n## Changes\n\n" + "\n".join(f"- {c}" for c in changes)
            + "\n\n" + _survey.to_markdown(after, "Survey after optimize").replace("# Survey", "## Survey", 1))
    step = "ship" if stage == "ship" else "prep"
    report = _intake.write_report(step, text)
    data = _intake.load_intake()
    data.setdefault("steps", {})[step] = {"done": time.strftime("%Y-%m-%d %H:%M"), "report": report,
                                          "changes": len(changes), "stage": stage}
    if data.get("plan") and stage != "edit":
        # the plan step then verifies (predicted vs measured) instead of re-planning from the optimized scene
        data["plan"]["applied"] = time.strftime("%Y-%m-%d %H:%M")
    _intake.save_intake(data)
    unreal.log(f"WebShip prep: {len(changes)} changes in {seconds} s; report {report}")
    return {"changes": changes, "report": report, "zones": zones, "before": before, "after": after}
