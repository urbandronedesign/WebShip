"""WebShip for Blender: reflection probes (Docs/PLAN_BLENDER_BAKE.md L5 (b) + (c)).

(b) Where: the scene's own light probe objects (SPHERE, Blender 5.x's name for the reflection cubemap), else rooms found
in the geometry by the auto-placer (probe_place.py: the pure rules).  The export writes them into the sidecar
(`probes`, Blender frame); the web export's step `blenderprobes` (Tools/three/blender_probes.py) runs `run_job` on the
source .blend and writes the viewer's `probes_blender.json` (glTF frame).

(c) What they see: per probe, Cycles renders an equirectangular panorama from the probe's point (every light, glossy
interreflection, the lamps and the world as the artist made them; the scene's own light paths and clamps, indirect
clamped at 10 when the scene does not clamp, OpenImageDenoise), scaled by `gain` (the intake's per_watt: the export's
units) and written as Radiance RGBE (`.hdr`): the viewer decodes it with the HDRLoader it already uses for the sky
(Quest-safe: CPU decode to half float, no float textures needed), draws it into the probe's cube and pre-filters it
with the same PMREM as a live capture, so nothing downstream changes.  A second, half-size copy serves the Quest tier.
Orientation: the camera at Euler (90, 0, -90) deg looks along +X with Z up, and Cycles' equirectangular image is then
exactly three.js' equirect layout in the glTF frame (+X in the middle, Blender +Y = glTF -Z a quarter in from the left,
up at the top; checked with coloured markers, tests/test_probes_blender.py).

Runs on a THROWAWAY session (Tools/blender/probes_blend.py, -b -Y): the scene is changed in memory and never saved.
"""
import json
import math
import os
import time

import bpy

from . import probe_place as pp
from . import sidecar as sc

PROBE_DIR = "probes_blender"
PROBE_JSON = "probes_blender.json"

DEFAULT_JOB = {
    "out_dir": None,            # the web export folder (<Project>/WebShip/three): probes_blender.json + probes_blender/
    "scene": None,
    "place": {},                # auto-placer overrides (probe_place.PLACE_DEFAULTS)
    "bake": True,               # False: placement only (the viewer captures them live)
    "size": [1024, 512],        # desktop panorama (a 256 px cube face holds ~ 1024 / 4)
    "size_quest": [512, 256],   # the Quest tier's (128 px cube)
    "samples": 256,
    "clamp_indirect": None,     # None: the scene's, else 10 when the scene does not clamp
    "gain": 1.0,                # x radiance: the intake's per_watt (Blender units -> the export's)
    "device": "AUTO",
    "max_probes": None,         # overrides place.max_probes
}


# ---------- (b) where ----------

def authored_probes(scene):
    rows = []
    for o in scene.objects:
        if o.type != "LIGHT_PROBE" or o.hide_render or o.data.type not in ("SPHERE", "CUBEMAP"):
            continue
        d = o.data
        rows.append(pp.authored_row(o.name, [list(r) for r in o.matrix_world], d.influence_type, d.influence_distance,
                                    getattr(d, "use_custom_parallax", False), getattr(d, "parallax_type", None),
                                    getattr(d, "parallax_distance", None)))
    return rows


def _collection_parents():
    par = {}
    for c in bpy.data.collections:
        for ch in c.children:
            par.setdefault(ch.name, []).append(c)
    return par


def _role(o, parents):
    """The sidecar role of an object (its custom property, else its collections' names, nearest first, up the tree)."""
    p = sc.normalize_role(o.get(sc.ROLE_PROPERTY)) if hasattr(o, "get") else None
    if p:
        return p
    names, todo, seen = [], list(o.users_collection), set()
    while todo:
        c = todo.pop(0)
        if c.name in seen:
            continue
        seen.add(c.name)
        names.append(c.name)
        todo.extend(parents.get(c.name, []))
    return sc.role_from_names(names)


