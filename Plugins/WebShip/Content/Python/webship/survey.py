"""Read-only scene survey against the web and Quest budgets (Twinmotion intake step 3; also the import report).

survey(world) -> dict: meshes (triangles placed, instances, LODs, Nanite), draw-call estimate (mesh components x
material slots), materials by parent, textures (sizes), lights by type and mobility, cameras, bounds, oversized
actors (sky domes, backdrops). budget_rows(stats) grades it red/orange/green. Nothing is changed.
"""

from __future__ import annotations

import collections

import unreal

# Targets (PLAN_TWINMOTION.md, step 3). Orange above the target, red above 1.5x. Calibration, Vol3 Interior (ships:
# web 298 MB, Quest APK 275 MB): 1.10 M triangles, 282 draw calls, 208 Mpix of textures after the 2048 cap (77 MB
# of ASTC textures in the APK). Quest triangles/draw calls are the usual Quest 3 guidance for 72 Hz; to be confirmed
# on the headset.
BUDGETS = {
    "quest": {"triangles": 1_000_000, "draw_calls": 400, "texture_mpix": 250.0},
    "web": {"triangles": 2_500_000, "draw_calls": 1500, "texture_mpix": 300.0},
}
BACKDROP_HALF_SIZE_CM = 5000.0      # same rule as the baked-lighting scripts: bigger = sky dome / backdrop
TEXTURE_CAP = 2048                  # max texture size shipped on both targets (device profiles)


def _mesh_components(world):
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            if comp.static_mesh:
                yield actor, comp


def _sections(mesh, mats) -> int:
    """Draw calls of one placed mesh: its LOD0 sections (a material slot without a section draws nothing; Twinmotion
    rocks have 6 slots, 1 used), falling back to the material slots."""
    n = mesh.get_num_sections(0) if hasattr(mesh, "get_num_sections") else 0
    return max(1, n or len(mats))


def _parent_name(mat) -> str:
    m = mat
    while isinstance(m, unreal.MaterialInstance):
        parent = m.get_editor_property("parent")
        if parent is None:
            break
        m = parent
    return m.get_path_name() if m else "?"


def _texture_size(tex) -> tuple[int, int]:
    """Imported (source) size from the asset registry tag "Dimensions" ("4096x4096"). blueprint_get_size_x/y return
    the resident mip when rendering is on (0.1 Mpix measured for Desert's 130 textures), the full size only
    under -nullrhi."""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    for data in reg.get_assets_by_package_name(tex.get_outermost().get_name()):
        dims = str(data.get_tag_value("Dimensions") or "")
        if "x" in dims:
            try:
                w, h = (int(float(v)) for v in dims.split("x")[:2])
                return w, h
            except ValueError:
                pass
    return tex.blueprint_get_size_x(), tex.blueprint_get_size_y()


_TEXTURE_CLASSES = {"Texture2D", "TextureCube", "Texture2DArray", "VolumeTexture"}


def _textures_of(mat) -> list:
    """Textures a material uses, from the asset registry (package dependencies of the material and its parents).
    MaterialEditingLibrary.get_used_textures needs compiled shaders (empty in a commandlet) and base materials only."""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    opts = unreal.AssetRegistryDependencyOptions(include_soft_package_references=False, include_hard_package_references=True,
                                                 include_searchable_names=False, include_soft_management_references=False,
                                                 include_hard_management_references=False)
    out = []
    # Direct: an instance's texture overrides (works right after an import, before the registry knows the new assets).
    m = mat
    while isinstance(m, unreal.MaterialInstance):
        for p in m.get_editor_property("texture_parameter_values") or []:
            tex = p.get_editor_property("parameter_value")
            if tex is not None:
                out.append(tex)
        m = m.get_editor_property("parent")
    seen, todo = set(), [mat.get_outermost().get_name()]
    while todo:
        pkg = todo.pop()
        if pkg in seen or pkg.startswith("/Script/"):
            continue
        seen.add(pkg)
        for data in reg.get_assets_by_package_name(pkg):
            cls = str(data.asset_class_path.asset_name)
            if cls in _TEXTURE_CLASSES:
                tex = data.get_asset()
                if tex is not None:
                    out.append(tex)
                break
            if cls.startswith("Material"):        # Material, MaterialInstanceConstant, MaterialFunction...
                todo += [str(d) for d in (reg.get_dependencies(pkg, opts) or [])]
    return out


