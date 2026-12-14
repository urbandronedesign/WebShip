"""The vegetation irradiance volume for the web export (Docs/PLAN_BLENDER_BAKE.md X2): the Python half of export-all.ps1's
`vegvolume` step.  Blender runs Tools/blender/vegvolume_blend.py (-b -Y) on the scene's .blend (a grid of Cycles-baked
irradiance probes over the plants + each plant mesh's own sky occlusion per vertex, on this export's scene.glb), then
veg_vertex.mjs writes the occlusion into scene.glb as the attribute _WS_VEGAO.  This file says what must run and stamps
what a good run was made from.

    python veg_volume.py plan  <Project>     prints VEGVOLUME_PLAN {json}
    python veg_volume.py stamp <Project>     after a run that PASSed (Blender and the injection)

Engine Python or any Python 3.9+: no numpy, no bpy.

plan
  Only for a scene that came from Blender (intake.json source_blend / a .blend source) and unless intake.json
  `lighting.vegetation_volume` is false, and when the export's sidecar lists no vegetation; else `skip`.  The job (Tools/blender/webship_export/veg_volume.py DEFAULT_JOB) =
  intake.json `lighting.vegetation` (place, samples, ao_samples, ...) + out_dir = <Project>/WebShip/three, gain =
  blender_lights.per_watt (the lightmaps' units), glb = three/scene.glb, work_dir = <Project>/WebShip/cycles/veg and the
  fine cascade's box = the play zone's near box (intake zones.play shrunk by play_margin_m, as compress's texture policy
  reads it; glTF x / z).  `stale` (Blender must run): no vegetation.json or volume yet, the job or the .blend changed, or
  scene.glb is not the one the vertex occlusion was baked on (the gltf / cyclesmaps steps rewrote it: its plant meshes
  may differ).  `inject` (only veg_vertex.mjs must run): scene.glb lost the attribute while its geometry is the one baked.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cyclesmaps as cm  # noqa: E402

TAG = "VEGVOLUME_PLAN"
OUT_JSON = "vegetation.json"
ATTR = "_WS_VEGAO"


def play_near_box(zones):
    """texture_policy.mjs playBox: intake zones.play (UE cm [X, Y]) -> glTF {minX, maxX, minZ, maxZ}, shrunk by
    play_margin_m; None without one."""
    p = (zones or {}).get("play") or {}
    if not p.get("min") or not p.get("max"):
        return None
    m = float((zones or {}).get("play_margin_m") or 0.0)

    def lo(a, b):
        return (a + b) / 2.0 if a + m >= b - m else a + m

    def hi(a, b):
        return (a + b) / 2.0 if a + m >= b - m else b - m
    x0, x1 = p["min"][0] / 100.0, p["max"][0] / 100.0
    z0, z1 = p["min"][1] / 100.0, p["max"][1] / 100.0
    return {"minX": lo(x0, x1), "maxX": hi(x0, x1), "minZ": lo(z0, z1), "maxZ": hi(z0, z1)}


def job_for(intake: dict, three: str, work: str) -> dict:
    lt = (intake or {}).get("lighting") or {}
    job = dict(lt.get("vegetation") or {})
    job["out_dir"] = three
    job["gain"] = cm.gain_of(intake)
    job["glb"] = os.path.join(three, "scene.glb")
    job["work_dir"] = work
    if "fine_box" not in job:
        fb = play_near_box((intake or {}).get("zones"))
        if fb:
            job["fine_box"] = fb
    b = cm.blend_of(intake)
    if b:
        job["blend"] = b
    return job


def glb_state(path: str):
    """size + mtime of scene.glb, and whether its JSON names the occlusion attribute."""
    if not os.path.isfile(path):
        return None, False
    st = os.stat(path)
    has = False
    try:
        with open(path, "rb") as f:
            head = f.read(20)
            jl = int.from_bytes(head[12:16], "little")
            has = ('"%s"' % ATTR).encode() in f.read(jl)
    except OSError:
        pass
    return {"size": st.st_size, "mtime": int(st.st_mtime)}, has


def staleness(three: str, work: str, job: dict, stamp_path: str):
    """-> (stale reason or None, inject reason or None)."""
    d = cm.read_json(os.path.join(three, OUT_JSON))
    if not d:
        return "no %s yet" % OUT_JSON, None
    vol = (d.get("volume") or {}).get("file")
    if not vol or not os.path.isfile(os.path.join(three, vol)):
        return "volume %s missing" % vol, None
    st = cm.read_json(stamp_path)
    if not st:
        return "no veg_stamp.json (made outside this step)", None
    if st.get("job") != cm.job_hash(job):
        return "the job changed", None
    now = cm.blend_state(job.get("blend"))
    if now and st.get("blend") != now:
        return "the .blend changed", None
    gs, has = glb_state(job["glb"])
    if gs and st.get("glb") != gs:
        if has:
            return "scene.glb changed since the vertex occlusion was baked", None
        ao = cm.read_json(os.path.join(work, "vertex_ao.json"))
        if not ao:
            return "no vertex_ao.json", None
        # the gltf / cyclesmaps steps wrote scene.glb again: the same plant meshes (their vertex counts) only need the
        # attribute back; any other change needs the bake
        if st.get("glb_counts") and st.get("glb_counts") == glb_counts(job["glb"], ao.get("rows") or []):
            return None, "scene.glb was rewritten (gltf / cyclesmaps): the attribute again"
        return "scene.glb's plant meshes changed", None
    return None, None


def glb_counts(path: str, rows: list):
    """The vertex count of each (mesh, primitive) of vertex_ao.json rows in scene.glb now (None: not readable)."""
    try:
        with open(path, "rb") as f:
            head = f.read(20)
            jl = int.from_bytes(head[12:16], "little")
            js = json.loads(f.read(jl).decode("utf-8"))
    except (OSError, ValueError):
        return None
    out = []
    for r in rows:
        try:
            p = js["meshes"][r["mesh"]]["primitives"][r["primitive"]]
            out.append(js["accessors"][p["attributes"]["POSITION"]]["count"])
        except (KeyError, IndexError):
            out.append(-1)
    return out


def has_vegetation(intake: dict):
    """Whether the export's sidecar (webship_blender.json next to the USD the level came from) lists an object with the
    vegetation role (the export's rule: webship_role, the instancer's, a collection name; the bake reads the same rule).
    None when there is no sidecar to read (then Blender decides). Without this an interior with no plant (Archviz Vol3
    through Blender) FAILed the step: "no vegetation in scene" from Blender, after a Blender start for nothing."""
    usd = intake.get("source_usd") or intake.get("source")
    if not usd:
        return None
    side = cm.read_json(os.path.join(os.path.dirname(str(usd)), "webship_blender.json"))
    objs = (side or {}).get("objects")
    if not isinstance(objs, dict):
        return None
    return any(isinstance(o, dict) and o.get("role") == "vegetation" for o in objs.values())


def plan(project: str) -> dict:
    intake_path = os.path.join(project, "WebShip", "intake.json")
    intake = cm.read_json(intake_path, {}) or {}
    three = os.path.join(project, "WebShip", "three")
    cyc = os.path.join(project, "WebShip", "cycles")
    work = os.path.join(cyc, "veg")
    out = {"three": three, "work": work, "intake": intake_path}
    blend = cm.blend_of(intake)
    if not blend:
        out["skip"] = "not a Blender scene (intake.json has no source_blend)"
        return out
    if ((intake.get("lighting") or {}).get("vegetation_volume")) is False:
        out["skip"] = "intake.json lighting.vegetation_volume is false"
        return out
    if has_vegetation(intake) is False:
        out["skip"] = "no vegetation in the scene (no object with the vegetation role in the export's sidecar)"
        return out
    job = job_for(intake, three, work)
    out.update(blend=blend, job=os.path.join(cyc, "veg_job.json"), stamp=os.path.join(cyc, "veg_stamp.json"),
               blender=cm.find_blender(), problems=[])
    if not os.path.isfile(blend):
        out["problems"].append("the .blend %s does not exist" % blend)
    if not os.path.isfile(job["glb"]):
        out["problems"].append("no three/scene.glb (run the gltf step first)")
    os.makedirs(work, exist_ok=True)
    if cm.read_json(out["job"]) != job:
        with open(out["job"], "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1)
    out["stale"], out["inject"] = staleness(three, work, job, out["stamp"])
    return out


def stamp(project: str) -> dict:
    cyc = os.path.join(project, "WebShip", "cycles")
    job = cm.read_json(os.path.join(cyc, "veg_job.json"), {})
    ao = cm.read_json(os.path.join(cyc, "veg", "vertex_ao.json"), {}) or {}
    gs, has = glb_state(job.get("glb") or "")
    s = {"job": cm.job_hash(job), "blend": cm.blend_state(job.get("blend")), "glb": gs, "glb_has_attribute": has,
         "glb_counts": glb_counts(job.get("glb") or "", ao.get("rows") or [])}
    with open(os.path.join(cyc, "veg_stamp.json"), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    return s


def main(argv):
    if len(argv) >= 2 and argv[0] == "plan":
        print(TAG, json.dumps(plan(argv[1])))
        return 0
    if len(argv) >= 2 and argv[0] == "stamp":
        print("VEGVOLUME_STAMP", json.dumps(stamp(argv[1])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