def scene_bvh(scene, min_object_m=0.3, site_max_m=200.0, log=print):
    """One BVH of the render-visible meshes that shape rooms: no vegetation / people / hidden roles, nothing the camera
    does not see (light portals), no object under min_object_m on every axis (props, leaves).  -> (bvh, lo, hi, count),
    lo / hi = the SITE: the bounds of the objects under site_max_m across (a ground plane or terrain running to the
    horizon, a sky dome, is in the BVH but does not stretch the grid; all objects when every one is that big)."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    dg = bpy.context.evaluated_depsgraph_get()
    verts, tris, n_obj, off = [], [], 0, 0
    lo = np.full(3, np.inf); hi = np.full(3, -np.inf)
    alo = np.full(3, np.inf); ahi = np.full(3, -np.inf)
    cache, parents, roles_of = {}, _collection_parents(), {}

    def role(o):
        if o.name not in roles_of:
            roles_of[o.name] = _role(o, parents)
        return roles_of[o.name]
    for inst in dg.object_instances:
        ob = inst.object
        if ob.type != "MESH":
            continue
        orig = ob.original
        if not getattr(orig, "visible_camera", True):
            continue
        roles = {role(orig)}
        if inst.is_instance and inst.parent is not None:
            roles.add(role(inst.parent.original))
        if roles & {"vegetation", "people", "hide"}:
            continue
        key = (orig.name, ob.data.name)
        if key not in cache:
            me = ob.to_mesh()
            me.calc_loop_triangles()
            v = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", v)
            t = np.empty(len(me.loop_triangles) * 3, np.int64); me.loop_triangles.foreach_get("vertices", t)
            cache[key] = (v.reshape(-1, 3), t.reshape(-1, 3))
            ob.to_mesh_clear()
        v, t = cache[key]
        if not len(t):
            continue
        m = np.array(inst.matrix_world, np.float64)
        w = v @ m[:3, :3].T + m[:3, 3]
        size = w.max(0) - w.min(0)
        if size.max() < min_object_m:
            continue
        alo = np.minimum(alo, w.min(0)); ahi = np.maximum(ahi, w.max(0))
        if max(size[0], size[1]) < site_max_m:
            lo = np.minimum(lo, w.min(0)); hi = np.maximum(hi, w.max(0))
        verts.append(w); tris.append(t + off); off += len(w); n_obj += 1
    if not verts:
        return None, None, None, 0
    if not np.isfinite(lo).all():
        lo, hi = alo, ahi
    lo[2], hi[2] = min(lo[2], alo[2]), max(hi[2], ahi[2])
    V = np.concatenate(verts); T = np.concatenate(tris)
    log("WEBSHIP_BLENDER_PROBES bvh: %d objects, %d triangles" % (n_obj, len(T)))
    return BVHTree.FromPolygons(V.tolist(), T.tolist(), all_triangles=True), lo.tolist(), hi.tolist(), n_obj


def auto_probes(scene, opts=None, log=print):
    """The auto-placer: columns sampled on a grid (every upward-facing surface down the column, its headroom), walkable
    floors flooded into rooms, probes placed (probe_place.place).  -> (rows, stats)."""
    from mathutils import Vector
    o = dict(pp.PLACE_DEFAULTS); o.update(opts or {})
    t0 = time.time()
    bvh, lo, hi, n = scene_bvh(scene, o["min_object_m"], o["site_max_m"], log)
    if bvh is None:
        return [], {"rooms": 0, "why": "no geometry"}
    cell = o["cell_m"] or pp.default_cell(lo, hi)
    nx = int(math.ceil((hi[0] - lo[0]) / cell)); ny = int(math.ceil((hi[1] - lo[1]) / cell))
    top = hi[2] + 1.0
    down, up = Vector((0, 0, -1)), Vector((0, 0, 1))
    columns = {}
    for ix in range(nx):
        x = lo[0] + (ix + 0.5) * cell
        for iy in range(ny):
            y = lo[1] + (iy + 0.5) * cell
            hits, z = [], top
            for _ in range(24):
                loc, nrm, _i, _d = bvh.ray_cast(Vector((x, y, z)), down, z - lo[2] + 1.0)
                if loc is None:
                    break
                if nrm.z > 0.7:
                    hits.append(loc.z)
                z = loc.z - 0.002

            def headroom(zf, x=x, y=y):
                # the first face above, seen from below, is a ceiling (it faces down); one facing UP is the inside of a
                # closed solid (a hedge, a wall's core: Pavilion's hedges were "rooms"): not walkable (-1)
                loc, nrm, _i, d = bvh.ray_cast(Vector((x, y, zf + 0.05)), up, 1e4)
                return None if loc is None else (-1.0 if nrm.z > 0.1 else d + 0.05)
            lv = pp.walkable_levels(hits, headroom, o["headroom_m"])
            if lv:
                columns[(ix, iy)] = lv

    def joined(a, b):
        za, ca = columns[a[:2]][a[2]]; zb, cb = columns[b[:2]][b[2]]
        heads = [c - z for c, z in ((ca, za), (cb, zb)) if c is not None]
        h = min([o["sight_m"]] + [0.85 * x for x in heads])
        pa = Vector((lo[0] + (a[0] + 0.5) * cell, lo[1] + (a[1] + 0.5) * cell, max(za, zb) + h))
        pb = Vector((lo[0] + (b[0] + 0.5) * cell, lo[1] + (b[1] + 0.5) * cell, max(za, zb) + h))
        d = pb - pa
        loc, _n, _i, _d = bvh.ray_cast(pa, d.normalized(), d.length)
        return loc is None
    room_list = pp.rooms(columns, o["step_m"], joined)
    rows = pp.place(columns, room_list, cell, o, origin=(lo[0], lo[1]))
    kept = sorted({r["room"] for r in rows})
    stats = {"cell_m": round(cell, 3), "columns": len(columns), "grid": [nx, ny], "regions": len(room_list),
             "rooms": len(kept), "probes": len(rows), "objects": n, "seconds": round(time.time() - t0, 2),
             "room_m2": [rows[[r["room"] for r in rows].index(k)]["room_m2"] for k in kept]}
    return rows, stats


def scene_probes(scene, opts=None, log=print):
    """(b): the authored probes when the scene has any, else the auto-placer's.  -> (rows, info)."""
    rows = authored_probes(scene)
    if rows:
        return rows, {"placement": "authored", "probes": len(rows)}
    rows, st = auto_probes(scene, opts, log)
    return rows, dict(st, placement="auto")