def survey(world: unreal.World, top: int = 15, center: unreal.Vector | None = None) -> dict:
    meshes: dict[str, dict] = {}
    materials: dict[str, dict] = {}
    textures: dict[str, dict] = {}
    draw_calls = 0
    draw_calls_quest = 0
    components = 0
    oversized = []
    lo = [1e18] * 3
    hi = [-1e18] * 3
    instanced = 0

    for actor, comp in _mesh_components(world):
        mesh = comp.static_mesh
        n_inst = comp.get_instance_count() if isinstance(comp, unreal.InstancedStaticMeshComponent) else 1
        if isinstance(comp, unreal.InstancedStaticMeshComponent):
            instanced += 1
        components += 1
        path = mesh.get_path_name()
        m = meshes.get(path)
        if m is None:
            nanite = mesh.get_editor_property("nanite_settings")
            lods = mesh.get_num_lods()
            quest_lod = min(max(0, mesh.get_minimum_lod_for_platform("Android")), lods - 1)
            m = meshes[path] = {"mesh": mesh.get_name(), "path": path, "instances": 0, "lods": lods,
                                "tris_lod0": mesh.get_num_triangles(0), "tris_quest": mesh.get_num_triangles(quest_lod),
                                "nanite": bool(nanite.get_editor_property("enabled")),
                                "lightmap_uv": mesh.get_editor_property("light_map_coordinate_index")}
        m["instances"] += n_inst
        # Quest (r.DetailMode=1) doesn't create components marked High/Epic (far scenery, web-only vegetation)
        on_quest = comp.get_editor_property("detail_mode") in (unreal.DetailMode.DM_LOW, unreal.DetailMode.DM_MEDIUM)
        m.setdefault("quest_instances", 0)
        if on_quest:
            m["quest_instances"] += n_inst
        mats = comp.get_materials()
        # one draw call per material slot per component (instanced components draw all their instances at once)
        sections = _sections(mesh, mats)
        draw_calls += sections
        if on_quest:
            draw_calls_quest += sections
        for mat in mats:
            if not mat:
                continue
            key = mat.get_path_name()
            entry = materials.setdefault(key, {"material": key, "parent": _parent_name(mat), "slots": 0})
            entry["slots"] += 1

        origin, extent = actor.get_actor_bounds(False)
        if max(extent.x, extent.y, extent.z) > BACKDROP_HALF_SIZE_CM:
            oversized.append({"actor": actor.get_actor_label(), "mesh": mesh.get_name(),
                              "size_m": round(max(extent.x, extent.y, extent.z) * 2 / 100, 1)})
        else:
            for i, (o, e) in enumerate(((origin.x, extent.x), (origin.y, extent.y), (origin.z, extent.z))):
                lo[i], hi[i] = min(lo[i], o - e), max(hi[i], o + e)

    for key in materials:
        mat = unreal.load_asset(key) if ":" not in key else None   # ":" = a dynamic instance made at load
        if mat is None:
            continue
        for tex in _textures_of(mat):
            tpath = tex.get_path_name()
            if tpath in textures:
                continue
            w, h = _texture_size(tex)
            textures[tpath] = {"texture": tex.get_name(), "w": w, "h": h, "vt": bool(tex.get_editor_property("virtual_texture_streaming"))
                               if hasattr(tex, "virtual_texture_streaming") else False}

    lights = collections.Counter()
    for light in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Light):
        comp = light.get_editor_property("light_component") if hasattr(light, "light_component") else None
        mob = comp.get_editor_property("mobility").name.capitalize() if comp else "?"
        lights[f"{type(light).__name__} ({mob})"] += 1
    for sky in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.SkyLight):
        lights["SkyLight"] += 1
    cameras = [c.get_actor_label() for c in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor)]
    starts = [p.get_actor_label() for p in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.PlayerStart)]

    rows = sorted(meshes.values(), key=lambda m: m["tris_lod0"] * m["instances"], reverse=True)
    tris = sum(m["tris_lod0"] * m["instances"] for m in rows)
    tex_rows = sorted(textures.values(), key=lambda t: t["w"] * t["h"], reverse=True)
    parents = collections.Counter(m["parent"].rsplit("/", 1)[-1] for m in materials.values())
    size_m = [round((hi[i] - lo[i]) / 100, 1) if hi[i] > lo[i] else 0 for i in range(3)]
    stats = {
        "mesh_components": components, "instanced_components": instanced, "unique_meshes": len(rows),
        "triangles_placed": tris, "draw_calls": draw_calls,
        "triangles_quest": sum(m["tris_quest"] * m.get("quest_instances", 0) for m in rows),
        "draw_calls_quest": draw_calls_quest,
        "nanite_meshes": sum(1 for m in rows if m["nanite"]), "meshes_with_lods": sum(1 for m in rows if m["lods"] > 1),
        "meshes_no_lightmap_uv": sum(1 for m in rows if m["lightmap_uv"] == 0),
        "heaviest": [{k: m[k] for k in ("mesh", "instances", "tris_lod0", "lods")} for m in rows[:top]],
        "most_instanced": [{"mesh": m["mesh"], "instances": m["instances"]} for m in
                           sorted(rows, key=lambda m: m["instances"], reverse=True)[:top] if m["instances"] > 1],
        "materials": len(materials), "material_parents": dict(parents.most_common(top)),
        "textures": len(textures),
        "texture_mpix_source": round(sum(t["w"] * t["h"] for t in tex_rows) / 1e6, 1),
        # what ships: both targets cap textures at 2048 (Quest device profile, web quality profile)
        "texture_mpix": round(sum(min(t["w"], TEXTURE_CAP) * min(t["h"], TEXTURE_CAP) for t in tex_rows) / 1e6, 1),
        "textures_over_2k": sum(1 for t in tex_rows if max(t["w"], t["h"]) > 2048),
        "textures_vt": sum(1 for t in tex_rows if t["vt"]),
        "largest_textures": [f"{t['texture']} {t['w']}x{t['h']}" for t in tex_rows[:10]],
        "texture_sizes": [[t["w"], t["h"]] for t in tex_rows],
        "lights": dict(lights), "cameras": cameras, "player_starts": starts,
        "bounds_m": size_m, "oversized": oversized,
    }
    if center is not None:
        stats["around_player"] = around_player(world, center)
        stats["around_player_center"] = [round(center.x), round(center.y), round(center.z)]
    return stats


