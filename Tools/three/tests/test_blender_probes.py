"""blender_probes.py plan / stamp (Docs/PLAN_BLENDER_BAKE.md L5), no Blender:

    python Tools/three/tests/test_blender_probes.py
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import blender_probes as bp  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)
        print("FAIL", what)


tmp = tempfile.mkdtemp(prefix="ws_bprobes_")
try:
    proj = os.path.join(tmp, "P")
    os.makedirs(os.path.join(proj, "WebShip", "three"))
    intake = os.path.join(proj, "WebShip", "intake.json")
    json.dump({"name": "P"}, open(intake, "w"))
    check("skip" in bp.plan(proj), "no .blend: skipped (a Twinmotion scene)")
    blend = os.path.join(tmp, "s.blend")
    open(blend, "wb").write(b"BLENDER")
    json.dump({"source_blend": blend, "lighting": {"baker": "cycles"}, "blender_lights": {"per_watt": 3.14}}, open(intake, "w"))
    p = bp.plan(proj)
    job = json.load(open(p["job"]))
    check(p.get("stale") == "no probes_blender.json yet", "first run is stale: %s" % p.get("stale"))
    check(job["bake"] is True and job["gain"] == 3.14 and job["blend"] == blend, "baker cycles: bake, gain per_watt: %s" % job)
    check(job["out_dir"] == os.path.join(proj, "WebShip", "three"), "out_dir = WebShip/three")
    three = job["out_dir"]
    os.makedirs(os.path.join(three, "probes_blender"))
    open(os.path.join(three, "probes_blender", "a.hdr"), "wb").write(b"#?RADIANCE")
    json.dump({"bake": {"seconds": 1}, "probes": [{"baked": {"hdr": "probes_blender/a.hdr"}}]},
              open(os.path.join(three, "probes_blender.json"), "w"))
    bp.stamp(proj)
    check((bp.plan(proj)["stale"] or "").startswith("no planar mirrors list"), "made before mirrors: stale")
    json.dump({"bake": {"seconds": 1}, "probes": [{"baked": {"hdr": "probes_blender/a.hdr"}}], "planar": []},
              open(os.path.join(three, "probes_blender.json"), "w"))
    os.remove(os.path.join(proj, "WebShip", "cycles", "probes_stamp.json"))
    check(bp.plan(proj)["stale"] == "no probes_stamp.json (made outside this step)", "no stamp: stale")
    bp.stamp(proj)
    check(bp.plan(proj)["stale"] is None, "after the stamp: current")
    os.remove(os.path.join(three, "probes_blender", "a.hdr"))
    check("missing" in (bp.plan(proj)["stale"] or ""), "a missing panorama: stale")
    open(os.path.join(three, "probes_blender", "a.hdr"), "wb").write(b"#?RADIANCE")
    json.dump({"source_blend": blend, "lighting": {"baker": "cycles", "probes": {"samples": 64}}, "blender_lights": {"per_watt": 3.14}}, open(intake, "w"))
    check(bp.plan(proj)["stale"] == "the job changed", "lighting.probes changed: stale")
    json.dump({"source_blend": blend}, open(intake, "w"))
    check(json.load(open(bp.plan(proj)["job"]))["bake"] is False, "baker lightmass: placement only")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("test_blender_probes: %s" % ("PASS" if not fails else "FAIL %d" % len(fails)))
sys.exit(1 if fails else 0)
