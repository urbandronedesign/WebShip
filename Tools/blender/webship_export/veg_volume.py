"""WebShip for Blender: the vegetation irradiance volume (Docs/PLAN_BLENDER_BAKE.md X2).

Plants are lit in the viewer by a grid of irradiance probes over the site that Cycles bakes here, sampled per pixel by
every plant material (Tools/three/viewer/vegetation.js), instead of one colour per plant (light_bake's `vegetation`
"constant") or the viewer's unlit fill (the trees no lightmap layout can hold).  The rules (grid, directions, fit,
encoding) are pure and live in veg_place.py; this file does the Blender half on a THROWAWAY session
(Tools/blender/vegvolume_blend.py, -b -Y): the scene is changed in memory and never saved.

How a probe is measured.  The probes are one mesh of tiny triangles, 14 per probe (veg_place.directions), invisible
to every ray (so they occlude nothing, each other included), baked by Cycles as a DIFFUSE bake (direct + indirect, the
colour pass off: the irradiance in the light bake's units) into a colour attribute per face corner: the scene's own
lights, world, light paths and clamps, the plants included, so a probe inside a crown sees the crown.  A second, small
bake (one triangle per probe facing the sun, the world black, every other light hidden, direct only) gives the sun's
visibility V at the probe.  The fit takes the sun's direct share out of the 14 values and keeps the rest as a colour
and an L1 direction; the viewer adds the sun back analytically (exact in direction, the grid's shadow).  A probe inside
solid geometry (under the ground, in a hedge, a wall: a ray up meets a surface facing up) is filled from its valid
neighbours.

Per-material translucency (the leaf's light through it, Cycles' Translucent BSDF in Poly Haven's plant groups) is read
off each vegetation material's node tree and written beside the volume: the viewer lights the back of a leaf with it.
"""
import json
import math
import os
import time

import bpy

from . import veg_place as vp

OUT_JSON = "vegetation.json"
OUT_DIR = "vegetation"
OUT_BIN = "volume.bin"

DEFAULT_JOB = {
    "out_dir": None,            # the web export folder (<Project>/WebShip/three): vegetation.json + vegetation/volume.bin
    "scene": None,
    "place": {},                # veg_place.PLACE_DEFAULTS overrides (cell_m, fine_cell_m, max_probes, ...)
    "fine_box": None,           # the play zone, glTF frame {minX, maxX, minZ, maxZ} (web export: intake zones.play);
                                # None: the scene's cameras' footprint padded by fine_pad_m
    "fine_pad_m": 15.0,
    "samples": 128,             # per face corner (3 corners a direction)
    "sun_samples": 32,
    "gain": 1.0,                # x irradiance: the intake's per_watt (Blender units -> the export's), as the lightmaps
    "device": "AUTO",
    "glb": None,                # the web export's scene.glb: per-vertex sky occlusion of its plant meshes (none: skipped)
    "work_dir": None,           # where vertex_ao.bin / .json go for veg_vertex.mjs (not published); None: out_dir/vegetation
    "ao_samples": 64,
}


def _log(msg):
    print(msg, flush=True)


def vegetation_objects(scene, vl):
    """The render-visible mesh instances with the vegetation role (the export's rule, as light_bake): ->
    (list of (object name, its 8 box corners in the glTF frame), set of materials)."""
    from . import exporter as ex
    parents = ex._collection_parents(scene)
    roles = {}

    def role_of(x):
        k = x.as_pointer()
        if k not in roles:
            roles[k] = ex._role_of(x, scene, parents)
        return roles[k]
    import mathutils
    dg = bpy.context.evaluated_depsgraph_get()
    out, mats = [], set()
    for inst in dg.object_instances:
        ob = inst.object
        if ob.type != "MESH":
            continue
        o = ob.original
        veg = role_of(o) == "vegetation" or (inst.is_instance and inst.parent is not None
                                             and role_of(inst.parent.original) == "vegetation")
        if not veg:
            continue
        # the box now: an instance's object is a temporary of the iteration (read later, it is another one's)
        M = inst.matrix_world
        out.append((o.name, [vp.to_gltf(tuple(M @ mathutils.Vector(c))) for c in ob.bound_box]))
        for s in o.material_slots:
            if s.material is not None:
                mats.add(s.material)
    return out, mats


def _bounds_gltf(objs):
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for _, corners in objs:
        for p in corners:
            for a in range(3):
                lo[a] = min(lo[a], p[a])
                hi[a] = max(hi[a], p[a])
    return lo, hi


def _camera_box(scene, pad):
    cams = [o for o in scene.objects if o.type == "CAMERA" and not o.hide_render]
    if not cams:
        return None
    ps = [vp.to_gltf(tuple(o.matrix_world.translation)) for o in cams]
    return {"minX": min(p[0] for p in ps) - pad, "maxX": max(p[0] for p in ps) + pad,
            "minZ": min(p[2] for p in ps) - pad, "maxZ": max(p[2] for p in ps) + pad}


