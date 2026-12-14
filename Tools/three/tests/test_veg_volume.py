"""veg_volume.py plan / stamp (Docs/PLAN_BLENDER_BAKE.md X2), no Blender:

    python Tools/three/tests/test_veg_volume.py
"""
import json
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import veg_volume as vv  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


def write_glb(path, js):
    j = json.dumps(js).encode("utf-8")
    j += b" " * ((4 - len(j) % 4) % 4)
    b = b"\0" * 16
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(j) + 8 + len(b)))
        f.write(struct.pack("<II", len(j), 0x4E4F534A) + j)
        f.write(struct.pack("<II", len(b), 0x004E4942) + b)


GLB = {"asset": {"version": "2.0"}, "accessors": [{"count": 3, "type": "VEC3"}, {"count": 5, "type": "VEC3"}],
       "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}, {"attributes": {"POSITION": 1}}]}]}

# the play zone's near box, as texture_policy.mjs playBox
nb = vv.play_near_box({"play": {"min": [-6600.0, -2900.0], "max": [5400.0, 7100.0]}, "play_margin_m": 30.0})
check(nb == {"minX": -36.0, "maxX": 24.0, "minZ": 1.0, "maxZ": 41.0}, "near box: %s" % nb)
check(vv.play_near_box({"play": {"min": [0, 0], "max": [1000, 1000]}, "play_margin_m": 30.0}) ==
      {"minX": 5.0, "maxX": 5.0, "minZ": 5.0, "maxZ": 5.0}, "a zone under twice the margin: its centre")
check(vv.play_near_box(None) is None and vv.play_near_box({}) is None, "no zone")

tmp = tempfile.mkdtemp(prefix="ws_vegvol_")
try:
    proj = os.path.join(tmp, "P")
    three = os.path.join(proj, "WebShip", "three")
    os.makedirs(three)
    intake = os.path.join(proj, "WebShip", "intake.json")
    json.dump({"name": "P"}, open(intake, "w"))
    check("skip" in vv.plan(proj), "no .blend: skipped")
    blend = os.path.join(tmp, "s.blend")
    open(blend, "wb").write(b"BLENDER")
    json.dump({"source_blend": blend, "lighting": {"vegetation_volume": False}}, open(intake, "w"))
    check("skip" in vv.plan(proj), "lighting.vegetation_volume false: skipped")
    # the export's sidecar lists no vegetation role: skipped (an interior with no plant FAILed in Blender before)
    exp = os.path.join(tmp, "export")
    os.makedirs(exp)
    usd = os.path.join(exp, "s.usdc")
    json.dump({"objects": {"/root/Wall": {"role": "none"}, "/root/Lamp": {"role": "glass"}}},
              open(os.path.join(exp, "webship_blender.json"), "w"))
    json.dump({"source_blend": blend, "source_usd": usd}, open(intake, "w"))
    p = vv.plan(proj)
    check("no vegetation" in (p.get("skip") or ""), "no vegetation role in the sidecar: skipped (%r)" % p.get("skip"))
    check(vv.has_vegetation({"source_usd": usd}) is False and vv.has_vegetation({}) is None
          and vv.has_vegetation({"source_usd": os.path.join(tmp, "nowhere", "x.usdc")}) is None, "has_vegetation: False / unknown")
    json.dump({"objects": {"/root/Tree": {"role": "vegetation"}}}, open(os.path.join(exp, "webship_blender.json"), "w"))
    check(vv.has_vegetation({"source_usd": usd}) is True and "skip" not in vv.plan(proj), "a plant: planned")
    json.dump({"source_blend": blend, "blender_lights": {"per_watt": 0.5},
               "zones": {"play": {"min": [-6600.0, -2900.0], "max": [5400.0, 7100.0]}, "play_margin_m": 30.0}},
              open(intake, "w"))
    p = vv.plan(proj)
    check(p["problems"] and "scene.glb" in p["problems"][0], "no scene.glb: a problem")
    glb = os.path.join(three, "scene.glb")
    write_glb(glb, GLB)
    p = vv.plan(proj)
    job = json.load(open(p["job"]))
    check(not p["problems"] and p["stale"] == "no vegetation.json yet" and p["inject"] is None, "first run: bake: %s" % p)
    check(job["gain"] == 0.5 and job["glb"] == glb and job["fine_box"] == nb and job["work_dir"] == p["work"], "job: %s" % job)
    os.makedirs(os.path.join(three, "vegetation"))
    open(os.path.join(three, "vegetation", "volume.bin"), "wb").write(b"\0" * 8)
    json.dump({"volume": {"file": "vegetation/volume.bin"}}, open(os.path.join(three, "vegetation.json"), "w"))
    check(vv.plan(proj)["stale"].startswith("no veg_stamp.json"), "no stamp: stale")
    # a run: Blender wrote vertex_ao.json, veg_vertex.mjs put the attribute in
    json.dump({"rows": [{"mesh": 0, "primitive": 0, "count": 3, "offset": 0}, {"mesh": 0, "primitive": 1, "count": 5, "offset": 6}]},
              open(os.path.join(p["work"], "vertex_ao.json"), "w"))
    g2 = json.loads(json.dumps(GLB))
    g2["meshes"][0]["primitives"][0]["attributes"][vv.ATTR] = 1
    write_glb(glb, g2)
    st = vv.stamp(proj)
    check(st["glb_has_attribute"] and st["glb_counts"] == [3, 5], "stamp: %s" % st)
    p = vv.plan(proj)
    check(p["stale"] is None and p["inject"] is None, "after the stamp: current: %s" % p)
    # the gltf / cyclesmaps steps wrote scene.glb again (the attribute gone, the same meshes): inject only
    write_glb(glb, dict(GLB, extras={"again": True}))
    p = vv.plan(proj)
    check(p["stale"] is None and p["inject"] and "rewritten" in p["inject"], "rewritten scene.glb: inject only: %s" % p)
    # ... other plant meshes: bake again
    g3 = json.loads(json.dumps(GLB))
    g3["accessors"][1]["count"] = 6
    write_glb(glb, g3)
    check(vv.plan(proj)["stale"] == "scene.glb's plant meshes changed", "other meshes: stale")
    write_glb(glb, g2)
    vv.stamp(proj)
    json.dump({"source_blend": blend, "blender_lights": {"per_watt": 0.5}, "lighting": {"vegetation": {"samples": 64}}},
              open(intake, "w"))
    check(vv.plan(proj)["stale"] == "the job changed", "lighting.vegetation changed: stale")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("test_veg_volume: %s" % ("PASS" if not fails else "FAIL %d" % len(fails)))
sys.exit(1 if fails else 0)