QUEST_VEG_CULL_CM = 8000      # foliage.MaxEndCullDistance in the Quest device profile (Templates/Android)


def _lod_screen_sizes(mesh, cache: dict) -> list[float]:
    key = mesh.get_path_name()
    if key not in cache:
        sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        if sub is None:
            unreal.load_module("StaticMeshEditor")
            sub = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        cache[key] = list(sub.get_lod_screen_sizes(mesh)) if sub else [1.0]
    return cache[key]


def _quest_veg_cull_cm() -> int:
    """foliage.MaxEndCullDistance of the project's Quest device profile (the AutoPrep plan may change it)."""
    import re
    from pathlib import Path
    ini = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_config_dir())) / "DefaultDeviceProfiles.ini"
    try:
        m = re.search(r"foliage\.MaxEndCullDistance=(\d+)", ini.read_text(encoding="utf-8-sig"))
    except OSError:
        m = None
    return int(m.group(1)) if m else QUEST_VEG_CULL_CM


def scene_model(world: unreal.World, center: unreal.Vector | None = None, zones: dict | None = None,
                texture_sizes: list | None = None) -> dict:
    """The scene as plain data for the estimators (webship/estimate.py, which documents the format): meshes (LOD
    triangles, screen sizes, bounds radius, sections, Quest minimum LOD, Nanite), placed components with every
    instance position, distance to the play box, detail mode, cull distance; textures. JSON-able."""
    from webship import zones as _zones
    cache: dict = {}
    meshes: dict[str, dict] = {}
    comps = []
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        ws_ism = actor.get_class().get_name().startswith("BP_WebShipInstances")
        dist = -1.0
        origin, extent = actor.get_actor_bounds(False)
        size_cm = round(2 * max(extent.x, extent.y, extent.z))
        if zones and not ws_ism:
            dist = round(_zones.distance_cm(origin, extent, zones), 1)
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if not mesh:
                continue
            n_lods = mesh.get_num_lods()
            if n_lods == 0:
                continue   # still building (async compile): skipped rather than crash
            path = mesh.get_path_name()
            if path not in meshes:
                ns = mesh.get_editor_property("nanite_settings")
                nanite = bool(ns.get_editor_property("enabled"))
                tris = [mesh.get_num_triangles(i) for i in range(n_lods)]
                source = tris[0]
                if nanite:
                    source = int(mesh.get_num_nanite_triangles() / max(ns.get_editor_property("keep_percent_triangles"), 1e-6))
                meshes[path] = {"name": mesh.get_name(), "tris": tris, "screen": [round(s, 5) for s in _lod_screen_sizes(mesh, cache)],
                                "radius": round(mesh.get_bounds().sphere_radius, 1), "sections": _sections(mesh, comp.get_materials()),
                                "quest_min_lod": min(max(0, mesh.get_minimum_lod_for_platform("Android")), n_lods - 1),
                                "nanite": nanite, "source_tris": source}
            if isinstance(comp, unreal.InstancedStaticMeshComponent):
                kind = "ism" if ws_ism or not isinstance(comp, unreal.HierarchicalInstancedStaticMeshComponent) else "veg"
                end_cull = comp.get_editor_property("instance_end_cull_distance") or 0
                points = []
                for i in range(comp.get_instance_count()):
                    t = comp.get_instance_transform(i, True)
                    p = t.translation
                    points.append([round(p.x), round(p.y), round(p.z),
                                   round(max(abs(t.scale3d.x), abs(t.scale3d.y), abs(t.scale3d.z)), 3)])
            else:
                kind, end_cull = "single", 0
                s, p = comp.get_world_scale(), comp.get_world_location()
                points = [[round(p.x), round(p.y), round(p.z), round(max(abs(s.x), abs(s.y), abs(s.z)), 3)]]
            entry = {"mesh": path, "kind": kind,
                     "high": comp.get_editor_property("detail_mode") not in (unreal.DetailMode.DM_LOW, unreal.DetailMode.DM_MEDIUM),
                     "end_cull": int(end_cull), "dist": dist, "size": size_cm,
                     "label": actor.get_actor_label(),
                     "mats": "|".join(m.get_path_name() if m else "" for m in comp.get_materials()), "points": points}
            if ws_ism:
                z = actor.get_actor_label().rsplit("_", 1)[-1]
                entry["zone"] = z if z in ("play", "mid", "far") else "play"
            comps.append(entry)
    c = center or unreal.Vector(0, 0, 170)
    from webship import matdedupe
    alias = matdedupe.aliases(matdedupe._world_materials(world))
    return {"center": [round(c.x), round(c.y), round(c.z)], "meshes": meshes, "components": comps,
            "material_alias": alias,
            "textures": texture_sizes or [], "quest_veg_cull_cm": _quest_veg_cull_cm(), "zones": zones}


