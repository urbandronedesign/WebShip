"""Blender-headless test of L3, importance-driven texel density (webship_export/texel_density.py, Docs/PLAN_BLENDER_BAKE.md
"L3 texel density").

    blender -b -Y --factory-startup --python Tools/blender/tests/test_texel_density_blender.py --python-exit-code 1

numpy helpers first (charts by UV corners, demand and the frustum, the noise-corrected gradient, the neighbours on the
surface), then a scene built in code like the Pavilion's ground: a 20 m garden grid with a ring out to 200 m that shares
only its corner vertices (two UV charts, the ring taking most of the square), a camera standing in the garden looking
at a wall with a sun shadow on it, a box seen by nobody (behind the wall, far), a sun.  The runner bakes it twice at
16 spp, by the band rule and by importance; checked: bake.json valid both ways, the same atlases, the ground repacked
with its garden chart denser than the ring, the wall raised, the hidden box not raised, the density block (budget,
movers, per class), the map in the glTF convention.  Prints WEBSHIP_TEXEL_DENSITY_BLENDER_TEST PASS|FAIL.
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
from webship_export import texel_density as T  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


# --- numpy helpers
UV = np.array([[[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 1], [0, 1]], [[3, 3], [4, 3], [4, 4]]], np.float64) * 0.1
lab, n = T.tri_charts(UV)
check(n == 2 and lab[0] == lab[1] and lab[2] != lab[0], "tri_charts: two triangles sharing UV corners are one chart: %s" % lab)
bx = T.chart_boxes(UV, lab, n)
check(np.allclose(bx[lab[0]], [0, 0, 0.1, 0.1]) and np.allclose(bx[lab[2]], [0.3, 0.3, 0.4, 0.4]), "chart_boxes: %s" % bx)
opts, _ = T.opts_from(None)
cam = {"pos": (0.0, 0.0, 0.0), "fwd": (0.0, 1.0, 0.0), "right": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "tan_h": 0.5,
       "tan_v": 0.3, "w_in": 1.0, "w_out": 0.25}
P = np.array([[0.0, 10.0, 0.0], [0.0, -10.0, 0.0], [0.0, 20.0, 0.0], [0.0, 10.0, 0.0]])
N = np.array([[0.0, -1.0, 0.0], [0.0, 1.0, 0.0], [0.0, -1.0, 0.0], [0.0, 1.0, 0.0]])
Dm = T.demand(P, N, [cam], opts)
th = opts["theta_px"]
check(abs(Dm[0] - 1.0 / (10 * th)) < 1e-6 and abs(Dm[1] - 0.25 / (10 * th)) < 1e-6 and abs(Dm[2] - Dm[0] / 2) < 1e-6
      and Dm[3] == 0.0, "demand: in the frustum 1 / (d theta), behind it w_out, twice as far half, facing away 0: %s" % Dm)
# the gradient: clusters on a flat field read ~0 once the noise is taken out; a 1 stop / m ramp reads ~1
rng = np.random.default_rng(5)
k = 4000
h = np.full((k, 2), 0.1)
sig = 0.05
flat = np.exp2(rng.normal(0, sig, (k, 4)))
c2, valid, s = T.complexity(flat, h, 1e-9)
check(valid.all() and abs(s - sig) < 0.01 and abs(float(c2.mean())) < 0.05, "a flat field: C^2 ~ 0 after the noise (%g, %g)"
      % (float(c2.mean()), s))
ang = rng.random(k) * 2 * np.pi
ramp = np.exp2(np.stack([np.zeros(k), np.zeros(k), 0.1 * np.cos(ang), 0.1 * np.sin(ang)], axis=1) + rng.normal(0, sig, (k, 4)))
c2, valid, s = T.complexity(ramp, h, 1e-9)
check(abs(float(np.sqrt(max(c2.mean(), 0))) - 1.0) < 0.15, "a 1 stop / m ramp reads ~1: %g" % float(np.sqrt(max(c2.mean(), 0))))
dead = flat.copy()
dead[:10, 2] = 0.0
dead[10:20, 0] = 0.0
c2, valid, s = T.complexity(dead, h, 1e-3)
check(not valid[10:20].any() and valid[:10].all() and np.isfinite(c2).all(), "a point inside geometry is dropped, a dead centre "
      "drops its cluster")
Pn = np.array([[0, 0, 0], [0.05, 0, 0], [0.3, 0, 0], [0, 0.3, 0], [0.01, 0, 0.5]], np.float64)
Nn = np.array([[0, 0, 1]] * 4 + [[1, 0, 0]], np.float64)
nb, hh = T.cluster_neighbours(Pn, Nn, np.full(5, 1.0 / (0.2 * 4)), np.array([0]), dict(opts, delta_m=[0.2, 0.5]))
check(nb[0, 0] == 2 and nb[0, 1] == 3 and abs(hh[0, 0] - 0.3) < 1e-9,
      "neighbours: same orientation, at least delta / 2 away, the second in another direction: %s %s" % (nb, hh))

# --- the scene
tmp = tempfile.mkdtemp(prefix="webship_l3_test_")
scene = bpy.context.scene
scene.name = "L3Scene"
for o in list(scene.objects):
    bpy.data.objects.remove(o)
scene.render.engine = "CYCLES"
scene.render.resolution_x, scene.render.resolution_y = 640, 360
import bmesh  # noqa: E402
bm = bmesh.new()
G, nx = 10.0, 10
V = [[bm.verts.new((-G + 2 * G * i / nx, -G + 2 * G * j / nx, 0.0)) for j in range(nx + 1)] for i in range(nx + 1)]
for i in range(nx):
    for j in range(nx):
        bm.faces.new((V[i][j], V[i + 1][j], V[i + 1][j + 1], V[i][j + 1]))
FAR = 100.0
c = [bm.verts.new((x, y, 0.0)) for x, y in ((-FAR, -FAR), (FAR, -FAR), (FAR, FAR), (-FAR, FAR))]
inner = [V[0][0], V[nx][0], V[nx][nx], V[0][nx]]
for a in range(4):
    b = (a + 1) % 4
    bm.faces.new((c[a], c[b], inner[b], inner[a]))
bm.normal_update()
for f in bm.faces:
    if f.normal.z < 0:
        f.normal_flip()
me = bpy.data.meshes.new("ground")
bm.to_mesh(me)
bm.free()
ground = bpy.data.objects.new("ground", me)
scene.collection.objects.link(ground)
bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 6, 3), rotation=(1.5708, 0, 0))
bpy.context.object.name = "Wall"
bpy.ops.mesh.primitive_cube_add(size=1, location=(-1, 4, 2))          # casts a sun shadow on the wall
bpy.context.object.name = "Caster"
bpy.ops.mesh.primitive_cube_add(size=1.5, location=(60, 80, 0.75))   # far away, behind everything
bpy.context.object.name = "Hidden"
bpy.ops.object.camera_add(location=(0, -4, 1.6), rotation=(1.5708, 0, 0))
scene.camera = bpy.context.object
bpy.ops.object.light_add(type="SUN", rotation=(0.9, 0.0, 0.4))
bpy.context.object.data.energy = 4.0
blend = os.path.join(tmp, "l3.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)

runner = os.path.join(HERE, "..", "bake_blend.py")
out = {}
for mode in ("bands", "importance"):
    o = os.path.join(tmp, mode)
    job = os.path.join(tmp, mode + ".json")
    with open(job, "w", encoding="utf-8") as f:
        json.dump({"out_dir": o, "preset": "preview", "samples": 16, "atlas_max": 1024, "blend": blend, "density": mode,
                   "lightmaps": "exterior", "density_opts": {"samples": 64, "clusters_total": 3000, "repack_max_charts": 256}}, f)
    r = subprocess.run([bpy.app.binary_path, "-b", "-Y", "--factory-startup", blend, "--python", runner, "--", job],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    last = [ln for ln in r.stdout.splitlines() if ln.startswith(B.PASS_TAG)]
    print("\n".join(ln for ln in r.stdout.splitlines() if ln.startswith(("texel density", B.PASS_TAG))))
    check(r.returncode == 0 and last and " PASS " in last[-1], "%s: the runner passes: %s\n%s" % (mode, last, r.stdout[-3000:]))
    p = os.path.join(o, B.BAKE_JSON)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            out[mode] = json.load(f)
        check(B.validate_bake(out[mode], o) == [], "%s: bake.json valid: %s" % (mode, B.validate_bake(out[mode], o)))

if len(out) == 2:
    a, b = out["bands"], out["importance"]
    check(a["density"] is None and a["settings"]["density"] == "bands", "bands: no density block")
    dn = b["density"] or {}
    check(dn.get("mode") == "importance" and dn["views"]["cameras"] and dn["views"]["walk_points"] > 0
          and dn["pre_bake"]["points"] > 0, "importance: views, walk grid and a pre-bake: %s" % dn.get("views"))
    sa = sorted((x["width"], x["height"]) for x in a["atlases"])
    sb = sorted((x["width"], x["height"]) for x in b["atlases"])
    check(len(sb) <= len(sa) and sum(w * h for w, h in sb) <= sum(w * h for w, h in sa),
          "the same atlases (or fewer texels): %s -> %s" % (sa, sb))
    check(b["texels"]["allocated"] <= dn["budget"], "within the budget: %s %s" % (b["texels"]["allocated"], dn["budget"]))
    check(dn["error"] <= dn["error_band"] + 1e-9, "the predicted error does not grow: %s -> %s" % (dn["error_band"], dn["error"]))
    P = {p["object"]: p for p in b["placements"]}
    Pa = {p["object"]: p for p in a["placements"]}
    gr = P.get("ground", {})
    rp = gr.get("uv_repack")
    # C1 lays this ground out face by face (Lightmap Pack: 100 garden quads + 4 ring quads): the ring's quads are the
    # biggest boxes, the garden's the smallest
    check(rp is not None and len(rp["charts"]) >= 2, "the ground is repacked: %s" % (rp and len(rp["charts"])))
    if rp:
        big = max(rp["charts"], key=lambda c: (c["box"][2] - c["box"][0]) * (c["box"][3] - c["box"][1]))
        small = min(rp["charts"], key=lambda c: (c["box"][2] - c["box"][0]) * (c["box"][3] - c["box"][1]))
        check(small["s"] > 4 * big["s"], "the garden's charts are scaled up against the ring's: %s / %s" % (small["s"], big["s"]))
        check(any(m["key"] == gr["key"] for m in dn["repacked"]), "listed in density.repacked")
    check(P["Wall"]["res"] >= Pa["Wall"]["res"], "the wall the camera frames keeps or gains texels: %s -> %s"
          % (Pa["Wall"]["res"], P["Wall"]["res"]))
    check(P["Hidden"]["density"]["D_px_per_m"] < 0.1 * P["Wall"]["density"]["D_px_per_m"],
          "the far box behind everything has a fraction of the wall's demand: %s / %s" % (
              P["Hidden"]["density"]["D_px_per_m"], P["Wall"]["density"]["D_px_per_m"]))
    check(dn.get("method") in ("greedy", "lagrangian", "band rule"), "the allocation method is reported")
    check(all(p.get("density") for p in b["placements"] if p["res"]), "every atlas placement has its density row")
    check(isinstance(dn.get("movers"), list) and isinstance(dn.get("by_class"), dict), "movers and per class")

print("WEBSHIP_TEXEL_DENSITY_BLENDER_TEST %s (%d failed)" % ("FAIL" if fails else "PASS", len(fails)))
sys.exit(1 if fails else 0)
