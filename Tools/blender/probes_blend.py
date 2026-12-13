"""Headless WebShip reflection probes (Docs/PLAN_BLENDER_BAKE.md L5):

    blender -b -Y <file.blend> --python Tools/blender/probes_blend.py -- <job.json>

Where the probes go (the scene's light probe objects, else the auto-placer's rooms) and, unless the job says
"bake": false, a Cycles panorama per probe.  Job keys: webship_export/probes.py DEFAULT_JOB.  Writes
<out_dir>/probes_blender.json (+ probes_blender/*.hdr).  Last line `WEBSHIP_BLENDER_PROBES PASS|FAIL <summary>`;
exit 0 / 1.  The scene is changed in memory only and never saved.
"""
import json
import os
import sys


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 1:
        print("WEBSHIP_BLENDER_PROBES FAIL usage: blender -b -Y <file.blend> --python probes_blend.py -- <job.json>")
        return 1
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from webship_export import probes
    with open(argv[0], encoding="utf-8") as f:
        job = json.load(f)
    ok, summary = probes.run_job(job)
    print("WEBSHIP_BLENDER_PROBES %s %s" % ("PASS" if ok else "FAIL", summary))
    return 0 if ok else 1


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:                 # never leave without the FAIL line
        import traceback
        traceback.print_exc()
        print("WEBSHIP_BLENDER_PROBES FAIL %s: %s" % (type(e).__name__, e))
    sys.stdout.flush()
    os._exit(code)
