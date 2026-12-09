"""Vegetation impostors: a few textured cards as the LAST LOD of every heavy plant (Serre_GRP01, 2026-12-09: 109
foliage meshes, the trees 30k-270k triangles each, whose 12% LOD3 still cost 4k-33k triangles at any distance).

For each foliage mesh (a material on M_WS_Foliage) of at least min_tris triangles at LOD0:
  - capture: the mesh alone (show-only list) at a scratch spot far below the scene, seen from `views` horizontal
    directions 180/views degrees apart, ORTHOGRAPHIC and square (the side = the widest silhouette of any view, so all
    cards share one scale). Two captures per view: base color (unlit, linear: written as sRGB for the ColorMap) and
    scene depth (the mask: what the masked leaves really cover, no threshold on colour);
  - textures T_Imp_<mesh>_C (sRGB colour; the empty pixels hold the average leaf colour so mips don't halo dark) and
    T_Imp_<mesh>_M (opacity) in an atlas of `views` tiles, and MI_Imp_<mesh> on M_WS_Foliage (ColorMap, OpacityMap,
    no normal map, low specular);
  - card mesh: one vertical quad per view through the bounds centre, facing that view's camera, UV = its tile
    (UV1 = UV0: tiles don't overlap, so it is also a valid lightmap UV), built with Geometry Script (explicit
    positions: no import axis conventions);
  - appended as the mesh's last LOD (StaticMeshEditorSubsystem.set_lod_from_static_mesh: its material slot
    "WS_Impostor" is added) and switched to beyond switch_radii x the mesh's radius (at least switch_m_min):
    screen size ~ 1.8 R / D (UE: 2 R x max(P[0][0], P[1][1]) / 2D, ~0.89 at 90 degrees, 16:9).
A mesh with a "WS_Impostor" slot already has one: skipped. The web build (glTF) exports LOD0 only: impostors
are for the Unreal targets (Quest, PC/VR).
Needs rendering: headless with -AllowCommandletRendering, without -nullrhi.
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
import time
import zlib

import unreal

from webship import intake as _intake

FOLDER = "/Game/WebShip/Impostors"
SLOT = "WS_Impostor"
FOLIAGE_MASTER = "M_WS_Foliage"
SCRATCH = unreal.Vector(0.0, 0.0, -1_000_000.0)       # 10 km below the scene: nothing else in frame anyway
DEFAULTS = {"min_tris": 5000, "views": 3, "tile_big": 512, "tile_small": 256, "big_radius_cm": 300.0,
            "switch_radii": 12.0, "switch_m_min": 15.0}


def settings() -> dict:
    return {**DEFAULTS, **(_intake.load_intake().get("impostors") or {})}


def _log(report: list, s: str) -> None:
    report.append(s)
    unreal.log("WebShip impostors: " + s)


def _root_name(m):
    while isinstance(m, unreal.MaterialInstance) and m.get_editor_property("parent"):
        m = m.get_editor_property("parent")
    return m.get_name() if m else None


def _mesh_lib():
    from webship import prep
    return prep._mesh_lib()


def _has_impostor(mesh) -> bool:
    return any(str(s.get_editor_property("material_slot_name")) == SLOT for s in mesh.get_editor_property("static_materials"))


def candidates(world, min_tris: int) -> dict:
    """{mesh path: (mesh, placed copies)} of the foliage meshes worth an impostor."""
    found: dict = {}
    for a in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            m = c.static_mesh
            if not m or m.get_path_name().startswith("/Engine/"):
                continue
            if FOLIAGE_MASTER not in {_root_name(x) for x in c.get_materials() if x}:
                continue
            if m.get_num_triangles(0) < min_tris:
                continue
            n = c.get_instance_count() if isinstance(c, unreal.InstancedStaticMeshComponent) else 1
            entry = found.setdefault(m.get_path_name(), [m, 0])
            entry[1] += n
    return {k: tuple(v) for k, v in found.items()}


# --- PNG (no PIL in the editor's Python) ---------------------------------------------------------------------------

def _png(path: str, width: int, height: int, rows: list, channels: int) -> None:
    """rows: `height` bytes objects of width * channels (top row first). channels 1 = grey, 3 = RGB."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    ctype = 0 if channels == 1 else 2
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, ctype, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


_SRGB = bytes(int(round(255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)))
              for x in (i / 4095 for i in range(4096)))


