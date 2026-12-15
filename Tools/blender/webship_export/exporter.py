"""WebShip Blender export: the work.  No UI here, so the add-on button and the headless
entry (Tools/blender/export_blend.py) run the very same code.

What `export()` does, in order, on the open file IN MEMORY (it never saves the .blend,
and puts back what it changed in `finally`):
  1. refuses a scene with missing linked libraries;
  2. freezes rigged / deformed meshes (armature, hook, lattice, shape keys, ...) at the
     current frame into static meshes, and turns curves / text with a surface into meshes;
  3. gives every mesh that has no UV map one (smart UV project);
  3a. the Variants section's material library: one swatch per option material (variants.py), so a
     material nothing else wears reaches the bake, the USD and Unreal; unlinked after the USD;
  3b. bakes every non-Principled material to plain PBR textures and swaps Principled
     duplicates in (material_bake.py; the swaps are undone with the rest);
  3c. lightmap UVs (lightmap_uv.py, Docs/PLAN_BLENDER_BAKE.md C1): a `wsLightmap` UV layer on every
     mesh the USD will hold, sized by the profile's texel density bands and checked texel by texel.
     For that, linked meshes are instanced from local copies and objects whose modifiers can
     duplicate faces with their UVs (array, mirror, solidify, ...) are frozen first (step 2);
  4. wm.usd_export, every argument checked against the operator's own properties;
  5. checks the written stage (no SkelRoot, UVs, instancing, lights, cameras; wsLightmap read back
     and checked again on every mesh prim);
  6. writes webship_blender.json, export_report.json and export_report.md.
"""
import datetime
import json
import math
import os
import shutil

import bpy

from . import glass_response as gr
from . import lightmap_uv as lmu
from . import look as lk
from . import material_bake as mb
from . import sidecar as sc
from . import variants_spec as vs

ROOT_PRIM = "/root"
DEFORM_MODIFIERS = {"ARMATURE", "HOOK", "LATTICE", "MESH_DEFORM", "SURFACE_DEFORM", "CURVE"}
GEOMETRY_TYPES = {"CURVE", "FONT", "SURFACE", "META"}
EXCLUDED_RIG_TYPES = {"ARMATURE", "LATTICE"}

# What we want from wm.usd_export.  Each key is checked against the operator at run time.
USD_OPTIONS = {
    "selected_objects_only": False,
    "export_animation": False,
    "export_uvmaps": True,
    "export_normals": True,
    "export_materials": True,
    "generate_preview_surface": True,
    "export_textures_mode": "NEW",
    "overwrite_textures": True,
    "relative_paths": True,
    "use_instancing": True,
    "evaluation_mode": "RENDER",
    # The mesh as Cycles renders it, subdivision applied.  The default (BEST_MATCH) writes a trailing Catmull-Clark
    # subdivision as a USD scheme over the CAGE for scene objects, yet subdivides inside instanced collections (the
    # Classroom, Blender 5.3): Unreal ignores the scheme, so the stage mixed cages and subdivided meshes, and the light
    # bake (which bakes the evaluated mesh) no longer matched what Unreal shows (thumbtacks, coat rack: C3b).
    "export_subdivision": "TESSELLATE",
    "export_lights": True,
    "export_cameras": True,
    "export_meshes": True,
    "convert_world_material": True,
    "root_prim_path": ROOT_PRIM,
    # Everything rigged is frozen first; these keep a stray rig from becoming a SkelRoot anyway.
    "export_armatures": False,
    "export_shapekeys": False,
    # Curves / text are converted to meshes by us; hair, points and volumes are out of scope.
    "export_curves": False,
    "export_hair": False,
    "export_points": False,
    "export_volumes": False,
    # Older / newer Blender versions may lack some of these: the report says which.
    "export_textures": True,
    "visible_objects_only": True,
}


class ExportError(Exception):
    pass


# --------------------------------------------------------------------------- helpers

def _chain(ob):
    names = []
    while ob is not None:
        names.append(ob.name)
        ob = ob.parent
    return list(reversed(names))


def _collection_parents(scene):
    parents = {}
    stack = [scene.collection]
    while stack:
        c = stack.pop()
        for ch in c.children:
            parents.setdefault(ch.name, c)
            stack.append(ch)
    return parents


def _role_of(ob, scene, parents):
    """Custom property on the object, then on its nearest collections, then collection names."""
    r = sc.normalize_role(ob.get(sc.ROLE_PROPERTY))
    if r:
        return r
    names = []
    seen = set()
    for c in ob.users_collection:
        chain = []
        cur = c
        while cur is not None and cur != scene.collection:
            chain.append(cur)
            cur = parents.get(cur.name)
        for cc in chain:
            if cc.name not in seen:
                seen.add(cc.name)
                names.append(cc)
    for c in names:
        r = sc.normalize_role(c.get(sc.ROLE_PROPERTY))
        if r:
            return r
    return sc.role_from_names([c.name for c in names])


def _mirror_ok_of(ob, scene, parents):
    """True when the artist marked a mirrored placement as intended: the custom property on the object, then on its
    nearest collections (nearest first), then the word `mirror_ok` in a collection name."""
    f = sc.normalize_flag(ob.get(sc.MIRROR_OK_PROPERTY))
    if f is not None:
        return f
    cols, seen = [], set()
    for c in ob.users_collection:
        cur = c
        while cur is not None and cur != scene.collection:
            if cur.name not in seen:
                seen.add(cur.name)
                cols.append(cur)
            cur = parents.get(cur.name)
    for c in cols:
        f = sc.normalize_flag(c.get(sc.MIRROR_OK_PROPERTY))
        if f is not None:
            return f
    return sc.mirror_ok_from_names([c.name for c in cols])


def _is_deformed(ob):
    if ob.type != "MESH":
        return False
    for m in ob.modifiers:
        if m.type in DEFORM_MODIFIERS and m.show_render:
            return True
    key = ob.data.shape_keys
    return bool(key and len(key.key_blocks) > 1)


def _principled_surface(mat):
    """'principled' when the material output's Surface is a Principled BSDF (a reroute in
    between is fine); everything else (Diffuse, Mix, groups ...) is 'other'."""
    if not mat or not mat.use_nodes or not mat.node_tree:
        return "other"
    nt = mat.node_tree
    out = None
    for n in nt.nodes:
        if n.type == "OUTPUT_MATERIAL" and getattr(n, "is_active_output", True):
            out = n
            if n.is_active_output:
                break
    if out is None:
        return "other"
    sock = out.inputs.get("Surface")
    hops = 0
    while sock is not None and sock.is_linked and hops < 16:
        node = sock.links[0].from_node
        if node.type == "BSDF_PRINCIPLED":
            return "principled"
        if node.type == "REROUTE":
            sock = node.inputs[0]
            hops += 1
            continue
        return "other"
    return "other"


def _principled_alpha(mat):
    """The Principled BSDF's Alpha when it is a plain number (a linked Alpha is a map: unknown here)."""
    for n in mat.node_tree.nodes if mat.use_nodes and mat.node_tree else ():
        if n.type == "BSDF_PRINCIPLED":
            a = n.inputs.get("Alpha")
            return None if a is None or a.is_linked else max(0.0, min(1.0, float(a.default_value)))
    return None


def _principled_transmission(mat):
    """sidecar.transmission_entry of the material's Principled BSDF (Transmission Weight, 'Transmission' before 4.0),
    or None when it has none (0, or no Principled)."""
    for n in mat.node_tree.nodes if mat.use_nodes and mat.node_tree else ():
        if n.type == "BSDF_PRINCIPLED":
            t = n.inputs.get("Transmission Weight") or n.inputs.get("Transmission")
            return None if t is None else sc.transmission_entry(t.default_value, t.is_linked)
    return None


# --------------------------------------------------------------------------- particles and material-less meshes
# Both run BEFORE anything else looks at the scene, in the export and in the light bake (light_bake.bake), so the two
# see the same objects under the same names (the bake's placements are matched to the USD by instancer and object).

PARTICLE_INSTANCES_MAX = 5000   # an emitter whose particles place more objects than this is not exported (listed in
                                # the report). Measured on the Pavilion's 20,000 pond pebbles (3 prototypes of 24 faces)
                                # under the water: exported, they cost the export 429 -> 2524 s (lightmap UVs 249 ->
                                # 2036 s), the import 490 -> 1352 s, the bake 697 -> 2312 s, +52 MB to download (lightmap
                                # tiles) and +1.3 / +1.6 ms GPU on the pool view, and the pool read 0.17 stop FURTHER
                                # from Cycles (the stones bake lighter than Cycles draws them): dropped, the bed's own
                                # texture shows them
PARTICLE_RENDER_TYPES = {"OBJECT", "COLLECTION"}
DEFAULT_SURFACE = "ws_default_surface"


def instancer_hidden(o):
    """True when a mesh object's own surface is not rendered because it instances particles: Object > Instancing >
    Show Instancer: Render off (Blender 5: on the object; 4.x: the particle settings' use_render_emitter) with a
    particle system shown in renders. Cycles then renders the particles only. Pure (duck-typed)."""
    systems = [m for m in getattr(o, "modifiers", ()) if m.type == "PARTICLE_SYSTEM" and m.show_render]
    if not systems:
        return False
    flag = getattr(o, "show_instancer_for_render", None)
    if flag is None:                               # before the flag moved to the object
        flag = any(getattr(m.particle_system.settings, "use_render_emitter", True) for m in systems)
    return not flag