def camera_ceilings(world: unreal.World, up_m: float = 8.0) -> dict:
    """Share of the cameras with geometry above them within up_m (a line trace up): the strongest interior signal."""
    cams = list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.CameraActor))
    points = [(c.get_actor_label(), c.get_actor_location()) for c in cams]
    source = "cameras"
    if not points:
        # no cameras (SketchUp models often have none): a 3 x 3 grid over the scene at eye height above its floor
        lo, hi = [1e18] * 3, [-1e18] * 3
        for actor, _comp in _mesh_components(world):
            origin, extent = actor.get_actor_bounds(False)
            if max(extent.x, extent.y, extent.z) > BACKDROP_HALF_SIZE_CM:
                continue
            for i, (o, e) in enumerate(((origin.x, extent.x), (origin.y, extent.y), (origin.z, extent.z))):
                lo[i], hi[i] = min(lo[i], o - e), max(hi[i], o + e)
        if hi[0] > lo[0]:
            z = lo[2] + 160.0
            for fx in (0.25, 0.5, 0.75):
                for fy in (0.25, 0.5, 0.75):
                    points.append((f"grid {fx:.2f},{fy:.2f}",
                                   unreal.Vector(lo[0] + fx * (hi[0] - lo[0]), lo[1] + fy * (hi[1] - lo[1]), z)))
            source = "grid (no cameras)"
    # Bounds, not line traces: right after a Datasmith import nothing has simple collision and traces in a commandlet
    # hit nothing at all, not even the floor (SUITE_1, 2026-11-12). A ceiling = a mesh at least 1.5 m wide whose
    # bounds cover the point and start between 0.5 m and up_m above it.
    boxes = []
    for actor, _comp in _mesh_components(world):
        o, e = actor.get_actor_bounds(False)
        if max(e.x, e.y) * 2 >= 150 and max(e.x, e.y, e.z) <= BACKDROP_HALF_SIZE_CM:
            boxes.append((o.x - e.x, o.x + e.x, o.y - e.y, o.y + e.y, o.z - e.z))
    covered = []
    for label, p in points:
        if any(x0 <= p.x <= x1 and y0 <= p.y <= y1 and p.z + 50 <= z0 <= p.z + up_m * 100
               for x0, x1, y0, y1, z0 in boxes):
            covered.append(label)
    return {"cameras": len(cams), "points": len(points), "source": source, "covered": covered,
            "ratio": round(len(covered) / len(points), 2) if points else None}


