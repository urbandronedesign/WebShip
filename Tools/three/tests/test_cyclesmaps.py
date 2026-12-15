"""Pure-Python tests for Tools/three/cyclesmaps.py (Docs/PLAN_BLENDER_BAKE.md C3): the step's plan (baker, job,
staleness), and the pairing of bake.json placements with the nodes of an Unreal glTF export (world matrix, bounding box,
lightmap UV signature; what is refused and what falls back).  No numpy, no bpy.

    python Tools/three/tests/test_cyclesmaps.py
"""
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "blender"))
import cyclesmaps as C  # noqa: E402
from webship_export import lightmap_uv as lmu  # noqa: E402  (bpy-free)

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# ------------------------------------------------------------------------------------------------- a tiny glTF
def quat_y(deg):
    a = math.radians(deg) / 2
    return [0.0, math.sin(a), 0.0, math.cos(a)]


def glb(nodes, meshes, lightmaps):
    """nodes: [{name, mesh, translation?, rotation?, scale?, lightmap?}], meshes: [{name, pos: [...], uv1: [...], idx}]"""
    js = {"asset": {"version": "2.0"}, "scenes": [{"nodes": list(range(len(nodes)))}], "scene": 0, "nodes": [],
          "meshes": [], "accessors": [], "bufferViews": [], "buffers": [{}]}
    blob = b""

    def add(values, fmt, typ, ctype, n, extra=None):
        nonlocal blob
        while len(blob) % 4:
            blob += b"\0"
        data = struct.pack("<%d%s" % (len(values), fmt), *values)
        js["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob += data
        a = {"bufferView": len(js["bufferViews"]) - 1, "componentType": ctype, "count": len(values) // n, "type": typ}
        a.update(extra or {})
        js["accessors"].append(a)
        return len(js["accessors"]) - 1

    for m in meshes:
        p = m["pos"]
        xs, ys, zs = p[0::3], p[1::3], p[2::3]
        pa = add(p, "f", "VEC3", 5126, 3, {"min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]})
        ua = add(m["uv1"], "f", "VEC2", 5126, 2)
        u0 = add([0.0] * len(m["uv1"]), "f", "VEC2", 5126, 2)
        ia = add(m["idx"], "H", "SCALAR", 5123, 1)
        js["meshes"].append({"name": m["name"], "primitives": [{"attributes": {"POSITION": pa, "TEXCOORD_0": u0,
                                                                               "TEXCOORD_1": ua}, "indices": ia}]})
    for n in nodes:
        d = {k: n[k] for k in ("name", "mesh", "translation", "rotation", "scale") if k in n}
        if n.get("lightmap") is not None:
            d["extensions"] = {C.EXT: {"lightmap": n["lightmap"]}}
        js["nodes"].append(d)
    js["extensions"] = {C.EXT: {"lightmaps": [{"texture": {"index": 0, "texCoord": 1}, "lightmapScale": [1, 1, 1, 1],
                                                "lightmapAdd": [0, 0, 0, 0], "coordinateScaleBias": [1, 1, 0, 0]}
                                               for _ in range(lightmaps)]}}
    js["buffers"][0]["byteLength"] = len(blob)
    return js, blob


# a unit quad split in two triangles, lightmap UVs in [u0, u0 + s] x [v0, v0 + s] (glTF v down)
def quad(name, size=(1.0, 1.0), u0=0.1, v0=0.1, s=0.5):
    w, h = size
    pos = [0, 0, 0, w, 0, 0, w, h, 0, 0, h, 0]
    uv = [u0, v0 + s, u0 + s, v0 + s, u0 + s, v0, u0, v0]
    return {"name": name, "pos": [float(v) for v in pos], "uv1": uv, "idx": [0, 1, 2, 0, 2, 3]}


def bake_sig(u0=0.1, v0=0.1, s=0.5):
    """the bake's uv_signature of quad()'s layout, in Blender's v up (v_b = 1 - v_g)"""
    tri = [(u0, 1 - (v0 + s), u0 + s, 1 - (v0 + s), u0 + s, 1 - v0), (u0, 1 - (v0 + s), u0 + s, 1 - v0, u0, 1 - v0)]
    return lmu.uv_signature(tri)


def blender_matrix(t, yaw_deg=0.0):
    """Blender world matrix (row-major 16) of a rotation about Blender Z + a translation."""
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    return [c, -s, 0, t[0], s, c, 0, t[1], 0, 0, 1, t[2], 0, 0, 0, 1]


# --- the frame: Blender (x, y, z) -> glTF (x, z, -y); a yaw about Blender Z is a rotation about glTF Y
G = C.gltf_from_blender(blender_matrix((1.0, 2.0, 3.0), 90))
check([round(G[i][3], 6) for i in range(3)] == [1.0, 3.0, -2.0], "translation into the glTF frame: %s" % G)
node_m = C._mat_trs({"translation": [1.0, 3.0, -2.0], "rotation": quat_y(90)})
check(C._close_matrix(node_m, G), "a 90 degree yaw in Blender = the glTF node's +90 degrees about Y")
check(C.bbox_to_gltf([[0, 1, 2], [3, 4, 5]]) == [[0, 2, -4], [3, 5, -1]], "the box into the glTF frame")

# --- the signature: the bake's (lightmap_uv.uv_signature, v up) equals the glTF channel's after the v flip
sig_b = bake_sig()
js, blob = glb([{"name": "a_0", "mesh": 0, "lightmap": 0}], [quad("SM_a")], 1)
sig_g = C.gltf_uv_signature(js, blob, 0, 1)
check(abs(sig_g["area"] - sig_b["area"]) < 1e-6 and all(abs(a - b) < 1e-6 for a, b in zip(sig_g["centroid"], sig_b["centroid"])),
      "glTF uv signature = lightmap_uv.uv_signature: %s %s" % (sig_g, sig_b))
check(C.sig_close(sig_g, sig_b, 64)[0], "same layout: close")
check(not C.sig_close(sig_g, bake_sig(u0=0.3), 64)[0], "an island moved 0.2 at res 64: refused")
check("area" in C.sig_close(sig_g, bake_sig(s=0.3), 64)[1], "a resized layout: refused on its area")
check(C.sig_close(sig_g, dict(sig_b, area=sig_b["area"] * 1.03), 64)[0], "3 % area (Unreal re-triangulation): accepted")
check(not C.sig_close(None, sig_b, 64)[0], "no channel: refused")


# --- matching: a chair's two parts share the chair's matrix (told apart by their box), one node's UVs are Unreal's
#     own (refused -> keeps Lightmass), one node has no lightmap (unlit fill), one placement has no node
def placement(key, mesh, t, yaw=0.0, atlas=0, sb=(0.25, 0.25, 0.0, 0.0)):
    return {"key": key, "object": key, "mesh": mesh, "mesh_prim": mesh, "prim": "/root/" + key,
            "matrix_world": blender_matrix(t, yaw), "res": 64, "atlas": atlas, "scale_bias": list(sb)}


bake = {"placements": [placement("chair|seat|0", "seat", (2, 0, 0), 30, sb=(0.25, 0.25, 0, 0)),
                       placement("chair|back|1", "back", (2, 0, 0), 30, sb=(0.25, 0.25, 0.25, 0)),
                       placement("|wall|", "wall", (0, 5, 0)),
                       placement("|paper|", "paper", (1, 1, 1)),
                       placement("|ghost|", "ghost", (9, 9, 9))],
        "meshes": {"seat": {"res": 64, "uv_sig": bake_sig(), "bbox": [[0, -0.0, 0], [1, 0.0, 0.5]]},
                   "back": {"res": 64, "uv_sig": bake_sig(), "bbox": [[0, -0.0, 0], [0.5, 0.0, 1]]},
                   "wall": {"res": 64, "uv_sig": bake_sig(), "bbox": [[0, 0, 0], [1, 0, 1]]},
                   "paper": {"res": 64, "uv_sig": bake_sig(u0=0.4), "bbox": [[0, 0, 0], [1, 0, 1]]},
                   "ghost": {"res": 64, "uv_sig": bake_sig(), "bbox": [[0, 0, 0], [1, 0, 1]]}}}
# glTF boxes: Blender (x, y, z) -> (x, z, -y): seat 1 x 0.5 in glTF x / y, back 0.5 x 1
t_chair = [2.0, 0.0, 0.0]
nodes = [{"name": "Mesh_006_0", "mesh": 1, "translation": t_chair, "rotation": quat_y(30), "lightmap": 0},   # back
         {"name": "Mesh_003_0", "mesh": 0, "translation": t_chair, "rotation": quat_y(30), "lightmap": 1},   # seat
         {"name": "wall_0", "mesh": 2, "translation": [0.0, 0.0, -5.0], "lightmap": 2},
         {"name": "paper_0", "mesh": 2, "translation": [1.0, 1.0, -1.0], "lightmap": 3},                     # wrong UVs
         {"name": "sky", "mesh": 2, "translation": [0.0, 50.0, 0.0]}]                                      # no lightmap
meshes = [quad("SM_seat", (1.0, 0.5)), quad("SM_back", (0.5, 1.0)), quad("SM_wall")]
js, blob = glb(nodes, meshes, 4)
r = C.match(js, blob, bake)
by_node = {m["name"]: m for m in r["matched"]}
check(by_node.get("Mesh_003_0", {}).get("key") == "chair|seat|0" and by_node.get("Mesh_006_0", {}).get("key") == "chair|back|1",
      "the chair's parts at one matrix go by their box, not their (renamed) labels: %s" % by_node)
check(by_node.get("wall_0", {}).get("scale_bias") == [0.25, 0.25, 0.0, 0.0] and by_node["wall_0"]["texCoord"] == 1,
      "the wall carries its tile and the node's lightmap channel")
un = {u["name"]: u for u in r["unmatched_nodes"]}
check(un.get("paper_0", {}).get("fallback") == "lightmass" and "|paper|" in un["paper_0"]["why"],
      "a node whose UVs are not the bake's keeps its Lightmass lightmap, and says why: %s" % un.get("paper_0"))
check(un.get("sky", {}).get("fallback") == "unlit fill", "a node with no lightmap: the viewer's unlit fill")
check({p["key"] for p in r["unused_placements"]} == {"|paper|", "|ghost|"}, "unused placements: %s" % r["unused_placements"])
c = r["counts"]
check(c["matched"] == 3 and c["lightmapped_nodes"] == 4 and c["fallback_lightmass"] == 1 and c["fallback_unlit"] == 1
      and c["refused_uv"] == 1, "counts: %s" % c)

# C3b: placements the bake left out by design (bake.json non_receivers): glass / emission lose their lightmap
# (fallback "none"), a camera-invisible helper is not drawn ("hidden"); a node elsewhere still keeps Lightmass
nr = json.loads(json.dumps(bake))
nr["placements"] = [p for p in nr["placements"] if p["key"] != "|paper|"]
nr["non_receivers"] = [{"object": "lampShade", "mesh": "paper", "kind": "emission", "matrix_world": blender_matrix((1, 1, 1)),
                        "bbox": [[0, 0, 0], [1, 0, 1]]},
                       {"object": "portal", "mesh": "wall", "kind": "camera_invisible", "matrix_world": blender_matrix((0, 50, 0)),
                        "bbox": [[0, 0, 0], [1, 0, 1]]},
                       {"object": "farGlass", "mesh": "wall", "kind": "glass", "matrix_world": blender_matrix((7, 7, 7)),
                        "bbox": [[0, 0, 0], [1, 0, 1]]}]
nodes_nr = nodes[:4] + [{"name": "portal_0", "mesh": 2, "translation": [0.0, 0.0, -50.0], "lightmap": 2}]
js_nr, blob_nr = glb(nodes_nr, meshes, 4)
r3 = C.match(js_nr, blob_nr, nr)
un3 = {u["name"]: u for u in r3["unmatched_nodes"]}
check(un3.get("paper_0", {}).get("fallback") == "none" and "emission" in un3["paper_0"]["why"],
      "an emission-only shade: no lightmap: %s" % un3.get("paper_0"))
check(un3.get("portal_0", {}).get("fallback") == "hidden", "a camera-invisible portal is not drawn: %s" % un3.get("portal_0"))
check(r3["counts"]["non_receivers"] == 1 and r3["counts"]["hidden"] == 1 and r3["counts"]["fallback_lightmass"] == 0,
      "counts: %s" % r3["counts"])
bad_box = json.loads(json.dumps(nr))
bad_box["non_receivers"][0]["bbox"] = [[0, 0, 0], [3, 0, 3]]
r4 = C.match(js_nr, blob_nr, bad_box)
check({u["name"]: u for u in r4["unmatched_nodes"]}["paper_0"]["fallback"] == "lightmass",
      "a non-receiver of another box at that matrix is not this node: Lightmass kept")

# a node with NO lightmap where a placement stands (Unreal made it volumetric, or an exterior lit dynamically: no
# Lightmass bake at all): the channel carrying the bake's layout is found by its signature, the node gets a NEW entry
js_nl, blob_nl = glb([{"name": "wall_0", "mesh": 2, "translation": [0.0, 0.0, -5.0]}], meshes, 0)
r5 = C.match(js_nl, blob_nl, bake)
m5 = r5["matched"][0] if r5["matched"] else {}
check(r5["counts"]["matched"] == 1 and m5.get("new_entry") and m5.get("texCoord") == 1 and r5["counts"]["new_entries"] == 1
      and r5["counts"]["lightmapped_nodes"] == 0, "a lightmap-less node at a placement: its channel found, new entry: %s" % r5)
check(C.uv_channels(js_nl, 2) == [1, 0], "lightmap-likely channels first: %s" % C.uv_channels(js_nl, 2))
# ... and when no channel carries the layout (another mesh's UVs): refused, unlit fill, the reason names the channels
js_nb, blob_nb = glb([{"name": "paper_0", "mesh": 2, "translation": [1.0, 1.0, -1.0]}], meshes, 0)
r6 = C.match(js_nb, blob_nb, bake)
u6 = r6["unmatched_nodes"][0] if r6["unmatched_nodes"] else {}
check(not r6["matched"] and u6.get("fallback") == "unlit fill" and "TEXCOORD_1" in u6.get("why", "")
      and r6["counts"]["refused_uv"] == 1, "no channel fits: refused, unlit fill: %s" % r6)

# an older bake.json (C2: uv_area only, no uv_sig / bbox): the area decides
old = json.loads(json.dumps(bake))
for k, m in old["meshes"].items():
    m["uv_area"] = m.pop("uv_sig")["area"]
    m.pop("bbox")
r2 = C.match(js, blob, old)
check(r2["counts"]["matched"] >= 2, "uv_area only: still pairs what it can: %s" % r2["counts"])


# L2: a tiny placement (bake.json tiny, no tile) pairs on its matrix + box even when its UVs are not the bake's (it
# reads one texel), carries its colour + direction, and is counted as matched (never "unmatched")
tb = json.loads(json.dumps(bake))
tp = next(p for p in tb["placements"] if p["key"] == "|paper|")
tp.update(atlas=None, scale_bias=None, res=0, tiny={"rgb": [0.1, 0.2, 0.3], "dir": [0, 0, 0.5], "texels": 20})
rt = C.match(js, blob, tb)
mt = {m["name"]: m for m in rt["matched"]}
check(mt.get("paper_0", {}).get("tiny") == {"rgb": [0.1, 0.2, 0.3], "dir": [0, 0, 0.5]} and mt["paper_0"]["atlas"] is None
      and "tiny" in mt["paper_0"]["by"], "a tiny placement matches by its box despite other UVs: %s" % mt.get("paper_0"))
check(rt["counts"]["tiny"] == 1 and rt["counts"]["refused_uv"] == 0 and rt["counts"]["matched"] == 4,
      "tiny counted as matched: %s" % rt["counts"])
check(C.engine_oidn_dir(os.path.join(tempfile.gettempdir(), "python.exe")) is None, "no engine: no OIDN dir")

# L3: a placement whose charts the bake scaled apart still pairs on its ORIGINAL layout (uv_sig) and hands its per-chart
# map to cycles_lightmaps.mjs (lightmap_repack.mjs rewrites the node's UVs)
rb = json.loads(json.dumps(bake))
rp = next(p for p in rb["placements"] if p["key"] == "chair|seat|0")
rp["uv_repack"] = {"charts": [{"box": [0, 0, 0.5, 0.5], "s": 1.5, "o": [0, 0]}, {"box": [0.5, 0.5, 1, 1], "s": 0.5, "o": [0, 0]}],
                   "tol": 0.004, "k": 1.5}
rr = C.match(js, blob, rb)
mr = {m["name"]: m for m in rr["matched"]}
check(mr.get("Mesh_003_0", {}).get("uv_repack") == rp["uv_repack"] and rr["counts"]["matched"] == r["counts"]["matched"]
      and not any("uv_repack" in m for m in rr["matched"] if m["name"] != "Mesh_003_0"),
      "uv_repack passed through on the matched row only: %s" % mr.get("Mesh_003_0"))


# ------------------------------------------------------------------------------------------------- the plan
tmp = tempfile.mkdtemp(prefix="ws_cyclesmaps_")
try:
    proj = os.path.join(tmp, "P")
    os.makedirs(os.path.join(proj, "WebShip"))
    intake = os.path.join(proj, "WebShip", "intake.json")
    with open(intake, "w", encoding="utf-8") as f:
        json.dump({"profile": "interior", "blender_lights": {"per_watt": 3.14}}, f)
    p = C.plan(proj)
    check(p["baker"] == "lightmass" and "job" not in p, "default baker: lightmass, nothing planned: %s" % p)
    check(abs(p["gain"] - 3.14) < 1e-9, "gain = per_watt")
    blend = os.path.join(tmp, "scene.blend")
    with open(blend, "wb") as f:
        f.write(b"BLENDER")
    usd_dir = os.path.join(tmp, "export")
    os.makedirs(usd_dir)
    with open(os.path.join(usd_dir, "scene.usdc"), "wb") as f:
        f.write(b"usd")
    with open(os.path.join(usd_dir, "wsLightmap_cache.json"), "w") as f:
        f.write("{}")
    with open(intake, "w", encoding="utf-8") as f:
        json.dump({"profile": "exterior", "source_blend": blend, "source_usd": os.path.join(usd_dir, "scene.usdc"),
                   "lighting": {"baker": "Cycles", "cycles": {"preset": "preview", "atlas_max": 1024}}}, f)
    p = C.plan(proj)
    job = json.load(open(p["job"], encoding="utf-8"))
    check(p["baker"] == "cycles" and not p["problems"], "baker cycles: %s" % p)
    check(job["preset"] == "preview" and job["atlas_max"] == 1024 and job["lightmaps"] == "exterior"
          and job["blend"] == blend and job["out_dir"] == p["bake_dir"], "the job: %s" % job)
    check(job.get("uv_cache", "").endswith("wsLightmap_cache.json"), "the export's layout cache is passed on")
    check(p["stale"] == "no bake.json yet", "no bake yet: stale (%s)" % p["stale"])
    with open(os.path.join(p["bake_dir"], "bake.json"), "w") as f:
        json.dump({"atlases": []}, f)
    check(C.plan(proj)["stale"].startswith("no stamp"), "a bake made outside the step: stale")
    C.stamp(proj)
    check(C.plan(proj)["stale"] is None, "stamped: current")
    st = os.stat(blend)
    os.utime(blend, (st.st_atime, st.st_mtime + 10))
    check(C.plan(proj)["stale"] == "the .blend changed", "the .blend touched: stale")
    C.stamp(proj)
    d = json.load(open(intake, encoding="utf-8"))
    d["lighting"]["cycles"]["preset"] = "final"
    with open(intake, "w", encoding="utf-8") as f:
        json.dump(d, f)
    check(C.plan(proj)["stale"] == "the job changed", "the job changed: stale")
    # C4: a bake.json naming a direction atlas it does not have is stale too
    C.stamp(proj)
    with open(os.path.join(p["bake_dir"], "bake.json"), "w") as f:
        json.dump({"atlases": [{"index": 0, "file": "a.exr", "dir_file": "a_dir.exr"}]}, f)
    with open(os.path.join(p["bake_dir"], "a.exr"), "w") as f:
        f.write("x")
    check(C.plan(proj)["stale"] == "direction a_dir.exr missing", "C4: the direction atlas missing: stale (%s)" % C.plan(proj)["stale"])
    with open(os.path.join(p["bake_dir"], "a_dir.exr"), "w") as f:
        f.write("x")
    check(C.plan(proj)["stale"] is None, "C4: with its direction atlas: current")
    C.stamp(proj)
    with open(os.path.join(usd_dir, "wsLightmap_cache.json"), "w") as f:
        f.write('{"meshes": {"x": 1}}')
    check(C.plan(proj)["stale"] == "the export's lightmap UVs changed", "a new export's layouts: stale (%s)" % C.plan(proj)["stale"])
    C.stamp(proj)
    check(C.plan(proj)["stale"] is None, "stamped with the new layouts: current")
    check(C.BAKE_REV == "S1", "the bake revision moved with the scene settings + material slots (S1: re-bakes)")
    # preset "scene" (the default for a Blender source): the sidecar's render settings go in the job
    with open(os.path.join(usd_dir, "webship_blender.json"), "w", encoding="utf-8") as f:
        json.dump({"render": {"samples": 1024, "diffuse_bounces": 8, "sample_clamp_indirect": 10.0,
                              "compute_type": "OPTIX"}}, f)
    d2 = {"profile": "interior", "source_blend": blend, "source_usd": os.path.join(usd_dir, "scene.usdc"),
          "lighting": {"baker": "cycles"}}
    j2 = C.job_for(d2, "out")
    check(j2["preset"] == "scene" and j2["render"] == {"samples": 1024, "diffuse_bounces": 8, "sample_clamp_indirect": 10.0}
          and j2["compute_type"] == "OPTIX", "no preset, a Blender source: the scene's settings from the sidecar: %s" % j2)
    j3 = C.job_for(dict(d2, lighting={"baker": "cycles", "cycles": {"preset": "Production"}}), "out")
    check(j3["preset"] == "production" and "render" not in j3, "an explicit preset wins: %s" % j3)
    check(C.job_for({"lighting": {"baker": "cycles"}}, "out")["preset"] == "production", "no .blend: production")
    check(C.job_hash(dict(j2, compute_type="CUDA")) == C.job_hash(j2), "the compute type does not change the bake")
    check(C.job_hash(dict(j2, render=dict(j2["render"], diffuse_bounces=2))) != C.job_hash(j2),
          "the scene's bounces do: a new job")
    os.remove(os.path.join(usd_dir, "webship_blender.json"))
    d["lighting"]["cycles"]["blend"] = os.path.join(tmp, "missing.blend")
    with open(intake, "w", encoding="utf-8") as f:
        json.dump(d, f)
    check(any("does not exist" in x for x in C.plan(proj)["problems"]), "lighting.cycles.blend wins, and must exist")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# a Cycles bake holds every lamp, the sun and the world: lights.json marks them baked (an exterior's Unreal level is lit
# dynamically, and the viewer would add its Movable sun on top of the lightmaps), once only
lj = {"lights": [{"name": "Sun", "type": "directional", "mobility": "movable"}, {"name": "Sky", "type": "sky", "mobility": "movable"},
                 {"name": "Lamp", "type": "point", "mobility": "static"}]}
check(C.mark_lights_baked(lj) == 3 and all(l["mobility"] == "static" and l["baked_by"] == "cycles" for l in lj["lights"])
      and lj["lights"][0]["mobility_unreal"] == "movable", "every light marked baked: %s" % lj)
check(C.mark_lights_baked(lj) == 0 and lj["lights"][0]["mobility_unreal"] == "movable", "a second run changes nothing")
tmpd = tempfile.mkdtemp()
os.makedirs(os.path.join(tmpd, "WebShip", "three"))
with open(os.path.join(tmpd, "WebShip", "three", "lights.json"), "w") as f:
    json.dump({"lights": [{"name": "Sun", "type": "directional", "mobility": "movable"}]}, f)
js_l, blob_l = glb([{"name": "wall_0", "mesh": 0, "translation": [0.0, 0.0, 0.0]}], [quad("SM_wall")], 0)
def write_glb(path, js_):
    jb = json.dumps(js_).encode(); jb += b" " * (-len(jb) % 4); bb = blob_l + b"\0" * (-len(blob_l) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bb)) + struct.pack("<II", len(jb), 0x4E4F534A) + jb
                + struct.pack("<II", len(bb), 0x004E4942) + bb)
write_glb(os.path.join(tmpd, "WebShip", "three", "scene.glb"), js_l)
check(C.lights_step(tmpd)["changed"] == 0, "no Cycles lightmaps in scene.glb: lights.json left alone")
js_l["asset"]["extras"] = {"webship_cycles": {"matched": 1}}
write_glb(os.path.join(tmpd, "WebShip", "three", "scene.glb"), js_l)
check(C.lights_step(tmpd)["changed"] == 1 and C.read_json(os.path.join(tmpd, "WebShip", "three", "lights.json"))["lights"][0]["mobility"] == "static",
      "Cycles scene: the Movable sun is marked baked")
shutil.rmtree(tmpd, ignore_errors=True)

# W + G: the glass responses by USD material prim leaf (the Unreal instances' names), from a Blender sidecar
WATER = {"model": "fresnel", "ior": 1.1, "tint": [1, 1, 1]}
FAKE = {"model": "mix", "factor": {"kind": "facing", "blend": 0.2}, "t": [0.97, 0], "r": [0.011, 0.8]}
sd = {"materials": {
    "water": {"kind": "baked", "prim": None, "atlases": ["Plane.002"], "glass_response": WATER},
    "glass_architectural": {"kind": "baked", "prim": None, "atlases": ["Cube.024", "Cube.025"], "glass_response": FAKE},
    "pebbles.ground": {"kind": "baked", "prim": "/root/_materials/pebbles_ground"},
    "Clear Glass": {"kind": "principled", "glass_response": WATER}},
    "material_atlases": [
        {"mesh": "Plane.002", "materials": ["water"], "prims": ["/root/_materials/water__Plane_002"]},
        {"mesh": "Cube.024", "materials": ["glass_architectural"], "prims": ["/root/_materials/glass_architectural__Cube_024"]},
        {"mesh": "Cube.025", "materials": ["glass_architectural"], "prims": ["/root/_materials/glass_architectural__Cube_025"]},
        {"mesh": "Cube.099", "materials": ["other"], "prims": ["/root/_materials/other__Cube_099"]}]}
g = C.glass_by_leaf(sd)
check(g == {"water__Plane_002": WATER, "glass_architectural__Cube_024": FAKE, "glass_architectural__Cube_025": FAKE,
            "Clear_Glass": WATER}, "glass responses by prim leaf: %s" % sorted(g))
check(C.glass_by_leaf({}) == {} and C.glass_by_leaf(None) == {}, "no sidecar: no glass")
tmpg = tempfile.mkdtemp()
try:
    with open(os.path.join(tmpg, "webship_blender.json"), "w", encoding="utf-8") as f:
        json.dump(sd, f)
    usd = os.path.join(tmpg, "scene.usdc")
    check(C.sidecar_of({"source_usd": usd}) == sd, "the sidecar next to the USD")
    check(C.sidecar_of({"steps": {"import": {"sidecar": os.path.join(tmpg, "webship_blender.json")}}}) == sd,
          "the import step's sidecar")
    check(C.sidecar_of({"source_usd": os.path.join(tmpg, "nope", "x.usdc")}) == {}, "no sidecar there: {}")
finally:
    shutil.rmtree(tmpg, ignore_errors=True)

# X1: the bake's sun row in the viewer's terms (glTF frame, three's units x the gain)
sv = C.sun_for_viewer({"light": "Sun", "to_sun": [0.3, -0.4, 0.866], "bake_irradiance": [1 / math.pi, 0.5 / math.pi, 0.2 / math.pi],
                       "mask_scale": 2, "strength": 1.0, "colour": [1, 0.5, 0.2], "angle_deg": 0.5}, 2.0)
check(sv["to_sun"] == [0.3, 0.866, 0.4] and all(abs(a - b) < 1e-6 for a, b in zip(sv["irradiance"], (2.0, 1.0, 0.4)))
      and sv["mask_scale"] == 2, "sun_for_viewer: (x, z, -y), strength x colour x gain: %s" % sv)
check(C.sun_for_viewer(None, 2.0) is None, "no sun row: none")

print("test_cyclesmaps: %d failures" % len(fails) if fails else "test_cyclesmaps: all passed")
sys.exit(1 if fails else 0)