def particle_systems_placing(o):
    """The render-visible particle-system modifiers of `o` whose particles place objects / collections."""
    return [m for m in getattr(o, "modifiers", ()) if m.type == "PARTICLE_SYSTEM" and m.show_render
            and m.particle_system.settings.render_type in PARTICLE_RENDER_TYPES]


def plan_particles(count, cap=PARTICLE_INSTANCES_MAX):
    """'convert' or 'drop' for an emitter placing `count` objects. Pure."""
    return "convert" if 0 < count <= cap else "drop"


def particles_to_instancers(scene, vl, undo=None, report=None, cap=PARTICLE_INSTANCES_MAX):
    """Particle systems that place objects / collections become collection-instance empties, one per placed object
    (a one-object collection each source object, so the instancing stays): the rest of the export (material bake,
    lightmap UVs, roles, the sidecar) and the light bake only know collection instances. Before this the lightmap
    freeze froze an emitter (its particle-system modifier is not 'safe'), which dropped every particle AND put the
    emitter's own plane in the USD although Cycles does not render it: the Pavilion's lotus emitter became an opaque
    white sheet over the whole pool, and the light bake (which froze it too) baked the pool bed under it black.
    Then the systems are switched off for renders and an emitter whose surface Cycles does not render
    (instancer_hidden) is hidden. Over `cap` placements the system is dropped (listed). Returns the report rows."""
    undo = undo if undo is not None else []
    rows = []
    emitters = [o for o in scene.objects if o.type == "MESH" and o.name in vl.objects and not o.hide_render
                and particle_systems_placing(o)]
    if not emitters:
        return rows

    def setv(idb, attr, val):
        old = getattr(idb, attr)
        if old != val:
            setattr(idb, attr, val)
            undo.append(lambda idb=idb, attr=attr, old=old: setattr(idb, attr, old))

    # the viewport depsgraph (the only one Python has) made to place what a render places
    for o in emitters:
        for m in particle_systems_placing(o):
            st = m.particle_system.settings
            setv(m, "show_viewport", True)
            setv(st, "display_percentage", 100)
            setv(st, "display_method", "RENDER")
            if getattr(st, "child_type", "NONE") != "NONE":
                setv(st, "child_percent", st.rendered_child_count)
    with bpy.context.temp_override(scene=scene, view_layer=vl):
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
    want = {o.as_pointer(): o for o in emitters}
    placed = {k: [] for k in want}
    for inst in dg.object_instances:
        if not inst.is_instance or inst.parent is None or inst.particle_system is None:
            continue
        par = inst.parent.original
        if par.as_pointer() in placed and inst.object is not None:
            placed[par.as_pointer()].append((tuple(inst.persistent_id), inst.object.original,
                                             inst.matrix_world.copy()))
    single = {}                                    # source object -> its one-object collection

    def one_object_collection(x):
        c = single.get(x.as_pointer())
        if c is None:
            c = bpy.data.collections.new("ws_ps_" + x.name)
            c.objects.link(x)
            single[x.as_pointer()] = c
            undo.append(lambda c=c: bpy.data.collections.remove(c))
        return c

    for key, o in want.items():
        items = sorted(placed[key], key=lambda t: t[0])
        action = plan_particles(len(items), cap)
        row = {"emitter": o.name, "placed": len(items), "action": action,
               "systems": [m.particle_system.name for m in particle_systems_placing(o)],
               "emitter_rendered": not instancer_hidden(o),
               "objects": sorted({x.name for _, x, _ in items})}
        if action == "convert":
            cols = o.users_collection or [scene.collection]
            for i, (_pid, x, M) in enumerate(items):
                e = bpy.data.objects.new("%s_ps_%04d" % (o.name, i), None)
                e.instance_type = "COLLECTION"
                e.instance_collection = one_object_collection(x)
                # inside an instance the object keeps its own world matrix behind the empty's (offset 0)
                e.matrix_world = M @ x.matrix_world.inverted()
                for k in ("webship_role",):
                    if k in o:
                        e[k] = o[k]
                for c in cols:
                    c.objects.link(e)
                undo.append(lambda e=e: bpy.data.objects.remove(e, do_unlink=True))
        hidden = instancer_hidden(o)
        for m in particle_systems_placing(o):
            setv(m, "show_render", False)
            setv(m, "show_viewport", False)
        if hidden:
            setv(o, "hide_render", True)
            setv(o, "hide_viewport", True)
        rows.append(row)
    vl.update()
    if report is not None:
        report.setdefault("particles", []).extend(rows)
        for r in rows:
            if r["action"] == "drop":
                report.setdefault("warnings", []).append(
                    "particles of %s: %d placements over the cap %d, not exported%s"
                    % (r["emitter"], r["placed"], cap, "" if r["emitter_rendered"] else " (its surface is not rendered)"))
    return rows


def default_surface_material():
    """Cycles' default surface (an object with no material renders as a Principled BSDF at its defaults: base 0.8;
    measured: the same pixels as a default Principled, not a Diffuse 0.8) as a material the USD can carry. Without
    one the USD importer gives the mesh its display colour and the viewer drew the Pavilion's material-less wall
    (Cube.019, 5.6 m behind the glazing, white in Cycles) black."""
    m = bpy.data.materials.get(DEFAULT_SURFACE)
    if m is None:
        m = bpy.data.materials.new(DEFAULT_SURFACE)
        m.use_nodes = True
    return m


def needs_default_surface(o):
    """A mesh object that renders with Cycles' default surface: no material slot holds a material. Pure."""
    return getattr(o, "type", None) == "MESH" and not any(s.material for s in o.material_slots)


def give_default_surface(objs, undo=None, report=None):
    """Every material-less mesh in `objs` gets default_surface_material() on its mesh data (undone after)."""
    undo = undo if undo is not None else []
    done, names = set(), []
    for o in objs:
        if not needs_default_surface(o) or o.data is None or o.data.library is not None:
            continue
        me = o.data
        if me.as_pointer() in done:
            continue
        done.add(me.as_pointer())
        mat = default_surface_material()
        if len(me.materials):
            prev = [m for m in me.materials]
            for i in range(len(me.materials)):
                me.materials[i] = mat
            undo.append(lambda me=me, prev=prev: [me.materials.__setitem__(i, m) for i, m in enumerate(prev)])
        else:
            me.materials.append(mat)
            undo.append(lambda me=me: me.materials.clear())
        names.append(o.name)
    if undo is not None and names and DEFAULT_SURFACE in bpy.data.materials:
        undo.append(lambda: bpy.data.materials.remove(bpy.data.materials[DEFAULT_SURFACE])
                    if DEFAULT_SURFACE in bpy.data.materials and not bpy.data.materials[DEFAULT_SURFACE].users
                    else None)
    if report is not None and names:
        report.setdefault("default_surface", []).extend(sorted(names))
    return names


def cycles_compute_type():
    """This session's Cycles compute device type (Preferences > System: OPTIX, CUDA, HIP, ONEAPI, METAL), or None
    (CPU only, the add-on off, or a --factory-startup session). It is a user preference, not saved in the .blend, so a
    light bake in a background Blender gets it through its job."""
    try:
        t = bpy.context.preferences.addons["cycles"].preferences.compute_device_type
    except (KeyError, AttributeError):
        return None
    return t if t in sc.COMPUTE_TYPES else None


def _eval_mesh_stats(ob, dg):
    """(has_uv, n_polygons) of the evaluated object, without keeping the temp mesh."""
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        if me is None:
            return False, 0
        return len(me.uv_layers) > 0, len(me.polygons)
    finally:
        ev.to_mesh_clear()


# --------------------------------------------------------------------------- the export

