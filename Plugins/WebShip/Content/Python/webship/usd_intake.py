"""USD intake (Docs/PLAN_BLENDER.md, workstream B1, step 1): a USD stage exported from Blender into a new map of the
project, in the shape the rest of WebShip expects of a Datasmith import.

    import_usd(usd_path, map_path, content_path)  the stage into a NEW level (actors, geometry, materials; no skeletal
                                                  animation, no level sequence; identical material slots merged)
    flatten(world, imported)                      every mesh component of the imported actors -> its own Static
                                                  StaticMeshActor (one per instance for an instanced component); the
                                                  USD hierarchy becomes World Outliner folders; lights, cameras and
                                                  skeletal meshes stay their own actors (the rig is listed, not baked)
    lightmap_uvs(meshes)                          a lightmap UV channel on every static mesh, as the Datasmith import
                                                  makes it (Unreal's USD importer makes none)
    save(map_path)                                the level AND the importer's packages written to disk
    prove(map_path, expected)                     the map loaded from disk in a FRESH editor process and counted

Why each piece exists (spike SB1, Blender's Classroom, 2026-12-13):
- the importer spawns generic Actors holding mesh components; prep, zones and the collision export look for
  StaticMeshActor ("no mesh to build collision from");
- it creates no lightmap UV channel: 30 of 208 meshes got a lightmap, the lightmap audit's black share was 0.158;
- save_current_level() alone wrote an EMPTY map (6 KB); only save_dirty_packages after the flatten wrote the actors.
  So the proof is a reload from disk in another process (a reload in the same process can be served from memory, and
  load_level from Python leaked the old world in an earlier session: Tools/editor/tm_bake_gpu_verify.py).

The pure helpers (names, folders, roles, UV0 state, resolution, proof comparison) run without Unreal:
Tests/test_usd_intake.py. Headless: Tools/editor/usd_import.py, driven by Tools/blender_intake.py.
"""

from __future__ import annotations

import math
import os
import re
import time

try:
    import unreal
except ImportError:              # the pure helpers are tested without Unreal
    unreal = None

CONTENT_ROOT = "/Game/Blender"   # imported assets: /Game/Blender/<name>/...
MAP_ROOT = "/Game/Maps"
FOLDER_ROOT = "Blender"          # World Outliner: Blender/<prim>/<prim>/...

# Lightmap UVs, the values the Datasmith import uses (webship.intake.import_datasmith: min LIGHTMAP_64, max 1024)
LM_MIN_RES = 64                  # build settings min_lightmap_resolution: the packing padding is planned for it
LM_MAX_RES = 1024
LM_DENSITY = 16.0                # texels per metre of sqrt(surface): the asset's own light_map_resolution, a starting
                                 # point only (the lighting step sizes each component from its area and the profile)

# UV0 that cannot carry a lightmap: a Blender mesh exported without a UV map comes in with UV0 all at (0, 0)
UV_AREA_EPS = 1e-9               # total UV area under this: collapsed
COLLAPSED_SHARE = 0.5            # or this share of the real (non-degenerate) triangles with no UV area
TRI_M2_EPS = 1e-10               # a triangle under this in 3D is degenerate (bake_rules' degenerate_share)

KEEP_CLASSES = ("LightComponentBase", "CameraComponent", "SkeletalMeshComponent")


# ---------------------------------------------------------------- pure helpers (no Unreal)

def name_for(usd_path: str) -> str:
    """Map / content name from the file: classroom.usdc -> Classroom (letters, digits, _ only)."""
    stem = os.path.splitext(os.path.basename(usd_path))[0]
    stem = re.sub(r"[^0-9A-Za-z_]+", "_", stem).strip("_") or "Scene"
    return stem[:1].upper() + stem[1:]


def default_paths(name: str) -> tuple[str, str]:
    """(map, content folder) for a scene name."""
    return f"{MAP_ROOT}/{name}", f"{CONTENT_ROOT}/{name}"


