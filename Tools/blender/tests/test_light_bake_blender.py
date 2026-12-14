"""Blender-headless test of the light bake core (webship_export/light_bake.py, Docs/PLAN_BLENDER_BAKE.md C2).

    blender -b -Y --factory-startup --python Tools/blender/tests/test_light_bake_blender.py

Builds a small room in code (a floor, a wall, a subdivided box placed twice through a collection instance, one copy
scaled down, a chrome cube, a glass sphere, a sun), saves it to a temp .blend, runs the headless runner
(Tools/blender/bake_blend.py) on it at 16 spp, then checks bake.json, the atlases and the numpy helpers.
Prints WEBSHIP_LIGHT_BAKE_BLENDER_TEST PASS|FAIL and exits 0 / 1.
"""
import json
import os
import subprocess
import sys
import tempfile

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from webship_export import light_bake as B  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- the numpy helpers (no scene needed)
tid = np.full((8, 8), -1, np.int32)
tid[0:4, 0:4] = 0
tid[0:4, 4:8] = 1
rgb = np.zeros((8, 8, 3), np.float32)
cov = np.zeros((8, 8), bool)
rgb[1, 1] = 1.0
cov[1, 1] = True
rgb[1, 6] = 3.0
cov[1, 6] = True
d, f = B.dilate(rgb, cov, tid, 1)
check(f[0:3, 0:3].all() and abs(float(d[2, 2, 0]) - 1.0) < 1e-6 and not f[1, 4] and float(d[1, 3, 0]) == 0.0,
      "dilate stays in its tile: %s" % d[..., 0])
d = B.fill_tiles(d, f, tid, 2)
check(abs(float(d[3, 3, 0]) - 1.0) < 1e-6 and abs(float(d[3, 7, 0]) - 3.0) < 1e-6 and float(d[6, 6, 0]) > 0,
      "fill: the tile mean inside tiles, the atlas mean outside")
st = B.stitch(np.arange(12, dtype=np.float32).reshape(2, 2, 3).copy(), np.array([0]), np.array([3]), passes=1)
check(np.allclose(st[0, 0], st[1, 1]) and np.allclose(st[0, 0], [4.5, 5.5, 6.5]), "stitch averages a pair")
L = np.full((8, 8), 0.5)
L[2, 2] = 0.6
m = B.placement_metrics(L, tid >= 0, tid, 2)
check(m[0]["covered"] == 16 and m[0]["black_share"] == 0 and m[0]["noise"] == 0.0 and m[0]["noise_samples"] == 4,
      "metrics: flat tile, one outlier: %s" % m[0])
L[0, 4:8] = 0.0
m = B.placement_metrics(L, tid >= 0, tid, 2)
check(abs(m[1]["black_share"] - 0.25) < 1e-9, "metrics: a black row is a quarter of the tile: %s" % m[1])
c = np.array([[[0.3, 0.2, 0.1]]], np.float32)
h = float(B.hq_luminance(c)[0, 0])
check(abs(h / float(B.luminance(c)[0, 0]) - 1) < 0.03, "HQ round trip within 3 %%: %s" % h)

# --- L2: charts, their own extension, the tiny props' fit
mask = np.zeros((8, 8), bool)
mask[1:3, 1:3] = True          # chart A in tile 0
mask[3, 3] = True              # touches A diagonally: the same chart
mask[1, 5:7] = True            # chart B in tile 1
mask[1:3, 3] = False
lab, n_c, boxes = B.label_charts(mask, tid)
check(n_c == 2 and lab[1, 1] == lab[3, 3] and lab[1, 5] != lab[1, 1] and lab[0, 0] == -1,
      "label_charts: 8-connected, one per tile: %d %s" % (n_c, lab))