def export(out_dir, scene=None, restore=True, bake=None, lightmaps=None):
    """Export `scene` (default: the current one) to `out_dir`.  Returns the report dict;
    `report["ok"]` is False (and `report["errors"]` says why) when it stopped.
    `bake`: None = bake non-Principled materials with the defaults, False = do not,
    a dict = options for material_bake (density_uv, max_res, cache_dir, device, ...).
    `lightmaps`: None = wsLightmap UVs with the defaults (interior bands, mode auto), False = none
    (the intake then generates lightmap UVs in Unreal, as before C1), a dict = {"mode": "auto" |
    "refresh", "settings": a profile name, a profile dict or its "bake" block}."""
    scene = scene or bpy.context.scene
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    report = {
        "ok": False,
        "scene": scene.name,
        "blender": bpy.app.version_string,
        "blend_file": os.path.basename(bpy.data.filepath) if bpy.data.filepath else None,
        "out_dir": out_dir,
        "errors": [],
        "warnings": [],
        "missing_libraries": [],
        "missing_images": [],
        "frozen_objects": [],
        "converted_curves": [],
        "excluded_objects": [],
        "uv_maps_added": [],
        "uv_skipped": [],
        "unknown_usd_args": [],
        "usd_args_used": {},
        "blend_dirty_before": bool(bpy.data.is_dirty),
        "counts": {},
        "stage": {},
        "sidecar_paths_missing": [],
    }

    # (1) missing libraries: stop before exporting a scene with holes
    for lib in bpy.data.libraries:
        if getattr(lib, "is_missing", False) or not os.path.exists(bpy.path.abspath(lib.filepath, library=lib.library)):
            report["missing_libraries"].append(lib.filepath)
    if report["missing_libraries"]:
        report["errors"].append("Missing linked libraries (%d): %s. Restore the files (or use File > "
                                "External Data > Find Missing Files) and export again."
                                % (len(report["missing_libraries"]), ", ".join(report["missing_libraries"])))
        _write_reports(out_dir, report)
        return report

    undo = []          # callables, run in reverse by `finally` when restore=True
    try:
        bake_opts = {"enabled": False} if bake is False else dict(bake or {})
        lm_opts = {"enabled": False} if lightmaps is False else dict(lightmaps or {})
        _export_inner(out_dir, scene, report, undo, bake_opts, lm_opts)
    except ExportError as e:
        report["errors"].append(str(e))
    except Exception as e:  # keep the report even when something unexpected breaks
        import traceback
        report["errors"].append("%s: %s" % (type(e).__name__, e))
        report["traceback"] = traceback.format_exc()
    finally:
        if restore:
            for fn in reversed(undo):
                try:
                    fn()
                except Exception as e:
                    report["warnings"].append("restore step failed: %s" % e)
        report["blend_dirty_after"] = bool(bpy.data.is_dirty)
    report["ok"] = not report["errors"]
    _write_reports(out_dir, report)
    return report


def _sync_render_modifiers(objs, undo):
    """Python only has the VIEWPORT depsgraph, the USD export evaluates for RENDER: an object about to be frozen gets
    its modifiers' render settings in the viewport (shown in renders = shown, render subdivision levels), undone after,
    so the frozen mesh is the one the USD would have held (the Classroom has render-only subdivisions and solidify)."""
    for o in objs:
        for m in o.modifiers:
            if m.show_viewport != m.show_render:
                v = m.show_viewport
                m.show_viewport = m.show_render
                undo.append(lambda m=m, v=v: setattr(m, "show_viewport", v))
            if hasattr(m, "render_levels") and hasattr(m, "levels") and m.levels != m.render_levels:
                v = m.levels
                m.levels = m.render_levels
                undo.append(lambda m=m, v=v: setattr(m, "levels", v))


def _instanced_collections(objs):
    """Every collection instanced by these objects, and by the objects inside those (nested), each once."""
    out, seen, todo = [], set(), [o for o in objs if o.instance_type == "COLLECTION" and o.instance_collection]
    while todo:
        o = todo.pop()
        c = o.instance_collection
        if c is None or c.name_full in seen:
            continue
        seen.add(c.name_full)
        out.append(c)
        todo.extend(x for x in c.all_objects if x.instance_type == "COLLECTION" and x.instance_collection)
    return out


def _localize_meshes(objs, undo, report):
    """Objects placed in the scene with a LINKED (or overridden) mesh: they get a local copy (one per mesh, shared by
    its objects), so the lightmap UVs can be added; undone after."""
    copies = {}
    for o in objs:
        me0 = o.data if o.type == "MESH" else None
        if me0 is None or (me0.library is None and me0.override_library is None) or not len(me0.polygons):
            continue
        if o.library is not None:
            report["warnings"].append("object %s is linked: its mesh %s gets no lightmap UVs" % (o.name, me0.name))
            continue
        key = me0.as_pointer()
        if key not in copies:
            copies[key] = me0.copy()
            undo.append(lambda me=copies[key]: bpy.data.meshes.remove(me))
        o.data = copies[key]
        undo.append(lambda o=o, me0=me0: setattr(o, "data", me0))
    return len(copies)