def replace_files(project_dir: str, map_path: str, content_path: str) -> list:
    """The files and folder a re-import replaces, on disk (the editor CLOSED): the map, its built data, the content
    folder. Only /Game paths; the content folder must be under CONTENT_ROOT (never /Game itself or another tree)."""
    if not map_path.startswith("/Game/") or not content_path.startswith(CONTENT_ROOT + "/"):
        raise ValueError(f"replace only under /Game/... and {CONTENT_ROOT}/...: {map_path}, {content_path}")
    content = os.path.join(project_dir, "Content")
    rel_map = map_path[len("/Game/"):].replace("/", os.sep)
    rel_dir = content_path[len("/Game/"):].strip("/").replace("/", os.sep)
    return [os.path.join(content, rel_map + ".umap"), os.path.join(content, rel_map + "_BuiltData.uasset"),
            os.path.join(content, rel_dir)]


def clean_part(s: str) -> str:
    """One World Outliner folder level: no slash (it would make a sub-folder), no empty name."""
    s = re.sub(r"[/\\]+", "_", str(s)).strip()
    return s or "_"


def folder_for(chain: list, root: str = FOLDER_ROOT) -> str:
    """World Outliner folder of a flattened mesh from its ancestors' names (top first)."""
    return "/".join([root] + [clean_part(c) for c in chain])


def unique_labels(labels: list) -> list:
    """Labels made unique in order: the second 'chair' becomes 'chair_2' (the glTF export and the reports name actors
    by label; two equal labels are two equal node names)."""
    seen: dict = {}
    taken = set(labels)
    out = []
    for lab in labels:
        n = seen.get(lab, 0) + 1
        seen[lab] = n
        if n == 1:
            out.append(lab)
            continue
        k = n
        while f"{lab}_{k}" in taken:
            k += 1
        new = f"{lab}_{k}"
        taken.add(new)
        out.append(new)
    return out


def actor_role(component_classes: list) -> str:
    """What happens to an imported actor, from its components' class names (and their bases):
    "keep" (a light, a camera or a skeletal mesh: stays its own actor), "flatten" (static mesh components only: they
    become StaticMeshActors and it goes), "drop" (nothing to keep: a USD Xform that only held others)."""
    names = set(component_classes)
    if any(k in names for k in KEEP_CLASSES):
        return "keep"
    if "StaticMeshComponent" in names:
        return "flatten"
    return "drop"


def _uv_tri_area(q) -> float:
    return abs((q[2] - q[0]) * (q[5] - q[1]) - (q[4] - q[0]) * (q[3] - q[1])) / 2