def _sun(scene):
    """The strongest render-visible sun lamp: (object, to-sun unit vector glTF, rgb W/m2) or None."""
    best = None
    for o in scene.objects:
        if o.type != "LIGHT" or o.data.type != "SUN" or o.hide_render:
            continue
        e = float(o.data.energy)
        if best is None or e > best[0]:
            best = (e, o)
    if best is None or best[0] <= 0:
        return None
    o = best[1]
    import mathutils
    v = (o.matrix_world.to_3x3() @ mathutils.Vector((0.0, 0.0, 1.0))).normalized()
    c = o.data.color
    return o, vp.to_gltf(tuple(v)), [best[0] * c[0], best[0] * c[1], best[0] * c[2]]


def _valid(points_b, bvh):
    """Per probe (Blender frame): False when a ray up meets a surface facing up (under the ground, inside a closed solid:
    probe_place's rule) or a ray down meets nothing (below everything)."""
    from mathutils import Vector
    up, down = Vector((0.0, 0.0, 1.0)), Vector((0.0, 0.0, -1.0))
    out = []
    for p in points_b:
        v = Vector(p)
        loc, nrm, _, _ = bvh.ray_cast(v, up)
        if loc is not None and nrm.z > 0.0:
            out.append(False)
            continue
        loc, nrm, _, _ = bvh.ray_cast(v, down)
        out.append(loc is not None)
    return out


def _probe_mesh(name, centres, dirs, size=0.004, offset=0.006):
    """One triangle per (centre, direction): its face normal = the direction, offset along it.  centres (N, 3) and dirs
    (K, 3) numpy, Blender frame -> a mesh object (not linked) with a FLOAT_COLOR corner attribute 'E'."""
    import numpy as np
    N, K = len(centres), len(dirs)
    d = np.asarray(dirs, np.float64)
    ref = np.where(np.abs(d[:, 2:3]) < 0.9, np.array([[0.0, 0.0, 1.0]]), np.array([[1.0, 0.0, 0.0]]))
    t = np.cross(ref, d)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    b = np.cross(d, t)
    ang = np.array([0.0, 2.0 * math.pi / 3.0, 4.0 * math.pi / 3.0])
    # counter-clockwise around d seen from its tip: the face normal is +d
    corners = (np.cos(ang)[None, :, None] * t[:, None, :] + np.sin(ang)[None, :, None] * b[:, None, :]) * size
    tri = d[:, None, :] * offset + corners                                     # (K, 3, 3)
    V = (np.asarray(centres, np.float64)[:, None, None, :] + tri[None]).reshape(-1, 3).astype(np.float32)
    me = bpy.data.meshes.new(name)
    nv = len(V)
    me.vertices.add(nv)
    me.vertices.foreach_set("co", V.ravel())
    me.loops.add(nv)
    me.loops.foreach_set("vertex_index", np.arange(nv, dtype=np.int32))
    me.polygons.add(nv // 3)
    me.polygons.foreach_set("loop_start", np.arange(0, nv, 3, dtype=np.int32))
    me.update(calc_edges=True)
    attr = me.color_attributes.new("E", "FLOAT_COLOR", "CORNER")
    me.color_attributes.active_color = attr
    ob = bpy.data.objects.new(name, me)
    for a in ("visible_camera", "visible_shadow", "visible_diffuse", "visible_glossy", "visible_transmission",
              "visible_volume_scatter"):
        if hasattr(ob, a):
            setattr(ob, a, False)
    mat = bpy.data.materials.new(name + "_mat")
    mat.use_nodes = True
    me.materials.append(mat)
    return ob, N, K


def _bake(scene, ob, passes):
    vl = scene.view_layers[0]
    scene.collection.objects.link(ob)
    vl.update()
    for o in vl.objects:
        o.select_set(o == ob)
    vl.objects.active = ob
    with bpy.context.temp_override(scene=scene, view_layer=vl, active_object=ob, object=ob, selected_objects=[ob],
                                   selected_editable_objects=[ob]):
        r = bpy.ops.object.bake(type="DIFFUSE", pass_filter=set(passes), target="VERTEX_COLORS", use_clear=True)
    if "FINISHED" not in r:
        raise RuntimeError("bake did not finish (%s)" % r)
    import numpy as np
    me = ob.data
    v = np.empty(len(me.loops) * 4, np.float32)
    me.color_attributes["E"].data.foreach_get("color", v)
    scene.collection.objects.unlink(ob)
    return v.reshape(-1, 3, 4)[:, :, :3].mean(axis=1)                          # (faces, 3): the 3 corners averaged


# ---------- translucency of a leaf material

def _const(sock, ctx, depth=0):
    """A socket's value when it reduces to constants through group inputs and simple maths; textures and other
    sources read as 1 (an alpha or a mask: the factor where the leaf is)."""
    if depth > 24:
        return 1.0
    if not sock.is_linked:
        v = getattr(sock, "default_value", 1.0)
        try:
            return float(v)
        except TypeError:
            return float(sum(v[:3]) / 3.0)
    fs = sock.links[0].from_socket
    n = fs.node
    if n.type == "REROUTE":
        return _const(n.inputs[0], ctx, depth + 1)
    if n.type == "GROUP_INPUT" and ctx:
        gnode, gctx = ctx[-1]
        s = gnode.inputs.get(fs.name)
        return _const(s, gctx, depth + 1) if s is not None else 1.0
    if n.type == "VALUE":
        return float(n.outputs[0].default_value)
    if n.type == "MATH":
        a = _const(n.inputs[0], ctx, depth + 1)
        b = _const(n.inputs[1], ctx, depth + 1)
        op = n.operation
        r = {"MULTIPLY": a * b, "ADD": a + b, "SUBTRACT": a - b, "DIVIDE": a / b if b else 0.0,
             "MINIMUM": min(a, b), "MAXIMUM": max(a, b), "POWER": a ** b if a >= 0 else 0.0}.get(op, a)
        return min(max(r, 0.0), 1.0) if n.use_clamp else r
    return 1.0


def _translucent_paths(nt, sock, w, ctx, out, depth=0):
    """Walk the shader tree from `sock`, carrying the weight; collect (weight, value scale) of Translucent BSDFs."""
    if depth > 32 or not sock.is_linked:
        return
    fs = sock.links[0].from_socket
    n = fs.node
    if n.type == "REROUTE":
        _translucent_paths(nt, n.inputs[0], w, ctx, out, depth + 1)
    elif n.type == "MIX_SHADER":
        f = min(max(_const(n.inputs[0], ctx), 0.0), 1.0)
        _translucent_paths(nt, n.inputs[1], w * (1.0 - f), ctx, out, depth + 1)
        _translucent_paths(nt, n.inputs[2], w * f, ctx, out, depth + 1)
    elif n.type == "ADD_SHADER":
        _translucent_paths(nt, n.inputs[0], w, ctx, out, depth + 1)
        _translucent_paths(nt, n.inputs[1], w, ctx, out, depth + 1)
    elif n.type == "GROUP" and n.node_tree is not None:
        go = [x for x in n.node_tree.nodes if x.type == "GROUP_OUTPUT"]
        if go:
            s = go[0].inputs.get(fs.name)
            if s is not None:
                _translucent_paths(n.node_tree, s, w, ctx + [(n, ctx)], out, depth + 1)
    elif n.type == "BSDF_TRANSLUCENT":
        val = 1.0
        c = n.inputs.get("Color")
        if c is not None and c.is_linked and c.links[0].from_node.type == "HUE_SAT":
            hv = c.links[0].from_node.inputs.get("Value")
            val = _const(hv, ctx) if hv is not None else 1.0
        out.append((w, val))


def translucency(mat):
    """The weight of the Translucent BSDF(s) under the material output, x the value its colour gets over the leaf's
    (a Hue/Saturation/Value node between them), 0 without one.  Poly Haven's plant group: Add(Principled, Mix(nothing,
    Translucent, Translucency x Alpha)): the input Translucency."""
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return 0.0
    nt = mat.node_tree
    outn = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) or \
        next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if outn is None:
        return 0.0
    found = []
    _translucent_paths(nt, outn.inputs["Surface"], 1.0, [], found)
    return round(float(sum(w * v for w, v in found)), 4)