def _export_inner(out_dir, scene, report, undo, bake_opts=None, lm_opts=None):
    lm_opts = lm_opts or {}
    lm_on = lm_opts.get("enabled", True)
    vl = scene.view_layers[0]
    vl.update()              # objects just created in code are not in the layer until it syncs
    ctx_override = dict(scene=scene, view_layer=vl)
    parents = _collection_parents(scene)

    def depsgraph():
        with bpy.context.temp_override(**ctx_override):
            dg = bpy.context.evaluated_depsgraph_get()
            dg.update()
            return dg

    # particles -> collection instances, emitters Cycles does not render hidden; material-less meshes get Cycles'
    # default surface (light_bake.bake does the same two, so both see one scene)
    particles_to_instancers(scene, vl, undo, report)
    in_layer = set(vl.objects.keys())
    objs = [o for o in scene.objects if o.name in in_layer and not o.hide_render]
    give_default_surface(objs + [x for c in _instanced_collections(objs) for x in c.all_objects
                                 if x.type == "MESH" and not x.hide_render], undo, report)

    # lightmap UVs are made on the base mesh: a modifier that can duplicate faces (array, mirror, solidify, ...) would
    # stack copies of one island in the USD, so such an object is frozen (its render evaluation) like a rig
    lm_freeze = [o for o in objs if lm_on and o.type == "MESH" and not _is_deformed(o) and lmu.needs_freeze(o)]
    _sync_render_modifiers(lm_freeze, undo)

    dg = depsgraph()

    # --- (2) freeze --------------------------------------------------------------------
    hidden_rig = []           # objects that must not reach the USD (rigs, lattices, originals)
    frozen = []               # (new_object, original_name)
    new_objects = []

    def hide_for_export(o):
        if not o.hide_render:
            o.hide_render = True
            undo.append(lambda o=o: setattr(o, "hide_render", False))
        hidden_rig.append(o)

    for o in objs:
        if o.type in EXCLUDED_RIG_TYPES:
            hide_for_export(o)
            report["excluded_objects"].append({"name": o.name, "type": o.type, "reason": "rig helper"})

    def make_static(o, reason):
        ev = o.evaluated_get(dg)
        me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        if me is None:
            return None
        orig_name = o.name
        # the frozen copy takes the original's name (so prim names stay the artist's),
        # the original steps aside and is put back afterwards
        o.name = orig_name + "__ws_src"
        undo.append(lambda o=o, n=orig_name: setattr(o, "name", n))
        no = bpy.data.objects.new(orig_name, me)
        me.name = orig_name + "_frozen"
        for slot_i, slot in enumerate(o.material_slots):
            if slot_i < len(no.material_slots) and slot.link == "OBJECT":
                no.material_slots[slot_i].link = "OBJECT"
                no.material_slots[slot_i].material = slot.material
        no.matrix_world = o.matrix_world.copy()
        for c in (o.users_collection or [scene.collection]):
            c.objects.link(no)
        for k in ("webship_role",):
            if k in o:
                no[k] = o[k]
        new_objects.append(no)
        undo.append(lambda no=no, me=me: (bpy.data.objects.remove(no, do_unlink=True),
                                          bpy.data.meshes.remove(me)))
        hide_for_export(o)
        frozen.append((no, orig_name, reason))
        return no

    for o in objs:
        if o.type == "MESH" and _is_deformed(o):
            if make_static(o, "rig"):
                report["frozen_objects"].append({"name": o.name.replace("__ws_src", ""), "reason": "rig",
                                                 "modifiers": [m.type for m in o.modifiers]})
        elif o in lm_freeze:
            if make_static(o, "lightmap"):
                report["frozen_objects"].append({"name": o.name.replace("__ws_src", ""), "reason": "lightmap",
                                                 "modifiers": [m.type for m in o.modifiers if m.show_render]})
        elif o.type in GEOMETRY_TYPES:
            _, npoly = _eval_mesh_stats(o, dg)
            if npoly:
                if make_static(o, "curve"):
                    report["converted_curves"].append(o.name.replace("__ws_src", ""))
            else:
                hide_for_export(o)
                report["excluded_objects"].append({"name": o.name, "type": o.type,
                                                   "reason": "curve/text without a surface"})

    # Linked (library) meshes inside an instanced collection are read-only, so they cannot
    # get a UV map.  Such a collection is replaced, for its instances, by a local copy whose
    # UV-less meshes are local copies: the instancing stays (all its instances share the copy).
    localized = {}
    for e in objs:
        col = e.instance_collection if e.instance_type == "COLLECTION" else None
        if col is None or col.library is None:
            continue
        if col.name not in localized:
            localized[col.name] = _localize_collection(col, scene, undo, report, all_meshes=lm_on)
        if localized[col.name] is not None:
            e.instance_collection = localized[col.name]
            undo.append(lambda e=e, col=col: setattr(e, "instance_collection", col))

    # children of anything hidden keep their world position without the parent
    hidden_set = set(hidden_rig)
    for o in scene.objects:
        if o.parent in hidden_set and o not in hidden_set:
            saved = (o.parent, o.parent_type, o.parent_bone, o.matrix_parent_inverse.copy())
            mw = o.matrix_world.copy()
            o.parent = None
            o.matrix_world = mw

            def _back(o=o, saved=saved):
                o.parent, o.parent_type, o.parent_bone = saved[:3]
                o.matrix_parent_inverse = saved[3]
            undo.append(_back)

    dg = depsgraph()

    if lm_on:
        # the objects INSIDE instanced collections (local now, or local copies of linked ones): the same freeze, the
        # frozen copy joins the collection so every instance shows it; and scene objects with a linked mesh get a
        # local copy (a linked mesh cannot take a UV layer)
        inner = [x for c in _instanced_collections(objs) if c.library is None for x in c.all_objects
                 if x.type == "MESH" and not x.hide_render and x.library is None and not _is_deformed(x)
                 and lmu.needs_freeze(x)]
        inner = list({x.as_pointer(): x for x in inner}.values())
        if inner:
            _sync_render_modifiers(inner, undo)
            dg = depsgraph()
            for x in inner:
                if make_static(x, "lightmap"):
                    report["frozen_objects"].append({"name": x.name.replace("__ws_src", ""), "reason": "lightmap",
                                                     "modifiers": [m.type for m in x.modifiers if m.show_render]})
        n_local = _localize_meshes([o for o in scene.objects if o.name in in_layer and not o.hide_render], undo,
                                   report)
        if n_local:
            report["warnings"].append("%d linked meshes placed in the scene: exported from local copies (lightmap UVs)"
                                      % n_local)
        dg = depsgraph()

    # --- (3) UV maps --------------------------------------------------------------------
    uv_done = set()
    frozen_new = {no.name for no, _, _ in frozen}
    for o in [x for x in scene.objects if x.type == "MESH" and x.name in in_layer or x in new_objects]:
        if o.hide_render or o.type != "MESH":
            continue
        # Judge the BASE mesh (an evaluated mesh can carry a phantom default UV layer);
        # only a geometry-nodes stack can create UVs of its own, so only it is evaluated.
        npoly = len(o.data.polygons)
        has_uv = len(o.data.uv_layers) > 0
        if not has_uv and any(m.type == "NODES" and m.show_render for m in o.modifiers):
            has_uv = _eval_mesh_stats(o, dg)[0]
        if has_uv or not npoly:
            continue
        me = o.data
        if me.name in uv_done:
            continue
        added = _try_add_uv(scene, vl, ctx_override, me, undo, report)
        if added:
            uv_done.add(me.name)
            dg = depsgraph()
            if not any(m.type == "NODES" and m.show_render for m in o.modifiers):
                continue
            if _eval_mesh_stats(o, dg)[0]:
                continue
            # the modifier stack (geometry nodes) throws the base UVs away: freeze this one
            if o.name not in frozen_new and make_static(o, "uv"):
                report["frozen_objects"].append({"name": o.name.replace("__ws_src", ""), "reason": "uv",
                                                 "modifiers": [m.type for m in o.modifiers]})
                dg = depsgraph()
                no = frozen[-1][0]
                if _try_add_uv(scene, vl, ctx_override, no.data, undo, report):
                    uv_done.add(no.data.name)
                    dg = depsgraph()
            else:
                report["uv_skipped"].append({"mesh": me.name, "reason": "evaluated mesh still has no UV"})

    for me in report.pop("_local_meshes", []):
        if me.name not in uv_done and _try_add_uv(scene, vl, ctx_override, me, undo, report):
            uv_done.add(me.name)

    # glass as Cycles draws it (glass_response.py), read from the artist's trees before the bake swaps them out
    glass_rows = {m.name: r for m in bpy.data.materials if m.library is None
                  for r in [gr.glass_response(m)] if r is not None}

    # --- (3a) the variant options' material library (variants.py): swatches baked and exported like any mesh ----
    from . import variants as wv
    # a headless export (export_blend.py, --factory-startup) has no add-on registered: the Variants data is in the .blend
    # as ID properties, and registering the property classes exposes it again (idempotent when the add-on is on)
    wv.register_props()
    swatches = wv.add_swatches(scene, undo, report)
    vgroups = wv.plain_groups(scene)                                 # the names before the bake's renames

    # --- (3b) material bake: Principled duplicates swapped in, undone in `finally` ----------
    clean = {im.name_full for im in bpy.data.images if im.source == "FILE" and not im.is_dirty}
    mb.bake_materials(scene, vl, out_dir, report, undo, bake_opts)
    # a source texture the bake changed in memory would be written over its file by the USD export (and every other
    # material using it would show the change): put it back from disk and say so
    for im in bpy.data.images:
        if im.name_full in clean and im.is_dirty:
            try:
                im.reload()
            except RuntimeError:
                pass
            report["warnings"].append("the material bake changed the texture %s in memory: reloaded from %s (a bake "
                                      "target must never be a source image; please report it)" % (im.name, im.filepath))
            report.setdefault("material_bake_touched_images", []).append(im.name)

    # --- (3c) lightmap UVs on the meshes the USD will hold (after the bake: its atlas meshes are those) ----
    lm_res = lm_cfg = None
    if lm_on:
        lm_cfg = lmu.settings_from(lm_opts.get("settings"))
        lm_res = lmu.make_lightmap_uvs(scene, lm_cfg, lm_opts.get("mode") or "auto", undo=undo, report=report)
        # the layouts for the light bake (job key uv_cache): it puts them back on the same geometry instead of laying
        # every mesh out a second time (C3; a cache that does not fit is ignored mesh by mesh)
        try:
            # by name, the mesh that CARRIES wsLightmap: a linked mesh's local copy has its library original's name,
            # and the original (no layout) used to shadow it, so the bake laid those out again (C3b: 85 meshes)
            cmeshes = {m.name: m for m in bpy.data.meshes if m.library is None and m.uv_layers.get(lmu.LM_UV)}
            cpath = lmu.save_layout_cache(out_dir, lm_res["meshes"], cmeshes)
            if cpath:
                report.setdefault("lightmap_uvs", {})["cache"] = os.path.basename(cpath)
        except Exception as e:                      # never fails the export
            report["warnings"].append("lightmap UV cache not written: %s" % e)

    # --- (4) the USD export -------------------------------------------------------------
    usd_name = sc.safe_prim_name(scene.name) + ".usdc"
    usd_path = os.path.join(out_dir, usd_name)
    # mapping Blender object -> prim path, computed on the exact hierarchy the exporter sees
    mapping = _compute_mapping(scene, vl, in_layer, parents, frozen)

    props = bpy.ops.wm.usd_export.get_rna_type().properties
    kwargs = {}
    for key, val in USD_OPTIONS.items():
        p = props.get(key)
        if p is None:
            report["unknown_usd_args"].append({"arg": key, "wanted": val,
                                               "why": "operator has no such property in Blender " + bpy.app.version_string})
            continue
        if p.type == "ENUM":
            items = [i.identifier for i in p.enum_items]
            if val not in items:
                report["unknown_usd_args"].append({"arg": key, "wanted": val, "why": "value not in %s" % items})
                continue
        kwargs[key] = val
    report["usd_args_used"] = dict(kwargs)

    with bpy.context.temp_override(**ctx_override):
        r = bpy.ops.wm.usd_export(filepath=usd_path, **kwargs)
    if "FINISHED" not in r or not os.path.exists(usd_path):
        raise ExportError("wm.usd_export did not finish (%s)" % (r,))
    report["usd_file"] = usd_name

    # --- (5)(6) stage check + sidecar ----------------------------------------------------
    stage = _inspect_stage(usd_path, report)
    pruned = mb.prune_textures(out_dir, usd_path, report)       # old bakes no longer referenced
    if report.get("material_bake") is not None:
        report["material_bake"]["pruned"] = pruned
    stage["instance_lights"] = _instance_light_prims(usd_path)
    sidecar_dict = _build_sidecar(scene, vl, in_layer, parents, mapping, frozen, usd_name, stage,
                                  out_dir, report)
    mb.apply_to_sidecar(sidecar_dict, report.get("material_bake"), ROOT_PRIM)
    # the Variants section (variants_spec.py): groups by material name, grabbable patterns, the swatches' prims; then the
    # swatches leave the scene before the probes' room finder and the look read it
    vb = wv.sidecar_variants(scene, swatches, lambda n: sc.prim_path(ROOT_PRIM, [n]), vgroups)
    wv.hide_swatches(scene, swatches)
    if vb is not None:
        sidecar_dict["variants"] = vb
        rv = report.setdefault("variants", {})
        rv.update({"groups": len(vb["groups"]), "options": sum(len(g["options"]) for g in vb["groups"]),
                   "grabbable": len(vb["grabbable"]), "library": len(vb["library"])})
        for sk in vb.get("skipped") or []:
            report["warnings"].append("variant group %s not exported: %s" % (sk["group"], sk["why"]))
        for row in vb["library"]:
            mrow = sidecar_dict["materials"].get(row["material"]) or {}
            if mrow.get("kind") == "baked" and mrow.get("mode") == "mesh":
                # an atlas follows the mesh it was baked on: on the target the option shows the swatch's layout
                report["warnings"].append("variant option %s is baked per mesh (it depends on the mesh, not on UVs): on the "
                                          "target it shows its bake on the swatch, tiled by the target's UVs" % row["material"])
    if lm_res is not None:
        sidecar_dict["lightmaps"] = _lightmap_section(lm_res, lm_cfg, usd_path, report)
    # how Blender displays the scene + its display chain as a 3D LUT (look.py, Docs/PLAN_BLENDER_BAKE.md L1): the
    # viewer tone maps with it instead of ACES. A failed LUT bake leaves look.lut null (the viewer keeps ACES).
    lut = None
    try:
        lut = lk.bake_lut(scene, out_dir)
    except Exception as e:  # noqa: BLE001 - the export goes on, the viewer falls back to ACES
        report["warnings"].append("look: the display LUT was not baked (%s): the viewer keeps ACES" % e)
    sidecar_dict["look"] = lk.look_row(scene, lut)
    comp = sidecar_dict["look"]["compositor"]
    if comp["used"] and comp["not_reproduced"]:
        report["warnings"].append("look: the compositor's %s are not reproduced in the viewer"
                                  % ", ".join(comp["not_reproduced"]))
    report["look"] = {k: sidecar_dict["look"][k] for k in ("view_transform", "look", "exposure", "gamma")}
    # the scene's Cycles render settings (samples, device, light paths, clamps, denoise): the web export's light bake
    # takes them when its settings come from the scene (cyclesmaps.py, light_bake.py preset "scene"). The compute type
    # is this session's preference (None in a --factory-startup session: the bake then picks the best GPU itself)
    sidecar_dict["render"] = sc.render_row(scene.cycles, compute_type=cycles_compute_type())
    report["render"] = dict(sidecar_dict["render"])
    # reflection probes (probes.py, Docs/PLAN_BLENDER_BAKE.md L5): the scene's light probe objects, else one per room
    # found in the geometry; Blender's frame. The web export's step blenderprobes places (and renders) them again on the
    # .blend with the same code; the sidecar carries them for the Unreal intake. A failure leaves them out (the viewer's
    # own grid then places its probes).
    try:
        from . import probes as pr
        rows, pinfo = pr.scene_probes(scene, log=lambda *a: None)
        sidecar_dict["probes"] = rows
        report["probes"] = {"placement": pinfo.get("placement"), "count": len(rows), "rooms": pinfo.get("rooms")}
    except Exception as e:  # noqa: BLE001 - optional
        report["warnings"].append("probes: not placed (%s): the viewer places its own" % e)
    for name, row in sidecar_dict["materials"].items():      # the bake leaves untouched materials without an opacity
        if row.get("kind") == "principled" and bpy.data.materials.get(name):
            if "opacity" not in row:
                alpha = _principled_alpha(bpy.data.materials[name])
                if alpha is not None:
                    row["opacity"] = sc.opacity_entry(constant=alpha)
            tr = _principled_transmission(bpy.data.materials[name])
            if tr is not None:          # the intake makes it glass (webship/usd_glass.py: transmission > 0.5)
                row["transmission"] = tr
    for name, row in sidecar_dict["materials"].items():      # the viewer's Cycles glass (Docs/PLAN_BLENDER_BAKE.md W + G)
        if name in glass_rows and isinstance(row, dict):
            row["glass_response"] = glass_rows[name]
    problems = sc.validate_sidecar(sidecar_dict)
    if problems:
        report["errors"].extend("sidecar: " + p for p in problems)
    with open(os.path.join(out_dir, sc.SIDECAR_NAME), "w", encoding="utf-8") as f:
        json.dump(sidecar_dict, f, indent=2)
    if stage.get("available"):
        for path in list(sidecar_dict["objects"]):
            if path not in stage["paths"]:
                report["sidecar_paths_missing"].append(path)
        for name, l in sidecar_dict["lights"].items():
            # a lamp inside an instanced collection is a prim behind an instance proxy: not in the plain traversal
            if l["prim"] and "instance" not in l and l["prim"] not in stage["paths"]:
                report["sidecar_paths_missing"].append(l["prim"])
        for c in sidecar_dict["cameras"]:
            if c["prim"] and c["prim"] not in stage["paths"]:
                report["sidecar_paths_missing"].append(c["prim"])
        stage.pop("paths", None)
        stage.pop("instance_lights", None)
    report["stage"] = {k: v for k, v in stage.items() if k not in ("paths", "units")}
    report["counts"] = {
        "objects_in_sidecar": len(sidecar_dict["objects"]),
        "frozen": len(report["frozen_objects"]),
        "curves_converted": len(report["converted_curves"]),
        "uv_maps_added": len(report["uv_maps_added"]),
        "lights": len(sidecar_dict["lights"]),
        "cameras": len(sidecar_dict["cameras"]),
        "sounds": len(sidecar_dict["sounds"]),
        "materials": len(sidecar_dict["materials"]),
    }
    if "lightmaps" in sidecar_dict:
        report["counts"]["lightmap_uvs"] = len(sidecar_dict["lightmaps"]["meshes"])
        report["counts"]["lightmap_uvs_failed"] = len(sidecar_dict["lightmaps"]["failed"])
    for k, bad in (("skel_roots", "a SkelRoot is left in the stage"),
                   ("skeletons", "a Skeleton is left in the stage")):
        if stage.get(k):
            report["errors"].append("%s: %d (%s)" % (k, stage[k], bad))
    if stage.get("meshes_without_st"):
        report["warnings"].append("%d mesh prims have no UV set (primvar st), first: %s"
                                  % (stage["meshes_without_st"], stage.get("meshes_without_st_examples")))
    if report["sidecar_paths_missing"]:
        report["warnings"].append("%d sidecar prim paths are not in the stage, first: %s"
                                  % (len(report["sidecar_paths_missing"]), report["sidecar_paths_missing"][:5]))