mask2 = np.zeros((8, 8), bool)
mask2[2, 2:6] = True           # one row crossing the tile border: two charts
lab2, n2, _ = B.label_charts(mask2, tid)
check(n2 == 2 and lab2[2, 3] != lab2[2, 4], "label_charts: a chart never crosses a tile border: %s" % lab2[2])
kn = np.zeros((6, 6), bool)
kn[2, 2] = True
pp = B.push_pull(np.where(kn[..., None], np.float32(2.0), np.float32(0.0)).astype(np.float32), kn)
check(np.allclose(pp, 2.0), "push_pull fills everything from the one known texel: %s" % pp[..., 0])
big = np.zeros((8, 8, 3), np.float32)
big[mask] = 1.0
big[1, 5:7] = 5.0              # chart B much brighter
crops = B.chart_crops(big, mask, lab, boxes, guard=3)
ca = next(c for c in crops if c[0] == lab[1, 1])
check(np.allclose(ca[3], 1.0), "a chart's crop is its own extension only (no 5 from chart B): %s" % ca[3][..., 0])
rng = np.random.default_rng(3)
Nn = rng.normal(size=(400, 3))
Nn /= np.linalg.norm(Nn, axis=1, keepdims=True)
dtrue = np.array([0.0, 0.0, 0.8])
Et = (0.5 * (1 + Nn @ dtrue))[:, None] * np.array([1.0, 0.8, 0.6])
cf, df, err = B.fit_tiny(Et, Nn)
lum = 0.5 * (B.LUMA[0] + 0.8 * B.LUMA[1] + 0.6 * B.LUMA[2])
check(np.allclose(df, dtrue, atol=0.05) and abs(cf[0] / cf[1] - 1.25) < 0.01 and err < 0.05,
      "fit_tiny recovers colour + direction: %s %s %s" % (cf, df, err))
one = np.tile([0.0, 0.0, 1.0], (50, 1))
cf, df, err = B.fit_tiny(np.full((50, 3), 0.3), one)
check(np.linalg.norm(df) < 0.3 and abs(cf[0] * (1 + df[2]) - 0.3) < 0.02, "fit_tiny: one side only keeps the mean: %s %s" % (cf, df))
check(B.input_scale_of(np.full((4, 4, 3), 0.18, np.float32), np.ones((4, 4), bool)) > 0.99,
      "inputScale = 0.18 / geometric mean")
# C4: the per-texel solve recovers E(n) = A + B . n from the four bakes, keeps the tangential gradient, drops the normal
# part (DIR_UN_RANGE), and the frame matches the bake's node group (tilted_normals)
Nt = rng.normal(size=(64, 3))
Nt /= np.linalg.norm(Nt, axis=1, keepdims=True)
Bt = rng.normal(size=(64, 3)) * 0.3
At = 1.0 + rng.random(64)
Ls = [At + np.sum(Bt * tn, axis=1) for tn in B.tilted_normals(Nt, 45.0)]
dm, km = B.solve_monosh(Ls, Nt, 45.0)
E0 = At + np.sum(Bt * Nt, axis=1)
ut = Bt / E0[:, None] - np.sum(Bt * Nt, axis=1, keepdims=True) / E0[:, None] * Nt
amb = B.tangent_frame(Nt)[3]
check(np.allclose(dm[~amb], ut[~amb], atol=1e-9) and np.allclose(km, 1.0) and np.allclose(np.sum(dm * Nt, axis=1), 0, atol=1e-9),
      "solve_monosh: d = the tangential gradient / E(n0), k = 1")
tn = B.tilted_normals(np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0]]), 45.0)
check(all(np.allclose(np.linalg.norm(t, axis=1), 1) for t in tn) and np.allclose(tn[0], [[0, 0, 1], [1, 0, 0]])
      and np.allclose(tn[1][0], [0, -np.sqrt(0.5), np.sqrt(0.5)]) and np.allclose(tn[1][1], [np.sqrt(0.5), np.sqrt(0.5), 0]),
      "the tangent frame: ref X for a floor (T = -Y), ref Z for a wall (T = +Y): %s" % tn[1])

# --- the scene
tmp = tempfile.mkdtemp(prefix="webship_lightbake_test_")
scene = bpy.context.scene
scene.name = "BakeScene"
for o in list(scene.objects):
    bpy.data.objects.remove(o)
scene.render.engine = "CYCLES"
scene.cycles.diffuse_bounces = 2


