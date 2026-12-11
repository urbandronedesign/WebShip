"""HDRI daylight for baked interiors (SUITE_1, 2026-11-13: a lamp-less interior lit by the engine sky sphere was black).

apply(world, hdr_path, exposure_bias):
- imports the equirectangular .hdr as a TextureCube /Game/WebShip/Lighting/HDRI_<name>;
- sky dome WS_HDRISky: engine sphere, 1 km radius, Movable (kept out of Lightmass), unlit two-sided material
  M_WS_HDRISky sampling the cube with the view direction (same mapping as the sky light: they line up);
  removes the engine sky sphere (WS_SkySphere);
- WS_SkyLight: source = that cubemap (stays Static: baked);
- WS_Sun: rotated to the HDRI's sun (`Tools/hdri_sun.py` writes <hdr>.json; UE's long-lat mapping);
- the sky turned about the vertical by one number, `turn` (rotation_for decides it, in this order: intake "lighting"
  "hdri_rotation_deg" set by hand; a Twinmotion sky dome's own angle when the extracted Twinmotion HDRI is the sky,
  webship/tm_hdri.py; the turn that puts the HDRI's sun under WS_Sun's aim, sun.hdri_rotation; else 0). Positive = the
  HDRI's sun moves to a larger UE yaw. The dome (M_WS_HDRISky "Rotation" = turn), the sky light (source_cubemap_angle
  = -turn: UE's copy shader turns the OTHER way, see apply) and the HDRI-aimed suns (yaw + turn) all move together;
- Lightmass Portals (WS_Portal_*) on the openings of the building's outer walls (wall_openings: empty or glazed
  holes in each side of its box);
- manual exposure bias on the WebShip post-process.
Every actor change is one undo step; nothing is saved. Then bake (Build > Build Lighting Only, Production).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import unreal

LIGHTING_DIR = "/Game/WebShip/Lighting"
DOME_LABEL = "WS_HDRISky"
PORTAL_PREFIX = "WS_Portal_"
DOME_RADIUS_M = 1000.0
GLASS_MASTER = "M_WS_Glass"
PORTAL_NEAR_OUTSIDE_CM = 80.0     # glass this close to the building's outer box counts as a window
PORTAL_MIN_AREA_M2 = 0.2
CLUSTER_CM = 30.0


def _log(report: list, s: str) -> None:
    report.append(s)
    unreal.log("WebShip HDRI: " + s)


def _actors(world, cls):
    # never an effect's own light or NiagaraActor (effects.is_fx): not a lamp of the scene, never baked or grouped
    from webship import effects
    return [a for a in unreal.GameplayStatics.get_all_actors_of_class(world, cls) if not effects.is_fx(a)]


def import_cube(hdr_path: Path, report: list, reuse: bool = False):
    """reuse: an existing cube of that name is used as is (the lighting scenarios, light_layers.scenario_state: a
    re-import would touch the asset the real map's sky light is built from)."""
    name = "HDRI_" + hdr_path.stem.replace("-", "_")
    if reuse and unreal.EditorAssetLibrary.does_asset_exist(f"{LIGHTING_DIR}/{name}"):
        cube = unreal.load_asset(f"{LIGHTING_DIR}/{name}")
        if isinstance(cube, unreal.TextureCube):
            _log(report, f"cubemap {cube.get_path_name()} (already imported)")
            return cube
    task = unreal.AssetImportTask()
    for k, v in (("filename", str(hdr_path)), ("destination_path", LIGHTING_DIR), ("destination_name", name),
                 ("automated", True), ("replace_existing", True), ("save", True)):
        task.set_editor_property(k, v)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    cube = unreal.load_asset(f"{LIGHTING_DIR}/{name}")
    if not isinstance(cube, unreal.TextureCube):
        raise RuntimeError(f"{hdr_path.name} imported as {type(cube).__name__}, expected a TextureCube")
    _log(report, f"imported {hdr_path.name} as cubemap {cube.get_path_name()}")
    return cube


def default_hdr() -> Path:
    return Path(__file__).resolve().parents[3] / "Templates" / "HDRI" / "kloofendal_48d_partly_cloudy_puresky_2k.hdr"


def resolve_hdr(hdr, project_dir: str | None = None):
    """intake "lighting" "hdri" -> a file path: absolute stays; relative is the project folder's when the file is there
    (webship/tm_hdri.py stores WebShip/hdri/<name>.hdr relative, so a moved project keeps its sky), else a preset's
    file name in the plugin's Templates/HDRI. None / True (the default sky) -> None."""
    import os
    if not isinstance(hdr, str) or not hdr:
        return None
    if os.path.isabs(hdr):
        return hdr
    if project_dir is None:
        from webship import intake
        project_dir = intake._project_dir()
    mine = os.path.join(project_dir, hdr)
    return mine if os.path.isfile(mine) else str(default_hdr().parent / hdr)


def sidecar(hdr_path: str | Path | None = None) -> dict:
    """The HDRI's sun as Tools/hdri_sun.py wrote it (<hdr>.json: u, v, elevation, azimuth, sun_yaw, sun_pitch)."""
    hdr = Path(hdr_path) if hdr_path else default_hdr()
    return json.loads(hdr.with_suffix(".json").read_text(encoding="utf-8"))


def ensure_sidecar(hdr_path: str | Path) -> dict:
    """The sidecar of a .hdr, written first when it is missing (Tools/hdri_sun.py's analysis, loaded from the repo:
    the presets and the Twinmotion sky bring theirs; a custom file the user picked does not). Raises RuntimeError saying
    why the sun cannot be found (not a Radiance RGBE file, a folder that cannot be written)."""
    import importlib.util
    hdr = Path(hdr_path)
    side = hdr.with_suffix(".json")
    if not side.is_file():
        tool = Path(__file__).resolve().parents[5] / "Tools" / "hdri_sun.py"
        if not tool.is_file():
            raise RuntimeError(f"{hdr.name} has no sun file ({side.name}) and Tools/hdri_sun.py is not here to make one")
        spec = importlib.util.spec_from_file_location("ws_hdri_sun", tool)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        try:
            info = mod.analyze(hdr)
            side.write_text(json.dumps(info, indent=1), encoding="utf-8")
        except (ValueError, IndexError, OSError) as e:
            raise RuntimeError(f"cannot find the sun in {hdr.name} ({e}): it must be an equirectangular Radiance .hdr, "
                               f"and {side.parent} writable") from e
    return sidecar(hdr)


def rotation_for(hdr_path: str | Path | None, rotation_deg: float | None = None, aim: tuple | None = None,
                 twinmotion_angle: float | None = None):
    """(degrees to turn the sky, note) for apply(), the ONE place that decides it: the explicit rotation_deg when given
    (intake "hdri_rotation_deg", by hand), else twinmotion_angle (a Twinmotion sky dome's mSkyDomeAngle / mBackdropAngle,
    passed only while the extracted Twinmotion HDRI is the sky: lighting.sky_turn_args), else the turn that puts the
    HDRI's sun under `aim` = (pitch, yaw) of the sun light (sun.hdri_rotation), else (0.0, ""). The note names the
    elevation gap that turning cannot close. Pure but for reading the sidecar."""
    from webship import sun
    if rotation_deg is not None:
        return float(rotation_deg), f"sky turned {float(rotation_deg):+.1f} deg (hdri_rotation_deg)"
    if twinmotion_angle is not None:
        # ASSUMED (no scene uses its HDRI yet, Docs/TWINMOTION_FIDELITY.md item 9): Twinmotion, a UE application, turns
        # its dome like UE's sky light SourceCubemapAngle, which moves the sky to a SMALLER yaw: so the turn is -angle
        turn = -float(twinmotion_angle)
        return turn, f"sky turned {turn:+.1f} deg (Twinmotion sky angle {float(twinmotion_angle):g})"
    info = sidecar(hdr_path)
    if aim is None:
        return 0.0, ""
    rot = round(sun.hdri_rotation(aim[1], info["azimuth"]), 3)
    gap = (-aim[0]) - info["elevation"]
    return rot, (f"sky turned {rot:+.1f} deg so its sun (azimuth {info['azimuth']:.1f}) meets the sun's "
                 f"({(aim[1] + 180.0) % 360.0:.1f}); elevations differ by {gap:+.1f} deg (the HDRI's {info['elevation']:.1f}, "
                 f"the sun's {-aim[0]:.1f}): turning cannot close that")


def build_dome_material(cube, report: list, name: str = "M_WS_HDRISky", rotation_deg: float = 0.0):
    """name: another asset for a map copy with another sky (the lighting scenarios): the cube is the material's default
    texture, so rebuilding the shared M_WS_HDRISky would change the real map's dome too. rotation_deg: the scalar
    parameter "Rotation", the sky turned about the vertical so its content moves to a larger yaw (the lookup direction is
    turned the other way)."""
    mel = unreal.MaterialEditingLibrary
    path = f"{LIGHTING_DIR}/{name}"
    mat = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
    if mat is None:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, LIGHTING_DIR, unreal.Material,
                                                                      unreal.MaterialFactoryNew())
    else:
        mel.delete_all_material_expressions(mat)
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("two_sided", True)
    cam = mel.create_material_expression(mat, unreal.MaterialExpressionCameraVectorWS, -900, 0)
    neg = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -700, 0)
    neg.set_editor_property("const_b", -1.0)                 # camera vector points to the camera: flip it
    mel.connect_material_expressions(cam, "", neg, "A")
    # the sky turned by Rotation degrees: sample at the view direction turned by -Rotation about Z. With c = cos, s = sin:
    # x' = x c + y s, y' = -x s + y c, z' = z (period 360: the Sine / Cosine nodes take degrees)
    rot = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -900, 300)
    rot.set_editor_property("parameter_name", "Rotation")
    rot.set_editor_property("default_value", float(rotation_deg))
    cos_n = mel.create_material_expression(mat, unreal.MaterialExpressionCosine, -700, 300)
    sin_n = mel.create_material_expression(mat, unreal.MaterialExpressionSine, -700, 400)
    for n in (cos_n, sin_n):
        n.set_editor_property("period", 360.0)
        mel.connect_material_expressions(rot, "", n, "")
    comps = []
    for i, ch in enumerate(("R", "G", "B")):
        m = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, -650, -200 + 100 * i)
        for c in ("r", "g", "b", "a"):                  # every channel explicitly: a new mask starts as R + G
            m.set_editor_property(c, c == ch.lower())
        mel.connect_material_expressions(neg, "", m, "")
        comps.append(m)

    def combine(a, an, b, bn, sign):
        ma = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -550, 0)
        mb = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -550, 100)
        mel.connect_material_expressions(a, "", ma, "A")
        mel.connect_material_expressions(an, "", ma, "B")
        mel.connect_material_expressions(b, "", mb, "A")
        mel.connect_material_expressions(bn, "", mb, "B")
        if sign < 0:
            mb2 = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -500, 100)
            mb2.set_editor_property("const_b", -1.0)
            mel.connect_material_expressions(mb, "", mb2, "A")
            mb = mb2
        add = mel.create_material_expression(mat, unreal.MaterialExpressionAdd, -450, 50)
        mel.connect_material_expressions(ma, "", add, "A")
        mel.connect_material_expressions(mb, "", add, "B")
        return add
    new_x = combine(comps[0], cos_n, comps[1], sin_n, +1)        # x c + y s
    new_y = combine(comps[1], cos_n, comps[0], sin_n, -1)        # y c - x s
    xy = mel.create_material_expression(mat, unreal.MaterialExpressionAppendVector, -400, 0)
    mel.connect_material_expressions(new_x, "", xy, "A")
    mel.connect_material_expressions(new_y, "", xy, "B")
    xyz = mel.create_material_expression(mat, unreal.MaterialExpressionAppendVector, -350, 0)
    mel.connect_material_expressions(xy, "", xyz, "A")
    mel.connect_material_expressions(comps[2], "", xyz, "B")
    tex = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSampleParameterCube, -500, 0)
    tex.set_editor_property("parameter_name", "HDRI")
    tex.set_editor_property("texture", cube)
    mel.connect_material_expressions(xyz, "", tex, "UVs")
    inten = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, -500, 250)
    inten.set_editor_property("parameter_name", "Intensity")
    inten.set_editor_property("default_value", 1.0)
    mul = mel.create_material_expression(mat, unreal.MaterialExpressionMultiply, -250, 0)
    mel.connect_material_expressions(tex, "RGB", mul, "A")
    mel.connect_material_expressions(inten, "", mul, "B")
    mel.connect_material_property(mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    # UE logs a broken graph as a Warning ("Failed to compile Material ... Default Material will be used") and the dome
    # then renders the default grid: scan the log as materials.build_masters does (a ComponentMask left at its default
    # R + G did exactly that, 2026-12-11), and read the parameter back (an unused or broken one reads 0)
    import os
    from webship import materials
    log = materials._log_path()
    start = os.path.getsize(log) if os.path.exists(log) else 0
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            f.seek(start)
            bad = [l.strip() for l in f.read().splitlines() if "Failed to compile Material" in l and f"/{name}." in l]
        if bad:
            raise RuntimeError(f"{path} failed to compile: {bad[0]}")
    got = mel.get_material_default_scalar_parameter_value(mat, "Rotation")
    if abs(got - float(rotation_deg)) > 1e-3:
        raise RuntimeError(f"{path}: Rotation reads {got}, expected {rotation_deg} (the rotation graph did not build)")
    _log(report, f"sky dome material {path} (unlit, view-direction cubemap, Rotation {float(rotation_deg):+.1f} deg)")
    return mat


def remove(world, report: list, sun: tuple | None = None) -> bool:
    """The engine sky again: undo apply() when the lighting no longer wants an HDRI (panel Lighting card, "Engine sky").
    Deletes the sky dome WS_HDRISky (the dome's material and the cube asset stay on disk, unused), points the sky lights
    back at the scene capture with no cubemap turn, restores the engine sky sphere (WS_SkySphere, linked to WS_Sun) that
    apply() removed, and aims the WS_ suns at `sun` = (pitch, yaw) when given (apply() had aimed them at the HDRI's).
    Exposure is not touched: lighting._post_process sets the intake's before this runs. One undo step. Returns whether
    there was a dome to remove (a map that never had an HDRI is left alone)."""
    domes = [a for a in _actors(world, unreal.Actor) if a.get_actor_label() == DOME_LABEL]
    if not domes:
        return False
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    with unreal.ScopedEditorTransaction("WebShip: engine sky (remove HDRI)"):
        for a in domes:
            eas.destroy_actor(a)
        _log(report, f"removed the sky dome {DOME_LABEL}")
        for sky in _actors(world, unreal.SkyLight):
            sc = sky.get_component_by_class(unreal.SkyLightComponent)
            sky.modify()
            sc.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_CAPTURED_SCENE)
            sc.set_editor_property("cubemap", None)
            sc.set_editor_property("source_cubemap_angle", 0.0)
            sc.recapture_sky()
            _log(report, f"{sky.get_actor_label()}: captured scene again (no cubemap)")
        suns = [a for a in _actors(world, unreal.DirectionalLight) if a.get_actor_label().startswith("WS_")]
        if sun is not None:
            for s in suns:
                s.modify()
                s.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=sun[0], yaw=sun[1]), False)
        from webship import lighting
        lighting.restore_sky_sphere(world, suns[0] if suns else None, report)
    return True