def _localize_collection(col, scene, undo, report, all_meshes=False):
    """Local copy of a linked collection tree; meshes that have faces but no UV map (every mesh with
    faces when all_meshes: the lightmap UVs need them all writable) are copied (local) and given
    one.  Returns the new collection, or None when nothing needed it."""
    need = [o for o in col.all_objects if o.type == "MESH" and o.data is not None
            and o.data.library is not None and (all_meshes or not o.data.uv_layers) and len(o.data.polygons)]
    if not need:
        return None
    mesh_copy = {}
    obj_copy = {}

    def copy_tree(c):
        nc = bpy.data.collections.new(c.name + "__ws_local")
        nc.instance_offset = c.instance_offset
        for o in c.objects:
            if o.name in obj_copy:
                nc.objects.link(obj_copy[o.name])
                continue
            no = o.copy()
            if o.type == "MESH" and o in need:
                if o.data.name not in mesh_copy:
                    mesh_copy[o.data.name] = o.data.copy()
                no.data = mesh_copy[o.data.name]
            obj_copy[o.name] = no
            nc.objects.link(no)
        for ch in c.children:
            nc.children.link(copy_tree(ch))
        return nc

    newcol = copy_tree(col)
    for o in col.all_objects:
        no = obj_copy.get(o.name)
        if no is not None and o.parent is not None and o.parent.name in obj_copy:
            no.parent = obj_copy[o.parent.name]
            no.matrix_parent_inverse = o.matrix_parent_inverse.copy()

    def _drop(newcol=newcol, objs=list(obj_copy.values()), meshes=list(mesh_copy.values())):
        def cols(c):
            yield c
            for ch in c.children:
                yield from cols(ch)
        for c in list(cols(newcol)):
            bpy.data.collections.remove(c)
        for o in objs:
            bpy.data.objects.remove(o, do_unlink=True)
        for m in meshes:
            bpy.data.meshes.remove(m)
    undo.append(_drop)
    # the new meshes still need their UV map: the UV pass picks them up through this list
    report.setdefault("_local_meshes", []).extend(mesh_copy.values())
    report["warnings"].append("collection %s is linked and has %d meshes %s: instanced from a local copy"
                              % (col.name, len(need), "to give lightmap UVs" if all_meshes else "without UV"))
    return newcol


def _lightmap_section(lm_res, cfg, usd_path, report):
    """The sidecar's `lightmaps` block: make_lightmap_uvs' rows re-keyed by the mesh's USD prim NAME (the data
    block's name, sanitised: what Unreal's importer names the asset after and records in its user data), each row's
    UV primvar names as the STAGE has them, and every mesh read back from the written stage and checked again
    (lightmap_uv.check_stage): a mesh whose wsLightmap overlaps there, or that is not there, moves to `failed` and
    the intake generates its lightmap UVs instead."""
    rows, failed = {}, dict(lm_res["failed"])
    by_prim = {}
    for name in lm_res["meshes"]:
        by_prim.setdefault(sc.safe_prim_name(name), []).append(name)
    for prim, names in by_prim.items():
        if len(names) > 1:                       # "a.b" and "a_b": one prim name, two layouts: neither is trusted
            for n in names:
                failed[n] = "prim name %s shared with %s" % (prim, [x for x in names if x != n])
            continue
        rows[prim] = dict(lm_res["meshes"][names[0]], mesh=names[0])
    chk = lmu.check_stage(usd_path, rows)
    if chk is None:
        report["warnings"].append("pxr not importable: wsLightmap was not read back from the stage")
        for prim, r in rows.items():
            me = bpy.data.meshes.get(r["mesh"])
            names = ["st" if l.active_render else sc.safe_prim_name(l.name) for l in me.uv_layers] if me else []
            rows[prim] = lmu.finish_row(r, names or ["st", lmu.LM_UV])
    else:
        for prim in list(rows):
            why = chk["bad"].get(prim) or ("not in the stage" if prim in chk["missing"] else None)
            if why:
                failed[rows.pop(prim)["mesh"]] = why
            else:
                rows[prim] = lmu.stage_area_row(
                    lmu.finish_row(rows[prim], chk["uv_sets"].get(prim) or [], chk["prims"].get(prim) or []),
                    (chk.get("areas") or {}).get(prim))
        if chk["bad"]:
            report["warnings"].append("%d meshes: wsLightmap not clean in the written stage (lightmap UVs generated "
                                      "in Unreal instead): %s" % (len(chk["bad"]), sorted(chk["bad"])[:8]))
    st = dict(lm_res["stats"], in_sidecar=len(rows), failed=len(failed),
              stage_checked=None if chk is None else chk["checked"], texels=sum(r["res"] ** 2 for r in rows.values()))
    report["lightmap_uvs"] = {"counts": st, "failed": failed}
    return lmu.section(rows, failed, cfg, st)