def _to8(v: float) -> int:
    return _SRGB[min(4095, max(0, int(v * 4095 + 0.5)))]


# --- capture -------------------------------------------------------------------------------------------------------

def _finish_loading():
    """Shaders compiled and textures fully streamed before a capture (a commandlet would otherwise draw the default
    material / the lowest mips)."""
    lib = getattr(unreal, "AutomationLibrary", None)
    if lib is not None and hasattr(lib, "finish_loading_before_screenshot"):
        lib.finish_loading_before_screenshot()


def _lod0_bounds(mesh):
    """(centre, half extent) of LOD0 in the mesh's space. The asset's bounds cover every LOD, so a re-bake would
    see the previous cards (square, 4% wider than the plant) and grow each time."""
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    read.set_editor_property("lod_index", 0)
    dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
    if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
        raise RuntimeError(f"{mesh.get_name()}: could not read LOD0")
    box = unreal.GeometryScript_MeshQueries.get_mesh_bounding_box(dm)
    lo, hi = box.min, box.max
    return (lo + hi) * 0.5, (hi - lo) * 0.5


def _views(views: int, extent) -> list:
    """[(yaw degrees, camera direction, right vector)] and the shared square side (cm)."""
    out, side = [], 0.0
    for k in range(views):
        yaw = 180.0 * k / views
        t = math.radians(yaw)
        d = unreal.Vector(math.cos(t), math.sin(t), 0.0)
        r = unreal.Vector(-math.sin(t), math.cos(t), 0.0)
        half_w = abs(extent.x * math.sin(t)) + abs(extent.y * math.cos(t))
        side = max(side, 2 * half_w, 2 * extent.z)
        out.append((yaw, d, r))
    return out, side * 1.04


def _capture(world, actor, comp, rt, source, cam_loc, yaw, side):
    comp.set_editor_property("capture_source", source)
    comp.set_editor_property("texture_target", rt)
    comp.get_owner().set_actor_location_and_rotation(cam_loc, unreal.Rotator(roll=0.0, pitch=0.0, yaw=yaw), False, True)
    comp.set_editor_property("ortho_width", side)
    comp.capture_scene()
    return unreal.RenderingLibrary.read_render_target_raw(world, rt, False)