def mesh_obj(name, op, coll=None, **kw):
    op(**kw)
    o = bpy.context.object
    o.name = name
    if coll is not None:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    return o


def mat(name, kind):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    if kind == "metal":
        m.node_tree.nodes.remove(p)
        g = m.node_tree.nodes.new("ShaderNodeBsdfGlossy")
        out = next(n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL")
        m.node_tree.links.new(g.outputs[0], out.inputs["Surface"])
    elif kind == "glass":
        p.inputs["Transmission Weight" if "Transmission Weight" in p.inputs else "Transmission"].default_value = 1.0
    return m


floor = mesh_obj("Floor", bpy.ops.mesh.primitive_plane_add, size=8)
wall = mesh_obj("Wall", bpy.ops.mesh.primitive_plane_add, size=8, location=(0, 4, 4), rotation=(1.5708, 0, 0))
box_coll = bpy.data.collections.new("BoxAsset")
box = mesh_obj("Box", bpy.ops.mesh.primitive_cube_add, coll=box_coll, size=1, location=(0, 0, 0.5))
box.modifiers.new("sub", "SUBSURF").render_levels = 1
for name, loc, s in (("BoxA", (-2, 0, 0), 1.0), ("BoxB", (2, 1, 0), 0.5)):
    e = bpy.data.objects.new(name, None)
    e.instance_type = "COLLECTION"
    e.instance_collection = box_coll
    e.location = loc
    e.scale = (s, s, s)
    scene.collection.objects.link(e)
chrome = mesh_obj("Chrome", bpy.ops.mesh.primitive_cube_add, size=0.6, location=(0, -2, 0.3))
chrome.data.materials.append(mat("Chrome", "metal"))
glass = mesh_obj("Glass", bpy.ops.mesh.primitive_uv_sphere_add, radius=0.4, location=(1, -1, 0.4))
tack = mesh_obj("Tack", bpy.ops.mesh.primitive_uv_sphere_add, radius=0.03, location=(-1, -1, 0.03))
glass.data.materials.append(mat("Glass", "glass"))
# a shrub in a "vegetation" collection (the export's role by collection name): off the atlas, one colour + direction
veg_coll = bpy.data.collections.new("Vegetation_beds")
scene.collection.children.link(veg_coll)
shrub = mesh_obj("Shrub", bpy.ops.mesh.primitive_ico_sphere_add, coll=veg_coll, radius=0.5, location=(-2, -2, 0.5))
# W + G: a "fake glass" pane (Mix(Facing, Add(Transparent, Glossy), Glossy): the Pavilion's glazing) is glass, not a
# metal baked as an opaque white copy; a particle emitter Cycles does not render places 3 stones (exporter's rule)
fg = bpy.data.materials.new("FakeGlass")
fg.use_nodes = True
nt = fg.node_tree
for n in list(nt.nodes):
    if n.type != "OUTPUT_MATERIAL":
        nt.nodes.remove(n)
tr, g1, g2 = nt.nodes.new("ShaderNodeBsdfTransparent"), nt.nodes.new("ShaderNodeBsdfGlossy"), nt.nodes.new("ShaderNodeBsdfGlossy")
ad, mx, lw = nt.nodes.new("ShaderNodeAddShader"), nt.nodes.new("ShaderNodeMixShader"), nt.nodes.new("ShaderNodeLayerWeight")
nt.links.new(tr.outputs[0], ad.inputs[0]); nt.links.new(g1.outputs[0], ad.inputs[1])
nt.links.new(lw.outputs["Facing"], mx.inputs[0]); nt.links.new(ad.outputs[0], mx.inputs[1]); nt.links.new(g2.outputs[0], mx.inputs[2])
nt.links.new(mx.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
pane = mesh_obj("FakePane", bpy.ops.mesh.primitive_plane_add, size=2, location=(3, -3, 1.5), rotation=(1.5708, 0, 0))
pane.data.materials.append(fg)
stones = bpy.data.collections.new("Stones")                 # placed by the particles only
stone = mesh_obj("Stone", bpy.ops.mesh.primitive_cube_add, coll=stones, size=0.3, location=(0, 0, 0))
pond = mesh_obj("Pond", bpy.ops.mesh.primitive_plane_add, size=2, location=(-3, 3, 0.01))
pond.modifiers.new("ps", "PARTICLE_SYSTEM")
pst = pond.particle_systems[0].settings
pst.count, pst.frame_start, pst.frame_end = 3, 1, 1
pst.render_type, pst.instance_collection, pst.emit_from = "COLLECTION", stones, "FACE"
pond.show_instancer_for_render = False
bpy.ops.object.light_add(type="SUN", rotation=(0.6, 0.2, 0.3))
bpy.context.object.data.energy = 3.0
blend = os.path.join(tmp, "room.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)

out = os.path.join(tmp, "bake")
job = os.path.join(tmp, "job.json")
with open(job, "w", encoding="utf-8") as f:
    json.dump({"out_dir": out, "preset": "preview", "samples": 16, "atlas_max": 256, "blend": blend, "directional": True}, f)
runner = os.path.join(HERE, "..", "bake_blend.py")
r = subprocess.run([bpy.app.binary_path, "-b", "-Y", "--factory-startup", blend, "--python", runner, "--", job],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
last = [ln for ln in r.stdout.splitlines() if ln.startswith(B.PASS_TAG)]
print("\n".join(ln for ln in r.stdout.splitlines() if ln.startswith(("light bake", B.PASS_TAG, B.PROGRESS_TAG))))
check(r.returncode == 0 and last and " PASS " in last[-1], "the runner passes: %s\n%s" % (last, r.stdout[-3000:]))
check(sum(ln.startswith(B.PROGRESS_TAG) for ln in r.stdout.splitlines()) >= 8, "progress lines")

if os.path.isfile(os.path.join(out, B.BAKE_JSON)):
    d = json.load(open(os.path.join(out, B.BAKE_JSON), encoding="utf-8"))
    check(B.validate_bake(d, out) == [], "bake.json valid: %s" % B.validate_bake(d, out))
    objs = sorted(p["object"] for p in d["placements"])
    check(objs == ["Box", "Box", "Chrome", "Floor", "Shrub", "Stone", "Stone", "Stone", "Tack", "Wall"],
          "placements: two boxes, chrome, floor, shrub, three particle stones (not the pond), tack, wall: %s" % objs)
    st_ = [p for p in d["placements"] if p["object"] == "Stone"]
    check(all(p["instancer"] and p["instancer"].startswith("Pond_ps_") for p in st_),
          "the stones are instanced by the export's empties: %s" % [p["instancer"] for p in st_])
    nr = {r["object"]: r["kind"] for r in d.get("non_receivers", [])}
    check(nr.get("FakePane") == "glass" and "FakePane" not in objs, "the fake-glass pane is glass, no receiver: %s" % nr)
    tk = next(p for p in d["placements"] if p["object"] == "Tack")
    check(tk["tiny"] and tk["atlas"] is None and tk["tile"] is None and tk["res"] == 0 and tk["tiny"]["texels"] > 0
          and sum(tk["tiny"]["rgb"]) > 0.05 and tk["tiny"]["dir"][2] > 0.1,
          "the 6 cm tack is tiny: no tile, a lit colour, lit from above: %s" % tk["tiny"])
    sh = next(p for p in d["placements"] if p["object"] == "Shrub")
    check(sh["tiny"] and sh["atlas"] is None and sh["tiny"]["why"] == "vegetation" and sh["tiny"]["scratch_res"] <= B.VEG_SCRATCH_RES
          and sum(sh["tiny"]["rgb"]) > 0.05 and d["counts"]["vegetation_constant"] == 1,
          "the shrub (vegetation collection) is off the atlas: %s %s" % (sh["tiny"], d["counts"]))
    check(d["counts"]["tiny"] == 5 and d["texels"]["tiny_scratch"] > 0 and len(d["atlases"]) == 1,   # tack, shrub, 3 stones
          "the tiny scratch atlas is not written: %s %s" % (d["counts"], d["texels"]))
    check(d["settings"]["denoise_filter"] in ("RTLightmap", "RT") and d["counts"]["charts"] >= 5,
          "denoised per chart: %s, %s charts" % (d["denoiser"], d["counts"]["charts"]))
    check(any(s["object"] == "Glass" for s in d["skipped"]), "glass is not a receiver: %s" % d["skipped"])
    boxes = [p for p in d["placements"] if p["object"] == "Box"]
    check(len({p["mesh"] for p in boxes}) == 1 and len({tuple(p["tile"]) for p in boxes}) == 2,
          "BC4: one mesh, two tiles")
    check({p["instancer"] for p in boxes} == {"BoxA", "BoxB"} and all(p["instancer_prim"].startswith("/root/Box")
                                                                       for p in boxes), "instancers recorded")
    check(boxes[0]["res"] >= boxes[1]["res"] or boxes[1]["res"] >= boxes[0]["res"], "res recorded")
    check(all(p["covered"] > 0 for p in d["placements"] if not p["tiny"]), "every placement has covered texels")
    fl = next(p for p in d["placements"] if p["object"] == "Floor")
    check(fl["lum_p50"] and fl["lum_p50"] > 0.1 and fl["black_share"] < 0.2, "the floor is lit: %s" % fl)
    ch = next(p for p in d["placements"] if p["object"] == "Chrome")
    check(ch["lum_p50"] and ch["lum_p50"] > 0.05, "the chrome cube baked as diffuse (not black): %s" % ch)
    check(d["device"]["type"] in B.GPU_ORDER + ("CPU",) and d["samples"] == 16, "device + samples")
    check(all(m.get("uv_hash") for m in d["meshes"].values()), "every mesh has a uv hash")
    for k in ("prepare", "uvs", "bake", "denoise", "dilate", "write", "total"):
        check(k in d["times"], "time of %s" % k)
    import OpenImageIO as oiio
    a0 = d["atlases"][0]
    img = oiio.ImageInput.open(os.path.join(out, a0["file"]))
    px = img.read_image("float")
    spec = img.spec()
    img.close()
    check(spec.width == a0["width"] and spec.height == a0["height"] and spec.nchannels == 3
          and spec.format == oiio.HALF, "EXR: half RGB at the atlas size")
    x, y, w, h = fl["tile"]
    tile = px[y:y + h, x:x + w]
    check(float(tile.min()) > 0.0, "the floor's tile is dilated: no black texel in it (min %s)" % tile.min())
    check(os.path.isfile(os.path.join(out, a0["mask"])) and os.path.isfile(os.path.join(out, a0["preview"])),
          "mask + preview written")
    # C4: the direction atlas, and the floor's direction leans toward the sun (tangent to the floor, k = 1)
    check(d["directional"] and a0.get("dir_file") and d["settings"]["dir_tilt"] == B.DIR_TILT_DEG,
          "directional bake recorded: %s" % {k: a0.get(k) for k in ("dir_file", "dir_norm_p50")})
    img = oiio.ImageInput.open(os.path.join(out, a0["dir_file"]))
    dpx = img.read_image("float")
    dspec = img.spec()
    img.close()
    check(dspec.nchannels == 4 and dspec.width == a0["width"], "dir EXR: RGBA at the atlas size")
    ft = dpx[y + h // 4:y + 3 * h // 4, x + w // 4:x + 3 * w // 4].reshape(-1, 4)
    sun = next(o for o in bpy.data.objects if o.type == "LIGHT")
    toward = np.array(sun.matrix_world.to_3x3() @ __import__("mathutils").Vector((0, 0, 1)))
    lean = float(np.median(ft[:, :2] @ toward[:2])) if np.linalg.norm(toward[:2]) > 0.1 else 1.0
    check(np.allclose(ft[:, 3], 1.0, atol=1e-3) and np.allclose(ft[:, 2], 0.0, atol=1e-2) and lean > 0.0,
          "the floor's d is tangent (k 1) and leans toward the sun: lean %s, k %s" % (lean, ft[:4, 3]))

print("WEBSHIP_LIGHT_BAKE_BLENDER_TEST", "FAIL %d" % len(fails) if fails else "PASS", tmp)
sys.stdout.flush()
os._exit(1 if fails else 0)