def _try_add_uv(scene, vl, ctx_override, me, undo, report):
    """Smart UV project on a mesh datablock, through a temporary object (works for meshes
    whose own objects are hidden or in excluded collections).  Returns True when added."""
    if me.library is not None or me.override_library is not None:
        report["uv_skipped"].append({"mesh": me.name, "reason": "linked mesh (read-only)"})
        return False
    if me.uv_layers:
        return True
    tmp = bpy.data.objects.new("_ws_uv_tmp", me)
    scene.collection.objects.link(tmp)
    prev_active = vl.objects.active
    try:
        with bpy.context.temp_override(**ctx_override, active_object=tmp, object=tmp,
                                       selected_objects=[tmp], selected_editable_objects=[tmp]):
            vl.objects.active = tmp
            for x in vl.objects:
                x.select_set(x == tmp)
            bpy.ops.object.mode_set(mode="EDIT")
            try:
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.003)
            finally:
                bpy.ops.object.mode_set(mode="OBJECT")
    except Exception as e:
        report["uv_skipped"].append({"mesh": me.name, "reason": "smart project failed: %s" % e})
        return False
    finally:
        scene.collection.objects.unlink(tmp)
        bpy.data.objects.remove(tmp)
        try:
            vl.objects.active = prev_active
        except Exception:
            pass
    if not me.uv_layers:
        report["uv_skipped"].append({"mesh": me.name, "reason": "smart project produced no UV layer"})
        return False
    layer_name = me.uv_layers[0].name

    def _rm(me=me, layer_name=layer_name):
        try:
            me.uv_layers.remove(me.uv_layers[layer_name])
        except Exception:
            pass
    undo.append(_rm)
    report["uv_maps_added"].append({"mesh": me.name, "uv_map": layer_name, "method": "smart_project"})
    return True


# --------------------------------------------------------------------------- mapping + sidecar

def _compute_mapping(scene, vl, in_layer, parents, frozen):
    """Blender object -> prim path of its Xform (and of its data prim) as Blender 5.x writes them:
    /root/<ancestor names>/<object name>, and the data (mesh / light / camera) as a child named
    after the DATA block.  Sanitising: every character outside [A-Za-z0-9_] becomes '_'."""
    out = {}
    for o in scene.objects:
        if o.name not in in_layer or o.hide_render:
            continue
        xf = sc.prim_path(ROOT_PRIM, _chain(o))
        data = None
        if o.type in ("MESH", "LIGHT", "CAMERA") and o.data is not None:
            data = sc.prim_path(ROOT_PRIM, _chain(o), o.data.name)
        out[o.name] = {"xform": xf, "data": data}
    return out


def _light_row(L, data_prim, xform_prim):
    """One `lights` row from a Blender light datablock (sizes in metres, the sun's in degrees)."""
    kind = L.type if L.type in ("SUN", "POINT", "SPOT", "AREA") else "POINT"
    size = spread = blend = None
    if kind == "SUN":
        size = math.degrees(L.angle)               # angular diameter, degrees
    elif kind == "AREA":
        size = [L.size, L.size_y] if L.shape in ("RECTANGLE", "ELLIPSE") else L.size
        spread = math.degrees(L.spread)
    else:
        size = L.shadow_soft_size                  # radius, m
        if kind == "SPOT":
            spread = math.degrees(L.spot_size)
            blend = L.spot_blend
    row = sc.light_entry(kind, L.energy, tuple(L.color), size, spread, data_prim, blend)
    row["xform"] = xform_prim
    row["shape"] = getattr(L, "shape", None) if kind == "AREA" else None
    row["size_unit"] = "deg" if kind == "SUN" else "m"
    return row


def _instance_light_prims(usd_path):
    """[(xform path, light prim path)] for every light behind an instance proxy of the written stage (a lamp inside an
    instanced collection lives in the prototype and is seen through each instance).  The Xform is the nearest
    instance root above the light: Blender writes every object of an instanced collection as its own instanceable
    Xform under the placement's prim ('/root/ceilingLamp_005/Point_001_9/Point': the lamp's prim, in the instance
    'Point_001_9' of the placement 'ceilingLamp_005').  None when pxr is not importable."""
    try:
        from pxr import Usd, UsdLux
    except Exception:
        return None
    st = Usd.Stage.Open(usd_path)
    out = []
    for p in Usd.PrimRange(st.GetPseudoRoot(), Usd.TraverseInstanceProxies()):
        if not p.IsInstanceProxy() or not (p.HasAPI(UsdLux.LightAPI) or p.GetTypeName().endswith("Light")):
            continue
        anc = p.GetParent()
        while anc and anc.IsValid() and not anc.IsInstance():
            anc = anc.GetParent()
        if anc and anc.IsValid():
            out.append((str(anc.GetPath()), str(p.GetPath())))
    return out


def _assign_units(objects, units, report):
    """Give every object its stage numbers.  A mesh object is ONE unit (its mesh prim).  A collection instance is
    however many the exporter wrote under it: Blender 5.x writes one instanceable prim per object of the collection,
    4.2 writes plain mesh copies; each is a `part` (the check counts a unit per prim, so does this).  An object's
    `triangles` is the sum, its position_m / bounds_m the box around its parts."""
    if units is None:
        return
    mesh_of = {o["mesh_prim"]: p for p, o in objects.items() if o.get("kind") == "mesh" and o.get("mesh_prim")}
    inst = {p for p, o in objects.items() if o.get("kind") == "instance"}
    parts, stray = {}, 0
    for name, u in units.items():
        owner = mesh_of.get(name)
        cur = name
        while owner is None and "/" in cur:      # nearest instance object above the prim
            cur = cur.rsplit("/", 1)[0]
            owner = cur if cur in inst else None
        if owner is None:
            stray += 1
            continue
        parts.setdefault(owner, []).append((name, u))
    if stray:
        report["warnings"].append("%d stage units belong to no sidecar object (counted in stats, not in objects)" % stray)
    for path, o in objects.items():
        mine = parts.get(path, [])
        if o.get("kind") == "mesh":
            if mine:
                u = mine[0][1]
                o.update(triangles=u["tris"], position_m=u["pos_m"], bounds_m=u["bounds_m"])
            continue
        o["parts"] = [{"prim": n[len(path) + 1:], "triangles": u["tris"], "position_m": u["pos_m"],
                       "bounds_m": u["bounds_m"], "instance": bool(u.get("inst"))} for n, u in mine]
        o["triangles"] = sum(u["tris"] for _, u in mine)
        if mine:
            lo = [min(u["pos_m"][i] - u["bounds_m"][i] / 2 for _, u in mine) for i in range(3)]
            hi = [max(u["pos_m"][i] + u["bounds_m"][i] / 2 for _, u in mine) for i in range(3)]
            o["position_m"] = [round((a + b) / 2, 4) for a, b in zip(lo, hi)]
            o["bounds_m"] = [round(b - a, 4) for a, b in zip(lo, hi)]
        else:
            o["position_m"], o["bounds_m"] = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]


def _build_stats(objects, stage):
    """`stats`: what check_usd needs to be exact without opening the stage (None when the stage was not read).
    blocks: per mesh data block / instanced collection, its triangles ONCE and how many placements use it."""
    units = stage.get("units")
    if units is None:
        return None
    blocks = {}
    for o in objects.values():
        if "triangles" not in o:
            continue
        key = o.get("instance_of") or (o.get("mesh_prim") or "").rsplit("/", 1)[-1]
        b = blocks.setdefault(key, {"kind": "collection" if o.get("instance_of") else "mesh",
                                    "triangles": o["triangles"], "copies": 0})
        b["copies"] += 1
    return {"meshes_unique": stage["meshes_unique"], "triangles_unique": stage["triangles_unique"],
            "triangles_placed": sum(u["tris"] for u in units.values()), "placed_copies": len(units),
            "blocks": blocks}


