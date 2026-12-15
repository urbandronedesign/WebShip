"""Blender reflection probes for the web export (Docs/PLAN_BLENDER_BAKE.md L5): the Python half of export-all.ps1's
`blenderprobes` step.  Blender itself runs Tools/blender/probes_blend.py (-b -Y) on the scene's .blend; this file says
whether it must, with which job, and stamps what a good run was made from.

    python blender_probes.py plan  <Project>     the step's plan (prints BLENDERPROBES_PLAN {json})
    python blender_probes.py stamp <Project>     after a run that PASSed

Engine Python or any Python 3.9+: no numpy, no bpy.

plan
  Only for a scene that came from Blender (intake.json source_blend, lighting.cycles.blend or a .blend source); else
  `skip`.  The job (Tools/blender/webship_export/probes.py DEFAULT_JOB) = intake.json `lighting.probes` (bake, place,
  samples, size, size_quest, max_probes, ...) + out_dir = <Project>/WebShip/three + gain = blender_lights.per_watt (the
  export's units, as cyclesmaps).  bake defaults to true when lighting.baker is "cycles" (the panoramas see the same
  light as the lightmaps), false otherwise (placement only: the viewer captures them).  Job + stamp in
  <Project>/WebShip/cycles/probes_job.json, probes_stamp.json; STALE when probes_blender.json or a panorama is missing,
  the job changed or the .blend changed.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cyclesmaps as cm  # noqa: E402

TAG = "BLENDERPROBES_PLAN"
OUT_JSON = "probes_blender.json"


def job_for(intake: dict, out_dir: str) -> dict:
    lt = (intake or {}).get("lighting") or {}
    job = dict(lt.get("probes") or {})
    job.setdefault("bake", cm.baker_of(intake) == "cycles")
    job["out_dir"] = out_dir
    job["gain"] = cm.gain_of(intake)
    b = cm.blend_of(intake)
    if b:
        job["blend"] = b
    return job


def staleness(three_dir: str, job: dict, stamp_path: str) -> str | None:
    d = cm.read_json(os.path.join(three_dir, OUT_JSON))
    if not d:
        return "no %s yet" % OUT_JSON
    st = cm.read_json(stamp_path)
    if not st:
        return "no probes_stamp.json (made outside this step)"
    if st.get("job") != cm.job_hash(job):
        return "the job changed"
    now = cm.blend_state(job.get("blend"))
    if now and st.get("blend") != now:
        return "the .blend changed"
    for p in d.get("probes") or []:
        for k in ("hdr", "hdr_quest"):
            f = (p.get("baked") or {}).get(k)
            if f and not os.path.isfile(os.path.join(three_dir, f)):
                return "panorama %s missing" % f
    if "planar" not in d:
        return "no planar mirrors list (made before the add-on found mirrors)"
    if job.get("bake") and not d.get("bake") and d.get("probes"):
        return "placed but not baked"
    return None


def plan(project: str) -> dict:
    intake_path = os.path.join(project, "WebShip", "intake.json")
    intake = cm.read_json(intake_path, {}) or {}
    three = os.path.join(project, "WebShip", "three")
    cyc = os.path.join(project, "WebShip", "cycles")
    out = {"three": three, "intake": intake_path}
    blend = cm.blend_of(intake)
    if not blend:
        out["skip"] = "not a Blender scene (intake.json has no source_blend)"
        return out
    job = job_for(intake, three)
    out.update(blend=blend, job=os.path.join(cyc, "probes_job.json"), stamp=os.path.join(cyc, "probes_stamp.json"),
               bake=bool(job.get("bake")), blender=cm.find_blender(), problems=[])
    if not os.path.isfile(blend):
        out["problems"].append("the .blend %s does not exist" % blend)
    os.makedirs(cyc, exist_ok=True)
    if cm.read_json(out["job"]) != job:
        with open(out["job"], "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1)
    out["stale"] = staleness(three, job, out["stamp"])
    return out


def stamp(project: str) -> dict:
    cyc = os.path.join(project, "WebShip", "cycles")
    job = cm.read_json(os.path.join(cyc, "probes_job.json"), {})
    s = {"job": cm.job_hash(job), "blend": cm.blend_state(job.get("blend"))}
    with open(os.path.join(cyc, "probes_stamp.json"), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    return s


def main(argv):
    if len(argv) >= 2 and argv[0] == "plan":
        print(TAG, json.dumps(plan(argv[1])))
        return 0
    if len(argv) >= 2 and argv[0] == "stamp":
        print("BLENDERPROBES_STAMP", json.dumps(stamp(argv[1])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
