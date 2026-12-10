"""Bake audit: which meshes should stay out of the light bake (lit by the volumetric lightmap instead), and why.

Every rule here is a problem met on a real project (Serre_GRP01, December 2026), where a lightmap cost size and bake
time and still looked wrong:
  vegetation  instanced grass / plants: Lightmass ignores "Force volumetric" on instanced components and gives each
              instance its own lightmap (5 grass components = three 8192 x 8192 atlases, 400 of 555 MB of
              _BuiltData). Advice: Movable (never lightmapped, lit by the volumetric lightmap; a Static sun casts
              no dynamic shadow from it, so it costs nothing at runtime).
  foliage     plants on M_WS_Foliage: their lightmap UVs overlap (trees: up to 83 %).
  small       objects under lighting "volumetric_below_m" (0.6 m): a 10 cm can doesn't need its own lightmap
              (Datasmith gave soda cans 1024 x 1024).
  detailed    dense objects up to person size (over lighting "lightmap_detail_tris_m2" triangles per m2, under
              "lightmap_detail_below_m"): Twinmotion's people. By surface they get 32 x 32 for 40-160 k triangles
              and hundreds of lightmap UV islands: blotchy; bigger maps only sharpened the blotches.
  bad UVs     lightmap UVs overlapping over MAX_OVERLAP, NaN UVs, or a lightmap channel the mesh doesn't have.
  web props   (info) prep's lightmapped instancers (BP_WebShipInstances): their per-instance lightmaps can't be
              exported to the web; the "quest" bake expands them (lighting._expand_instancers).

audit(world, deep=True) -> {"rows": [...], "summary": str, "report": path}. Read-only.
apply(world, rows) -> count: the advised change on each row, one undo step.
Menu: WebShip > Lighting > Bake audit (report + select) / Apply bake audit advice.
"""

from __future__ import annotations

import os
import time

import unreal

from webship import intake as _intake

MAX_OVERLAP = 0.10
CATEGORY_LABEL = {
    "vegetation": "Instanced vegetation",
    "foliage": "Foliage",
    "small": "Small objects",
    "detailed": "Detailed objects (people...)",
    "bad_uvs": "Broken lightmap UVs",
    "web_props": "Lightmapped instancers (web export)",
}


def _cfg() -> dict:
    from webship import lighting
    return {**lighting.DEFAULTS, **(_intake.load_intake().get("lighting") or {})}


def _res(comp) -> int:
    if comp.get_editor_property("override_light_map_res"):
        return comp.get_editor_property("overridden_light_map_res")
    return comp.static_mesh.get_editor_property("light_map_resolution")


def _is_instancer(actor) -> bool:
    return actor.get_class().get_name().startswith("BP_WebShipInstances")


def _uv_problem(mesh, cache: dict) -> str | None:
    """'overlap NN %' / 'NaN UVs' / 'no lightmap UV channel' / None. One check per mesh (cached)."""
    from webship import prep
    key = mesh.get_path_name()
    if key in cache:
        return cache[key]
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    problem = None
    if outcome == unreal.GeometryScriptOutcomePins.SUCCESS:
        ch = mesh.get_editor_property("light_map_coordinate_index")
        n_uv = unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm)
        if ch >= n_uv:
            problem = f"no lightmap UV channel (index {ch}, {n_uv} channels)"
        else:
            try:
                ov = prep.uv_overlap(dm, ch, mesh.get_num_triangles(0), 128)
                if ov > MAX_OVERLAP:
                    problem = f"lightmap UVs overlap {ov:.0%}"
            except ValueError:
                problem = "NaN lightmap UVs"
    cache[key] = problem
    return problem