def _tri_m2(p) -> float:
    ux, uy, uz = p[3] - p[0], p[4] - p[1], p[5] - p[2]
    vx, vy, vz = p[6] - p[0], p[7] - p[1], p[8] - p[2]
    return 0.5 * ((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2) ** 0.5 / 1e4


def uv0_state(uvs: list, pos: list | None = None) -> str:
    """'ok', 'collapsed' (UV0 exists but has no area: no layout to build lightmap UVs from) or 'none' (no triangle
    read). uvs: per triangle (u0, v0, u1, v1, u2, v2); pos: per triangle 9 floats in cm (optional): degenerate 3D
    triangles do not count either way. NaN / infinite UVs are collapsed."""
    if not uvs:
        return "none"
    total = 0.0
    real = flat = 0
    for i, q in enumerate(uvs):
        if any(x != x or x in (float("inf"), float("-inf")) for x in q):
            return "collapsed"
        a = _uv_tri_area(q)
        total += a
        if pos is not None and i < len(pos) and _tri_m2(pos[i]) <= TRI_M2_EPS:
            continue
        real += 1
        if a <= UV_AREA_EPS:
            flat += 1
    if total <= UV_AREA_EPS:
        return "collapsed"
    if real and flat / real >= COLLAPSED_SHARE:
        return "collapsed"
    return "ok"


def surface_m2(pos: list) -> float:
    return sum(_tri_m2(p) for p in pos)


def lightmap_res(area_m2: float, density: float = LM_DENSITY, lo: int = LM_MIN_RES, hi: int = LM_MAX_RES) -> int:
    """The asset's light_map_resolution: density x sqrt(surface), the nearest power of 2, within [lo, hi]."""
    want = density * math.sqrt(max(0.0, area_m2))
    res = lo
    while res < hi and res * math.sqrt(2) < want:
        res *= 2
    return max(lo, min(hi, res))


def lightmap_channel(n_source_uv_sets: int) -> int:
    """The channel the lightmap UVs go to: after the source's own UV sets (never over a texture UV set), at least 1."""
    return max(1, int(n_source_uv_sets or 0))


def share(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def proof_problems(expected: dict, got: dict) -> list:
    """Why the level read back from disk is not the one saved ([] = proven). expected: the import session's counts
    (static_mesh_actors, lightmap_ready); got: the same keys counted after the reload, plus mesh_components_left
    (mesh components on actors that are not StaticMeshActors: the flatten did not stick)."""
    out = []
    sma_want, sma_got = int(expected.get("static_mesh_actors", 0)), int(got.get("static_mesh_actors", 0))
    if sma_got == 0:
        out.append("no StaticMeshActor in the saved map (the importer's actors were not written)")
    elif sma_got != sma_want:
        out.append(f"{sma_got} StaticMeshActors on disk, {sma_want} saved")
    if got.get("mesh_components_left"):
        out.append(f"{got['mesh_components_left']} mesh components still on non-StaticMeshActor actors")
    lm_want, lm_got = int(expected.get("lightmap_ready", 0)), int(got.get("lightmap_ready", 0))
    if lm_got < lm_want:
        out.append(f"{lm_got} meshes with a lightmap UV channel on disk, {lm_want} in the import session")
    return out


# ---------------------------------------------------------------- Unreal

def _class_names(obj) -> list:
    """The class of obj and its bases, by name (StaticMeshComponent for an InstancedStaticMeshComponent too)."""
    out = []
    cls = type(obj)
    for c in cls.__mro__:
        out.append(c.__name__)
    return out


def _actors(world) -> list:
    return list(unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor))


def _components(actor) -> list:
    return list(actor.get_components_by_class(unreal.ActorComponent))


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def import_usd(usd_path: str, map_path: str, content_path: str) -> dict:
    """The stage into a NEW level map_path, assets under content_path. An existing map is refused: a re-run deletes
    the map and the content folder ON DISK with the editor closed first (blender_intake --replace, replace_files):
    deleting them from inside the editor loads every mesh, and new_level then still found the map ("An asset already
    exists at this location", 2026-12-13). Returns {"map", "content", "seconds", "actors": [the imported actors],
    "imported": n, "assets": n}."""
    if not os.path.isfile(usd_path):
        raise FileNotFoundError(usd_path)
    if unreal.EditorAssetLibrary.does_asset_exist(map_path):
        raise FileExistsError(f"{map_path} already exists: pick another map, or --replace (deletes it with the "
                              "editor closed)")
    t0 = time.time()
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not les.new_level(map_path):
        raise RuntimeError(f"could not create {map_path}")
    world = _world()
    before = {a.get_path_name() for a in _actors(world)}

    opts = unreal.UsdStageImportOptions()
    for prop, value in (("import_actors", True), ("import_geometry", True), ("import_materials", True),
                        ("import_skeletal_animations", False), ("import_level_sequences", False),
                        ("merge_identical_material_slots", True), ("prim_path_folder_structure", False)):
        opts.set_editor_property(prop, value)
        if opts.get_editor_property(prop) != value:
            raise RuntimeError(f"USD import option {prop} did not take")
    task = unreal.AssetImportTask()
    for prop, value in (("filename", usd_path), ("destination_path", content_path), ("automated", True),
                        ("save", True), ("replace_existing", True), ("options", opts)):
        task.set_editor_property(prop, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    assets = list(task.get_editor_property("imported_object_paths") or [])

    world = _world()
    imported = [a for a in _actors(world) if a.get_path_name() not in before]
    if not imported:
        raise RuntimeError(f"the USD import spawned no actor ({len(assets)} assets): see the Output Log")
    return {"map": map_path, "content": content_path, "seconds": round(time.time() - t0, 1),
            "imported": len(imported), "assets": len(assets), "actors": imported}


def _chain(comp) -> list:
    """Names of comp's ancestors (top first): an actor's root component counts as the actor's label (the prim name the
    importer gave it), any other component as its own name (a child prim)."""
    names = []
    c = comp.get_attach_parent()
    while c is not None:
        owner = c.get_owner()
        if owner is not None and owner.get_editor_property("root_component") == c:
            names.append(owner.get_actor_label())
        else:
            names.append(c.get_name())
        c = c.get_attach_parent()
    return list(reversed(names))


def _own_label(comp) -> str:
    owner = comp.get_owner()
    if owner is not None and owner.get_editor_property("root_component") == comp:
        return owner.get_actor_label()
    return comp.get_name()


def _instance_transforms(ism) -> list:
    out = []
    for i in range(ism.get_instance_count()):
        t = ism.get_instance_transform(i, True)
        out.append(t[-1] if isinstance(t, tuple) else t)
    return out


def flatten(world=None, imported: list | None = None) -> dict:
    """Every mesh component of the imported actors (all actors when None) -> a Static StaticMeshActor: world transform,
    mesh, the component's materials where they differ from the mesh's, shadow casting and collision copied, label from
    the prim, the USD hierarchy as its World Outliner folder. An instanced component gives one actor per instance
    (lighting._expand_instancers: each copy its own lightmap). Invisible components are skipped (a hidden Blender
    object does not bake). Lights, cameras and skeletal meshes stay their own actors, detached and filed in the same
    folders; every other imported actor is destroyed. Returns counts, the skeletal meshes left (the rig: the Blender
    add-on freezes it, step 2) and "actors": the new StaticMeshActors."""
    world = world or _world()
    imported = imported if imported is not None else _actors(world)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    plan = []                   # (label, folder, transform, comp, mesh) per actor to make
    keep, drop, skipped_hidden, no_mesh = [], [], 0, 0
    skeletal = []
    for actor in imported:
        comps = _components(actor)
        role = actor_role([n for c in comps for n in _class_names(c)])
        if role == "keep":
            keep.append(actor)
            for c in comps:
                if isinstance(c, unreal.SkeletalMeshComponent):
                    sk = c.get_editor_property("skeletal_mesh_asset") if hasattr(c, "skeletal_mesh_asset") else None
                    skeletal.append({"actor": actor.get_actor_label(), "component": c.get_name(),
                                     "mesh": sk.get_path_name() if sk else None})
        else:
            drop.append(actor)
        for c in comps:
            if not isinstance(c, unreal.StaticMeshComponent):
                continue
            if c.static_mesh is None:
                no_mesh += 1
                continue
            if not c.is_visible():
                skipped_hidden += 1
                continue
            chain, label = _chain(c), _own_label(c)
            if isinstance(c, unreal.InstancedStaticMeshComponent):
                for t in _instance_transforms(c):
                    plan.append((label, folder_for(chain + [label]), t, c))
            else:
                plan.append((label, folder_for(chain), c.get_world_transform(), c))

    labels = unique_labels([p[0] for p in plan])
    made = []
    overrides = 0
    for (label, folder, t, c), lab in zip(plan, labels):
        mesh = c.static_mesh
        a = eas.spawn_actor_from_class(unreal.StaticMeshActor, t.translation, t.rotation.rotator())
        if a is None:
            raise RuntimeError(f"could not spawn a StaticMeshActor for {label}")
        a.set_actor_transform(t, False, True)
        a.set_actor_label(lab)
        a.set_folder_path(folder)
        sc = a.static_mesh_component
        sc.set_mobility(unreal.ComponentMobility.STATIC)
        sc.set_static_mesh(mesh)
        for k in range(c.get_num_materials()):
            m = c.get_material(k)
            own = mesh.get_material(k)
            if m is not None and (own is None or m.get_path_name() != own.get_path_name()):
                sc.set_material(k, m)
                overrides += 1
        sc.set_editor_property("cast_shadow", c.get_editor_property("cast_shadow"))
        sc.set_collision_enabled(c.get_collision_enabled())
        if sc.static_mesh != mesh:
            raise RuntimeError(f"{lab}: the mesh did not take")
        made.append(a)

    # keepers: off their (doomed) parents, into the folders, Static where they can be; mesh components they carried
    # are now StaticMeshActors, so they go from the keeper (else the geometry would be there twice)
    removed_from_keepers = 0
    for actor in keep:
        actor.set_folder_path(folder_for(_chain(actor.get_editor_property("root_component"))))
        actor.detach_from_actor(unreal.DetachmentRule.KEEP_WORLD, unreal.DetachmentRule.KEEP_WORLD,
                                unreal.DetachmentRule.KEEP_WORLD)
        for c in actor.get_components_by_class(unreal.StaticMeshComponent):
            if c.static_mesh is not None:
                # no mesh at all, not just hidden: the bake counts (and the GPU verify reads) every Static component
                # with a mesh, so 16 hidden copies on the Classroom's blinds stood in the "not lightmapped" column
                c.set_static_mesh(None)
                if c.static_mesh is not None:
                    raise RuntimeError(f"{actor.get_actor_label()}: could not clear {c.get_name()}'s mesh")
                removed_from_keepers += 1
    doomed = {a.get_path_name() for a in drop}
    for actor in drop:
        eas.destroy_actor(actor)
    left = [a for a in _actors(world) if a.get_path_name() in doomed]   # re-listed: the effect, not the call
    if left:
        raise RuntimeError(f"{len(left)} imported actors could not be destroyed")
    return {"static_mesh_actors": len(made), "from_instances": sum(
                1 for p in plan if isinstance(p[3], unreal.InstancedStaticMeshComponent)),
            "material_overrides": overrides, "kept": [a.get_actor_label() for a in keep],
            "destroyed": len(drop), "hidden_skipped": skipped_hidden, "no_mesh": no_mesh,
            "cleared_on_keepers": removed_from_keepers, "skeletal": skeletal, "actors": made}


def _source_uv0(mesh) -> tuple:
    """(n source UV sets, UV0 triangles, positions) of LOD0's SOURCE model (no generated lightmap channel in it)."""
    from webship import bake_rules
    dm = bake_rules._read_source_lod0(mesh)
    n = unreal.GeometryScript_MeshQueries.get_num_uv_sets(dm)
    if n < 1:
        return 0, [], []
    uvs, pos = bake_rules.read_lightmap_triangles(dm, 0)
    return n, uvs, pos


def _render_state(mesh) -> dict:
    """What the bake will read: the lightmap index, the RENDER DATA's UV channel count and that channel's state."""
    from webship import bake_rules
    mf = bake_rules.MeshFacts(mesh.get_path_name(), mesh)
    ch, n = mf.get("lm_channel"), mf.get("n_uv_sets")
    state = "none"
    if ch is not None and n is not None and ch < n:
        dm = mf._dynamic_mesh()
        uvs, pos = bake_rules.read_lightmap_triangles(dm, ch)
        state = uv0_state(uvs, pos)           # same test: a channel with no area carries no lightmap
    mf.release()
    return {"lm_channel": ch, "n_uv_sets": n, "state": state}


def lightmap_uvs(meshes: list) -> dict:
    """A lightmap UV channel on every static mesh, the effect checked on the render data the bake reads.
    - UV0 with a layout: Unreal generates the lightmap UVs from it at build, as the Datasmith import does (LOD0 build
      settings generate_lightmap_u_vs, src 0, dst = after the source's UV sets (1 normally), min_lightmap_resolution
      LM_MIN_RES), the asset's light_map_coordinate_index = dst, light_map_resolution from its surface.
    - UV0 collapsed or absent (a Blender mesh with no UV map): charts from the geometry, the bake audit's own checked
      generator (bake_rules.regen_lightmap_uvs: xatlas, PatchBuilder for dense meshes; written into the source model,
      generate_lightmap_u_vs False so the build keeps them). A mesh no generator can lay out (UVCollapsed) is left
      and reported: the audit's volumetric fallback takes it.
    Raises when a setting did not take on some mesh (listed); per-mesh outcomes in "meshes"."""
    from webship import bake_rules, prep
    lib = prep._mesh_lib()                 # synchronous builds: the re-read sees the rebuilt mesh
    rows, failed = [], []
    counts = {"from_uv0": 0, "from_geometry": 0, "already": 0, "left_to_audit": 0}
    for mesh in meshes:
        name = mesh.get_name()
        try:
            n_src, uvs, pos = _source_uv0(mesh)
            uv0 = uv0_state(uvs, pos)
            res = lightmap_res(surface_m2(pos))
            row = {"mesh": name, "uv_sets": n_src, "uv0": uv0, "res": res}
            s = lib.get_lod_build_settings(mesh, 0)
            if uv0 == "ok":
                dst = lightmap_channel(n_src)
                if (s.get_editor_property("generate_lightmap_u_vs") and s.get_editor_property("src_lightmap_index") == 0
                        and s.get_editor_property("dst_lightmap_index") == dst
                        and mesh.get_editor_property("light_map_coordinate_index") == dst):
                    row["how"] = "already"
                else:
                    s.set_editor_property("generate_lightmap_u_vs", True)
                    s.set_editor_property("src_lightmap_index", 0)
                    s.set_editor_property("dst_lightmap_index", dst)
                    s.set_editor_property("min_lightmap_resolution", LM_MIN_RES)
                    lib.set_lod_build_settings(mesh, 0, s)
                    row["how"] = "from_uv0"
                mesh.set_editor_property("light_map_coordinate_index", dst)
                mesh.set_editor_property("light_map_resolution", res)
                got = lib.get_lod_build_settings(mesh, 0)
                if not got.get_editor_property("generate_lightmap_u_vs") or \
                        got.get_editor_property("dst_lightmap_index") != dst:
                    raise RuntimeError("the build settings did not take")
            else:
                mesh.set_editor_property("light_map_resolution", res)
                info: dict = {}
                try:
                    bake_rules.regen_lightmap_uvs(mesh, res, info=info, tiny_res=res)
                    row["how"] = "from_geometry"
                    row["generator"] = info.get("generator")
                except bake_rules.UVNotFixed as e:
                    row["how"] = "already" if "already has" in str(e) else "left_to_audit"
                    row["why"] = str(e)[:200]
                except bake_rules.UVCollapsed as e:
                    row["how"] = "left_to_audit"
                    row["why"] = str(e)[:200]
            st = _render_state(mesh)
            row.update(st)
            if row["how"] != "left_to_audit" and (st["state"] != "ok" or st["lm_channel"] is None
                                                  or st["lm_channel"] < 1):
                raise RuntimeError(f"no usable lightmap channel after the change ({st})")
            counts[row["how"]] += 1
        except Exception as e:  # noqa: BLE001 - collected: every mesh is tried, then one error lists them
            row = {"mesh": name, "how": "failed", "why": f"{type(e).__name__}: {e}"[:300]}
            failed.append(name)
        rows.append(row)
    unreal.EditorAssetLibrary.save_loaded_assets([m for m in meshes], False)
    ready = sum(1 for r in rows if r.get("state") == "ok" and (r.get("lm_channel") or 0) >= 1)
    out = {"meshes": rows, "total": len(meshes), "lightmap_ready": ready, **counts, "failed": failed}
    if failed:
        raise RuntimeError(f"lightmap UVs not applied on {len(failed)} of {len(meshes)} meshes: {failed[:12]} "
                           f"(first: {next(r['why'] for r in rows if r['how'] == 'failed')})")
    return out


def level_meshes(actors: list) -> list:
    """The project's static meshes the given StaticMeshActors use (engine content left out), each once."""
    seen, out = set(), []
    for a in actors:
        m = a.static_mesh_component.static_mesh
        if m is None:
            continue
        p = m.get_path_name()
        if p.startswith("/Game/") and p not in seen:
            seen.add(p)
            out.append(m)
    return out


def save(map_path: str) -> dict:
    """The level and every dirty package (the importer's actors are only written with the second: spike SB1)."""
    world = _world()
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, map_path):
        raise RuntimeError(f"could not save {map_path}")
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    f = _map_file(map_path)
    return {"map_file": f, "bytes": os.path.getsize(f) if f and os.path.isfile(f) else 0}


def _map_file(map_path: str) -> str | None:
    rel = map_path.removeprefix("/Game/")
    content = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_content_dir())
    return os.path.normpath(os.path.join(content, rel + ".umap"))


