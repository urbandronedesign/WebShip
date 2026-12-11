"""Headless lightmap-UV dump (bake audit v2, step 3: calibration data for bake_rules' overlap measure). Changes nothing.
Writes <Project>/WebShip/reports/uv_dump.json: per mesh
  {path, name, lm_channel, n_uv_sets, res_base, comp_res: [every lightmapped component's resolution],
   build: {min_lightmap_resolution, generate_lightmap_u_vs, src_lightmap_index, dst_lightmap_index} (LOD0),
   lods: [{tris: [[[u, v] x3], ...], pos: [[[x, y, z] x3], ...] (cm, LOD0 only), seconds}]}
for every LOD (render data, the triangles Lightmass is sent), in the mesh's lightmap channel.
WEBSHIP_UV_MESHES = comma-separated mesh names (asset names, e.g. Rock_5,Kids_Game_P7Z); empty = every mesh used by a
lightmapped component of intake.json "map" (large: use names).

UnrealEditor-Cmd <uproject> -run=pythonscript -script=<WebShip>/Tools/editor/ws_uv_dump.py -nullrhi -unattended -nop4
  -nosplash -DisablePlugins=Fab
Log: WEBSHIP_UV_DUMP PASS <n> meshes <path> | WEBSHIP_UV_DUMP FAIL <traceback>
"""

import json
import os
import time
import traceback

import unreal

from webship import intake, vr


def _lightmapped(c) -> bool:
    """bake_rules._lightmapped on a live component: never Movable; instanced always; else unless Force volumetric."""
    if c.get_editor_property("mobility") == unreal.ComponentMobility.MOVABLE:
        return False
    if isinstance(c, unreal.InstancedStaticMeshComponent):
        return True
    return c.get_editor_property("lightmap_type") != unreal.LightmapType.FORCE_VOLUMETRIC


def _res(c, m) -> int:
    if c.get_editor_property("override_light_map_res"):
        return int(c.get_editor_property("overridden_light_map_res"))
    return int(m.get_editor_property("light_map_resolution"))


def _build(m) -> dict:
    try:
        unreal.load_module("StaticMeshEditor")
        s = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem).get_lod_build_settings(m, 0)
        return {k: s.get_editor_property(k) for k in ("min_lightmap_resolution", "generate_lightmap_u_vs",
                                                      "src_lightmap_index", "dst_lightmap_index")}
    except Exception as e:  # noqa: BLE001 - recorded, not fatal
        return {"error": str(e)}


def _lod(m, lod: int, ch: int, with_pos: bool) -> dict:
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    t0 = time.time()
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    read.set_editor_property("lod_index", lod)
    dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        m, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        return {"error": f"copy_mesh_from_static_mesh LOD {lod}: {outcome}"}
    n_sets = q.get_num_uv_sets(dm)
    if ch >= n_sets:
        return {"error": f"LOD {lod}: channel {ch} missing ({n_sets} UV sets)"}
    tris_idx = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
    pos = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1]) if with_pos else None
    tris, ps, bad = [], [], 0
    for t, tri in enumerate(tris_idx):
        u1, u2, u3, ok = q.get_triangle_u_vs(dm, ch, t)
        if not ok:
            bad += 1
            continue
        tris.append([[round(u.x, 6), round(u.y, 6)] for u in (u1, u2, u3)])
        if with_pos:
            ps.append([[round(pos[i].x, 3), round(pos[i].y, 3), round(pos[i].z, 3)] for i in (tri.x, tri.y, tri.z)])
    out = {"tris": tris, "skipped": bad, "seconds": round(time.time() - t0, 3)}
    if with_pos:
        out["pos"] = ps
    try:
        dm.reset()
    except Exception:  # noqa: BLE001
        pass
    return out


try:
    t_all = time.time()
    world = vr.load_map(intake.load_intake()["map"])
    names = {n.strip() for n in os.environ.get("WEBSHIP_UV_MESHES", "").split(",") if n.strip()}
    meshes: dict = {}
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m or not _lightmapped(c) or (names and m.get_name() not in names):
                continue
            e = meshes.setdefault(m.get_path_name(), {"mesh": m, "comp_res": []})
            e["comp_res"].append(_res(c, m))
    out = {}
    for path, e in sorted(meshes.items()):
        m = e["mesh"]
        ch = int(m.get_editor_property("light_map_coordinate_index"))
        out[path] = {"path": path, "name": m.get_name(), "lm_channel": ch,
                     "res_base": int(m.get_editor_property("light_map_resolution")),
                     "comp_res": sorted(e["comp_res"]), "build": _build(m),
                     "lods": [_lod(m, i, ch, i == 0) for i in range(m.get_num_lods())]}
        unreal.log(f"WEBSHIP_UV_DUMP {m.get_name()}: {[len(lo.get('tris', [])) for lo in out[path]['lods']]} tris")
    missing = sorted(names - {v["name"] for v in out.values()})
    folder = os.path.join(os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())),
                          "WebShip", "reports")
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, "uv_dump.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump({"map": intake.load_intake()["map"], "meshes": out, "missing": missing,
                   "seconds": round(time.time() - t_all, 1)}, f, separators=(",", ":"))
    if not out:
        raise RuntimeError(f"no lightmapped mesh matched {sorted(names) or 'the map'}")
    # check the effect: the file is there and every mesh has LOD0 triangles
    with open(dst, encoding="utf-8") as f:
        back = json.load(f)["meshes"]
    empty = [v["name"] for v in back.values() if not v["lods"] or not v["lods"][0].get("tris")]
    if empty:
        raise RuntimeError(f"no LOD0 lightmap triangles read for {empty}")
    unreal.log_warning(f"WEBSHIP_UV_DUMP PASS {len(out)} meshes (missing {missing}) {time.time() - t_all:.0f} s {dst}")
except Exception:
    unreal.log_error("WEBSHIP_UV_DUMP FAIL " + traceback.format_exc().replace("\n", " | "))
