"""Headless WebShip vegetation irradiance volume (Docs/PLAN_BLENDER_BAKE.md X2):

    blender -b -Y <file.blend> --python Tools/blender/vegvolume_blend.py -- <job.json>

A grid of irradiance probes over the scene's plants, baked by Cycles, for the viewer's plant materials.  Job keys:
webship_export/veg_volume.py DEFAULT_JOB.  Writes <out_dir>/vegetation.json + vegetation/volume.bin.  Last line
`WEBSHIP_BLENDER_VEGVOLUME PASS|FAIL <summary>`; exit 0 / 1.  The scene is changed in memory only and never saved.
"""
import json
import os
import sys


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 1:
        print("WEBSHIP_BLENDER_VEGVOLUME FAIL usage: blender -b -Y <file.blend> --python vegvolume_blend.py -- <job.json>")
        return 1
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from webship_export import veg_volume
    with open(argv[0], encoding="utf-8") as f:
        job = json.load(f)
    ok, summary = veg_volume.run_job(job)
    print("WEBSHIP_BLENDER_VEGVOLUME %s %s" % ("PASS" if ok else "FAIL", summary))
    return 0 if ok else 1


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:                 # never leave without the FAIL line
        import traceback
        traceback.print_exc()
        print("WEBSHIP_BLENDER_VEGVOLUME FAIL %s: %s" % (type(e).__name__, e))
    sys.stdout.flush()
    os._exit(code)