def count(world) -> dict:
    """The level's shape as WebShip sees it."""
    sma = mesh_left = lights = cameras = skel = 0
    meshes = {}
    for a in _actors(world):
        if isinstance(a, unreal.StaticMeshActor):
            m = a.static_mesh_component.static_mesh
            if m is not None:
                sma += 1
                meshes[m.get_path_name()] = m
            continue
        for c in _components(a):
            if isinstance(c, unreal.StaticMeshComponent) and c.static_mesh is not None:
                mesh_left += 1
            elif isinstance(c, unreal.LightComponentBase):
                lights += 1
            elif isinstance(c, unreal.CameraComponent):
                cameras += 1
            elif isinstance(c, unreal.SkeletalMeshComponent):
                skel += 1
    ready = 0
    for m in meshes.values():
        st = _render_state(m)
        if st["state"] == "ok" and (st["lm_channel"] or 0) >= 1:
            ready += 1
    return {"static_mesh_actors": sma, "meshes": len(meshes), "lightmap_ready": ready,
            "mesh_components_left": mesh_left, "lights": lights, "cameras": cameras, "skeletal": skel}


def prove(map_path: str, expected: dict | None = None) -> dict:
    """In a FRESH editor process: the map loaded from disk and counted; problems against what the import session
    saved (proof_problems). Returns {"counts", "problems", "bytes"}."""
    world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    if not world:
        raise RuntimeError(f"can't load {map_path}")
    got = count(world)
    f = _map_file(map_path)
    return {"counts": got, "problems": proof_problems(expected or {}, got) if expected else
            proof_problems({"static_mesh_actors": got["static_mesh_actors"]}, got),
            "bytes": os.path.getsize(f) if f and os.path.isfile(f) else 0}