def _house_box(world):
    lo, hi = [1e18, 1e18, 1e18], [-1e18, -1e18, -1e18]
    for a in _actors(world, unreal.StaticMeshActor):
        o, e = a.get_actor_bounds(False)
        if max(e.x, e.y, e.z) > 25000 or e.x + e.y + e.z <= 0:
            continue
        for i, (c, x) in enumerate(((o.x, e.x), (o.y, e.y), (o.z, e.z))):
            lo[i], hi[i] = min(lo[i], c - x), max(hi[i], c + x)
    return lo, hi


def _is_glass(material) -> bool:
    m = material
    while isinstance(m, unreal.MaterialInstance) and m.get_editor_property("parent"):
        m = m.get_editor_property("parent")
    return m is not None and m.get_name() == GLASS_MASTER


WALL_CELL_CM = 10.0
WALL_NEAR_CM = 60.0               # triangles within this of a side of the building's box belong to that wall


def wall_openings(world, report: list) -> list:
    """Windows = holes in the building's outer walls. Each side of the building's box (x-, x+, y-, y+, roof) is
    rasterized (10 cm) from every triangle lying within WALL_NEAR_CM of it, opaque or glass; window glass counts as an
    opening (light goes through). Openings = connected glass/empty regions that don't touch the edge of the face (the
    edge = outside an L-shaped footprint). SUITE_1: its glass-object search found showers and partitions, while the
    real daylight comes through a 4 m unglazed opening; sides of an L-shape's notch are not covered."""
    from webship import start as _start
    q, lists = unreal.GeometryScript_MeshQueries, unreal.GeometryScript_List
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    lo, hi = _house_box(world)
    g_cm = WALL_CELL_CM
    faces = []
    for ax, val, name in ((0, lo[0], "x-"), (0, hi[0], "x+"), (1, lo[1], "y-"), (1, hi[1], "y+"), (2, hi[2], "roof")):
        a1, a2 = [i for i in range(3) if i != ax]
        n1, n2 = int((hi[a1] - lo[a1]) / g_cm) + 1, int((hi[a2] - lo[a2]) / g_cm) + 1
        faces.append({"ax": ax, "val": val, "name": name, "a1": a1, "a2": a2, "n1": n1, "n2": n2,
                      "solid": bytearray(n1 * n2), "glass": bytearray(n1 * n2)})
    for mesh, t in _start._mesh_placements(world):
        dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
            mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
        if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
            continue
        glass_ids = {i for i, m in enumerate(mesh.get_editor_property("static_materials"))
                     if _is_glass(m.get_editor_property("material_interface"))}
        ids = lists.convert_index_list_to_array(unreal.GeometryScript_Materials.get_all_triangle_material_i_ds(dm)[1])
        xf = _start._transform_fn(t)
        w = [xf((v.x, v.y, v.z)) for v in lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])]
        for tri, mid in zip(lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1]), ids):
            pa, pb, pc = w[tri.x], w[tri.y], w[tri.z]
            for f in faces:
                ax, val, a1, a2, n1 = f["ax"], f["val"], f["a1"], f["a2"], f["n1"]
                if max(abs(pa[ax] - val), abs(pb[ax] - val), abs(pc[ax] - val)) > WALL_NEAR_CM:
                    continue
                grid = f["glass"] if mid in glass_ids else f["solid"]
                ext = max(max(pa[a1], pb[a1], pc[a1]) - min(pa[a1], pb[a1], pc[a1]),
                          max(pa[a2], pb[a2], pc[a2]) - min(pa[a2], pb[a2], pc[a2]))
                n = max(1, int(ext / (g_cm / 2)) + 1)
                for i in range(n + 1):
                    for j in range(n + 1 - i):
                        u, v = i / n, j / n
                        c1 = int((pa[a1] + (pb[a1] - pa[a1]) * u + (pc[a1] - pa[a1]) * v - lo[a1]) / g_cm)
                        c2 = int((pa[a2] + (pb[a2] - pa[a2]) * u + (pc[a2] - pa[a2]) * v - lo[a2]) / g_cm)
                        if 0 <= c1 < n1 and 0 <= c2 < f["n2"]:
                            grid[c2 * n1 + c1] = 1
    boxes = []
    for f in faces:
        n1, n2, solid = f["n1"], f["n2"], f["solid"]
        seen = bytearray(n1 * n2)
        for start in range(n1 * n2):
            if solid[start] or seen[start]:
                continue
            stack, cells, edge = [start], [], False
            seen[start] = 1
            while stack:
                k = stack.pop()
                cells.append(k)
                k1, k2 = k % n1, k // n1
                if k1 in (0, n1 - 1) or k2 in (0, n2 - 1):
                    edge = True
                for d1, d2 in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    m1, m2 = k1 + d1, k2 + d2
                    if 0 <= m1 < n1 and 0 <= m2 < n2:
                        m = m2 * n1 + m1
                        if not solid[m] and not seen[m]:
                            seen[m] = 1
                            stack.append(m)
            area = len(cells) * g_cm * g_cm / 1e4
            if edge or area < PORTAL_MIN_AREA_M2:
                continue
            c1s, c2s = [k % n1 for k in cells], [k // n1 for k in cells]
            bmin, bmax = [0.0] * 3, [0.0] * 3
            bmin[f["ax"]], bmax[f["ax"]] = f["val"] - WALL_NEAR_CM / 2, f["val"] + WALL_NEAR_CM / 2
            bmin[f["a1"]], bmax[f["a1"]] = lo[f["a1"]] + min(c1s) * g_cm, lo[f["a1"]] + (max(c1s) + 1) * g_cm
            bmin[f["a2"]], bmax[f["a2"]] = lo[f["a2"]] + min(c2s) * g_cm, lo[f["a2"]] + (max(c2s) + 1) * g_cm
            glazed = sum(f["glass"][k] for k in cells) * 100 // len(cells)
            boxes.append((bmin, bmax, round(area, 2)))
            _log(report, f"opening in the {f['name']} wall: {round(area, 2)} m2 ({glazed}% glazed), "
                         f"{[round(x) for x in bmin]} .. {[round(x) for x in bmax]}")
    if not boxes:
        _log(report, "no opening found in the outer walls: daylight can't come in, the interior needs lamps")
    return boxes


def window_boxes(world, report: list) -> list:
    """(Unused: found showers and partitions on SUITE_1; see wall_openings.) Boxes of glass triangles, clustered."""
    q = unreal.GeometryScript_MeshQueries
    lists = unreal.GeometryScript_List
    read = unreal.GeometryScriptMeshReadLOD()
    read.set_editor_property("lod_type", unreal.GeometryScriptLODType.RENDER_DATA)
    from webship.start import _transform_fn
    tris_world = []
    for actor in _actors(world, unreal.Actor):
        for comp in actor.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.static_mesh
            if mesh is None or isinstance(comp, unreal.InstancedStaticMeshComponent):
                continue
            glass_slots = {i for i in range(comp.get_num_materials()) if _is_glass(comp.get_material(i))}
            if not glass_slots:
                continue
            dm, outcome = unreal.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
                mesh, unreal.DynamicMesh(), unreal.GeometryScriptCopyMeshFromAssetOptions(), read)
            if outcome != unreal.GeometryScriptOutcomePins.SUCCESS:
                continue
            ids = lists.convert_index_list_to_array(unreal.GeometryScript_Materials.get_all_triangle_material_i_ds(dm)[1])
            verts = lists.convert_vector_list_to_array(q.get_all_vertex_positions(dm, False)[1])
            tris = lists.convert_triangle_list_to_array(q.get_all_triangle_indices(dm, False)[1])
            xf = _transform_fn(comp.get_world_transform())
            for t, mid in zip(tris, ids):
                if mid in glass_slots:
                    tris_world.append(tuple(xf((verts[i].x, verts[i].y, verts[i].z)) for i in (t.x, t.y, t.z)))
    # cluster: triangles whose centroids fall in touching CLUSTER_CM voxels
    parent = {}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    vox_tris = {}
    for n, tri in enumerate(tris_world):
        c = tuple(int(math.floor(sum(p[i] for p in tri) / 3 / CLUSTER_CM)) for i in range(3))
        vox_tris.setdefault(c, []).append(n)
        parent.setdefault(c, c)
    for c in list(vox_tris):
        for d in [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)]:
            nb = (c[0] + d[0], c[1] + d[1], c[2] + d[2])
            if nb in parent:
                ra, rb = find(c), find(nb)
                if ra != rb:
                    parent[ra] = rb
    clusters = {}
    for c, ns in vox_tris.items():
        clusters.setdefault(find(c), []).extend(ns)
    hlo, hhi = _house_box(world)
    boxes = []
    for ns in clusters.values():
        pts = [p for n in ns for p in tris_world[n]]
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        area = 0.0
        for n in ns:
            a, b, c = tris_world[n]
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            cr = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            area += 0.5 * math.sqrt(sum(x * x for x in cr)) / 1e4
        near_out = min(lo[0] - hlo[0], hhi[0] - hi[0], lo[1] - hlo[1], hhi[1] - hi[1]) <= PORTAL_NEAR_OUTSIDE_CM
        if area / 2 >= PORTAL_MIN_AREA_M2 and near_out:          # / 2: panes usually have two faces
            boxes.append((lo, hi, round(area / 2, 2)))
    _log(report, f"glass: {len(tris_world)} triangles, {len(clusters)} groups, {len(boxes)} windows on the outside")
    return boxes