def bake_one(world, mesh, cfg: dict, report: list) -> dict | None:
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    name = mesh.get_name()
    holder = eas.spawn_actor_from_class(unreal.StaticMeshActor, SCRATCH)
    cap = eas.spawn_actor_from_class(unreal.SceneCapture2D, SCRATCH)
    try:
        smc = holder.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(mesh)
        smc.set_editor_property("forced_lod_model", 1)                  # 1 = LOD0
        holder.set_actor_location(SCRATCH, False, True)
        origin, extent = _lod0_bounds(mesh)
        origin = origin + SCRATCH
        radius = math.sqrt(extent.x ** 2 + extent.y ** 2 + extent.z ** 2)
        tile = cfg["tile_big"] if radius > cfg["big_radius_cm"] else cfg["tile_small"]
        views, side = _views(cfg["views"], extent)
        dist = radius + 1000.0

        comp = cap.get_component_by_class(unreal.SceneCaptureComponent2D)
        comp.set_editor_property("projection_type", unreal.CameraProjectionMode.ORTHOGRAPHIC)
        for prop, value in (("auto_calculate_ortho_planes", False), ("ortho_near_clip_plane", 0.0),
                            ("ortho_far_clip_plane", 2 * dist + 1000.0), ("update_ortho_planes", False)):
            try:
                comp.set_editor_property(prop, value)
            except Exception:  # noqa: BLE001 - not every engine has these (5.4+)
                pass
        comp.set_editor_property("primitive_render_mode", unreal.SceneCapturePrimitiveRenderMode.PRM_USE_SHOW_ONLY_LIST)
        comp.show_only_actor_components(holder, False)
        comp.set_editor_property("capture_every_frame", False)
        comp.set_editor_property("capture_on_movement", False)
        rt_c = unreal.RenderingLibrary.create_render_target2d(world, tile, tile, unreal.TextureRenderTargetFormat.RTF_RGBA16F)
        rt_d = unreal.RenderingLibrary.create_render_target2d(world, tile, tile, unreal.TextureRenderTargetFormat.RTF_RGBA16F)   # R32F: no readback in 5.9
        _finish_loading()

        width = tile * len(views)
        color = [bytearray(width * 3) for _ in range(tile)]
        mask = [bytearray(width) for _ in range(tile)]
        covered, acc = 0, [0.0, 0.0, 0.0]
        max_depth = dist + 2 * radius + 100.0
        for k, (yaw, d, _r) in enumerate(views):
            cam = origin - d * dist
            px_c = _capture(world, holder, comp, rt_c, unreal.SceneCaptureSource.SCS_BASE_COLOR, cam, yaw, side)
            px_d = _capture(world, holder, comp, rt_d, unreal.SceneCaptureSource.SCS_SCENE_DEPTH, cam, yaw, side)
            if len(px_c) != tile * tile or len(px_d) != tile * tile:
                raise RuntimeError(f"{name}: capture read back {len(px_c)} / {len(px_d)} pixels, expected {tile * tile}")
            x0 = k * tile
            for y in range(tile):
                row_c, row_m, base = color[y], mask[y], y * tile
                for x in range(tile):
                    if px_d[base + x].r < max_depth:
                        p = px_c[base + x]
                        i = (x0 + x) * 3
                        row_c[i], row_c[i + 1], row_c[i + 2] = _to8(p.r), _to8(p.g), _to8(p.b)
                        row_m[x0 + x] = 255
                        covered += 1
                        acc[0] += p.r; acc[1] += p.g; acc[2] += p.b
        if covered < 0.002 * width * tile:
            raise RuntimeError(f"{name}: the captures are empty ({covered} pixels covered): nothing rendered")
        fill = bytes(_to8(a / covered) for a in acc)
        for y in range(tile):                                            # empty pixels = the average leaf colour
            row_c, row_m = color[y], mask[y]
            for x in range(width):
                if not row_m[x]:
                    row_c[x * 3:x * 3 + 3] = fill

        tmp = tempfile.mkdtemp(prefix="ws_imp_")
        tex_c = _import_png(os.path.join(tmp, f"T_Imp_{name}_C.png"), width, tile, [bytes(r) for r in color], 3, True)
        tex_m = _import_png(os.path.join(tmp, f"T_Imp_{name}_M.png"), width, tile, [bytes(r) for r in mask], 1, False)
        mi = _material(name, tex_c, tex_m)
        cards = _card_mesh(name, mesh, origin - SCRATCH, views, side, tile, mi)
        coverage = covered / (width * tile)
    finally:
        eas.destroy_actor(cap)
        eas.destroy_actor(holder)

    lib = _mesh_lib()
    sizes = list(lib.get_lod_screen_sizes(mesh))
    dest, replaced = _target_lod(mesh, len(views))
    replaced_tris = mesh.get_num_triangles(dest) if replaced else None
    # reuse slots: the cards' material MI_Imp_<mesh> maps onto an existing WS_Impostor slot on a re-bake
    lod = lib.set_lod_from_static_mesh(mesh, dest, cards, 0, True)
    if lod < 0 or not _has_impostor(mesh):
        raise RuntimeError(f"{name}: set_lod_from_static_mesh failed ({lod})")
    lod = dest
    # LODs after a collapsed one become cards too (StaticMesh.set_num_source_models doesn't rebuild the render data
    # from Python: the LOD count stayed). Same cards, smaller screen size: never visibly different.
    for i in range(dest + 1, mesh.get_num_lods()):
        lib.set_lod_from_static_mesh(mesh, i, cards, 0, True)
    switch_cm = max(cfg["switch_m_min"] * 100.0, cfg["switch_radii"] * radius)
    if replaced and dest < len(sizes):
        screen = sizes[dest]                         # the switch the scene already had, to a LOD worth looking at
    else:
        screen = min(1.8 * radius / switch_cm, (sizes[dest - 1] if 0 < dest <= len(sizes) else 1.0) * 0.9)
    switch_cm = 1.8 * radius / max(screen, 1e-4)
    new_sizes = (sizes + [screen] * mesh.get_num_lods())[:mesh.get_num_lods()]
    new_sizes[dest] = screen
    for i in range(dest + 1, len(new_sizes)):
        new_sizes[i] = new_sizes[i - 1] * 0.8
    lib.set_lod_screen_sizes(mesh, new_sizes)
    unreal.EditorAssetLibrary.save_loaded_asset(mesh, False)
    unreal.EditorAssetLibrary.delete_asset(cards.get_path_name())       # its data now lives in the mesh's LOD
    return {"mesh": name, "lod": lod, "tris_last": mesh.get_num_triangles(max(0, lod - 1)), "views": len(views),
            "tile": tile, "switch_m": round(switch_cm / 100, 1), "screen": round(screen, 4),
            "coverage": round(coverage, 2), "radius_m": round(radius / 100, 1), "replaced_tris": replaced_tris}