def _build_sidecar(scene, vl, in_layer, parents, mapping, frozen, usd_name, stage, out_dir, report):
    paths = stage.get("paths") or set()

    def resolve(cands):
        for c in cands:
            if c in paths:
                return c
        return cands[0]

    def prim_for(o, key):
        m = mapping.get(o.name)
        if not m or not m[key]:
            return None
        if key == "data":
            alt = sc.prim_path(ROOT_PRIM, [sc.safe_prim_name(n, "prefix") for n in _chain(o)], o.data.name)
            return resolve([m[key], alt])
        return resolve([m[key]])

    frozen_names = {no.name: reason for no, _, reason in frozen}
    objects = {}
    for o in scene.objects:
        if o.name not in in_layer or o.hide_render or o.name not in mapping or vs.LIBRARY_PROPERTY in o:
            continue
        is_inst = o.instance_type == "COLLECTION" and o.instance_collection is not None
        if o.type != "MESH" and not is_inst:
            continue
        path = prim_for(o, "xform")
        if (not is_inst and paths and path not in paths and o.type == "MESH"
                and not len(o.data.polygons)):
            report["excluded_objects"].append({"name": o.name, "type": "MESH",
                                               "reason": "no faces: Blender does not write it to the USD"})
            continue
        entry = {
            "role": _role_of(o, scene, parents),
            "frozen_from_rig": frozen_names.get(o.name) == "rig",
            "blender_object": o.name,
            "kind": "instance" if is_inst else "mesh",
        }
        if is_inst:
            entry["instance_of"] = o.instance_collection.name
        else:
            entry["mesh_prim"] = prim_for(o, "data")
            if o.name in frozen_names:
                entry["frozen_reason"] = frozen_names[o.name]
        if o.matrix_world.determinant() < 0:         # a negative scale: the placement is mirrored
            entry["mirrored"] = True
            if _mirror_ok_of(o, scene, parents):
                entry["mirror_ok"] = True
        objects[path] = entry
    _assign_units(objects, stage.get("units"), report)

    stats = _build_stats(objects, stage)

    lights = {}
    for o in scene.objects:
        if o.type != "LIGHT" or o.name not in in_layer or o.hide_render:
            continue
        lights[o.name] = _light_row(o.data, prim_for(o, "data"), prim_for(o, "xform"))

    # lamps inside instanced collections (Classroom: ceilingLamp holds Point.001, placed 6 times): one row per
    # PLACEMENT, keyed "<instance object>/<lamp object>", with the prim path the importer sees (the instance's own
    # path + the lamp's prims: an instance proxy), so the Unreal intake can match each placed lamp
    stage_lights = stage.get("instance_lights")
    for o in scene.objects:
        if (o.name not in in_layer or o.hide_render or o.instance_type != "COLLECTION"
                or o.instance_collection is None):
            continue
        lamps = [x for x in o.instance_collection.all_objects if x.type == "LIGHT"]
        if not lamps:
            continue
        inst_path = prim_for(o, "xform")
        cands = [c for c in (stage_lights or []) if c[0].startswith(inst_path + "/")]
        claimed = set()
        picks = sc.match_instance_lights([(x.name, x.data.name) for x in lamps], cands, inst_path, claimed)
        for x, (xf, data, found) in zip(lamps, picks):
            if stage_lights is not None and not found:
                report["warnings"].append("lamp %s of instance %s: no light prim under %s in the stage (path predicted)"
                                          % (x.name, o.name, inst_path))
            row = _light_row(x.data, data, xf)
            import mathutils
            at = (o.matrix_world @ mathutils.Matrix.Translation(-o.instance_collection.instance_offset)
                  @ x.matrix_world).translation          # where this placement puts the lamp (scene units)
            row.update({"instance": o.name, "instance_of": o.instance_collection.name, "blender_object": x.name,
                        "position_m": [round(v * (stage.get("meters_per_unit") or 1.0), 6) for v in at]})
            lights["%s/%s" % (o.name, x.name)] = row
    if stage_lights is None and any(o.instance_collection and any(x.type == "LIGHT" for x in o.instance_collection.all_objects)
                                    for o in scene.objects):
        report["warnings"].append("pxr not importable: lamps inside instanced collections have predicted prim paths")

    materials = {}
    used = set()
    for o in list(scene.objects) + [x for c in {i.instance_collection for i in scene.objects
                                                  if i.instance_collection} for x in c.all_objects]:
        if o.hide_render and o not in [no for no, _, _ in frozen]:
            continue
        for slot in o.material_slots:
            if slot.material:
                used.add(slot.material)
    for m in sorted(used, key=lambda m: m.name):
        row = {"kind": "other" if _principled_surface(m) != "principled" else "principled",
               "prim": ROOT_PRIM + "/_materials/" + sc.safe_prim_name(m.name)}
        alpha = _principled_alpha(m) if row["kind"] == "principled" else None
        if alpha is not None:
            row["opacity"] = sc.opacity_entry(constant=alpha)
        tr = _principled_transmission(m) if row["kind"] == "principled" else None
        if tr is not None:
            row["transmission"] = tr
        materials[m.name] = row

    mpu = stage.get("meters_per_unit") or 1.0
    cams = []
    for o in scene.objects:
        if o.type != "CAMERA" or o.name not in in_layer or o.hide_render:
            continue
        C = o.data
        cams.append({
            "name": o.name, "prim": prim_for(o, "data"), "xform": prim_for(o, "xform"),
            "active": o == scene.camera,
            "lens_mm": C.lens, "sensor_width_mm": C.sensor_width, "sensor_height_mm": C.sensor_height,
            "sensor_fit": C.sensor_fit, "clip_start": C.clip_start, "clip_end": C.clip_end,
            "ortho": C.type == "ORTHO",
            # where it stands, so the check does not need the stage: metres, Blender's Z up; rotation = the world
            # matrix as Euler XYZ degrees (Blender's convention: a camera with 0,0,0 looks down -Z)
            "position_m": [round(v * mpu, 6) for v in o.matrix_world.translation],
            "rotation_deg": [round(math.degrees(a), 4) for a in o.matrix_world.to_euler("XYZ")],
        })
    cams.sort(key=lambda c: not c["active"])

    sounds = []
    audio_dir = os.path.join(out_dir, "audio")
    for o in scene.objects:
        if o.type != "SPEAKER" or o.name not in in_layer or o.hide_render:
            continue
        S = o.data
        snd = S.sound
        row = {"name": o.name, "file": None, "volume": S.volume, "distance_max": S.distance_max,
               "distance_reference": S.distance_reference, "attenuation": S.attenuation, "pitch": S.pitch,
               "position": [round(v, 6) for v in o.matrix_world.translation],
               "position_m": [round(v * mpu, 6) for v in o.matrix_world.translation],
               "prim": prim_for(o, "xform") if prim_for(o, "xform") in paths else None}
        if snd is None:
            report["warnings"].append("speaker %s has no sound" % o.name)
        else:
            os.makedirs(audio_dir, exist_ok=True)
            name = os.path.basename(bpy.path.abspath(snd.filepath, library=snd.library)) or (snd.name + ".wav")
            dest = os.path.join(audio_dir, name)
            try:
                if snd.packed_file is not None:
                    with open(dest, "wb") as f:
                        f.write(snd.packed_file.data)
                else:
                    shutil.copyfile(bpy.path.abspath(snd.filepath, library=snd.library), dest)
                row["file"] = "audio/" + name
            except Exception as e:
                report["warnings"].append("speaker %s: sound not copied (%s)" % (o.name, e))
        sounds.append(row)

    units = {"system": scene.unit_settings.system, "scale_length": scene.unit_settings.scale_length,
             "usd_meters_per_unit": mpu, "up_axis": stage.get("up_axis") or "Z"}
    return sc.build_sidecar(
        blender=bpy.app.version_string, scene=scene.name, units=units,
        exported_at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        usd=usd_name, objects=objects, lights=lights, materials=materials, cameras=cams, sounds=sounds, stats=stats,
        world=_world_row(scene, report))


def _world_row(scene, report):
    """sidecar.world_entry for the scene's world: a Background node straight into the World Output, its Color either
    plain or an Environment Texture (optionally through a Mapping whose Z rotation turns it); anything else "complex"
    (reported: the intake then keeps WebShip's sky unless lighting.blender_sky says otherwise). No world: None."""
    w = scene.world
    if w is None:
        return None
    if not w.use_nodes or w.node_tree is None:
        return sc.world_entry("color", tuple(w.color), 1.0)
    out = next((n for n in w.node_tree.nodes if n.bl_idname == "ShaderNodeOutputWorld" and n.is_active_output), None) \
        or next((n for n in w.node_tree.nodes if n.bl_idname == "ShaderNodeOutputWorld"), None)
    links = out.inputs["Surface"].links if out else []
    bg = links[0].from_node if links else None
    if bg is None:
        return sc.world_entry("color", (0.0, 0.0, 0.0), 0.0)
    if bg.bl_idname != "ShaderNodeBackground" or bg.inputs["Strength"].links:
        report["warnings"].append("world %s: not a plain Background (%s): not reproduced in Unreal" % (w.name, bg.bl_idname))
        return sc.world_entry("complex")
    strength = bg.inputs["Strength"].default_value
    col = bg.inputs["Color"]
    if not col.links:
        return sc.world_entry("color", tuple(col.default_value), strength)
    src = col.links[0].from_node
    if src.bl_idname == "ShaderNodeTexEnvironment" and src.image is not None:
        rot = 0.0
        vec = src.inputs["Vector"].links
        if vec and vec[0].from_node.bl_idname == "ShaderNodeMapping":
            rot = math.degrees(vec[0].from_node.inputs["Rotation"].default_value[2])
        path = bpy.path.abspath(src.image.filepath, library=src.image.library)
        return sc.world_entry("hdri", (1.0, 1.0, 1.0), strength, os.path.normpath(path), rot)
    report["warnings"].append("world %s: Background colour from %s: not reproduced in Unreal" % (w.name, src.bl_idname))
    return sc.world_entry("complex", (0.0, 0.0, 0.0), strength)


