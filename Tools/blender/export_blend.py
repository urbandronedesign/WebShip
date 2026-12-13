"""Headless WebShip export:

    blender -b -Y <file.blend> --python Tools/blender/export_blend.py -- --out <dir> [--scene name]
        [--no-bake] [--bake-cache <dir>] [--bake-device AUTO|GPU|CPU] [--bake-variants N]

Non-Principled materials are baked to textures (material_bake.py) unless --no-bake.

-Y keeps auto-run scripts OFF (a downloaded .blend can carry Python).  Prints
WEBSHIP_BLENDER_EXPORT PASS|FAIL <summary> and exits 0 / 1.
"""
import os
import sys


def _args():
    argv = sys.argv
    argv = argv[argv.index("--") + 1:] if "--" in argv else []
    out = scene = None
    bake = {}
    i = 0
    while i < len(argv):
        if argv[i] == "--out" and i + 1 < len(argv):
            out = argv[i + 1]; i += 2
        elif argv[i] == "--scene" and i + 1 < len(argv):
            scene = argv[i + 1]; i += 2
        elif argv[i] == "--no-bake":
            bake = False; i += 1
        elif argv[i] == "--bake-cache" and i + 1 < len(argv):
            if bake is not False:
                bake["cache_dir"] = argv[i + 1]
            i += 2
        elif argv[i] == "--bake-device" and i + 1 < len(argv):
            if bake is not False:
                bake["device"] = argv[i + 1]
            i += 2
        elif argv[i] == "--bake-variants" and i + 1 < len(argv):
            if bake is not False:
                bake["variants"] = int(argv[i + 1])
            i += 2
        else:
            i += 1
    return out, scene, bake


def main():
    out, scene_name, bake = _args()
    if not out:
        print("WEBSHIP_BLENDER_EXPORT FAIL usage: -- --out <dir> [--scene name]")
        return 1
    import bpy
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from webship_export import exporter
    scene = None
    if scene_name:
        scene = bpy.data.scenes.get(scene_name)
        if scene is None:
            print("WEBSHIP_BLENDER_EXPORT FAIL no scene named %r (have %s)"
                  % (scene_name, [s.name for s in bpy.data.scenes]))
            return 1
    rep = exporter.export(out, scene, bake=bake)
    if rep["ok"]:
        c, st = rep["counts"], rep["stage"]
        print("WEBSHIP_BLENDER_EXPORT PASS scene=%s objects=%d frozen=%d uv_added=%d lights=%d cameras=%d "
              "instances=%s prototypes=%s unknown_args=%d out=%s"
              % (rep["scene"], c["objects_in_sidecar"], c["frozen"], c["uv_maps_added"], c["lights"],
                 c["cameras"], st.get("instances"), st.get("prototypes"), len(rep["unknown_usd_args"]), out))
        mb = rep.get("material_bake") or {}
        if mb.get("enabled"):
            mc = mb.get("counts") or {}
            print("WEBSHIP_BLENDER_BAKE principled=%s baked=%s (uv=%s mesh=%s atlases=%s constant=%s) fallback=%s "
                  "variant_sets=%s collection_copies=%s seconds=%s bakes=%s cache_hits=%s device=%s"
                  % (mc.get("principled"), mc.get("baked"), mc.get("baked_uv"), mc.get("baked_mesh"),
                     mc.get("atlases"), mc.get("atlases_constant"), mc.get("fallback"), mc.get("variant_sets"),
                     mb.get("collection_copies"), mb.get("seconds"), mb.get("bakes"),
                     mb.get("cache_hits"), mb.get("device")))
        return 0
    print("WEBSHIP_BLENDER_EXPORT FAIL " + " | ".join(rep["errors"])[:1500])
    return 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