def around_player(world: unreal.World, center: unreal.Vector) -> dict:
    """Triangles and draw calls drawn around a player standing at `center` (360 degrees, so an upper bound for one
    view), per platform: each placed mesh / instance at the LOD the engine picks for its distance (screen size =
    radius / distance at 90 degrees FOV, compared with the mesh's LOD screen sizes, as in ComputeStaticMeshLOD),
    culled instances left out. Quest: its minimum LOD, components marked High+ not created, vegetation capped by
    the project's foliage.MaxEndCullDistance. Nanite meshes draw their fallback (no LODs).
    Same code as the planner's estimator (estimate.measure on scene_model)."""
    from webship import estimate
    result = estimate.measure(scene_model(world, center))
    return {t: {"triangles": result[t]["triangles"], "draw_calls": result[t]["draw_calls"], "top": result[t]["top"]}
            for t in estimate.TARGETS}


def budget_rows(stats: dict) -> list[tuple[str, str, str, str]]:
    """(target, metric, value, status ok|warn|fail) for the budgets. With an around-player estimate (survey with a
    center), triangles and draw calls are graded on it; otherwise on the placed totals."""
    rows = []
    for target, b in BUDGETS.items():
        ap = (stats.get("around_player") or {}).get(target)
        if ap:
            tris, draws = ap["triangles"], ap["draw_calls"]
        else:
            tris = stats.get("triangles_quest", stats["triangles_placed"]) if target == "quest" else stats["triangles_placed"]
            draws = stats.get("draw_calls_quest", stats["draw_calls"]) if target == "quest" else stats["draw_calls"]
        for metric, value in (("triangles", tris), ("draw_calls", draws),
                              ("texture_mpix", stats["texture_mpix"])):
            limit = b[metric]
            status = "ok" if value <= limit else ("warn" if value <= limit * 1.5 else "fail")
            rows.append((target, metric, f"{value:,} / {limit:,}", status))
    return rows


def to_markdown(stats: dict, title: str) -> str:
    mark = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}
    lines = [f"# {title}", "", "| Target | Metric | Value / budget | |", "| --- | --- | --- | --- |"]
    lines += [f"| {t} | {m} | {v} | {mark[s]} |" for t, m, v, s in budget_rows(stats)]
    ap = stats.get("around_player")
    if ap:
        lines += ["", f"Triangles and draw calls: **around a player at {stats.get('around_player_center')}** (360 degrees, "
                      "LOD by distance, culling, Quest min LOD / 80 m vegetation / far zone off). "
                      f"Placed totals (every instance at LOD0): {stats['triangles_placed']:,} triangles, "
                      f"{stats['draw_calls']:,} draw calls."]
        for platform in ("quest", "web"):
            lines.append(f"- Most triangles around the player, {platform}: "
                         + ", ".join(f"{n} {t:,}" for n, t in ap[platform].get("top", [])))
    lines += ["", f"- Mesh components: {stats['mesh_components']} ({stats['instanced_components']} instanced), "
                  f"unique meshes: {stats['unique_meshes']}, with LODs: {stats['meshes_with_lods']}, "
                  f"Nanite: {stats['nanite_meshes']}, lightmap UV index 0: {stats['meshes_no_lightmap_uv']}",
              f"- Materials: {stats['materials']}; textures: {stats['textures']} "
              f"({stats['texture_mpix_source']} Mpix as authored, {stats['texture_mpix']} Mpix after the 2048 cap, "
              f"{stats['textures_over_2k']} over 2K, {stats['textures_vt']} virtual)",
              f"- Lights: {stats['lights'] or 'none'}",
              f"- Cameras: {len(stats['cameras'])} {stats['cameras'][:10]}; PlayerStarts: {stats['player_starts']}",
              f"- Bounds (m, without backdrops): {stats['bounds_m']}; oversized actors: {stats['oversized'] or 'none'}",
              "", "## Heaviest meshes (triangles x instances)", ""]
    lines += [f"- {m['mesh']}: {m['tris_lod0']:,} tris x {m['instances']} (LODs {m['lods']})" for m in stats["heaviest"]]
    lines += ["", "## Most instanced meshes", ""]
    lines += [f"- {m['mesh']}: {m['instances']}" for m in stats["most_instanced"]] or ["- none"]
    lines += ["", "## Material parents", ""]
    lines += [f"- {p}: {n}" for p, n in stats["material_parents"].items()]
    lines += ["", "## Largest textures", ""] + [f"- {t}" for t in stats["largest_textures"]]
    return "\n".join(lines) + "\n"