def _proto_of(prim):
    return prim.GetPrototype() if hasattr(prim, "GetPrototype") else prim.GetMaster()


def _prim_tris(mesh):
    counts = mesh.GetFaceVertexCountsAttr().Get()
    return int(sum(max(0, int(c) - 2) for c in counts)) if counts is not None else 0


def _stage_units(st, Usd, UsdGeom):
    """What a reader of the written stage sees, the same rules as the plugin's usd_stage.read (the check's own stage
    read): one UNIT per mesh prim outside any instance and per instance prim.  Returns {"units": {prim path:
    {"tris", "pos_m", "bounds_m"}}, "meshes_unique", "mpu"}; positions are the world bounding-box centre, bounds_m
    its size, both in metres.  `sidecar.stats` and the per-object numbers come from here, so the check can skip the
    stage and still be exact."""
    mpu = float(st.GetMetadata("metersPerUnit") or 1.0)
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())
    proto_tris, proto_meshes = {}, {}

    def proto_stats(proto):
        key = str(proto.GetPath())
        if key not in proto_tris:
            t = n = 0
            for p in Usd.PrimRange(proto):
                if p.IsA(UsdGeom.Mesh):
                    t += _prim_tris(UsdGeom.Mesh(p))
                    n += 1
                elif p.IsInstance():
                    sub = _proto_of(p)
                    if sub and sub.IsValid() and str(sub.GetPath()) != key:
                        a, b = proto_stats(sub)
                        t += a
                        n += b
            proto_tris[key], proto_meshes[key] = t, n
        return proto_tris[key], proto_meshes[key]

    def placed(prim, tris):
        box = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if box.IsEmpty():
            c = xc.GetLocalToWorldTransform(prim).ExtractTranslation()
            centre, size = (c[0], c[1], c[2]), (0.0, 0.0, 0.0)
        else:
            c, sz = box.GetMidpoint(), box.GetSize()
            centre, size = (c[0], c[1], c[2]), (sz[0], sz[1], sz[2])
        return {"tris": tris, "pos_m": [round(v * mpu, 4) for v in centre], "bounds_m": [round(v * mpu, 4) for v in size]}

    units, unique, tris_unique = {}, 0, 0
    for prim in st.Traverse():            # the default predicate skips what lives under an instance
        if prim.IsInstance():
            proto = _proto_of(prim)
            if proto and proto.IsValid():
                units[str(prim.GetPath())] = dict(placed(prim, proto_stats(proto)[0]), inst=True)
        elif prim.IsA(UsdGeom.Mesh):
            unique += 1
            t = _prim_tris(UsdGeom.Mesh(prim))
            tris_unique += t
            units[str(prim.GetPath())] = placed(prim, t)
    unique += sum(proto_meshes.values())
    # each prototype's own meshes once (a prototype's nested instances count in THEIR prototype)
    for proto in st.GetPrototypes() if hasattr(st, "GetPrototypes") else st.GetMasters():
        tris_unique += sum(_prim_tris(UsdGeom.Mesh(p)) for p in Usd.PrimRange(proto) if p.IsA(UsdGeom.Mesh))
    return {"units": units, "meshes_unique": unique, "triangles_unique": tris_unique, "mpu": mpu}


def _inspect_stage(usd_path, report):
    out = {"available": False}
    try:
        from pxr import Usd, UsdGeom, UsdLux  # bundled with Blender
    except Exception:
        report["warnings"].append("pxr not importable: the written stage was not inspected")
        return out
    st = Usd.Stage.Open(usd_path)
    out["available"] = True
    out["meters_per_unit"] = UsdGeom.GetStageMetersPerUnit(st)
    out["up_axis"] = str(UsdGeom.GetStageUpAxis(st))
    paths = set()
    for p in st.Traverse():
        paths.add(str(p.GetPath()))
    out["paths"] = paths
    protos = list(st.GetPrototypes())
    out["prototypes"] = len(protos)
    out["instances"] = sum(1 for p in st.Traverse() if p.IsInstance())
    skel = skels = meshes = no_st = lights = dome = cams = proto_lights = empty_meshes = 0
    examples = []

    def walk(prim):
        nonlocal skel, skels, meshes, no_st, lights, dome, cams, proto_lights, empty_meshes
        for p in Usd.PrimRange(prim, Usd.TraverseInstanceProxies()):
            key = str(p.GetPath())
            t = p.GetTypeName()
            if t == "SkelRoot":
                skel += 1
            elif t == "Skeleton":
                skels += 1
            elif t == "Mesh":
                if p.IsInstanceProxy():
                    continue
                counts = UsdGeom.Mesh(p).GetFaceVertexCountsAttr().Get()
                if not counts:
                    empty_meshes += 1      # no faces: nothing to texture, not a defect
                    continue
                meshes += 1
                if not UsdGeom.PrimvarsAPI(p).GetPrimvar("st").IsDefined():
                    no_st += 1
                    if len(examples) < 5:
                        examples.append(key)
            elif t == "DomeLight":
                dome += 1
            elif p.HasAPI(UsdLux.LightAPI) or t.endswith("Light"):
                if key.startswith("/__Prototype"):
                    proto_lights += 1
                elif not p.IsInstanceProxy():
                    lights += 1
            elif t == "Camera":
                if not p.IsInstanceProxy():
                    cams += 1

    walk(st.GetPseudoRoot())
    for pr in protos:
        walk(pr)
    out.update(_stage_units(st, Usd, UsdGeom))
    out.update(skel_roots=skel, skeletons=skels, meshes=meshes, empty_meshes=empty_meshes, meshes_without_st=no_st,
               meshes_without_st_examples=examples, lights=lights, lights_in_prototypes=proto_lights, dome_lights=dome, cameras=cams)
    return out


# --------------------------------------------------------------------------- reports

def _write_reports(out_dir, report):
    with open(os.path.join(out_dir, "export_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    L = ["# WebShip Blender export report", "",
         "- scene: `%s`, Blender %s, result: **%s**" % (report["scene"], report["blender"],
                                                         "OK" if report["ok"] else "FAILED"),
         "- output: `%s`" % report["out_dir"], ""]
    if report["errors"]:
        L += ["## Errors"] + ["- " + e for e in report["errors"]] + [""]
    if report["warnings"]:
        L += ["## Warnings"] + ["- " + w for w in report["warnings"]] + [""]
    if report["missing_libraries"]:
        L += ["## Missing linked libraries"] + ["- `%s`" % m for m in report["missing_libraries"]] + [""]
    if report["counts"]:
        L += ["## Counts"] + ["- %s: %s" % kv for kv in report["counts"].items()] + [""]
    if report["stage"]:
        L += ["## Stage"] + ["- %s: %s" % kv for kv in report["stage"].items()] + [""]
    L += ["## Frozen to static meshes (%d)" % len(report["frozen_objects"])]
    L += ["- %s (%s)" % (f["name"], f["reason"]) for f in report["frozen_objects"]] + [""]
    L += ["## Curves / text turned into meshes (%d)" % len(report["converted_curves"])]
    L += ["- " + n for n in report["converted_curves"]] + [""]
    L += ["## Excluded from the export (%d)" % len(report["excluded_objects"])]
    L += ["- %s [%s]: %s" % (e["name"], e["type"], e["reason"]) for e in report["excluded_objects"]] + [""]
    L += ["## UV maps added (%d)" % len(report["uv_maps_added"])]
    L += ["- %s (%s)" % (u["mesh"], u["method"]) for u in report["uv_maps_added"]] + [""]
    if report["uv_skipped"]:
        L += ["## UV maps NOT added"] + ["- %s: %s" % (u["mesh"], u["reason"]) for u in report["uv_skipped"]] + [""]
    L += mb.report_lines(report.get("material_bake"))
    lmr = report.get("lightmap_uvs")
    if lmr:
        c = lmr["counts"]
        L += ["## Lightmap UVs (wsLightmap)",
              "- %s meshes in the sidecar (%s made, %s kept), %s M texels at their resolution, %s s; read back from the "
              "stage: %s" % (c.get("in_sidecar", c.get("meshes")), c.get("made"), c.get("kept"),
                             round((c.get("texels") or 0) / 1e6, 2), c.get("seconds"), c.get("stage_checked"))]
        L += ["- NOT given (Unreal generates them): %s: %s" % kv for kv in sorted(lmr["failed"].items())] + [""]
    L += ["## USD arguments the operator does not have (%d)" % len(report["unknown_usd_args"])]
    L += ["- `%s` = %r: %s" % (u["arg"], u["wanted"], u["why"]) for u in report["unknown_usd_args"]] + [""]
    with open(os.path.join(out_dir, "export_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
