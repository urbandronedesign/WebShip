"""Headless WebShip light bake (Cycles lightmaps, Docs/PLAN_BLENDER_BAKE.md C2):

    blender -b -Y <file.blend> --python Tools/blender/bake_blend.py -- <job.json>

The job (JSON; webship_export/light_bake.py DEFAULT_JOB has every key):
    {"out_dir": "<folder>", "preset": "scene" | "preview" | "production" | "final", "scene": null, "atlas_max": 2048,
     "texel_budget": 33554432, "resolution_scale": 1, "lightmaps": "interior", "lightmap_mode": "auto",
     "device": "AUTO", "compute_type": null, "render": null, "samples": null, "denoise": null, "stitch": true,
     "previews": true, "blend": null}
preset "scene" (the default) bakes with the scene's Render Properties: samples, device, denoise on / off, light paths
and clamps (`render`, the export's copy of them, wins over the file's); compute_type = the GPU type to use (OPTIX,
CUDA, ...): this runner's --factory-startup Blender has no user preferences.

Writes <out_dir>/bake.json and <out_dir>/lightmaps/WSLM_<n>.exr (+ _mask.png, _preview.png).  Prints progress lines
`WEBSHIP_BLENDER_PROGRESS i/N phase` and, last, `WEBSHIP_BLENDER_LIGHTBAKE PASS <summary>` only when bake.json was
written, read back and validated, else `WEBSHIP_BLENDER_LIGHTBAKE FAIL <reason>`; exits 0 / 1.

-Y keeps auto-run scripts OFF (a downloaded .blend can carry Python).  The scene is changed in memory (instances
copied, linked data made local, objects frozen) and never saved.
"""
import os
import sys


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 1:
        print("WEBSHIP_BLENDER_LIGHTBAKE FAIL usage: blender -b -Y <file.blend> --python bake_blend.py -- <job.json>")
        return 1
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from webship_export import light_bake
    code, line = light_bake.run_job_file(argv[0])
    print(line)
    return code


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:                 # never leave without the FAIL line
        import traceback
        traceback.print_exc()
        print("WEBSHIP_BLENDER_LIGHTBAKE FAIL %s: %s" % (type(e).__name__, e))
    sys.stdout.flush()
    os._exit(code)