def run(usd_path: str, map_path: str, content_path: str) -> dict:
    """import_usd, flatten, lightmap_uvs, save; the import report written to WebShip/reports/import.md. Returns a
    JSON-able report (the "expected" for prove)."""
    from webship import intake, survey
    t0 = time.time()
    imp = import_usd(usd_path, map_path, content_path)
    world = _world()
    fl = flatten(world, imp.pop("actors"))
    meshes = level_meshes(fl["actors"])
    lm = lightmap_uvs(meshes)
    saved = save(map_path)
    counts = count(world)
    seconds = round(time.time() - t0, 1)
    fl.pop("actors")
    report = {"map": map_path, "content": content_path, "source": usd_path, "seconds": seconds,
              "import": imp, "flatten": fl, "lightmap": {k: v for k, v in lm.items() if k != "meshes"},
              "saved": saved, "counts": counts,
              "lightmap_share": share(counts["lightmap_ready"], counts["meshes"])}
    stats = survey.survey(world)
    md = survey.to_markdown(stats, f"Import report: {os.path.basename(usd_path)} ({seconds} s)")
    md += "\n" + to_markdown(report, lm["meshes"])
    report["report"] = intake.write_report("import", md)
    return report


def to_markdown(report: dict, mesh_rows: list) -> str:
    fl, lm, c = report["flatten"], report["lightmap"], report["counts"]
    lines = [f"## USD intake (Blender)", "", f"Source: `{report['source']}`", "",
             f"- imported: {report['import']['imported']} actors, {report['import']['assets']} assets in "
             f"{report['import']['seconds']} s",
             f"- flattened: {fl['static_mesh_actors']} StaticMeshActors ({fl['from_instances']} from instances), "
             f"{fl['destroyed']} source actors removed, {fl['hidden_skipped']} hidden components skipped",
             f"- kept as their own actors: {len(fl['kept'])} ({', '.join(fl['kept'][:20])})",
             f"- skeletal meshes left (the rig; frozen by the Blender add-on later): {len(fl['skeletal'])}",
             f"- lightmap UVs: {lm['from_uv0']} from UV0, {lm['from_geometry']} from the geometry (no UV map), "
             f"{lm['already']} already set, {lm['left_to_audit']} left to the audit",
             f"- level: {c['static_mesh_actors']} StaticMeshActors, {c['meshes']} meshes, {c['lightmap_ready']} with a "
             f"lightmap UV channel ({report['lightmap_share']:.0%}), {c['lights']} lights, {c['cameras']} cameras",
             "", "| Mesh | UV sets | UV0 | Lightmap UVs | Res | Channel |", "|---|---|---|---|---|---|"]
    for r in mesh_rows:
        lines.append(f"| {r['mesh']} | {r.get('uv_sets', '')} | {r.get('uv0', '')} | {r['how']}"
                     f"{' (' + r['generator'] + ')' if r.get('generator') else ''} | {r.get('res', '')} | "
                     f"{r.get('lm_channel', '')} |")
    for s in fl["skeletal"]:
        lines.append(f"\nSkeletal: {s['actor']} / {s['component']} ({s['mesh']})")
    return "\n".join(lines) + "\n"