def audit(world=None, deep: bool = True) -> dict:
    from webship import impostors, lighting
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    cfg = _cfg()
    t0 = time.time()
    area_cache: dict = {}
    uv_cache: dict = {}
    rows: list = []
    kept_texels = 0
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        instancer = _is_instancer(actor)
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m or c.get_editor_property("mobility") == unreal.ComponentMobility.MOVABLE:
                continue
            volumetric = c.get_editor_property("lightmap_type") == unreal.LightmapType.FORCE_VOLUMETRIC
            inst = isinstance(c, unreal.InstancedStaticMeshComponent)
            n = c.get_instance_count() if inst else 1
            res = _res(c)
            texels = n * res * res
            row = {"actor": actor, "component": c, "label": actor.get_actor_label(), "mesh": m.get_name(),
                   "instances": n, "res": res, "texels": texels}
            if inst and not instancer:
                # volumetric is not enough on an instanced component: only Movable keeps it out of Lightmass
                rows.append({**row, "category": "vegetation", "action": "movable",
                             "reason": f"{n} instances, each would get a {res} x {res} lightmap"})
                continue
            if inst and instancer:
                rows.append({**row, "category": "web_props", "action": None,
                             "reason": f"{n} lightmapped copies; the quest bake expands them for the web export"})
                kept_texels += texels
                continue
            if volumetric:
                continue
            _o, extent, _r = unreal.SystemLibrary.get_component_bounds(c)
            size_m = 2 * max(extent.x, extent.y, extent.z) / 100.0
            mats = {impostors._root_name(x) for x in c.get_materials() if x}
            reason, cat = None, None
            if impostors.FOLIAGE_MASTER in mats:
                cat, reason = "foliage", "plant material (overlapping lightmap UVs)"
            elif size_m < cfg["volumetric_below_m"]:
                cat, reason = "small", f"{size_m:.2f} m"
            else:
                area = lighting._surface_m2(m, area_cache)
                dens = m.get_num_triangles(0) / max(area, 1e-3)
                if size_m < cfg.get("lightmap_detail_below_m", 3.0) and dens > cfg.get("lightmap_detail_tris_m2", 1500.0) \
                        and m.get_num_triangles(0) >= cfg.get("lightmap_detail_min_tris", 5000):
                    cat, reason = "detailed", f"{m.get_num_triangles(0):,} triangles, {dens:,.0f} per m2, {size_m:.1f} m"
                elif deep:
                    p = _uv_problem(m, uv_cache)
                    if p:
                        cat, reason = "bad_uvs", p
            if cat:
                rows.append({**row, "category": cat, "action": "volumetric", "reason": reason})
            else:
                kept_texels += texels
    rows.sort(key=lambda r: (r["category"], -r["texels"]))
    saved = sum(r["texels"] for r in rows if r["action"])
    summary = (f"{sum(1 for r in rows if r['action'])} components to keep out of the bake "
               f"({saved / 1e6:.1f} M lightmap texels); {kept_texels / 1e6:.1f} M texels stay baked. "
               f"{time.time() - t0:.0f} s{'' if deep else ' (quick: lightmap UVs not checked)'}.")
    return {"rows": rows, "summary": summary, "report": _write_report(world, rows, summary)}


def _write_report(world, rows: list, summary: str) -> str:
    out = os.path.join(_intake._project_dir(), "WebShip", "reports")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "bake_audit.md")
    lines = [f"# Bake audit: {world.get_path_name().split('.')[0]}", "", time.strftime("%Y-%m-%d %H:%M"), "", summary, ""]
    for cat, label in CATEGORY_LABEL.items():
        sel = [r for r in rows if r["category"] == cat]
        if not sel:
            continue
        advice = {"movable": "make Movable (volumetric lightmap)", "volumetric": "Force volumetric lightmap",
                  None: "information"}[sel[0]["action"]]
        lines += [f"## {label}: {len(sel)} ({advice})", "", "| Actor | Mesh | Why | Lightmap texels |", "| --- | --- | --- | --- |"]
        lines += [f"| {r['label']} | {r['mesh']} | {r['reason']} | {r['texels']:,} |" for r in sel[:200]]
        if len(sel) > 200:
            lines.append(f"| ... {len(sel) - 200} more | | | |")
        lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def select(rows: list) -> int:
    actors = list({r["label"]: r["actor"] for r in rows if r["action"]}.values())
    unreal.get_editor_subsystem(unreal.EditorActorSubsystem).set_selected_level_actors(actors)
    return len(actors)


def apply(world, rows: list) -> int:
    n = 0
    with unreal.ScopedEditorTransaction("WebShip: apply bake audit"):
        for r in rows:
            c = r["component"]
            if r["action"] == "movable":
                c.modify()
                c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
                c.set_mobility(unreal.ComponentMobility.MOVABLE)
                n += 1
            elif r["action"] == "volumetric":
                c.modify()
                c.set_editor_property("lightmap_type", unreal.LightmapType.FORCE_VOLUMETRIC)
                n += 1
    return n