# ---------- per-vertex sky occlusion of each plant mesh, on the web export's own geometry

AO_ATTR = "_WS_VEGAO"
AO_BIN = "vertex_ao.bin"
_CT = {5120: "i1", 5121: "u1", 5122: "i2", 5123: "u2", 5125: "u4", 5126: "f4"}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def read_glb(path):
    """(json, bin as a numpy uint8 array) of a .glb."""
    import numpy as np
    with open(path, "rb") as f:
        head = f.read(20)
        jl = int.from_bytes(head[12:16], "little")
        js = json.loads(f.read(jl).decode("utf-8"))
        bh = f.read(8)
        bl = int.from_bytes(bh[0:4], "little")
        b = np.frombuffer(f.read(bl), np.uint8)
    return js, b


def accessor(js, b, i):
    """An accessor as a float64 (count, n) numpy array (normalized integers scaled to 0..1 / -1..1)."""
    import numpy as np
    a = js["accessors"][i]
    n = _NC[a["type"]]
    dt = np.dtype("<" + _CT[a["componentType"]])
    cnt = a["count"]
    if "bufferView" not in a:
        return np.zeros((cnt, n))
    bv = js["bufferViews"][a["bufferView"]]
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or dt.itemsize * n
    raw = np.lib.stride_tricks.as_strided(b[off:], shape=(cnt, n * dt.itemsize), strides=(stride, 1))
    out = np.ascontiguousarray(raw).view(dt).reshape(cnt, n).astype(np.float64)
    if a.get("normalized"):
        out /= float(np.iinfo(dt).max)
    return out