def _mirror_values(m):
    """(metallic, roughness) of a material's surface when they are constants: a Principled BSDF (its unlinked Metallic
    and Roughness), or a Glossy / Metallic BSDF alone (metallic 1); None for anything driven by a texture or mixed."""
    if m is None or not getattr(m, "node_tree", None):
        return None, None
    out = next((n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if out is None or not out.inputs["Surface"].is_linked:
        return None, None
    n = out.inputs["Surface"].links[0].from_node
    if n.type == "BSDF_PRINCIPLED":
        me, ro = n.inputs.get("Metallic"), n.inputs.get("Roughness")
        if me is None or ro is None or me.is_linked or ro.is_linked:
            return None, None
        return float(me.default_value), float(ro.default_value)
    if n.type in ("BSDF_GLOSSY", "BSDF_METALLIC", "BSDF_ANISOTROPIC"):
        ro = n.inputs.get("Roughness")
        return (1.0, float(ro.default_value)) if ro is not None and not ro.is_linked else (None, None)
    return None, None


def scene_mirrors(scene):
    """The scene's planar mirrors (probe_place.mirror_plane over the faces of each render-visible mesh's mirror-like
    slot, world space): rows {name, material, position, normal, area_m2}, Blender frame."""
    import numpy as np
    vl = scene.view_layers[0]
    dg = vl.depsgraph if hasattr(vl, "depsgraph") else bpy.context.evaluated_depsgraph_get()
    unit = scene.unit_settings.scale_length or 1.0
    vals = {}
    rows = []
    for inst in dg.object_instances:
        ob = inst.object
        if ob is None or ob.type != "MESH" or ob.original.hide_render:
            continue
        slots = [s.material.original if s.material is not None else None for s in ob.material_slots]
        want = [i for i, m in enumerate(slots) if m is not None and
                pp.mirror_material(*vals.setdefault(m.name, _mirror_values(m)))]
        if not want:
            continue
        me = ob.data
        n = len(me.polygons)
        if not n:
            continue
        mi = np.empty(n, np.int32); me.polygons.foreach_get("material_index", mi)
        ce = np.empty(3 * n, np.float32); me.polygons.foreach_get("center", ce)
        no = np.empty(3 * n, np.float32); me.polygons.foreach_get("normal", no)
        ar = np.empty(n, np.float32); me.polygons.foreach_get("area", ar)
        M = np.array(inst.matrix_world, np.float64)
        R = M[:3, :3]
        ce = ce.reshape(-1, 3) @ R.T + M[:3, 3]
        no = no.reshape(-1, 3) @ np.linalg.inv(R)            # normals by the inverse transpose
        ln = np.maximum(np.linalg.norm(no, axis=1), 1e-12)
        no /= ln[:, None]
        ar = ar * abs(float(np.linalg.det(R))) * ln            # a flat face's area: det(R) |R^-T n| (any scale)
        for i in want:
            sel = mi == i
            if not sel.any():
                continue
            pl = pp.mirror_plane((ce[sel] * unit).tolist(), no[sel].tolist(), (ar[sel] * unit * unit).tolist())
            if pl is not None:
                name = ob.original.name if not inst.is_instance else "%s|%s" % (inst.parent.original.name, ob.original.name)
                rows.append(dict(pl, name=name, material=slots[i].name))
    return rows


# ---------- (c) what they see ----------

def _write_hdr(path, rgb, w, h):
    """rgb: float32 (h, w, 3), row 0 = the TOP of the image -> Radiance RGBE."""
    import numpy as np
    img = bpy.data.images.new("ws_probe_out", w, h, float_buffer=True, alpha=False)
    try:
        rgba = np.ones((h, w, 4), np.float32); rgba[..., :3] = rgb
        img.pixels.foreach_set(rgba[::-1].ravel())      # Blender's rows go bottom-up
        img.filepath_raw = path
        img.file_format = "HDR"
        img.save()
    finally:
        bpy.data.images.remove(img)


def _downscale(rgb, f):
    """Box filter by an integer factor (the Quest copy)."""
    h, w = rgb.shape[:2]
    return rgb[:h - h % f, :w - w % f].reshape(h // f, f, w // f, f, 3).mean((1, 3))


def render_panoramas(scene, rows, job, out_dir, log=print):
    """(c): one Cycles equirect per probe -> <out_dir>/probes_blender/<i>_<name>.hdr (+ _q.hdr).  Adds row["baked"]."""
    import numpy as np
    from . import light_bake as lb
    report = {"warnings": []}
    typ, names = lb.setup_device(scene, job.get("device") or "AUTO", report)
    r, cy = scene.render, scene.cycles
    r.engine = "CYCLES"
    w, h = job["size"]; wq, hq = job["size_quest"]
    r.resolution_x, r.resolution_y, r.resolution_percentage = int(w), int(h), 100
    r.film_transparent = False
    r.use_compositing = False
    if hasattr(r, "use_sequencer"):
        r.use_sequencer = False
    cy.samples = int(job["samples"])
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
    except TypeError:
        pass
    if job.get("clamp_indirect") is not None:
        cy.sample_clamp_indirect = float(job["clamp_indirect"])
    elif not cy.sample_clamp_indirect:
        cy.sample_clamp_indirect = 10.0
    r.image_settings.file_format = "OPEN_EXR"
    r.image_settings.color_depth = "32"
    cam = bpy.data.cameras.new("ws_probe_cam")
    cam.type = "PANO"
    if hasattr(cam, "panorama_type"):
        cam.panorama_type = "EQUIRECTANGULAR"
    else:
        cam.cycles.panorama_type = "EQUIRECTANGULAR"
    cam.clip_start = 0.02
    co = bpy.data.objects.new("ws_probe_cam", cam)
    scene.collection.objects.link(co)
    scene.camera = co
    co.rotation_euler = (math.pi / 2, 0.0, -math.pi / 2)
    os.makedirs(os.path.join(out_dir, PROBE_DIR), exist_ok=True)
    tmp = os.path.join(out_dir, PROBE_DIR, "_render.exr")
    gain = float(job.get("gain") or 1.0)
    total = 0.0
    for i, row in enumerate(rows):
        t0 = time.time()
        co.location = row["position"]
        r.filepath = tmp
        bpy.ops.render.render(write_still=True, scene=scene.name)
        im = bpy.data.images.load(tmp)
        try:
            px = np.empty(im.size[0] * im.size[1] * 4, np.float32); im.pixels.foreach_get(px)
            rgb = px.reshape(im.size[1], im.size[0], 4)[::-1, :, :3] * gain
        finally:
            bpy.data.images.remove(im)
        rgb = np.nan_to_num(np.clip(rgb, 0, 65000), nan=0.0)
        stem = "%02d_%s" % (i, sc.safe_prim_name(row["name"]))
        f, fq = os.path.join(PROBE_DIR, stem + ".hdr"), os.path.join(PROBE_DIR, stem + "_q.hdr")
        _write_hdr(os.path.join(out_dir, f), rgb, int(w), int(h))
        _write_hdr(os.path.join(out_dir, fq), _downscale(rgb, max(1, int(w) // int(wq))), int(wq), int(hq))
        L = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
        # solid-angle weights of an equirect row (cos latitude): the panorama's mean radiance, as the viewer's SH sees it
        lat = (0.5 - (np.arange(int(h)) + 0.5) / int(h)) * math.pi
        wt = np.cos(lat)[:, None] * np.ones((1, int(w)))
        row["baked"] = {"hdr": f.replace(os.sep, "/"), "hdr_quest": fq.replace(os.sep, "/"),
                        "size": [int(w), int(h)], "size_quest": [int(wq), int(hq)],
                        "mb": round(os.path.getsize(os.path.join(out_dir, f)) / 1048576, 3),
                        "mb_quest": round(os.path.getsize(os.path.join(out_dir, fq)) / 1048576, 3),
                        "mean_luminance": round(float((L * wt).sum() / wt.sum()), 5),
                        "max_luminance": round(float(L.max()), 3), "seconds": round(time.time() - t0, 2)}
        total += time.time() - t0
        log("WEBSHIP_BLENDER_PROGRESS %d/%d probe %s %.1f s" % (i + 1, len(rows), row["name"], time.time() - t0))
    if os.path.exists(tmp):
        os.remove(tmp)
    return {"device": typ, "devices": names, "samples": int(job["samples"]), "size": [int(w), int(h)],
            "size_quest": [int(wq), int(hq)], "gain": gain, "clamp_indirect": round(float(cy.sample_clamp_indirect), 3),
            "seconds": round(total, 1), "format": "rgbe", "warnings": report["warnings"]}


def run_job(job, log=print):
    """The headless entry: (b) + (c) on the open .blend -> <out_dir>/probes_blender.json.  -> (ok, summary)."""
    j = dict(DEFAULT_JOB); j.update(job or {})
    if not j.get("out_dir"):
        return False, "job needs out_dir"
    scene = bpy.data.scenes[j["scene"]] if j.get("scene") else bpy.context.scene
    vl = scene.view_layers[0]
    from . import light_bake as lb
    lb._render_visibility(scene, vl)
    opts = dict(j.get("place") or {})
    if j.get("max_probes"):
        opts["max_probes"] = int(j["max_probes"])
    rows, info = scene_probes(scene, opts, log)
    errs = pp.validate_probes(rows)
    if errs:
        return False, "; ".join(errs[:3])
    out = {"version": 1, "frame": "glTF, metres, Y up; (x, y, z) = (X, Z, -Y)_blender",
           "source": "blender", "blend": os.path.basename(bpy.data.filepath), "scene": scene.name,
           "placement": info, "probes": None, "bake": None, "scenarios": {}}
    os.makedirs(j["out_dir"], exist_ok=True)
    if rows and j.get("bake"):
        out["bake"] = render_panoramas(scene, rows, j, j["out_dir"], log)
    vrows = pp.to_viewer(rows)
    for v, r in zip(vrows, rows):
        if "baked" in r:
            v["baked"] = r["baked"]
    out["probes"] = vrows
    # planar mirrors (probe_place MIRROR_*): the viewer draws a real-time reflection there, as at a PlanarReflection
    try:
        out["planar"] = pp.to_viewer_planar(scene_mirrors(scene))
    except Exception as e:  # noqa: BLE001 - the probes still go out
        out["planar"] = []
        out["planar_error"] = "%s: %s" % (type(e).__name__, e)
    with open(os.path.join(j["out_dir"], PROBE_JSON), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    mb = sum(p["baked"]["mb"] for p in vrows if "baked" in p)
    mbq = sum(p["baked"]["mb_quest"] for p in vrows if "baked" in p)
    return True, "%d probes (%s%s), %d mirrors%s" % (len(rows), info.get("placement"),
                                         ", %d rooms" % info["rooms"] if "rooms" in info else "", len(out["planar"]),
                                         (", baked %.1f s, %.2f MB desktop + %.2f MB Quest" % (out["bake"]["seconds"], mb, mbq))
                                         if out["bake"] else ", not baked")