def place_portals(world, boxes, report: list) -> int:
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for a in _actors(world, unreal.LightmassPortal):
        if a.get_actor_label().startswith(PORTAL_PREFIX):
            eas.destroy_actor(a)
    for n, (lo, hi, _area) in enumerate(boxes):
        centre = unreal.Vector(*[(lo[i] + hi[i]) / 2 for i in range(3)])
        half = [max((hi[i] - lo[i]) / 2 + 5.0, 10.0) for i in range(3)]     # 5 cm margin, >= 20 cm thick
        portal = eas.spawn_actor_from_class(unreal.LightmassPortal, centre)
        portal.set_actor_label(f"{PORTAL_PREFIX}{n}")
        comp = portal.get_component_by_class(unreal.LightmassPortalComponent)
        comp.set_relative_scale3d(unreal.Vector(*half))                     # the portal box is +/-1 x scale
    _log(report, f"{len(boxes)} Lightmass Portals ({PORTAL_PREFIX}*), "
                 f"{round(sum(b[2] for b in boxes), 1)} m2 of window")
    return len(boxes)


SITE_M = 150.0                    # a "house" box wider than this is a site (Serre_GRP01: 1.8 km): no portals


def apply(world=None, hdr_path: str | Path | None = None, exposure_bias: float = 2.0,
          portals: bool | None = None, dome_material: str = "M_WS_HDRISky", reuse_cube: bool = False,
          rotation_deg: float | None = None, aim: tuple | None = None, twinmotion_angle: float | None = None) -> list:
    """portals: OPT-IN (intake lighting "portals": true; None and False place none). The automatic ones were wrong on
    SUITE_1 (Docs/HANDOFF.md: the owner deleted them by hand), and a bad portal costs a bake. When on, a site box
    wider than SITE_M still gets none: wall_openings rasterizes each side of the box at 10 cm, which a 1.8 km site
    can't afford, and a site's daylight doesn't come in through windows anyway.
    rotation_deg / aim: the sky's turn (rotation_for): a number of degrees, or the (pitch, yaw) of the sun the HDRI's sun must
    meet. Both None = unturned. The turn goes to the dome and to the sky light, the same number."""
    world = world or unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    hdr = Path(hdr_path) if hdr_path else default_hdr()
    report: list = []
    sun_info = ensure_sidecar(hdr)
    turn, note = rotation_for(hdr, rotation_deg, aim, twinmotion_angle)
    cube = import_cube(hdr, report, reuse=reuse_cube)
    mat = build_dome_material(cube, report, dome_material, turn)
    if note:
        _log(report, note)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    hlo, hhi = _house_box(world)
    centre = unreal.Vector(*[(hlo[i] + hhi[i]) / 2 for i in range(3)])
    half_diag_m = math.sqrt(sum((hhi[i] - hlo[i]) ** 2 for i in range(3))) / 200.0
    dome_m = min(5000.0, max(DOME_RADIUS_M, 1.2 * half_diag_m))     # a site must fit inside the dome
    site = max(hhi[0] - hlo[0], hhi[1] - hlo[1]) > SITE_M * 100
    with unreal.ScopedEditorTransaction("WebShip: HDRI daylight"):
        for a in _actors(world, unreal.Actor):
            if a.get_actor_label() in ("WS_SkySphere", DOME_LABEL):
                eas.destroy_actor(a)
        dome = eas.spawn_actor_from_class(unreal.StaticMeshActor, centre)
        dome.set_actor_label(DOME_LABEL)
        smc = dome.static_mesh_component
        smc.set_mobility(unreal.ComponentMobility.MOVABLE)                 # out of Lightmass
        smc.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/Sphere"))
        smc.set_material(0, mat)
        smc.set_editor_property("cast_shadow", False)
        smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        dome.set_actor_scale3d(unreal.Vector(1, 1, 1) * (dome_m * 100 / 50))
        _log(report, f"sky dome {DOME_LABEL}: {dome_m:.0f} m radius, Movable, no shadow; engine sky sphere removed")

        skies = _actors(world, unreal.SkyLight)
        if not skies:
            skies = [eas.spawn_actor_from_class(unreal.SkyLight, centre)]
            skies[0].set_actor_label("WS_SkyLight")
        for sky in skies:
            sc = sky.get_component_by_class(unreal.SkyLightComponent)
            sky.modify()
            sc.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
            sc.set_editor_property("cubemap", cube)
            # NEGATED: ReflectionEnvironmentShaders.usf CopyCubemapToCubeFaceColorPS samples the source at
            # (x cos a - y sin a, x sin a + y cos a, z) = R(+a)·dir, which moves the sky to a SMALLER yaw; the dome samples
            # at R(-turn)·dir (a larger yaw, with the sun at yaw + turn). The same number on both turned them apart.
            sc.set_editor_property("source_cubemap_angle", -turn)
            sc.recapture_sky()
            _log(report, f"{sky.get_actor_label()}: specified cubemap {cube.get_name()}, "
                         f"{sc.get_editor_property('mobility')}, intensity {sc.get_editor_property('intensity')}")

        suns = [a for a in _actors(world, unreal.DirectionalLight)]
        for sun in suns:
            sun.modify()
            yaw = sun_info["sun_yaw"] + turn            # the HDRI's sun, turned with its sky
            sun.set_actor_rotation(unreal.Rotator(roll=0.0, pitch=sun_info["sun_pitch"], yaw=yaw), False)
            _log(report, f"{sun.get_actor_label()}: aimed like the HDRI sun (pitch {sun_info['sun_pitch']}, yaw {yaw:.1f})")
        for light_cls in (unreal.PointLight, unreal.SpotLight, unreal.RectLight):
            for a in _actors(world, light_cls):
                c = a.get_component_by_class(unreal.LightComponent)
                _log(report, f"kept {light_cls.__name__} {a.get_actor_label()}: {c.get_editor_property('mobility')}, "
                             f"intensity {c.get_editor_property('intensity')}")

        if not portals:
            _log(report, "portals: off (set lighting.portals true for a single building with windows)")
        elif not site:
            place_portals(world, wall_openings(world, report), report)
        else:
            _log(report, f"no Lightmass Portals: a site ({(hhi[0] - hlo[0]) / 100:.0f} x {(hhi[1] - hlo[1]) / 100:.0f} m), "
                         f"not one building")

        for p in _actors(world, unreal.PostProcessVolume):
            if p.get_actor_label().startswith("WS_"):
                p.modify()
                s = p.get_editor_property("settings")
                s.set_editor_property("override_auto_exposure_method", True)
                s.set_editor_property("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL)
                s.set_editor_property("override_auto_exposure_bias", True)
                s.set_editor_property("auto_exposure_bias", exposure_bias)
                p.set_editor_property("settings", s)
                _log(report, f"{p.get_actor_label()}: manual exposure {exposure_bias:+.1f}")
    return report
