"""Headless WebShip look only (Docs/PLAN_BLENDER_BAKE.md L1): the display LUT + the sidecar's `look` row, without a
whole export (the export writes both itself; this brings an older export up to date):

    blender -b -Y <file.blend> --python Tools/blender/look_blend.py -- --out <export dir> [--scene name]

Writes <out>/look_lut.png and puts the `look` row into <out>/webship_blender.json (validated; the file is rewritten
only when the sidecar is valid with it). Without a sidecar there, the row goes to <out>/webship_look.json.
Prints WEBSHIP_BLENDER_LOOK PASS|FAIL <summary> and exits 0 / 1. -Y keeps auto-run scripts OFF. Nothing is saved
into the .blend.
"""
import json
import os
import sys


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = scene_name = None
    i = 0
    while i < len(argv):
        if argv[i] == "--out" and i + 1 < len(argv):
            out = argv[i + 1]; i += 2
        elif argv[i] == "--scene" and i + 1 < len(argv):
            scene_name = argv[i + 1]; i += 2
        else:
            print("WEBSHIP_BLENDER_LOOK FAIL unknown argument %r" % argv[i]); return 1
    if not out:
        print("WEBSHIP_BLENDER_LOOK FAIL usage: ... --python look_blend.py -- --out <export dir> [--scene name]")
        return 1
    import bpy
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from webship_export import look as lk
    from webship_export import sidecar as sc
    scene = bpy.data.scenes.get(scene_name) if scene_name else bpy.context.scene
    if scene is None:
        print("WEBSHIP_BLENDER_LOOK FAIL no scene %r" % scene_name); return 1
    os.makedirs(out, exist_ok=True)
    row = lk.look_row(scene, lk.bake_lut(scene, out))
    errs = sc.validate_look(row)
    if errs:
        print("WEBSHIP_BLENDER_LOOK FAIL look row: %s" % "; ".join(errs)); return 1
    side = os.path.join(out, sc.SIDECAR_NAME)
    if os.path.isfile(side):
        with open(side, encoding="utf-8") as f:
            data = json.load(f)
        data["look"] = row
        errs = sc.validate_sidecar(data)
        if errs:
            print("WEBSHIP_BLENDER_LOOK FAIL sidecar invalid with the look: %s" % "; ".join(errs[:5])); return 1
        dest = side
    else:
        data, dest = row, os.path.join(out, "webship_look.json")
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    comp = row["compositor"]
    print("WEBSHIP_BLENDER_LOOK PASS view=%s look=%s exposure=%g gamma=%g lut=%s compositor=%s -> %s"
          % (row["view_transform"], row["look"], row["exposure"], row["gamma"], row["lut"]["file"],
             "used" if comp["used"] else "off", os.path.basename(dest)))
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:                 # never leave without the FAIL line
        import traceback
        traceback.print_exc()
        print("WEBSHIP_BLENDER_LOOK FAIL %s: %s" % (type(e).__name__, e))
    sys.stdout.flush()
    os._exit(code)