def _image_file(js, b, tex_index, tmp_dir, cache):
    """The texture's image written to a temp file (glTF embedded PNG / JPEG) -> path or None."""
    if tex_index is None:
        return None
    t = js["textures"][tex_index]
    src = t.get("source")
    if src is None:
        return None
    if src in cache:
        return cache[src]
    im = js["images"][src]
    if "bufferView" not in im:
        cache[src] = None
        return None
    bv = js["bufferViews"][im["bufferView"]]
    data = bytes(b[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])
    ext = ".png" if im.get("mimeType", "image/png") == "image/png" else ".jpg"
    p = os.path.join(tmp_dir, "img_%d%s" % (src, ext))
    with open(p, "wb") as f:
        f.write(data)
    cache[src] = p
    return p


def _ao_material(name, img_path, cutoff, masked):
    """White diffuse with the leaf's cut-out (alpha > cutoff) as transparency: the shadow rays see the leaf's shape."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    dif = nt.nodes.new("ShaderNodeBsdfDiffuse")
    dif.inputs["Color"].default_value = (0.8, 0.8, 0.8, 1.0)
    if masked and img_path:
        img = bpy.data.images.load(img_path, check_existing=True)
        img.colorspace_settings.name = "Non-Color"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.interpolation = "Closest"
        uv = nt.nodes.new("ShaderNodeUVMap")
        uv.uv_map = "uv0"
        nt.links.new(uv.outputs[0], tex.inputs["Vector"])
        gt = nt.nodes.new("ShaderNodeMath")
        gt.operation = "GREATER_THAN"
        gt.inputs[1].default_value = float(cutoff)
        nt.links.new(tex.outputs["Alpha"], gt.inputs[0])
        # opaque where the bake samples (a bake path starts as a camera ray): a card's vertices sit in its cut-away
        # corners, and a transparent point bakes no diffuse light at all; every other ray sees the cut-out
        lp = nt.nodes.new("ShaderNodeLightPath")
        mx = nt.nodes.new("ShaderNodeMath")
        mx.operation = "MAXIMUM"
        nt.links.new(gt.outputs[0], mx.inputs[0])
        nt.links.new(lp.outputs["Is Camera Ray"], mx.inputs[1])
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(mx.outputs[0], mix.inputs[0])
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(dif.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
    else:
        nt.links.new(dif.outputs[0], out.inputs["Surface"])
    return m


def vertex_occlusion(glb_path, stems, out_dir, samples=64, spacing_m=400.0, log=_log):
    """Per vertex of every plant mesh of the web export (`glb_path`, primitives whose material stem is in `stems`):
    the sky's visibility on each side of the surface through the plant's OWN geometry (the leaves' cut-outs
    respected), Cycles DIFFUSE direct under a uniform white world, the mesh alone (one copy, far from the others).
    The grid's probes hold every other occluder; this holds what is smaller than a cell: a leaf deep in a crown.
    -> (rows, bytes): rows = [{mesh, primitive, count, offset}], bytes = uint8 (front, back) per vertex in the order
    of the glTF's own vertices, written to out_dir/vertex_ao.bin."""
    import numpy as np
    import tempfile
    js, b = read_glb(glb_path)
    mats = js.get("materials") or []
    want = {i for i, m in enumerate(mats) if vp.stem_match(m.get("name", ""), stems)}
    jobs = []                                            # (mesh index, [(prim index, prim)])
    for mi, me in enumerate(js.get("meshes") or []):
        prims = [(pi, p) for pi, p in enumerate(me["primitives"]) if p.get("material") in want and
                 "POSITION" in p["attributes"] and p.get("mode", 4) == 4]
        if prims:
            jobs.append((mi, prims))
    if not jobs:
        return [], b""
    # one bake per distinct geometry: a material variant is a copy of the same mesh (the jacaranda: 4 x 2.9 M vertices),
    # and the same bytes on each lets compress.mjs's dedup keep one accessor for all of them
    import hashlib
    first, same = {}, {}
    for mi, prims in jobs:
        h = hashlib.sha1()
        for pi, p in prims:
            h.update(accessor(js, b, p["attributes"]["POSITION"]).astype(np.float32).tobytes())
            if "indices" in p:
                h.update(accessor(js, b, p["indices"]).astype(np.int64).tobytes())
        k = h.hexdigest()
        if k in first:
            same[mi] = first[k]
        else:
            first[k] = mi
    dups = [(mi, prims) for mi, prims in jobs if mi in same]
    jobs = [(mi, prims) for mi, prims in jobs if mi not in same]
    sc = bpy.data.scenes.new("_ws_vegao")
    sc.render.engine = "CYCLES"
    report = {"warnings": []}
    from . import light_bake as lb
    lb.setup_device(sc, "AUTO", report)
    sc.cycles.samples = int(samples)
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 0
    sc.cycles.transparent_max_bounces = 32
    w = bpy.data.worlds.new("_ws_vegao_world")
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs["Strength"].default_value = 1.0
    sc.world = w
    tmp = tempfile.mkdtemp(prefix="ws_vegao_")
    imgs = {}
    matcache = {}
    objs = []
    smooth_faces = {}
    cols = int(math.ceil(math.sqrt(len(jobs))))
    for k, (mi, prims) in enumerate(jobs):
        V, F, UV, slots, ranges = [], [], [], [], []
        base = 0
        for si, (pi, p) in enumerate(prims):
            pos = accessor(js, b, p["attributes"]["POSITION"])
            n = len(pos)
            uv = accessor(js, b, p["attributes"]["TEXCOORD_0"]) if "TEXCOORD_0" in p["attributes"] else np.zeros((n, 2))
            idx = accessor(js, b, p["indices"])[:, 0].astype(np.int64) if "indices" in p else np.arange(n)
            V.append(pos); UV.append(uv)
            F.append(idx.reshape(-1, 3) + base)
            slots.append(np.full(len(idx) // 3, si, np.int32))
            ranges.append((pi, base, n))
            base += n
        V = np.concatenate(V); F = np.concatenate(F); UV = np.concatenate(UV); S = np.concatenate(slots)
        smooth_faces[mi] = F
        Vb = np.stack([V[:, 0], -V[:, 2], V[:, 1]], axis=1)          # glTF -> Blender
        off = np.array([(k % cols) * spacing_m, (k // cols) * spacing_m, 0.0])
        Vb = Vb - Vb.mean(axis=0) + off
        me = bpy.data.meshes.new("_ws_vegao_%d" % mi)
        me.vertices.add(len(Vb))
        me.vertices.foreach_set("co", Vb.astype(np.float32).ravel())
        nl = F.size
        me.loops.add(nl)
        me.loops.foreach_set("vertex_index", F.ravel().astype(np.int32))
        me.polygons.add(len(F))
        me.polygons.foreach_set("loop_start", np.arange(0, nl, 3, dtype=np.int32))
        me.polygons.foreach_set("material_index", S)
        me.update(calc_edges=True)
        uvl = me.uv_layers.new(name="uv0")
        luv = UV[F.ravel()]
        uvl.data.foreach_set("uv", np.stack([luv[:, 0], 1.0 - luv[:, 1]], axis=1).astype(np.float32).ravel())
        for pi, p in prims:
            mat = mats[p["material"]]
            key = p["material"]
            if key not in matcache:
                pbr = mat.get("pbrMetallicRoughness") or {}
                tex = (pbr.get("baseColorTexture") or {}).get("index")
                masked = mat.get("alphaMode") in ("MASK", "BLEND")
                matcache[key] = _ao_material("_ws_vegao_m%d" % key, _image_file(js, b, tex, tmp, imgs),
                                             mat.get("alphaCutoff", 0.5), masked)
            me.materials.append(matcache[key])
        ca = me.color_attributes.new("AO", "FLOAT_COLOR", "POINT")
        me.color_attributes.active_color = ca
        ob = bpy.data.objects.new("_ws_vegao_%d" % mi, me)
        sc.collection.objects.link(ob)
        objs.append((ob, mi, ranges, len(Vb)))
    log("WEBSHIP_BLENDER_PROGRESS vertex occlusion: %d plant meshes, %d vertices" %
        (len(objs), sum(o[3] for o in objs)))
    vl = sc.view_layers[0]

    def bake():
        for o in vl.objects:
            o.select_set(True, view_layer=vl)
        vl.objects.active = objs[0][0]
        with bpy.context.temp_override(scene=sc, view_layer=vl, active_object=objs[0][0], object=objs[0][0],
                                       selected_objects=[o[0] for o in objs],
                                       selected_editable_objects=[o[0] for o in objs]):
            r = bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT"}, target="VERTEX_COLORS", use_clear=True)
        if "FINISHED" not in r:
            raise RuntimeError("vertex occlusion bake did not finish (%s)" % r)
        res = []
        for ob, _, _, nv in objs:
            v = np.empty(nv * 4, np.float32)
            ob.data.color_attributes["AO"].data.foreach_get("color", v)
            res.append(v.reshape(-1, 4)[:, :3] @ np.array(vp.LUMA))
        return res
    t0 = time.time()
    front = bake()
    import bmesh
    for ob, _, _, _ in objs:                             # the other side: the faces turned over, the vertices kept
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
        bm.to_mesh(ob.data)
        bm.free()
        ob.data.update()
    back = bake()
    log("WEBSHIP_BLENDER_PROGRESS vertex occlusion baked in %.1f s" % (time.time() - t0))
    rows, parts, at = [], [], 0
    where = {}                                           # mesh -> its rows (a copy of the geometry reuses them)
    for (ob, mi, ranges, _), f, bk in zip(objs, front, back):
        # two passes of the 1-ring mean (the bake's noise, 64 samples a vertex, is not detail) and 16 levels: the
        # meshopt codec stores a smooth, coarse attribute in a fraction of a byte a vertex (raw 8-bit noise: 1.7)
        F = smooth_faces[mi]
        v = np.stack([f, bk], axis=1)
        for _ in range(2):
            acc = np.zeros_like(v)
            cnt = np.zeros(len(v))
            for c in range(3):
                np.add.at(acc, F[:, c], v[F].sum(axis=1))
                np.add.at(cnt, F[:, c], 3.0)
            v = np.where(cnt[:, None] > 0, acc / np.maximum(cnt[:, None], 1.0), v)
        q = (np.clip(np.rint(v * 15.0), 0, 15) * 17).astype(np.uint8)
        where[mi] = []
        for pi, start, n in ranges:
            parts.append(q[start:start + n].tobytes())
            row = {"mesh": mi, "primitive": pi, "count": int(n), "offset": at,
                   "stem": vp.stem_match(mats[js["meshes"][mi]["primitives"][pi]["material"]].get("name", ""), stems),
                   "mean": [round(float(v[start:start + n, 0].mean()), 4), round(float(v[start:start + n, 1].mean()), 4)]}
            rows.append(row)
            where[mi].append(row)
            at += 2 * n
    for mi, prims in dups:                               # the same bytes (same offset) for a copy of a baked mesh
        for (pi, p), src in zip(prims, where.get(same[mi], [])):
            rows.append(dict(src, mesh=mi, primitive=pi, copy_of=same[mi]))
    data = b"".join(parts)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, AO_BIN), "wb") as fh:
        fh.write(data)
    for ob, _, _, _ in objs:
        bpy.data.objects.remove(ob)
    bpy.data.scenes.remove(sc)
    return rows, data


# ---------- the job

def run_job(job, log=_log):
    import numpy as np
    j = dict(DEFAULT_JOB)
    j.update(job or {})
    if not j.get("out_dir"):
        return False, "job needs out_dir"
    t_all = time.time()
    scene = bpy.data.scenes[j["scene"]] if j.get("scene") else bpy.context.scene
    vl = scene.view_layers[0]
    from . import light_bake as lb
    from . import probes as pr
    lb._render_visibility(scene, vl)
    times = {}
    t0 = time.time()
    objs, mats = vegetation_objects(scene, vl)
    if not objs:
        return False, "no vegetation in scene %s (role vegetation: webship_role or a collection name)" % scene.name
    lo, hi = _bounds_gltf(objs)
    fine = j.get("fine_box") or _camera_box(scene, float(j["fine_pad_m"]))
    cs, pinfo = vp.plan_cascades(lo, hi, fine, j.get("place"))
    times["place"] = round(time.time() - t0, 2)
    log("WEBSHIP_BLENDER_PROGRESS 1/5 placed: %d plants, %d probes in %d cascade(s) (%s)" %
        (len(objs), pinfo["probes"], len(cs), pinfo))

    # validity against the solid scene (no plants: a crown is not a wall)
    t0 = time.time()
    bvh = pr.scene_bvh(scene, min_object_m=0.0, log=log)[0]
    pts_g = [np.array(vp.positions(c), np.float64) for c in cs]
    pts_b = [np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1) for p in pts_g]
    valid = [np.array(_valid(p.tolist(), bvh), bool) if bvh is not None else np.ones(len(p), bool) for p in pts_b]
    times["validity"] = round(time.time() - t0, 2)
    log("WEBSHIP_BLENDER_PROGRESS 2/5 validity: %d of %d probes inside geometry" %
        (sum(int((~v).sum()) for v in valid), sum(len(v) for v in valid)))

    # Cycles
    report = {"warnings": []}
    dev, devnames = lb.setup_device(scene, j.get("device") or "AUTO", report)
    scene.render.engine = "CYCLES"
    cy = scene.cycles
    cy.samples = int(j["samples"])
    cy.use_denoising = False
    if hasattr(cy, "use_adaptive_sampling"):
        cy.use_adaptive_sampling = False
    dirs_g = vp.directions()
    dirs_b = np.array([vp.to_blender(d) for d in dirs_g], np.float64)
    allc = np.concatenate(pts_b)
    t0 = time.time()
    obA, N, K = _probe_mesh("_ws_veg_probes", allc, dirs_b)
    A = _bake(scene, obA, ("DIRECT", "INDIRECT")).reshape(N, K, 3).astype(np.float64)
    times["bake"] = round(time.time() - t0, 2)
    log("WEBSHIP_BLENDER_PROGRESS 3/5 baked %d probes x %d directions in %.1f s" % (N, K, times["bake"]))

    # the sun's visibility: its own small bake (the world black, the other lights hidden, direct only); one more
    # triangle far above everything measures the unoccluded sun in the bake's units
    sun = _sun(scene)
    V = np.zeros(N)
    sun_rgb = [0.0, 0.0, 0.0]
    to_sun = [0.0, 1.0, 0.0]
    if sun is not None:
        t0 = time.time()
        so, to_sun, _ = sun
        sb = vp.to_blender(to_sun)
        top = max(float(allc[:, 2].max()), 0.0) + 200.0
        sky_pt = np.array([[float(allc[:, 0].mean()), float(allc[:, 1].mean()), top]])
        hidden = []
        for o in scene.objects:
            if o.type == "LIGHT" and o is not so and not o.hide_render:
                o.hide_render = True
                hidden.append(o)
        world = scene.world
        black = bpy.data.worlds.new("_ws_black")
        black.use_nodes = True
        bg = black.node_tree.nodes.get("Background")
        if bg is not None:
            bg.inputs["Strength"].default_value = 0.0
        scene.world = black
        cy.samples = int(j["sun_samples"])
        obB, _, _ = _probe_mesh("_ws_veg_sun", np.concatenate([allc, sky_pt]), np.array([sb]))
        B = _bake(scene, obB, ("DIRECT",)).astype(np.float64)
        scene.world = world
        for o in hidden:
            o.hide_render = False
        full = B[-1]
        lum = lambda x: x @ np.array(vp.LUMA)
        V = np.clip(lum(B[:-1]) / max(float(lum(full)), 1e-9), 0.0, 1.0)
        sun_rgb = [float(x) for x in full]
        times["sun"] = round(time.time() - t0, 2)
        log("WEBSHIP_BLENDER_PROGRESS 4/5 sun visibility in %.1f s (unoccluded %s, mean V %.3f)" %
            (times["sun"], [round(x, 4) for x in sun_rgb], float(V.mean())))

    # fit: the sun's direct share out, then colour x (1 + d . n) by least squares (one matrix for every probe)
    t0 = time.time()
    dg = np.array(dirs_g)
    S = np.maximum(dg @ np.array(to_sun), 0.0)                                   # (K,)
    Eamb = np.maximum(A - V[:, None, None] * S[None, :, None] * np.array(sun_rgb)[None, None, :], 0.0)
    L = Eamb @ np.array(vp.LUMA)                                                 # (N, K)
    P = np.array(vp.fit_matrix(dirs_g))                                          # (4, K)
    X = L @ P.T                                                                   # (N, 4)
    a = np.maximum(X[:, 0], 0.0)
    d = np.where(a[:, None] > 1e-9, X[:, 1:] / np.maximum(a[:, None], 1e-12), 0.0)
    n = np.linalg.norm(d, axis=1, keepdims=True)
    d = np.where(n > vp.DIR_MAX, d * vp.DIR_MAX / np.maximum(n, 1e-12), d)
    Ls = L.sum(axis=1)
    chroma = np.where(Ls[:, None] > 1e-12, Eamb.sum(axis=1) / np.maximum(Ls[:, None], 1e-12), 1.0)
    rgb = chroma * a[:, None]
    gain = float(j.get("gain") or 1.0)
    rgb *= gain
    sun_rgb = [x * gain for x in sun_rgb]
    vals = np.concatenate([rgb, d, V[:, None]], axis=1)                          # (N, 7)

    # invalid probes: their valid 6-neighbours' mean, ring after ring (veg_place.fill_invalid, in bulk)
    off = 0
    filled = 0
    per = []
    for c, ok in zip(cs, valid):
        nx, ny, nz = c["dims"]
        cnt = nx * ny * nz
        g = vals[off:off + cnt].reshape(ny, nz, nx, 7).copy()
        okg = ok.reshape(ny, nz, nx).copy()
        for _ in range(max(nx, ny, nz)):
            if okg.all():
                break
            acc = np.zeros_like(g)
            num = np.zeros(okg.shape)
            for ax in range(3):
                for s in (1, -1):
                    sh = np.roll(g * okg[..., None], s, axis=ax)
                    so_ = np.roll(okg, s, axis=ax).astype(float)
                    edge = [slice(None)] * 3
                    edge[ax] = 0 if s == 1 else -1
                    sh[tuple(edge)] = 0.0
                    so_[tuple(edge)] = 0.0
                    acc += sh
                    num += so_
            new = (~okg) & (num > 0)
            if not new.any():
                break
            g[new] = acc[new] / num[new][:, None]
            okg |= new
            filled += int(new.sum())
        per.append(g.reshape(-1, 7))
        off += cnt
    vals = np.concatenate(per)
    times["fit"] = round(time.time() - t0, 2)

    # encode: RGBA8, two slabs per cascade along the depth (veg_place.layout / encode_probe)
    W, H, D, offs = vp.layout(cs)
    scale = float(np.percentile(vals[:, :3].max(axis=1), 99.9)) if len(vals) else 1.0
    scale = max(scale, 1e-6)
    tex = np.zeros((D, H, W, 4), np.uint8)
    off = 0
    for c, so_ in zip(cs, offs):
        nx, ny, nz = c["dims"]
        g = vals[off:off + nx * ny * nz].reshape(ny, nz, nx, 7)
        q = lambda x: np.clip(np.rint(x * 255.0), 0, 255).astype(np.uint8)
        tex[so_:so_ + ny, :nz, :nx, :3] = q(np.sqrt(np.maximum(g[..., :3], 0.0) / scale))
        tex[so_:so_ + ny, :nz, :nx, 3] = q(g[..., 6])
        tex[so_ + ny:so_ + 2 * ny, :nz, :nx, :3] = q(0.5 + 0.5 * g[..., 3:6])
        tex[so_ + ny:so_ + 2 * ny, :nz, :nx, 3] = 255
        off += nx * ny * nz
    os.makedirs(os.path.join(j["out_dir"], OUT_DIR), exist_ok=True)
    rel = OUT_DIR + "/" + OUT_BIN
    with open(os.path.join(j["out_dir"], OUT_DIR, OUT_BIN), "wb") as f:
        f.write(tex.tobytes())

    mat_rows = {}
    for m in sorted(mats, key=lambda x: x.name):
        mat_rows[vp.material_stem(m.name)] = {"translucency": translucency(m), "blender": m.name}

    # per vertex: each plant mesh's own sky occlusion, on the web export's geometry (scene.glb), for the inject step
    vertex = None
    if j.get("glb") and os.path.isfile(j["glb"]):
        t0 = time.time()
        wd = j.get("work_dir") or os.path.join(j["out_dir"], OUT_DIR)
        rows, data = vertex_occlusion(j["glb"], set(mat_rows), wd, int(j.get("ao_samples") or 64), log=log)
        with open(os.path.join(wd, "vertex_ao.json"), "w", encoding="utf-8") as f:
            json.dump({"glb": j["glb"], "attribute": AO_ATTR, "file": AO_BIN, "rows": rows}, f, indent=1)
        times["vertex_ao"] = round(time.time() - t0, 2)
        vertex = {"attribute": AO_ATTR, "primitives": len(rows), "vertices": sum(r["count"] for r in rows),
                  "samples": int(j.get("ao_samples") or 64),
                  "mean": [round(sum(r["mean"][s] * r["count"] for r in rows) / max(1, sum(r["count"] for r in rows)), 4)
                           for s in (0, 1)]}
        # each plant material's mean occlusion (front, back): the viewer can keep only its variation (?vegao=k,n)
        for stem in mat_rows:
            rs = [r for r in rows if r.get("stem") == stem and not r.get("copy_of")]
            n = sum(r["count"] for r in rs)
            if n:
                mat_rows[stem]["ao_mean"] = [round(sum(r["mean"][s] * r["count"] for r in rs) / n, 4) for s in (0, 1)]
    times["total"] = round(time.time() - t_all, 2)
    out = {
        "version": 1,
        "frame": "glTF, metres, Y up; (x, y, z) = (X, Z, -Y)_blender",
        "units": "irradiance as the lightmaps (Blender's DIFFUSE bake x gain); the viewer multiplies by pi",
        "blend": os.path.basename(bpy.data.filepath), "scene": scene.name,
        "volume": {"file": rel, "format": "rgba8", "size": [W, H, D], "scale": round(scale, 6),
                   "encoding": "slab 0: sqrt(rgb / scale), sun visibility; slab 1: d / 2 + 1 / 2, 1",
                   "cascades": [dict(c, slice=o_) for c, o_ in zip(cs, offs)],
                   "bytes": int(tex.nbytes)},
        "sun": {"to_sun": [round(x, 6) for x in to_sun], "rgb": [round(x, 6) for x in sun_rgb],
                "lamp": sun[0].name if sun else None},
        "materials": mat_rows,
        "vertex": vertex,
        "stats": {"plants": len(objs), "probes": int(N), "invalid": int(sum(int((~v).sum()) for v in valid)),
                  "filled": filled, "directions": K, "placement": pinfo, "bounds": [lo, hi],
                  "fine_box": fine, "mean_v": round(float(V.mean()), 4)},
        "bake": {"device": dev, "devices": devnames, "samples": int(j["samples"]), "sun_samples": int(j["sun_samples"]),
                 "gain": gain, "light_paths": {"diffuse_bounces": cy.diffuse_bounces, "max_bounces": cy.max_bounces,
                                               "clamp_indirect": round(float(cy.sample_clamp_indirect), 3)},
                 "seconds": times, "warnings": report["warnings"]},
    }
    with open(os.path.join(j["out_dir"], OUT_JSON), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    log("WEBSHIP_BLENDER_PROGRESS 5/5 written %s (%.2f MB)" % (rel, tex.nbytes / 1048576))
    return True, "%d probes (%s), %.2f MB, %d plants, %d materials, %.0f s" % (
        N, ", ".join("%gm %dx%dx%d" % (c["cell"][0], *c["dims"]) for c in cs), tex.nbytes / 1048576, len(objs),
        len(mat_rows), times["total"])