COLLAPSED_TRIS = 200                 # an automatic LOD this small is a blob, not a plant (Growth_*: 36 triangles)
COLLAPSED_SHARE = 0.005


def _impostor_lod(mesh, views: int) -> int:
    """Index of the LOD that is our cards (2 triangles per view, mesh has the WS_Impostor slot), else -1."""
    if not _has_impostor(mesh):
        return -1
    for i in range(mesh.get_num_lods() - 1, 0, -1):
        if mesh.get_num_triangles(i) == 2 * views:
            return i
    return -1


def _target_lod(mesh, views: int) -> tuple[int, bool]:
    """(LOD index for the cards, True if it replaces an existing LOD): the first collapsed LOD (an earlier
    impostor counts: re-baked in place) (Serre_GRP01: prep's 12% LOD3 of a 157k-triangle tree had 36 triangles and showed
    from ~45 m), else a new last LOD."""
    lod0 = mesh.get_num_triangles(0)
    for i in range(1, mesh.get_num_lods()):
        if mesh.get_num_triangles(i) < max(COLLAPSED_TRIS, COLLAPSED_SHARE * lod0):
            return i, True
    return mesh.get_num_lods(), False


def _import_png(path: str, width: int, height: int, rows: list, channels: int, srgb: bool):
    _png(path, width, height, rows, channels)
    name = os.path.splitext(os.path.basename(path))[0]
    task = unreal.AssetImportTask()
    for k, v in (("filename", path), ("destination_path", FOLDER), ("destination_name", name),
                 ("automated", True), ("replace_existing", True), ("save", False)):
        task.set_editor_property(k, v)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    tex = unreal.load_asset(f"{FOLDER}/{name}")
    if tex is None:
        raise RuntimeError(f"could not import {path}")
    tex.set_editor_property("srgb", srgb)
    tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    return tex


def _material(name: str, tex_c, tex_m):
    mel = unreal.MaterialEditingLibrary
    path = f"{FOLDER}/MI_Imp_{name}"
    mi = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else \
        unreal.AssetToolsHelpers.get_asset_tools().create_asset(f"MI_Imp_{name}", FOLDER, unreal.MaterialInstanceConstant,
                                                                unreal.MaterialInstanceConstantFactoryNew())
    mel.set_material_instance_parent(mi, unreal.load_asset(f"/Game/WebShip/Materials/{FOLIAGE_MASTER}"))
    mel.set_material_instance_texture_parameter_value(mi, "ColorMap", tex_c)
    mel.set_material_instance_texture_parameter_value(mi, "OpacityMap", tex_m)
    for p, v in (("NormalMapAmount", 0.0), ("SpecularAmount", 0.2), ("RoughnessAmount", 1.0), ("MetallicAmount", 0.0)):
        mel.set_material_instance_scalar_parameter_value(mi, p, v)
    mel.update_material_instance(mi)
    unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
    return mi


def _card_mesh(name: str, mesh, centre, views: list, side: float, tile: int, mi):
    """One vertical quad per view, in the mesh's own space, through its bounds centre, facing the camera of that view.
    Triangles wound so Geometry Script's normal ((v1-v0) x (v2-v0)) points back at the camera."""
    gs_edit, gs_uv = unreal.GeometryScript_MeshEdits, unreal.GeometryScript_UVs
    dm = unreal.DynamicMesh()
    gs_uv.set_num_uv_sets(dm, 2)
    h = side / 2
    up = unreal.Vector(0, 0, 1)
    n = len(views)
    inset = 0.5 / (tile * n)
    for k, (_yaw, _d, r) in enumerate(views):
        tl = centre - r * h + up * h
        tr = centre + r * h + up * h
        br = centre + r * h - up * h
        bl = centre - r * h - up * h
        ids = []
        for p in (tl, tr, br, bl):
            res = gs_edit.add_vertex_to_mesh(dm, p)
            ids.append(res[1] if isinstance(res, tuple) else res)
        u0, u1 = k / n + inset, (k + 1) / n - inset
        uv = {0: unreal.Vector2D(u0, 0.0 + 0.5 / tile), 1: unreal.Vector2D(u1, 0.5 / tile),
              2: unreal.Vector2D(u1, 1.0 - 0.5 / tile), 3: unreal.Vector2D(u0, 1.0 - 0.5 / tile)}
        for a, b, c in ((0, 2, 3), (0, 1, 2)):                          # TL, BR, BL and TL, TR, BR
            res = gs_edit.add_triangle_to_mesh(dm, unreal.IntVector(ids[a], ids[b], ids[c]))
            tri = res[1] if isinstance(res, tuple) else res
            t = unreal.GeometryScriptUVTriangle()
            t.set_editor_property("uv0", uv[a]); t.set_editor_property("uv1", uv[b]); t.set_editor_property("uv2", uv[c])
            for channel in (0, 1):
                gs_uv.set_mesh_triangle_u_vs(dm, channel, tri, t)
    unreal.GeometryScript_Normals.set_per_vertex_normals(dm)
    opts = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
    for prop, value in (("enable_recompute_normals", False), ("enable_recompute_tangents", True),
                        ("enable_nanite", False), ("enable_collision", False)):
        try:
            opts.set_editor_property(prop, value)
        except Exception:  # noqa: BLE001
            pass
    path = f"{FOLDER}/SM_ImpCards_{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        unreal.EditorAssetLibrary.delete_asset(path)
    res = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(dm, path, opts)
    cards = res[0] if isinstance(res, tuple) else res
    if not isinstance(cards, unreal.StaticMesh):
        raise RuntimeError(f"{name}: card mesh not created ({res})")
    mats = cards.get_editor_property("static_materials")
    slot = unreal.StaticMaterial()
    slot.set_editor_property("material_interface", mi)
    slot.set_editor_property("material_slot_name", SLOT)
    if mats:
        mats[0] = slot
    else:
        mats = [slot]
    cards.set_editor_property("static_materials", mats)
    return cards


def run(world=None, only: list | None = None, force: bool = False) -> dict:
    """force: re-bake meshes that already have impostor cards."""
    cfg = settings()
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    unreal.SystemLibrary.execute_console_command(None, "Editor.AsyncStaticMeshCompilation 0")
    report: list = []
    done, skipped, failed = [], [], []
    cands = candidates(world, cfg["min_tris"])
    _log(report, f"{len(cands)} foliage meshes of {cfg['min_tris']:,}+ triangles")
    for path, (mesh, copies) in sorted(cands.items(), key=lambda kv: -kv[1][0].get_num_triangles(0) * kv[1][1]):
        if only and mesh.get_name() not in only:
            continue
        if not force and _impostor_lod(mesh, cfg["views"]) > 0:
            skipped.append(mesh.get_name())
            continue
        t0 = time.time()
        try:
            r = bake_one(world, mesh, cfg, report)
            r["copies"] = copies
            done.append(r)
            _log(report, f"{r['mesh']} (x{copies}, {r['radius_m']} m): impostor LOD{r['lod']} ({r['views']} cards, "
                         f"{r['tile']} px tiles, {r['coverage']:.0%} covered) beyond {r['switch_m']} m "
                         f"(screen {r['screen']})" + (f", replacing a {r['replaced_tris']:,}-triangle LOD" if r["replaced_tris"] else "")
                         + f"; the LOD before it: {r['tris_last']:,} triangles [{time.time() - t0:.0f} s]")
        except Exception as e:  # noqa: BLE001 - one bad mesh doesn't stop the others; listed in the report
            failed.append(mesh.get_name())
            _log(report, f"FAILED {mesh.get_name()}: {e}")
    if skipped:
        _log(report, f"{len(skipped)} already had an impostor: " + ", ".join(skipped[:20]))
    data = _intake.load_intake()
    data.setdefault("steps", {})["impostors"] = {"done": time.strftime("%Y-%m-%d %H:%M"), "made": len(done),
                                                 "failed": failed}
    _intake.save_intake(data)
    path = _intake.write_report("impostors", "# Vegetation impostors\n\n" + "\n".join(f"- {r}" for r in report) + "\n")
    return {"done": done, "skipped": skipped, "failed": failed, "report": path, "lines": report}
